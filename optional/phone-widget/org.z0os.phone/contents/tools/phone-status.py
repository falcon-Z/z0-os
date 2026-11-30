"""Read connection and app state from the installed Z0 phone runner."""

import json
import os
from pathlib import Path
import runpy
from subprocess import TimeoutExpired
import sys


def read_status(recover):
    # The existing runner owns device selection, ADB recovery, and the app cache.
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    runner = runpy.run_path(str(data / "z0-phone/phone-runner.py"))
    try:
        transport = runner["phone_transport"](recover=recover)
    except (RuntimeError, TimeoutExpired):
        connection = "offline"
    else:
        connection = "usb" if transport == runner["PHONE_SERIAL"] else "wifi"

    try:
        cached = json.loads(runner["CACHE"].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = {}

    apps = [
        {"id": package, "name": label}
        for package, label in cached.items()
        if isinstance(label, str) and label
    ] if isinstance(cached, dict) else []
    apps.sort(key=lambda app: (app["name"].casefold(), app["id"]))
    return {"connection": connection, "apps": apps}


if __name__ == "__main__":
    try:
        status = read_status("--recover" in sys.argv[1:])
    except (ImportError, KeyError, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    print(json.dumps(status))
