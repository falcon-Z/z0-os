#!/usr/bin/python3
"""Search a paired Android phone from KRunner and launch apps with scrcpy."""

from fcntl import LOCK_EX, LOCK_NB, flock
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory, TemporaryFile
from threading import Event, Lock, Thread
from time import monotonic, sleep, time

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import Gio, GLib


HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "phone-runner"
SETTINGS = json.loads((CONFIG / "settings.json").read_text(encoding="utf-8"))
ADB = Path(SETTINGS["adb"])
SCRCPY = Path(SETTINGS["scrcpy"])
SCRCPY_NAVIGATION = HOME / ".local/opt/scrcpy-navigation/scrcpy"
PHONE_SERIAL = SETTINGS["serial"]
DISCONNECTED = "Connect your phone via USB or turn on Wireless debugging on the same Wi-Fi network."
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "phone-runner" / f"apps-{PHONE_SERIAL}.json"
AUDIO_CONFIG = CONFIG / "audio.json"
PLACEMENT_CONFIG = CONFIG / "window-placement"
PLACEMENTS = ("floating", "left", "right")
ENV = {**os.environ, "ADB": str(ADB)}
SERVICE = "org.z0os.PhoneRunner"
IFACE = "org.kde.krunner1"
CONNECTION_UNIT = "phone-auto-connect.service"
ICON = "phone-apple-iphone-symbolic"
APP_LINE = re.compile(r"^ [*-] (.+?)[ \t]+([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+)$", re.MULTILINE)
COMMAND = re.compile(r"^(?:ph|phone)(?:\s+(.*))?$", re.IGNORECASE)
KEYGUARD = re.compile(r"(?m)^[ \t]*KeyguardServiceDelegate[ \t]*\r?\n[ \t]+showing=(true|false)\b")
UNLOCK_WAIT_SECONDS = 90
RECONNECT_INTERVALS = (2, 4, 8)
CONNECTED_INTERVAL = 15


def capture(args, timeout):
    result = subprocess.run(
        args, env=ENV, stdin=subprocess.DEVNULL, capture_output=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(detail.splitlines()[-1] if detail else "Command failed.")
    return result.stdout


def phone_transport(recover=False):
    transports = []
    offline = set()
    for line in capture([ADB, "devices"], 4).splitlines():
        columns = line.split()
        if len(columns) < 2:
            continue
        transport, state = columns[:2]
        if state == "device":
            transports.append(transport)
        elif state == "offline":
            offline.add(transport)

    usb = [transport for transport in transports if transport == PHONE_SERIAL]
    wireless = [transport for transport in transports if transport.startswith(f"adb-{PHONE_SERIAL}-")]
    direct = [transport for transport in transports if ":" in transport]
    for transport in usb + wireless + direct:
        try:
            serial = capture([ADB, "-s", transport, "shell", "getprop", "ro.serialno"], 3)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            continue
        if serial.strip() == PHONE_SERIAL:
            return transport

    if recover:
        return recover_transport(offline, wireless)
    raise RuntimeError(DISCONNECTED)


def recover_transport(offline, wireless):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with (CACHE.parent / "connect.lock").open("a") as lock:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(DISCONNECTED) from None

        # Reconnect only transports belonging to the configured hardware serial.
        stale = sorted(transport for transport in offline
                       if transport == PHONE_SERIAL or transport.startswith(f"adb-{PHONE_SERIAL}-"))
        for transport in [*stale, *wireless]:
            try:
                capture([ADB, "-s", transport, "reconnect"], 3)
                return phone_transport()
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                continue
        for line in capture([ADB, "mdns", "services"], 3).splitlines():
            columns = line.split()
            if len(columns) != 3:
                continue
            name, kind, endpoint = columns
            if name.startswith(f"adb-{PHONE_SERIAL}-") and kind.rstrip(".") == "_adb-tls-connect._tcp":
                try:
                    if endpoint in offline:
                        capture([ADB, "-s", endpoint, "reconnect"], 3)
                    capture([ADB, "connect", endpoint], 5)
                    return phone_transport()
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    continue
    raise RuntimeError(DISCONNECTED)


def refresh_catalog(transport=None):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with (CACHE.parent / "refresh.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        transport = transport or phone_transport()
        output = capture([SCRCPY, "-s", transport, "--list-apps"], 25)
        apps = {package: name.strip() for name, package in APP_LINE.findall(output)}
        if not apps:
            raise RuntimeError("scrcpy returned no launchable apps.")

        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=CACHE.parent, delete=False) as stream:
            pending = Path(stream.name)
            try:
                json.dump(apps, stream, ensure_ascii=False)
                stream.flush()
                pending.replace(CACHE)
            finally:
                pending.unlink(missing_ok=True)
    return len(apps)


def keep_connected():
    def cache_apps(transport):
        try:
            print(f"Cached {refresh_catalog(transport)} phone apps.", flush=True)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            print("The phone is connected. The app list will be retried.", flush=True)

    def resumed(_bus, _sender, _path, _interface, _signal, args):
        if not args.unpack()[0]:
            changed.set()

    changed = Event()
    monitor = Gio.NetworkMonitor.get_default()
    monitor.connect("network-changed", lambda *_: changed.set())
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except GLib.Error:
        print("Could not subscribe to system resume events.", flush=True)
    else:
        bus.signal_subscribe(
            "org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
            "/org/freedesktop/login1", None, Gio.DBusSignalFlags.NONE, resumed,
        )
    Thread(target=GLib.MainLoop().run, daemon=True).start()
    connected = False
    failures = 0
    catalog_worker = None
    next_catalog = 0
    print("Looking for the paired phone.", flush=True)
    while True:
        try:
            if not connected:
                # Keep the shared ADB server independent of the auto-connect switch.
                capture(["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect", ADB, "start-server"], 10)
            transport = phone_transport(recover=True)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            if connected:
                print("Waiting for the phone to reconnect.", flush=True)
            connected = False
            interval = RECONNECT_INTERVALS[failures]
            failures = min(failures + 1, len(RECONNECT_INTERVALS) - 1)
        else:
            if not connected:
                print("Phone connected.", flush=True)
            connected = True
            failures = 0
            interval = CONNECTED_INTERVAL
            if monotonic() >= next_catalog and not CACHE.exists() and not (catalog_worker and catalog_worker.is_alive()):
                next_catalog = monotonic() + 30
                catalog_worker = Thread(target=cache_apps, args=(transport,), daemon=True)
                catalog_worker.start()
        if changed.wait(interval):
            changed.clear()
            failures = 0


def auto_connect_enabled():
    result = subprocess.run(
        ["/usr/bin/systemctl", "--user", "is-enabled", "--quiet", CONNECTION_UNIT],
        capture_output=True, timeout=3,
    )
    return result.returncode == 0


def set_auto_connect(enable):
    action = "enable" if enable else "disable"
    try:
        capture(["/usr/bin/systemctl", "--user", action, "--now", CONNECTION_UNIT], 8)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        notify(f"Could not {action} auto-connect. {error}")
    else:
        notify(f"Phone auto-connect {'enabled' if enable else 'disabled'}.")


def notify(message):
    subprocess.run(["/usr/bin/notify-send", "--app-name=Phone Apps", f"--icon={ICON}", "Phone Apps", message], check=False)


def wait_for_unlocked_phone(name):
    deadline = monotonic() + UNLOCK_WAIT_SECONDS
    next_recovery = float("-inf")
    previous_notice = None
    wake_requested = False
    while monotonic() < deadline:
        now = monotonic()
        recover = now >= next_recovery
        if recover:
            next_recovery = now + 6
        try:
            transport = phone_transport(recover=recover)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            notice = f"Phone disconnected. Turn on Wireless debugging or connect by USB to open {name}."
        else:
            adb = [ADB, "-s", transport, "shell"]
            notice = f"Connected to your phone. Waiting for it to respond before opening {name}."
            try:
                policy = capture([*adb, "dumpsys", "window", "policy"], 4)
                lock = KEYGUARD.search(policy)
                if lock is None or lock[1] == "false":
                    return transport
                notice = f"Unlock your phone to open {name}."
                if not wake_requested:
                    wake_requested = True
                    capture([*adb, "input", "keyevent", "KEYCODE_WAKEUP"], 3)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass
        if notice != previous_notice:
            notify(f"{notice} This request will wait up to {UNLOCK_WAIT_SECONDS} seconds.")
            previous_notice = notice
        sleep(2)
    notify(f"Stopped waiting for your phone. Try opening {name} again when your phone is connected and unlocked.")
    return None


class AudioRouting:
    def __init__(self):
        self.lock = Lock()
        self.windows = {}
        self.process = None
        try:
            data = json.loads(AUDIO_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.preferences = data if isinstance(data, dict) else {}

    @staticmethod
    def send(channel, route):
        try:
            channel.send(route, socket.MSG_DONTWAIT)
        except OSError:
            pass

    def publish(self):
        route = b"C" if self.process is not None else b"P"
        for channel in self.windows:
            self.send(channel, route)

    def apply_preference(self):
        if self.windows:
            app, transport = self.windows[next(reversed(self.windows))]
            computer = self.preferences.get(app, "computer") != "phone"
        else:
            computer = False

        if computer and self.process is None:
            try:
                self.process = subprocess.Popen(
                    [SCRCPY, "-s", transport, "--no-window", "--no-control",
                     "--no-power-on", "--audio-source=output", "--require-audio"],
                    env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as error:
                notify(f"Could not send audio to the computer. {error}")
        elif not computer and self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
        self.publish()

    def open_window(self, channel, app, transport):
        with self.lock:
            self.windows[channel] = (app, transport)
            self.apply_preference()

    def activate(self, channel, toggle=False):
        with self.lock:
            app, transport = self.windows.pop(channel)
            self.windows[channel] = app, transport
            if toggle:
                self.preferences[app] = "phone" if self.process is not None else "computer"
                try:
                    AUDIO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
                    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=AUDIO_CONFIG.parent, delete=False) as stream:
                        pending = Path(stream.name)
                        try:
                            json.dump(self.preferences, stream, indent=2, sort_keys=True)
                            stream.write("\n")
                            stream.close()
                            pending.replace(AUDIO_CONFIG)
                        finally:
                            pending.unlink(missing_ok=True)
                except OSError as error:
                    notify(f"Could not save your audio preference. {error}")
            self.apply_preference()

    def poll(self):
        with self.lock:
            if self.process is not None and self.process.poll() is not None:
                self.process = None
                self.publish()
                notify("Computer audio disconnected. Audio is back on the phone.")

    def close_window(self, channel):
        with self.lock:
            if channel in self.windows:
                active = channel is next(reversed(self.windows))
                del self.windows[channel]
                if active:
                    self.apply_preference()


def launch(transport, package, name, mirror, audio, placement):
    try:
        client = SCRCPY_NAVIGATION if SCRCPY_NAVIGATION.is_file() else SCRCPY
        args = [
            client, "-s", transport, "--max-size=1600", "--window-height=800",
            "--turn-screen-off", "--keep-active",
        ]
        if package:
            args += [f"--start-app={package}", f"--window-title={name} · Android"]
            if not mirror:
                args += ["--new-display", "--no-vd-system-decorations", "--no-power-on", "--display-ime-policy=local"]
        else:
            args += ["--window-title=Phone · Android"]

        channel, child = socket.socketpair()
        with channel, child, TemporaryFile() as log:
            environment = {**ENV, "SCRCPY_NAVIGATION_BAR": "1"}
            if placement != "floating":
                # KWin reads the launch preference from the SDL window's app ID.
                environment["SDL_APP_ID"] = f"org.z0os.phone.{placement}"
            pass_fds = ()
            app = package or "mirror"
            if client == SCRCPY_NAVIGATION:
                args.append("--no-audio")
                environment["SCRCPY_AUDIO_FD"] = str(child.fileno())
                pass_fds = (child.fileno(),)
            elif audio.preferences.get(app) == "phone":
                args.append("--no-audio")

            with subprocess.Popen(args, env=environment, pass_fds=pass_fds,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=log) as process:
                child.close()
                channel.settimeout(0.25)
                registered = False
                try:
                    if pass_fds:
                        while process.poll() is None:
                            audio.poll()
                            try:
                                events = channel.recv(64)
                            except TimeoutError:
                                continue
                            if not events:
                                break
                            for event in events:
                                if event == ord("R") and not registered:
                                    audio.open_window(channel, app, transport)
                                    registered = True
                                elif registered and event in (ord("F"), ord("T")):
                                    audio.activate(channel, toggle=event == ord("T"))
                    returncode = process.wait()
                finally:
                    if registered:
                        audio.close_window(channel)
            log.seek(0)
            output = log.read().decode("utf-8", errors="replace") if returncode else ""

        if returncode:
            errors = [line.split("ERROR:", 1)[1].strip() for line in output.splitlines() if "ERROR:" in line]
            detail = errors[-1] if errors else f"scrcpy exited with status {returncode}."
            notify(f"Could not open {name}. {detail}")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        notify(f"Could not open {name}. {error}")


def runner_match(result_id, label, subtext, relevance, actions=()):
    return (result_id, label, ICON, 90, relevance, {
        "subtext": subtext, "actions": dbus.Array(actions, signature="s"),
    })


class PhoneRunner(dbus.service.Object):
    def __init__(self, bus_name):
        super().__init__(bus_name, "/runner")
        self.refresh_worker = None
        self.last_refresh = float("-inf")
        self.pending_launches = set()
        self.pending_lock = Lock()
        self.audio = AudioRouting()
        try:
            placement = PLACEMENT_CONFIG.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            placement = "floating"
        self.window_placement = placement if placement in PLACEMENTS else "floating"

    @dbus.service.method(SERVICE, out_signature="s")
    def GetWindowPlacement(self):
        return self.window_placement

    @dbus.service.method(SERVICE, in_signature="s")
    def SetWindowPlacement(self, placement):
        if placement not in PLACEMENTS:
            raise dbus.exceptions.DBusException("Invalid phone window placement.")
        if placement != self.window_placement:
            with TemporaryDirectory(dir=CONFIG) as directory:
                pending = Path(directory) / PLACEMENT_CONFIG.name
                pending.write_text(f"{placement}\n", encoding="utf-8")
                pending.replace(PLACEMENT_CONFIG)
            self.window_placement = str(placement)

    def refresh(self, announce=False):
        if self.refresh_worker and self.refresh_worker.is_alive():
            if announce:
                notify("The app list is already updating. Try your search again in a few seconds.")
            return

        def update():
            try:
                count = refresh_catalog()
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                if announce:
                    notify(str(error))
            else:
                if announce:
                    notify(f"Updated {count} apps. Open KRunner and type ph to search.")

        self.last_refresh = monotonic()
        self.refresh_worker = Thread(target=update, daemon=True)
        self.refresh_worker.start()

    def catalog(self):
        try:
            updated = CACHE.stat().st_mtime
            apps = json.loads(CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            updated, apps = 0, {}
        if time() - updated > 120 and monotonic() - self.last_refresh > 20:
            self.refresh()
        return apps

    @dbus.service.method(IFACE, out_signature="a(sss)")
    def Actions(self):
        return [("mirror", "Open on the phone screen", ICON)]

    @dbus.service.method(IFACE, in_signature="s", out_signature="a(sssida{sv})")
    def Match(self, query):
        query = query.strip()
        mirror = runner_match("mirror", "Mirror phone", "Open the full phone screen on your desktop", 1.0)
        if query.casefold() == "phmirror":
            return [mirror]
        command = COMMAND.fullmatch(query)
        if not command:
            return []
        search = " ".join((command[1] or "").casefold().split())
        if search == "mirror":
            return [mirror]
        reconnect = runner_match("connect", "Check phone connection", "Reconnect over Wi-Fi or check USB debugging", 0.95)
        if search in ("connect", "reconnect", "status"):
            return [reconnect]
        if search == "refresh":
            return [runner_match("refresh", "Refresh phone apps", "Read the installed apps from your phone", 1.0)]
        if search == "auto":
            enabled = auto_connect_enabled()
            action = "disable" if enabled else "enable"
            status = "on" if enabled else "off"
            return [runner_match(action, f"{action.capitalize()} phone auto-connect", f"Automatic connection is {status}", 1.0)]

        results = []
        if not search:
            results.extend([mirror, reconnect])
        apps = self.catalog()
        for package, name in sorted(apps.items(), key=lambda app: app[1].casefold()):
            label = name.casefold()
            if search == label or search == package:
                relevance = 1.0
            elif search and label.startswith(search):
                relevance = 0.9
            elif all(word in label or word in package for word in search.split()):
                relevance = 0.65
            else:
                continue
            results.append(runner_match(package, name, f"Android app · {package}", relevance, ("mirror",)))
        if not apps:
            results.append(runner_match("refresh", "Load phone apps", "Connect your phone, then refresh the list", 0.8))
        return sorted(results, key=lambda match: -match[4])[:18]

    @dbus.service.method(IFACE, in_signature="ss")
    def Run(self, result_id, action_id):
        if result_id in ("enable", "disable"):
            Thread(target=set_auto_connect, args=(result_id == "enable",), daemon=True).start()
            return
        if result_id == "connect":
            def reconnect():
                try:
                    phone_transport(recover=True)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    notify(DISCONNECTED)
                else:
                    notify("Phone connected. Type ph followed by an app name.")
                    self.refresh()
            Thread(target=reconnect, daemon=True).start()
            return
        if result_id == "refresh":
            self.refresh(announce=True)
            return
        if result_id == "mirror":
            package, name = None, "the phone mirror"
        else:
            name = self.catalog().get(result_id)
            if not name:
                return
            package = str(result_id)
        mirror = action_id == "mirror"
        request = (package, mirror)
        with self.pending_lock:
            if request in self.pending_launches:
                return
            self.pending_launches.add(request)

        def launch_when_ready():
            try:
                transport = wait_for_unlocked_phone(name)
            finally:
                with self.pending_lock:
                    self.pending_launches.remove(request)
            if transport is not None:
                launch(transport, package, name, mirror, self.audio, self.window_placement)

        Thread(target=launch_when_ready, daemon=True).start()


if __name__ == "__main__":
    if sys.argv[1:] == ["--keep-connected"]:
        keep_connected()
    elif sys.argv[1:] == ["--refresh"]:
        try:
            print(f"Cached {refresh_catalog()} phone apps.")
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            raise SystemExit(str(error))
    else:
        DBusGMainLoop(set_as_default=True)
        bus_name = dbus.service.BusName(SERVICE, bus=dbus.SessionBus(), do_not_queue=True)
        runner = PhoneRunner(bus_name)
        GLib.MainLoop().run()
