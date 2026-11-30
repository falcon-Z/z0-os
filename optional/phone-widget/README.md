# Z0 Phone

A Plasma panel widget and KRunner launcher for an Android phone. The bottom-left icon shows the ADB connection at a glance. Open it to mirror the phone or search for an app to open in its own window.

## Install

Use Plasma 6.4 or newer with systemd user services, `adb`, `notify-send`, and the system Python bindings for D-Bus and GLib. Install a current scrcpy release. On Fedora the dependency packages are `android-tools`, `libnotify`, `python3-dbus`, and `python3-gobject`. [scrcpy installation for Linux](https://github.com/Genymobile/scrcpy/blob/master/doc/linux.md)

Authorize your phone over USB or pair Android Wireless debugging and connect both devices to the same network. The installer uses the only authorized phone it sees, or keeps the phone already configured. Use `--phone-serial SERIAL` to choose a device if several are attached. [Android Wireless debugging](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi)

Run setup from a Plasma terminal as your desktop user.

```sh
./setup.sh
```

Setup installs the widget, KRunner provider, and reconnect service for your account. It places the widget first on the bottom panel and reloads Plasma when the widget changes. For a preview, run `./setup.sh --dry-run`.

The runner uses standard scrcpy. It also recognizes an existing compatible local navigation build and preserves its audio preferences. Device selection and binary paths are stored per account. [Z0 OS integration](https://github.com/falcon-Z/z0-os)

## KRunner commands

| Command | Action |
| --- | --- |
| `phmirror` | Mirror the full phone screen |
| `ph` or `ph <app>` | Browse or search apps |
| `ph refresh` | Update the installed app list |
| `ph auto` | Toggle background reconnection |
