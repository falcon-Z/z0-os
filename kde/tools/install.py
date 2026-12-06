"""Install or restore the Z0 OS settings for the current Unix account."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tarfile
import tempfile
from uuid import uuid4

REPO = Path(__file__).resolve().parent.parent
PAYLOAD = REPO / "payload"
ICON_THEME = "arcticons-dark"
ICON_ARCHIVE = PAYLOAD / "arcticons-dark.tar.xz"
OPTIONAL = REPO / "optional"
HOME = Path.home()
ROOTS = {
    "config": Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config"),
    "data": Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share"),
}
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "z0-os"
APPLETS = "plasma-org.kde.plasma.desktop-appletsrc"
PANEL = re.compile(r"^\[PlasmaViews\]\[Panel (\d+)\]")
CONTAINMENT = re.compile(r"^\[Containments\]\[(\d+)\]")
HEADER = re.compile(r"(?m)^(\[[^\n]+\])[ \t]*\n")


def sections(text):
    parts = HEADER.split(text)
    return {"": parts[0], **dict(zip(parts[1::2], parts[2::2]))}


def render(groups):
    return "\n\n".join(
        (header + "\n" + body if header else body).rstrip()
        for header, body in groups.items() if header or body.strip()
    ) + "\n"


def entries(body):
    return dict(line.split("=", 1) for line in body.splitlines()
                if "=" in line and not line.lstrip().startswith(("#", ";")))


def update(group, changes):
    remaining = dict(changes)
    lines = []
    for line in group.splitlines():
        key = line.split("=", 1)[0]
        if key in remaining:
            line = f"{key}={remaining.pop(key)}"
        lines.append(line)
    lines.extend(f"{key}={value}" for key, value in remaining.items())
    return "\n".join(lines).rstrip()


def merge(groups, template):
    for header, body in template.items():
        if header:
            groups[header] = update(groups.get(header, ""), entries(body))


def read(path):
    return path.read_text() if path.is_file() else ""


def desktop_exec(path):
    # Desktop Entry Exec arguments have two levels of escaping.
    value = str(path)
    for char in ('\\', '"', '`', '$'):
        value = value.replace(char, '\\' + char)
    return '"' + value.replace("\\", "\\\\").replace("%", "%%") + '"'


def apply_panels(groups, shell, bundled, read_aloud, phone_widget, wallpaper):
    previous = set()
    desktop_count = 0
    for header, body in list(groups.items()):
        match = CONTAINMENT.fullmatch(header)
        if not match:
            continue
        values = entries(body)
        if values.get("plugin") == "org.kde.panel" and values.get("lastScreen", "0") == "0":
            previous.add(int(match[1]))
        elif values.get("plugin") in {"org.kde.desktopcontainment", "org.kde.plasma.folder"}:
            desktop_count += 1
            groups[header] = update(body, {"wallpaperplugin": "org.kde.image"})
            target = header + "[Wallpaper][org.kde.image][General]"
            groups[target] = update(groups.get(target, ""), {"FillMode": "2", "Image": wallpaper.as_uri()})

    for header in list(groups):
        match = CONTAINMENT.match(header)
        if match and int(match[1]) in previous:
            del groups[header]
    for header in list(shell):
        match = PANEL.match(header)
        if match and int(match[1]) in previous:
            del shell[header]

    panels = sections((bundled / APPLETS).read_text())
    panel_views = sections((bundled / "plasmashellrc").read_text())
    if read_aloud:
        tray = "[Containments][111][Applets][114]"
        panels[tray + "[Applets][150]"] = "immutability=1\nplugin=org.kde.plasma.readaloud"
        current = entries(panels[tray + "[General]"])
        panels[tray + "[General]"] = update(panels[tray + "[General]"], {
            key: current[key] + ",org.kde.plasma.readaloud" for key in ("extraItems", "knownItems")
        })
    if phone_widget:
        dock = "[Containments][2]"
        panels[dock + "[Applets][151]"] = "immutability=1\nplugin=org.z0os.phone"
        layout = dock + "[General]"
        order = entries(panels[layout])["AppletOrder"]
        panels[layout] = update(panels[layout], {"AppletOrder": "151;" + order})

    used = {int(number) for header in groups for number in re.findall(r"\[(\d+)\]", header)}
    used.update(int(match[1]) for header in shell if (match := PANEL.match(header)))
    bundled_ids = {int(number) for header in panels for number in re.findall(r"\[(\d+)\]", header)}
    next_id = max(used | bundled_ids, default=0) + 1
    mapping = {}
    for panel_id in sorted(bundled_ids):
        mapping[panel_id] = next_id if panel_id in used else panel_id
        if panel_id in used:
            next_id += 1

    for header, body in panels.items():
        if not header:
            continue
        new_header = re.sub(r"\[(\d+)\]", lambda match: f"[{mapping[int(match[1])]}]", header)
        order = entries(body).get("AppletOrder")
        if order:
            body = update(body, {"AppletOrder": ";".join(str(mapping[int(item)]) for item in order.split(";"))})
        groups[new_header] = body
    for header, body in panel_views.items():
        if header:
            target = PANEL.sub(lambda match: f"[PlasmaViews][Panel {mapping[int(match[1])]}]", header)
            shell[target] = body

    return desktop_count


def apply_kwin(groups):
    desktops = entries(groups.get("[Desktops]", ""))
    desktop_ids = [desktops.get(f"Id_{index}") or str(uuid4()) for index in (1, 2)]
    groups["[Desktops]"] = update(groups["[Desktops]"], {
        f"Id_{index}": desktop_id for index, desktop_id in enumerate(desktop_ids, 1)
    })
    output_config = ROOTS["config"] / "kwinoutputconfig.json"
    if output_config.is_file():
        sections = json.loads(output_config.read_text())
        outputs = next((section["data"] for section in sections if section.get("name") == "outputs"), [])
        tiles = '{"layoutDirection":"horizontal","tiles":[{"width":0.25},{"width":0.5},{"width":0.25}]}'
        for desktop in desktop_ids:
            for output in outputs:
                if "uuid" in output:
                    groups[f"[Tiling][{desktop}][{output['uuid']}]"] = f"padding=4\ntiles={tiles}"


def install_plan(args):
    plan = {}
    cfg = ROOTS["config"]
    bundled = PAYLOAD / "config"
    wallpaper = ROOTS["data"] / "wallpapers/z0-os/moon.png"

    for source in sorted((PAYLOAD / "data").rglob("*")):
        if source.is_file():
            plan["data", str(source.relative_to(PAYLOAD / "data"))] = source.read_bytes()

    kdeglobals = (bundled / "kdeglobals").read_text()
    desktop_palette = sections(kdeglobals)
    scheme_name = entries(desktop_palette["[General]"])["ColorScheme"]
    scheme_file = plan["data", f"color-schemes/{scheme_name}.colors"]
    scheme = sections(scheme_file.decode())
    merge(desktop_palette, {group: body for group, body in scheme.items() if group not in {"", "[General]"}})
    overrides = {
        "kdeglobals": render(desktop_palette).replace("@SCHEME_HASH@", hashlib.sha1(scheme_file).hexdigest()),
        "kscreenlockerrc": (bundled / "kscreenlockerrc").read_text()
        .replace("@WALLPAPER@", str(wallpaper).replace("\\", "\\\\")),
    }
    for source in sorted(bundled.rglob("*")):
        if not source.is_file():
            continue
        name = str(source.relative_to(bundled))
        if name in {APPLETS, "plasmashellrc"}:
            continue
        value = overrides.get(name)
        if value is None:
            value = source.read_text() if source.suffix in {"", ".ini"} else None
        if value is not None and name not in {"kde-xdg-terminals.list", "xdg-terminals.list"}:
            groups = sections(read(cfg / name))
            merge(groups, sections(value))
            if name == "kwinrc":
                apply_kwin(groups)
                if args.read_aloud:
                    groups["[Plugins]"] = update(groups["[Plugins]"], {"plasma-read-aloudEnabled": "true"})
            if name == "kglobalshortcutsrc":
                if args.read_aloud:
                    merge(groups, sections((OPTIONAL / "read-aloud/shortcuts.conf").read_text()))
                if args.dell_monitor_serial:
                    merge(groups, sections((OPTIONAL / "dell-shortcuts.conf").read_text()))
            content = render(groups).encode()
        else:
            content = source.read_bytes()
        plan["config", name] = content

    rules = sections(read(cfg / "kwinrulesrc"))
    rule_order = entries(rules.get("[General]", "")).get("Order", "").split(",")
    if "[Z0Glass]" in rules or "Z0Glass" in rule_order:
        rules.pop("[Z0Glass]", None)
        if "Z0Glass" in rule_order:
            order = ",".join(rule for rule in rule_order if rule and rule != "Z0Glass")
            rules["[General]"] = update(rules["[General]"], {"Order": order})
        plan["config", "kwinrulesrc"] = render(rules).encode()

    applets = sections(read(cfg / APPLETS))
    shell = sections(read(cfg / "plasmashellrc"))
    desktop_count = apply_panels(applets, shell, bundled, args.read_aloud, args.phone_widget, wallpaper)
    plan["config", APPLETS] = render(applets).encode()
    plan["config", "plasmashellrc"] = render(shell).encode()
    if not desktop_count:
        plan["data", "z0-os/login-wallpaper.py"] = (REPO / "tools/login-wallpaper.py").read_bytes()
        helper = desktop_exec(ROOTS["data"] / "z0-os/login-wallpaper.py")
        plan["config", "autostart/z0-os-wallpaper.desktop"] = (
            "[Desktop Entry]\nType=Application\nName=Z0 OS wallpaper\nOnlyShowIn=KDE;\n"
            f"Exec=python3 {helper}\n"
        ).encode()

    if args.read_aloud:
        source = OPTIONAL / "read-aloud"
        for kind, package in (("plasma/plasmoids", "org.kde.plasma.readaloud"),
                              ("kwin/scripts", "plasma-read-aloud")):
            for asset in (source / package).rglob("*"):
                if asset.is_file():
                    plan["data", f"{kind}/{asset.relative_to(source)}"] = asset.read_bytes()
        plan["config", "plasma-read-aloud/settings.json"] = (source / "settings.json").read_bytes()

    if args.phone_widget:
        phone_setup = runpy.run_path(str(OPTIONAL / "phone-widget/install.py"))
        plan.update(phone_setup["build_plan"](cfg, ROOTS["data"], args.phone_serial))

    if args.dell_monitor_serial:
        helper_path = ROOTS["data"] / "z0-os/dell-monitor-input-toggle"
        profile = (OPTIONAL / "dell-monitor-input-toggle.desktop").read_text()
        profile = profile.replace('"@MONITOR_HELPER@"', "bash " + desktop_exec(helper_path))
        plan["data", "applications/dell-monitor-input-toggle.desktop"] = profile.encode()
        plan["data", "z0-os/dell-monitor-input-toggle"] = (
            (OPTIONAL / "dell-monitor-input-toggle").read_text()
            .replace("@MONITOR_SERIAL@", args.dell_monitor_serial).encode()
        )
    return plan


def preflight(args):
    tools = ["gdbus"]
    if not args.restore:
        if not hasattr(tarfile, "data_filter"):
            raise ValueError("Install Python 3.12 or newer.")
        tools.extend(("plasmashell", "konsole", "fish", "fc-cache"))
    if args.dell_monitor_serial:
        tools.append("ddcutil")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.dell_monitor_serial):
            raise ValueError("The Dell monitor serial may contain letters, numbers, dots, underscores and hyphens.")
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        raise ValueError("Install the missing commands first: " + ", ".join(missing))
    if not args.restore:
        result = subprocess.run(["plasmashell", "--version"], check=True, capture_output=True, text=True,
                                timeout=10, env={**os.environ, "QT_QPA_PLATFORM": "offscreen",
                                                 "DBUS_SESSION_BUS_ADDRESS": "unix:path=/dev/null"})
        version = re.search(r"\b(\d+)\.(\d+)", result.stdout)
        if version is None or int(version[1]) < 6:
            raise ValueError("This snapshot requires KDE Plasma 6.")
        if args.phone_widget and tuple(map(int, version.groups())) < (6, 4):
            raise ValueError("The Phone widget requires KDE Plasma 6.4 or newer.")
    if not args.dry_run:
        if os.getuid() == 0:
            raise ValueError("Run setup as the desktop user without sudo.")
        result = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                                 "--object-path", "/org/freedesktop/DBus", "--method",
                                 "org.freedesktop.DBus.NameHasOwner", "org.kde.plasmashell"],
                                capture_output=True, text=True, timeout=5)
        if "true" in result.stdout or os.environ.get("KDE_FULL_SESSION", "").lower() == "true":
            raise ValueError("Log out of Plasma and run setup from a text console as the same user.")


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(content)
    temp = Path(handle.name)
    try:
        temp.chmod((path.stat().st_mode & 0o777) if path.is_file() and not path.is_symlink() else 0o644)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def copy_item(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir() and not source.is_symlink():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)


def exists(path):
    return path.exists() or path.is_symlink()


def remove_item(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def restore(backup, keys):
    for kind, name in reversed(keys):
        target = ROOTS[kind] / name
        old = backup / kind / name
        remove_item(target)
        if exists(old):
            copy_item(old, target)


def changes_for(plan, icon_hash):
    changes = {}
    for (kind, name), content in plan.items():
        path = ROOTS[kind] / name
        if isinstance(content, Path):
            current = path.readlink() if path.is_symlink() else None
        else:
            current = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        if current != content:
            changes[kind, name] = content
    icon_name = f"icons/{ICON_THEME}"
    marker_name = f"z0-os/{ICON_THEME.lower()}.sha256"
    icons = ROOTS["data"] / icon_name
    marker = ROOTS["data"] / marker_name
    if not (icons / "index.theme").is_file() or read(marker).strip() != icon_hash:
        changes["data", icon_name] = None
        changes["data", marker_name] = (icon_hash + "\n").encode()
    return changes


def apply(changes, archive):
    backups = STATE / "backups"
    backups.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = Path(tempfile.mkdtemp(prefix="before-", dir=backups))
    keys = list(changes)
    for kind, name in keys:
        target = ROOTS[kind] / name
        if exists(target):
            copy_item(target, backup / kind / name)
    (backup / "manifest.json").write_text(json.dumps({
        "roots": {kind: str(path) for kind, path in ROOTS.items()}, "paths": keys
    }, indent=2))
    applied = []
    try:
        for (kind, name), content in changes.items():
            target = ROOTS[kind] / name
            applied.append((kind, name))
            if content is None:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                    with tarfile.open(archive) as bundle:
                        bundle.extractall(tmp, filter="data")
                    remove_item(target)
                    (Path(tmp) / target.name).replace(target)
            elif isinstance(content, Path):
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                    link = Path(tmp) / target.name
                    link.symlink_to(content)
                    link.replace(target)
            else:
                atomic_write(target, content)
    except Exception:
        restore(backup, applied)
        raise
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="show pending changes without writing")
    mode.add_argument("--restore", type=Path, metavar="BACKUP", help="restore a previous backup printed by setup")
    parser.add_argument("--read-aloud", action="store_true", help="restore shortcuts and appearance for Plasma Read Aloud")
    parser.add_argument("--phone-widget", action="store_true", help="install the Phone widget, KRunner, and reconnect service")
    parser.add_argument("--phone-serial", metavar="SERIAL", help="install Phone and select an ADB hardware serial")
    parser.add_argument("--dell-monitor-serial", metavar="SERIAL", help="enable Alt+F1 for a supported Dell monitor")
    args = parser.parse_args()
    args.phone_widget = args.phone_widget or args.phone_serial is not None
    if args.restore and (args.read_aloud or args.phone_widget or args.dell_monitor_serial):
        parser.error("--restore cannot be combined with install options")

    try:
        preflight(args)
        if args.dry_run:
            changes = changes_for(install_plan(args), hashlib.sha256(ICON_ARCHIVE.read_bytes()).hexdigest())
            print(f"Would update {len(changes)} paths in {ROOTS['config']} and {ROOTS['data']}.")
            return
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (STATE / "setup.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.restore:
                backup = args.restore.resolve()
                manifest = json.loads((backup / "manifest.json").read_text())
                if manifest["roots"] != {kind: str(path) for kind, path in ROOTS.items()}:
                    raise ValueError("The backup belongs to different XDG directories.")
                keys = manifest["paths"]
                for kind, name in keys:
                    relative = Path(name)
                    if kind not in ROOTS or not relative.parts or relative.is_absolute() or ".." in relative.parts:
                        raise ValueError("The backup contains an invalid path.")
                restore(backup, keys)
                print(f"Restored {len(keys)} paths. Log in to Plasma to use the restored settings.")
                return
            changes = changes_for(install_plan(args), hashlib.sha256(ICON_ARCHIVE.read_bytes()).hexdigest())
            if not changes:
                print("Z0 OS is already installed.")
                return
            backup = apply(changes, ICON_ARCHIVE)
            subprocess.run(["fc-cache", str(ROOTS["data"] / "fonts")], check=False)
            print(f"Installed Z0 OS. Backup: {backup}")
            if args.phone_widget:
                phone_setup = runpy.run_path(str(OPTIONAL / "phone-widget/install.py"))
                try:
                    phone_setup["reload_background"](ROOTS, changes)
                except (OSError, subprocess.SubprocessError):
                    print("The Phone reconnect service will load when the user session restarts.")
            print("Log in to Plasma to use the new settings.")
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as error:
        parser.exit(1, f"setup: {error}\n")


if __name__ == "__main__":
    main()
