"""Install Z0 Phone for the current Plasma user."""

import argparse
import ast
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import tempfile


SOURCE = Path(__file__).resolve().parent
HOME = Path.home()
WIDGET = "org.z0os.phone"
PLACEMENT_SCRIPT = "z0-phone-placement"
SERVICE = "org.z0os.PhoneRunner"
AUTOCONNECT = "phone-auto-connect.service"
LEGACY_RUNNER = HOME / ".local/libexec/phone-runner"
SERIAL = re.compile(r"[A-Za-z0-9_-]+")
PANEL_SCRIPT = """
let panel = panels().find(panel => panel.location === "bottom" && panel.screen === 0);
if (!panel) {
    panel = new Panel;
    panel.location = "bottom";
}
const widget = panel.widgets("org.z0os.phone")[0] || panel.addWidget("org.z0os.phone");
if (!widget) throw new Error("Could not add the Phone widget");
widget.index = 0;
if (panel.location !== "bottom" || !panel.widgets("org.z0os.phone").length)
    throw new Error("Phone is missing from the bottom panel");
print(widget.type);
"""


def output(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=10).stdout


def find_tool(name, *locations):
    command = shutil.which(name)
    for path in [*locations, command]:
        if path and os.access(path, os.X_OK) and Path(path).is_file():
            return Path(path).absolute()
    raise ValueError(f"Install {name} and make it available on PATH.")


def legacy_serial():
    if not LEGACY_RUNNER.is_file():
        return None
    for node in ast.parse(LEGACY_RUNNER.read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            if any(isinstance(target, ast.Name) and target.id == "PHONE_SERIAL" for target in node.targets):
                return node.value.value
    return None


def attached_serial(adb):
    serials = set()
    for line in output(adb, "devices").splitlines()[1:]:
        fields = line.split()
        if len(fields) < 2 or fields[1] != "device" or fields[0].startswith("emulator-"):
            continue
        try:
            serial = output(adb, "-s", fields[0], "shell", "getprop", "ro.serialno").strip()
        except subprocess.SubprocessError:
            continue
        if SERIAL.fullmatch(serial):
            serials.add(serial)
    if len(serials) == 1:
        return serials.pop()
    raise ValueError("Authorize one phone in ADB or pass --phone-serial with its hardware serial.")


def systemd_path(path):
    quoted = str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{quoted}"'


def build_runner_plan(config, data, serial=None):
    adb = find_tool("adb", HOME / "Android/Sdk/platform-tools/adb")
    scrcpy = find_tool("scrcpy", HOME / ".local/bin/scrcpy")
    help_text = output(scrcpy, "--help")
    if not all(option in help_text for option in ("--list-apps", "--new-display", "--keep-active")):
        raise ValueError("Install a current scrcpy release with app listing and virtual display support.")
    output("/usr/bin/python3", "-c", "import dbus; from gi.repository import Gio, GLib")
    settings_path = config / "phone-runner/settings.json"
    if serial is None and settings_path.is_file():
        serial = json.loads(settings_path.read_text()).get("serial")
    serial = serial if serial is not None else legacy_serial() or attached_serial(adb)
    if not isinstance(serial, str) or not SERIAL.fullmatch(serial):
        raise ValueError("Use the phone's hardware serial, not an IP address or mDNS name.")

    runner = data / "z0-phone/phone-runner.py"
    unit = config / "systemd/user" / AUTOCONNECT
    enabled = unit.parent / "default.target.wants" / AUTOCONNECT
    service = (
        "[D-BUS Service]\n" f"Name={SERVICE}\n"
        f"Exec=/usr/bin/python3 {shlex.quote(str(runner))}\n"
    )
    settings = {"serial": serial, "adb": str(adb), "scrcpy": str(scrcpy)}
    plan = {
        ("config", "phone-runner/settings.json"): (json.dumps(settings, indent=2) + "\n").encode(),
        ("config", f"systemd/user/{AUTOCONNECT}"): (
            "[Unit]\nDescription=Keep the selected Android phone connected over ADB\n\n"
            "[Service]\n"
            f"ExecStart=/usr/bin/python3 {systemd_path(runner)} --keep-connected\n"
            "Restart=on-failure\nRestartSec=2s\n\n"
            "[Install]\nWantedBy=default.target\n"
        ).encode(),
        ("data", "z0-phone/phone-runner.py"): (SOURCE / "phone-runner.py").read_bytes(),
        ("data", f"dbus-1/services/{SERVICE}.service"): service.encode(),
    }
    if not unit.is_file() or enabled.is_symlink():
        plan["config", f"systemd/user/default.target.wants/{AUTOCONNECT}"] = Path("..") / AUTOCONNECT
    return plan


def build_plan(config, data, serial=None):
    plan = build_runner_plan(config, data, serial)
    plan["data", "krunner/dbusplugins/z0-phone.desktop"] = (SOURCE / "z0-phone.desktop").read_bytes()
    for directory, package in (("plasma/plasmoids", WIDGET), ("kwin/scripts", PLACEMENT_SCRIPT)):
        for asset in sorted((SOURCE / package).rglob("*")):
            if asset.is_file():
                plan["data", f"{directory}/{asset.relative_to(SOURCE)}"] = asset.read_bytes()
    return plan


def matches(path, content):
    if isinstance(content, Path):
        return path.is_symlink() and path.readlink() == content
    return path.is_file() and not path.is_symlink() and path.read_bytes() == content


def write_item(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        pending = Path(staging) / path.name
        if isinstance(content, Path):
            pending.symlink_to(content)
        else:
            pending.write_bytes(content)
        pending.replace(path)


def restart_runner(runner):
    import dbus

    bus = dbus.SessionBus()
    if not bus.name_has_owner(SERVICE):
        return
    daemon = bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus")
    pid = daemon.GetConnectionUnixProcessID(SERVICE, dbus_interface="org.freedesktop.DBus")
    cmdline = Path(f"/proc/{pid}/cmdline")
    if not cmdline.is_file():
        return
    command = cmdline.read_bytes().split(b"\0")
    if any(os.fsencode(path) in command for path in (runner, LEGACY_RUNNER)):
        os.kill(pid, signal.SIGTERM)


def reload_background(roots, changes):
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=10)
    if changes:
        restart_runner(roots["data"] / "z0-phone/phone-runner.py")
        subprocess.run(["systemctl", "--user", "try-restart", AUTOCONNECT], check=True, timeout=15)
    if (roots["config"] / "systemd/user/default.target.wants" / AUTOCONNECT).is_symlink():
        subprocess.run(["systemctl", "--user", "start", AUTOCONNECT], check=True, timeout=15)
    if any(key.startswith(f"kwin/scripts/{PLACEMENT_SCRIPT}/") for _, key in changes):
        import dbus

        bus = dbus.SessionBus()
        if bus.name_has_owner("org.kde.KWin"):
            scripting = bus.get_object("org.kde.KWin", "/Scripting")
            scripting.unloadScript(PLACEMENT_SCRIPT, dbus_interface="org.kde.kwin.Scripting", timeout=10)
            kwin = bus.get_object("org.kde.KWin", "/KWin")
            kwin.reconfigure(dbus_interface="org.kde.KWin", timeout=10)


def reload_session(roots, changes):
    import dbus

    reload_background(roots, changes)
    if not dbus.SessionBus().name_has_owner("org.kde.plasmashell"):
        return False
    if changes and any(key.startswith(f"plasma/plasmoids/{WIDGET}/") for _, key in changes):
        subprocess.run(["systemctl", "--user", "restart", "plasma-plasmashell.service"], check=True, timeout=15)
        subprocess.run(["gdbus", "wait", "--session", "--timeout", "15", "org.kde.plasmashell"], check=True, timeout=16)
    # A previous failed panel refresh must not prevent KRunner from loading Phone.
    key = ["--file", "krunnerrc", "--group", "Plugins", "--key", "z0-phoneEnabled"]
    if output("kreadconfig6", *key).strip() != "true":
        output("kwriteconfig6", "--notify", *key, "true")
    subprocess.run(["systemctl", "--user", "try-restart", "plasma-krunner.service"], check=True, timeout=15)
    runner = dbus.SessionBus().get_object(SERVICE, "/runner")
    match = runner.get_dbus_method("Match", "org.kde.krunner1")
    for query in ("ph", "phmirror"):
        if not any(item[0] == "mirror" for item in match(query, timeout=10)):
            raise ValueError(f"Phone search did not answer {query}.")
    result = output("gdbus", "call", "--session", "--dest", "org.kde.plasmashell", "--object-path", "/PlasmaShell",
                    "--method", "org.kde.PlasmaShell.evaluateScript", PANEL_SCRIPT)
    if result.strip() != f"('{WIDGET}',)":
        raise ValueError(f"Plasma could not place the Phone widget. {result.strip()}")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phone-serial", metavar="SERIAL", help="select an ADB hardware serial")
    parser.add_argument("--dry-run", action="store_true", help="preview installation")
    args = parser.parse_args()
    roots = {
        "config": Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config"),
        "data": Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share"),
    }
    try:
        if os.getuid() == 0:
            raise ValueError("Run setup as the desktop user without sudo.")
        version = output("plasmashell", "--version")
        match = re.search(r"\b(\d+)\.(\d+)", version)
        if not match or tuple(map(int, match.groups())) < (6, 4):
            raise ValueError("Z0 Phone needs Plasma 6.4 or newer.")
        plan = build_plan(roots["config"], roots["data"], args.phone_serial)
        changes = {key: content for key, content in plan.items() if not matches(roots[key[0]] / key[1], content)}
        if args.dry_run:
            print(f"Would update {len(changes)} paths. Setup places Phone at the left of the bottom panel in Plasma.")
            return
        for (kind, name), content in changes.items():
            write_item(roots[kind] / name, content)
        live = reload_session(roots, changes)
        if not live:
            raise ValueError("Phone files saved. Run setup inside Plasma to activate the panel and KRunner.")
        print("  Verified Phone on the bottom panel and search responses for ph and phmirror.")
        print("  Type ph connect in KRunner to check or reconnect the saved phone.")
    except (OSError, SyntaxError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"setup: {error}\n")


if __name__ == "__main__":
    main()
