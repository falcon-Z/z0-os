"""Install Z0 GNOME preferences and capture or restore a private desktop backup."""
import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import tempfile
from uuid import uuid4

from gi.repository import GLib


GNOME = Path(__file__).resolve().parent.parent
PAYLOAD = GNOME / "payload"
SHARED = GNOME.parent / "kde/payload"
HOME = Path.home()
ROOTS = {
    "home": HOME,
    "config": Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config"),
    "data": Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share"),
    "state": Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state"),
}
STATE = ROOTS["state"] / "z0-os"
BLUR = "blur-my-shell@aunetx"
TERMINAL = "org.gnome.Ptyxis.desktop"
PTYXIS = "/org/gnome/Ptyxis/"
CHROMIUM = "Output/Audio:application.name:Chromium"
PHONE_APP = "org.z0os.PhoneSearch.desktop"
PHONE_WIDGET = "z0-phone@z0os.org"
PHONE_UNIT = "systemd/user/phone-auto-connect.service"
PHONE_SOURCE = GNOME.parent / "kde/optional/phone-widget"
DELL_CONFIG = "z0-os/dell-monitor-serial"
DELL_BRIGHTNESS = "z0-os/gnome-dell-brightness"
DELL_INPUT = "z0-os/dell-monitor-input-toggle"
MEDIA_KEYS = "/org/gnome/settings-daemon/plugins/media-keys/"
PRIVATE_PATHS = {
    "home": (".gtkrc-2.0",),
    "config": (
        "autostart", "fish", "fontconfig", "gnome-shell", "gsconnect", "gtk-3.0",
        "gtk-4.0", "gtkrc", "gtkrc-2.0", "kdeglobals", "kde-xdg-terminals.list",
        "mimeapps.list", "monitors.xml", "org.gnome.Ptyxis", "phone-runner", "pipewire",
        "plasma-read-aloud", "qt5ct", "qt6ct", "wireplumber", "xdg-terminals.list",
        "gnome-xdg-terminals.list", "xsettingsd",
        "systemd/user/plasma-read-aloud.service",
        "systemd/user/graphical-session.target.wants/plasma-read-aloud.service",
        PHONE_UNIT, "systemd/user/default.target.wants/phone-auto-connect.service", DELL_CONFIG,
    ),
    "data": (
        "backgrounds", "wallpapers/z0-os", "color-schemes", "fonts", "gnome-shell/extensions",
        "org.gnome.Ptyxis", "flatpak/overrides", "sounds", "z0-phone",
        f"applications/{PHONE_APP}", "dbus-1/services/org.z0os.PhoneRunner.service",
        "dbus-1/services/org.z0os.PhoneSearch.service",
        "flatpak/exports/share/gnome-shell/search-providers/org.z0os.PhoneSearch.ini",
        DELL_BRIGHTNESS, DELL_INPUT, "applications/org.z0os.DellBrightness.desktop",
    ),
}


def dconf(*arguments, content=None, env=None):
    return subprocess.run(
        ["dconf", *arguments], input=content, text=True, capture_output=True, check=True, env=env,
    ).stdout


def key_file(text):
    ini = GLib.KeyFile()
    if text:
        ini.load_from_data(text, len(text.encode()), GLib.KeyFileFlags.KEEP_COMMENTS)
    return ini


def user_dump():
    profile = Path(os.environ.get("DCONF_PROFILE") or "user")
    if not profile.is_absolute():
        profile = Path("/etc/dconf/profile") / profile
    lines = profile.read_text().splitlines() if profile.is_file() else []
    user_db = next((line.strip() for line in lines if line.strip().startswith(("user-db:", "service-db:"))), "user-db:user")
    with tempfile.TemporaryDirectory(prefix="z0-dconf-") as directory:
        user_profile = Path(directory) / "profile"
        user_profile.write_text(user_db + "\n")
        return dconf("dump", "/", env={**os.environ, "DCONF_PROFILE": str(user_profile)})


def user_settings():
    ini = key_file(user_dump())
    return {
        f"/{group}/{key}": ini.get_value(group, key)
        for group in ini.get_groups()[0] for key in ini.get_keys(group)[0]
    }


def write_settings(values, ignore_locked=False):
    ini = GLib.KeyFile()
    for path, value in values.items():
        if not re.fullmatch(r"/[\w./:-]+", path) or "//" in path:
            raise ValueError(f"Invalid dconf path {path!r}")
        section, key = path[1:].rsplit("/", 1)
        if value is None:
            dconf("reset", path)
        else:
            variant = GLib.Variant.parse(None, value, None, None)
            ini.set_value(section, key, variant.print_(True))
    if ini.get_groups()[0]:
        arguments = ("load", "-f", "/") if ignore_locked else ("load", "/")
        dconf(*arguments, content=ini.to_data()[0])


def string(value):
    return GLib.Variant("s", value).print_(True)


def string_list(value):
    return GLib.Variant("as", value).print_(True)


def unpack(value, variant_type, default):
    if value is None:
        return default
    return GLib.Variant.parse(GLib.VariantType.new(variant_type), value, None, None).unpack()


def get_setting(schema, key, variant_type):
    output = subprocess.check_output(["gsettings", "get", schema, key], text=True)
    return unpack(output.strip(), variant_type, None)


def enable_extension(current, uuid):
    enabled_key = "/org/gnome/shell/enabled-extensions"
    disabled_key = "/org/gnome/shell/disabled-extensions"
    enabled = unpack(current.get(enabled_key), "as", None)
    if enabled is None:
        enabled = get_setting("org.gnome.shell", "enabled-extensions", "as")
    disabled = unpack(current.get(disabled_key), "as", [])
    values = {}
    if uuid not in enabled:
        values[enabled_key] = string_list([*enabled, uuid])
    if uuid in disabled:
        values[disabled_key] = string_list([item for item in disabled if item != uuid])
    return values


def terminal_settings(settings, snapshot):
    profile = unpack(settings.get(PTYXIS + "default-profile-uuid"), "s", "")
    profiles = unpack(settings.get(PTYXIS + "profile-uuids"), "as", [])
    if not re.fullmatch(r"[a-fA-F0-9-]{32,36}", profile):
        profile = uuid4().hex
    if profile not in profiles:
        profiles.append(profile)
    values = {f"{PTYXIS}Profiles/{profile}/{key}": value for key, value in snapshot.items()}
    values[PTYXIS + "default-profile-uuid"] = string(profile)
    values[PTYXIS + "profile-uuids"] = string_list(profiles)
    return values


def locate(root, name):
    relative = Path(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError(f"Invalid backup path {name!r}")
    target = ROOTS[root] / relative
    if not target.parent.resolve().is_relative_to(ROOTS[root].resolve()):
        raise ValueError(f"Path leaves its configured directory: {target}")
    return target


def read_file(path):
    if path.is_file() and not path.is_symlink():
        return path.read_bytes()
    if path.exists() or path.is_symlink():
        raise ValueError(f"Expected a regular file: {path}")
    return None


def update_gtk(path):
    before = read_file(path)
    ini = key_file(before.decode() if before else "")
    options = {
        "gtk-application-prefer-dark-theme": "true",
        "gtk-font-name": "Inter,  14",
    }
    remove = (
        "gtk-theme-name", "gtk-icon-theme-name", "gtk-cursor-theme-name",
        "gtk-cursor-theme-size", "gtk-sound-theme-name", "gtk-decoration-layout",
        "gtk-cursor-blink-time", "gtk-toolbar-style", "gtk-button-images", "gtk-menu-images",
    )
    keys = ini.get_keys("Settings")[0] if ini.has_group("Settings") else []
    for key in remove:
        if key in keys:
            ini.remove_key("Settings", key)
    if "gtk-modules" in keys:
        kde_modules = {"colorreload-gtk-module", "window-decorations-gtk-module",
                       "appmenu-gtk-module", "menubar-hover-gtk-module"}
        modules = ini.get_value("Settings", "gtk-modules").split(":")
        keep = [module for module in modules if module not in kde_modules]
        if keep:
            ini.set_value("Settings", "gtk-modules", ":".join(keep))
        else:
            ini.remove_key("Settings", "gtk-modules")
    for key, value in options.items():
        ini.set_value("Settings", key, value)
    return ini.to_data()[0].encode()


def flatpak_preferences(path):
    before = read_file(path)
    ini = key_file(before.decode() if before else "")
    filesystems = ini.get_string_list("Context", "filesystems") if (
        ini.has_group("Context") and "filesystems" in ini.get_keys("Context")[0]
    ) else []
    excluded = {"xdg-config/kdeglobals", "xdg-data/color-schemes"}
    keep = [entry for entry in filesystems if entry.split(":")[0] not in excluded]
    for gtk in ("gtk-3.0", "gtk-4.0"):
        entry = f"xdg-config/{gtk}"
        if not any(item.lstrip("!").split(":")[0] == entry for item in keep):
            keep.append(f"{entry}:ro")
    ini.set_string_list("Context", "filesystems", keep)
    return ini.to_data()[0].encode()


def kde_fallback(path, palette):
    before = read_file(path)
    kde = runpy.run_path(str(GNOME.parent / "kde/tools/install.py"))
    target = kde["sections"](before.decode() if before else "")
    source = kde["sections"](palette.decode())
    kde["merge"](target, {group: body for group, body in source.items() if group.startswith("[Colors:")})
    target["[General]"] = kde["update"](target.get("[General]", ""), {"ColorScheme": "Z0Monochrome"})
    return kde["render"](target).encode()


def install_plan(settings):
    snapshot = json.loads((PAYLOAD / "settings.json").read_text())
    profile = snapshot.pop("Ptyxis default profile")
    profile["custom-command"] = string(shutil.which("fish"))
    values = {
        f"/{section}/{key}": value
        for section, keys in snapshot.items() for key, value in keys.items()
    }
    values.update(terminal_settings(settings, profile))
    values["/org/gnome/desktop/applications/terminal/exec"] = string(
        "xdg-terminal-exec" if shutil.which("xdg-terminal-exec") else "ptyxis"
    )
    wallpaper = "backgrounds/z0-os/moon.png"
    uri = string(locate("data", wallpaper).as_uri())
    for key in ("background/picture-uri", "background/picture-uri-dark", "screensaver/picture-uri"):
        values[f"/org/gnome/desktop/{key}"] = uri
    whitelist_key = "/org/gnome/shell/extensions/blur-my-shell/applications/whitelist"
    whitelist = unpack(settings.get(whitelist_key), "as", [])
    if "org.gnome.Ptyxis" not in whitelist:
        whitelist.append("org.gnome.Ptyxis")
    values[whitelist_key] = string_list(whitelist)
    if (ROOTS["data"] / "gnome-shell/extensions" / BLUR / "metadata.json").is_file() or (
        Path("/usr/share/gnome-shell/extensions") / BLUR / "metadata.json"
    ).is_file():
        values.update(enable_extension(settings, BLUR))

    files = {("data", wallpaper): (SHARED / "data/wallpapers/z0-os/moon.png").read_bytes()}
    for source_dir in (PAYLOAD / "fira-code", SHARED / "data/fonts/z0-inter"):
        for source in sorted(source_dir.iterdir()):
            if source.is_file() and source.suffix in {".ttf", ".txt"}:
                files["data", f"fonts/{source_dir.name}/{source.name}"] = source.read_bytes()
    files["data", "fonts/z0-inter/OFL.txt"] = (GNOME.parent / "kde/licenses/Inter-OFL.txt").read_bytes()
    prompt = "fish/functions/fish_prompt.fish"
    files["config", prompt] = (SHARED / "config" / prompt).read_bytes()
    for gtk in ("gtk-3.0", "gtk-4.0"):
        name = f"{gtk}/settings.ini"
        files["config", name] = update_gtk(locate("config", name))
        for stylesheet in ("gtk.css", "colors.css"):
            name = f"{gtk}/{stylesheet}"
            target = locate("config", name)
            if target.is_file() and not target.is_symlink() and target.read_bytes() == (SHARED / "config" / name).read_bytes():
                files["config", name] = None
    name = "gnome-xdg-terminals.list"
    previous = (read_file(locate("config", name)) or b"").decode().splitlines()
    files["config", name] = ("\n".join([TERMINAL, *(line for line in previous if line != TERMINAL)]) + "\n").encode()
    name = "flatpak/overrides/global"
    if shutil.which("flatpak") or locate("data", name).exists():
        files["data", name] = flatpak_preferences(locate("data", name))
    name = "color-schemes/Z0Monochrome.colors"
    palette = (SHARED / "data" / name).read_bytes()
    files["data", name] = palette
    files["config", "kdeglobals"] = kde_fallback(locate("config", "kdeglobals"), palette)
    return values, files


def phone_plan(current, runner_setup):
    files = runner_setup["build_runner_plan"](ROOTS["config"], ROOTS["data"])
    for asset in sorted((GNOME / "optional/phone-widget").iterdir()):
        if asset.is_file():
            files["data", f"gnome-shell/extensions/{PHONE_WIDGET}/{asset.name}"] = asset.read_bytes()
    status = PHONE_SOURCE / "org.z0os.phone/contents/tools/phone-status.py"
    files["data", "z0-phone/phone-status.py"] = status.read_bytes()
    values = enable_extension(current, PHONE_WIDGET)
    search_values, search_files = phone_search_plan()
    return values | search_values, files | search_files


def phone_search_plan():
    schema = "org.gnome.desktop.search-providers"
    if get_setting(schema, "disable-external", "b"):
        print("GNOME search providers are disabled in Settings → Search.")
        return {}, {}
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    user_data = ROOTS["data"].resolve()
    provider_dir = next((path for entry in data_dirs.split(":") if entry and (path := Path(entry).resolve()).is_relative_to(user_data)), None)
    if provider_dir is None:
        print("GNOME has no per-user search-provider directory in XDG_DATA_DIRS.")
        return {}, {}
    root = provider_dir.relative_to(user_data) / "gnome-shell/search-providers"
    files = {}
    name = "org.z0os.PhoneSearch"
    destination = "z0-phone/search-provider.py"
    script = locate("data", destination)
    kde = runpy.run_path(str(GNOME.parent / "kde/tools/install.py"))
    files["data", destination] = (GNOME / "optional/phone-search/search-provider.py").read_bytes()
    files["data", f"dbus-1/services/{name}.service"] = (
        f"[D-BUS Service]\nName={name}\nExec=/usr/bin/python3 {shlex.quote(str(script))}\n"
    ).encode()
    files["data", f"applications/{PHONE_APP}"] = (
        "[Desktop Entry]\nType=Application\nName=Phone Apps\n"
        "Comment=Mirror Android apps from GNOME search\nIcon=phone-apple-iphone-symbolic\n"
        f"Exec=/usr/bin/python3 {kde['desktop_exec'](script)} --mirror\nCategories=Utility;\n"
    ).encode()
    files["data", str(root / f"{name}.ini")] = (
        f"[Shell Search Provider]\nDesktopId={PHONE_APP}\nBusName={name}\n"
        "ObjectPath=/org/z0os/PhoneSearch\nVersion=2\n"
    ).encode()
    order = get_setting(schema, "sort-order", "as")
    disabled = get_setting(schema, "disabled", "as")
    settings = {"/org/gnome/desktop/search-providers/sort-order": string_list([PHONE_APP, *(item for item in order if item != PHONE_APP)])}
    if PHONE_APP in disabled:
        settings["/org/gnome/desktop/search-providers/disabled"] = string_list([item for item in disabled if item != PHONE_APP])
    return settings, files


def dell_serial():
    saved = locate("config", DELL_CONFIG)
    legacy = HOME / ".local/bin/dell-monitor-input-toggle"
    if saved.is_file():
        serial = saved.read_text().strip()
    else:
        previous = re.search(r"--sn\s+([A-Za-z0-9_.-]+)", legacy.read_text()) if legacy.is_file() else None
        if previous:
            serial = previous[1]
        else:
            serials = set()
            for connector in sorted(Path("/sys/class/drm").glob("card*-*/edid")):
                try:
                    edid = connector.read_bytes()
                except OSError:
                    continue
                if len(edid) < 128 or edid[8:10] != b"\x10\xac" or b"DELL P2725H" not in edid[:128]:
                    continue
                for offset in range(54, 126, 18):
                    if edid[offset:offset + 5] == b"\0\0\0\xff\0":
                        serials.add(edid[offset + 5:offset + 18].decode("ascii").strip())
            if len(serials) != 1:
                return None
            serial = serials.pop()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", serial):
        raise ValueError("Invalid Dell monitor serial")
    return serial


def dell_plan(current, serial):
    missing = [command for command in ("ddcutil", "flock", "zenity", "notify-send") if not shutil.which(command)]
    if missing:
        raise ValueError("Install the Dell monitor dependencies first: " + ", ".join(missing))
    brightness = str(locate("data", DELL_BRIGHTNESS))
    bindings = {
        "z0-dell-input": ("Switch Dell HDMI / DisplayPort", "<Alt>F1", [brightness, "input"]),
        "z0-dell-brightness-down": ("Dell brightness down", "<Alt>F2", [brightness, "down"]),
        "z0-dell-brightness-up": ("Dell brightness up", "<Alt>F3", [brightness, "up"]),
        "z0-dell-brightness-key-down": ("Dell brightness down", "XF86MonBrightnessDown", [brightness, "down"]),
        "z0-dell-brightness-key-up": ("Dell brightness up", "XF86MonBrightnessUp", [brightness, "up"]),
        "z0-dell-brightness-fine-down": ("Dell brightness down by 1%", "<Shift>XF86MonBrightnessDown", [brightness, "down", "1"]),
        "z0-dell-brightness-fine-up": ("Dell brightness up by 1%", "<Shift>XF86MonBrightnessUp", [brightness, "up", "1"]),
    }
    values = {}
    paths_key = MEDIA_KEYS + "custom-keybindings"
    paths = unpack(current.get(paths_key), "as", [])
    owned = {MEDIA_KEYS + f"custom-keybindings/{name}/" for name in bindings}
    accelerators = {binding.casefold() for _label, binding, _command in bindings.values()}
    for path in paths:
        key = unpack(current.get(path + "binding"), "s", "")
        if path not in owned and key.casefold() in accelerators:
            label = unpack(current.get(path + "name"), "s", key)
            raise ValueError(f"The custom keyboard shortcut {label!r} already uses {key}")

    for name, (label, binding, command) in bindings.items():
        path = MEDIA_KEYS + f"custom-keybindings/{name}/"
        if path not in paths:
            paths.append(path)
        values[path + "name"] = string(label)
        values[path + "binding"] = string(binding)
        values[path + "command"] = string(shlex.join(["/usr/bin/bash", *command]))
    values[paths_key] = string_list(paths)

    competing = {
        "org.gnome.desktop.wm.keybindings": ("/org/gnome/desktop/wm/keybindings/", (
            "panel-main-menu", "panel-run-dialog", "activate-window-menu",
        )),
        "org.gnome.shell.keybindings": ("/org/gnome/shell/keybindings/", (
            "screen-brightness-down", "screen-brightness-up",
            "screen-brightness-down-monitor", "screen-brightness-up-monitor",
        )),
    }
    for schema, (path, keys) in competing.items():
        for key in keys:
            previous = get_setting(schema, key, "as")
            keep = [binding for binding in previous if binding.casefold() not in accelerators]
            if keep != previous:
                values[path + key] = string_list(keep)

    kde = runpy.run_path(str(GNOME.parent / "kde/tools/install.py"))
    files = {
        ("config", DELL_CONFIG): f"{serial}\n".encode(),
        ("data", DELL_BRIGHTNESS): (GNOME / "optional/dell-monitor/brightness.sh").read_bytes().replace(b"@MONITOR_SERIAL@", serial.encode()),
        ("data", DELL_INPUT): (GNOME.parent / "kde/optional/dell-monitor-input-toggle").read_bytes().replace(b"@MONITOR_SERIAL@", serial.encode()),
        ("data", "applications/org.z0os.DellBrightness.desktop"): (
            "[Desktop Entry]\nType=Application\nName=Dell Monitor Brightness\n"
            "Comment=Adjust the Dell monitor brightness\nIcon=display-brightness-symbolic\n"
            f"Exec=/usr/bin/bash {kde['desktop_exec'](Path(brightness))} slider\nCategories=Utility;\n"
        ).encode(),
    }
    return values, files


def atomic_write(path, contents, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
        if mode is None:
            mode = (path.stat().st_mode & 0o777) if path.is_file() and not path.is_symlink() else 0o644
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def atomic_link(path, link_target):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        link = Path(directory) / "link"
        link.symlink_to(link_target)
        link.replace(path)


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def backup(backup_dir, paths, settings, kind):
    manifest = {"version": 1, "kind": kind, "roots": {key: str(path) for key, path in ROOTS.items()}, "files": []}
    for root, name in paths:
        source = locate(root, name)
        saved = backup_dir / "files" / root / name
        if source.is_symlink() or source.is_file():
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, saved, follow_symlinks=False)
            present = True
        elif source.exists():
            raise ValueError(f"Expected a regular file or link: {source}")
        else:
            present = False
        manifest["files"].append([root, name, present])
    (backup_dir / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return backup_dir


def snapshot():
    paths = []
    for root, names in PRIVATE_PATHS.items():
        for name in names:
            target = locate(root, name)
            if target.is_dir() and not target.is_symlink():
                paths.extend((root, str(path.relative_to(ROOTS[root]))) for path in sorted(target.rglob("*"))
                             if path.is_file() or path.is_symlink())
            elif target.is_file() or target.is_symlink():
                paths.append((root, name))
    dump = user_dump()
    saved = backup(Path(tempfile.mkdtemp(prefix=f"z0-gnome-backup-{stamp()}-", dir=HOME)), paths, {}, "snapshot")
    (saved / "dconf.ini").write_text(dump)
    observed = saved / "runtime"
    observed.mkdir()
    wireplumber = ROOTS["state"] / "wireplumber"
    if wireplumber.is_dir():
        shutil.copytree(wireplumber, observed / "wireplumber", symlinks=True)
        state = wireplumber / "stream-properties"
        if state.is_file():
            ini = key_file(state.read_text())
            if CHROMIUM in ini.get_keys("stream-properties")[0]:
                (observed / "chromium-playback.json").write_text(ini.get_value("stream-properties", CHROMIUM) + "\n")
    if shutil.which("systemctl"):
        service = subprocess.run(
            ["systemctl", "--user", "show", "plasma-read-aloud.service", "-p", "UnitFileState", "-p", "ActiveState"],
            capture_output=True, text=True, check=False,
        )
        if service.returncode == 0:
            (observed / "plasma-read-aloud-service.txt").write_text(service.stdout)
    (saved / "README.md").write_text(
        "# Private GNOME backup\n\n"
        "From the Z0 OS checkout, run `./gnome/setup.sh --restore PATH` with this directory as PATH. "
        "The backup belongs to the same home and XDG directories.\n\n"
        "The restore merges the captured dconf keys and desktop files. Audio routing and service status "
        "are archived in `runtime/`. This backup may contain personal app settings and paired-device data.\n"
    )
    print(f"Private backup: {saved}")
    print(f"Captured the dconf database and {len(paths)} configuration and asset files.")


def load_backup(source):
    manifest = json.loads((source / "manifest.json").read_text())
    if manifest["version"] != 1 or manifest["roots"] != {key: str(path) for key, path in ROOTS.items()}:
        raise ValueError("The backup belongs to different home or XDG directories")
    if manifest["kind"] == "snapshot":
        ini = key_file((source / "dconf.ini").read_text())
        settings = {
            f"/{group}/{key}": ini.get_value(group, key)
            for group in ini.get_groups()[0] for key in ini.get_keys(group)[0]
        }
    else:
        settings = json.loads((source / "settings.json").read_text())
    for root, name, present in manifest["files"]:
        target = locate(root, name)
        saved = source / "files" / root / name
        if present and not (saved.is_file() or saved.is_symlink()):
            raise ValueError(f"Missing backup file: {saved}")
        if target.is_dir() and not target.is_symlink():
            raise ValueError(f"Cannot replace a directory with a file: {target}")
    return manifest["files"], settings


def restore(source, paths, values, ignore_locked=False):
    for root, name, present in paths:
        target = locate(root, name)
        saved = source / "files" / root / name
        if not present:
            target.unlink(missing_ok=True)
        elif saved.is_symlink():
            atomic_link(target, saved.readlink())
        else:
            atomic_write(target, saved.read_bytes(), saved.stat().st_mode & 0o777)
    current = user_settings()
    pending = {key: value for key, value in values.items() if current.get(key) != value}
    write_settings(pending, ignore_locked)
    if ignore_locked:
        after = user_settings()
        return sum(after.get(key) == value for key, value in pending.items())
    return len(pending)


def rollback_backup(paths, values):
    backups = STATE / "backups"
    backups.mkdir(parents=True, exist_ok=True, mode=0o700)
    return backup(Path(tempfile.mkdtemp(prefix=f"gnome-before-{stamp()}-", dir=backups)), paths, values, "rollback")


def install(dry_run, phone=False, dell=False):
    desktop = not (phone or dell)
    dependencies = ("dconf", "gsettings", "ptyxis", "fish", "fc-cache") if desktop else ("dconf", "gsettings")
    missing = [command for command in dependencies if not shutil.which(command)]
    if missing:
        raise ValueError("Install the required commands first: " + ", ".join(missing))
    current = user_settings()
    values, files = install_plan(current) if desktop else ({}, {})
    runner_setup = None
    if phone or (desktop and locate("config", "phone-runner/settings.json").is_file()):
        runner_setup = runpy.run_path(str(PHONE_SOURCE / "install.py"))
        phone_values, phone_files = phone_plan({**current, **values}, runner_setup)
        values.update(phone_values)
        files.update(phone_files)
    if dell or (desktop and (locate("config", DELL_CONFIG).is_file() or shutil.which("ddcutil"))):
        serial = dell_serial()
        if dell and serial is None:
            raise ValueError("Connect one Dell P2725H or restore its saved monitor configuration")
        if serial is not None:
            dell_values, dell_files = dell_plan(current, serial)
            values.update(dell_values)
            files.update(dell_files)
    values = {key: value for key, value in values.items() if current.get(key) != value}
    changed = {}
    for key, content in files.items():
        target = locate(*key)
        if isinstance(content, Path):
            if not target.is_symlink() or target.readlink() != content:
                changed[key] = content
        elif read_file(target) != content:
            changed[key] = content
    files = changed
    print(f"{'Would update' if dry_run else 'Updating'} {len(values)} settings and {len(files)} files.")
    if dry_run:
        return
    if values or files:
        saved = rollback_backup(files, {key: current.get(key) for key in values})
        try:
            for path, content in files.items():
                target = locate(*path)
                if content is None:
                    target.unlink()
                elif isinstance(content, Path):
                    atomic_link(target, content)
                else:
                    atomic_write(target, content)
            write_settings(values)
        except (GLib.Error, OSError, ValueError, subprocess.CalledProcessError):
            restore(saved, *load_backup(saved))
            raise
        print(f"Rollback backup: {saved}")
    if runner_setup:
        runner_paths = {
            ("config", PHONE_UNIT), ("config", "phone-runner/settings.json"), ("data", "z0-phone/phone-runner.py"),
            ("data", "dbus-1/services/org.z0os.PhoneRunner.service"),
        }
        runner_setup["reload_background"](ROOTS, runner_paths & files.keys())
        if ("data", f"gnome-shell/extensions/{PHONE_WIDGET}/extension.js") in files:
            print("The Phone widget loads on the next GNOME sign-in.")
    if desktop and (values or files):
        refresh_fonts()


def refresh_fonts():
    directory = ROOTS["data"] / "fonts"
    if directory.is_dir() and shutil.which("fc-cache"):
        result = subprocess.run(["fc-cache", "-f", str(directory)], check=False)
        if result.returncode:
            print("Font cache refresh returned an error. The installed font files are on disk.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview changes without writing")
    mode.add_argument("--backup", action="store_true", help="capture a private desktop snapshot in your home directory")
    mode.add_argument("--restore", type=Path, metavar="BACKUP", help="restore a backup or roll back an install")
    parser.add_argument("--phone", action="store_true", help="install the phone widget, search and auto-connect")
    parser.add_argument("--dell-monitor", action="store_true", help="install the Dell monitor controls and shortcuts")
    args = parser.parse_args()
    if (args.phone or args.dell_monitor) and (args.backup or args.restore):
        parser.error("integration flags work alone or with --dry-run")
    try:
        if args.dry_run:
            install(True, args.phone, args.dell_monitor)
            return
        if os.getuid() == 0:
            raise ValueError("Run setup as the desktop user")
        if not args.backup and "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
            raise ValueError("Run GNOME setup from a GNOME login session")
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (STATE / "gnome-setup.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.backup:
                snapshot()
            elif args.restore:
                source = args.restore.resolve()
                paths, values = load_backup(source)
                private = (source / "dconf.ini").is_file()
                current = user_settings()
                saved = rollback_backup(((root, name) for root, name, _ in paths), {key: current.get(key) for key in values})
                try:
                    count = restore(source, paths, values, ignore_locked=private)
                except (GLib.Error, OSError, ValueError, subprocess.CalledProcessError):
                    restore(saved, *load_backup(saved))
                    raise
                refresh_fonts()
                print(f"Restored {count} settings and {len(paths)} files. Prior state: {saved}")
            else:
                install(False, args.phone, args.dell_monitor)
    except (GLib.Error, KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        message = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
        parser.exit(1, f"setup: {message}\n")


if __name__ == "__main__":
    main()
