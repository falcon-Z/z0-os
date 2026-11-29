"""Apply the wallpaper when Plasma creates the first desktop containment."""
import json
import os
from pathlib import Path
import subprocess
import time

home = Path.home()
data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
wallpaper = (data / "wallpapers/z0-os/moon.png").as_uri()
script = """
var targets = desktops();
for (var i = 0; i < targets.length; i++) {
    var desktop = targets[i];
    desktop.wallpaperPlugin = "org.kde.image";
    desktop.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    desktop.writeConfig("FillMode", 2);
    desktop.writeConfig("Image", %s);
}
if (targets.length > 0) print("Z0WallpaperApplied");
""" % json.dumps(wallpaper)

for attempt in range(30):
    try:
        result = subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.kde.plasmashell",
             "--object-path", "/PlasmaShell", "--method", "org.kde.PlasmaShell.evaluateScript", script],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and "Z0WallpaperApplied" in result.stdout:
            (config / "autostart/z0-os-wallpaper.desktop").unlink(missing_ok=True)
            break
    except subprocess.TimeoutExpired:
        pass
    time.sleep(2)
else:
    raise SystemExit("Could not find a Plasma desktop for the Z0 OS wallpaper.")
