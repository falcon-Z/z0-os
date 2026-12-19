# Z0 Phone

A Plasma panel widget and KRunner launcher for an Android phone. The bottom-left phone icon shows Wi-Fi waves or a USB symbol for the active connection, three dots while connecting and a cross when disconnected. Hover for the connection type. Open it to mirror the phone or search for an app to open in its own window.

## Install

Use Plasma 6.4 or newer with systemd user services, `adb`, `notify-send`, and the system Python bindings for D-Bus and GLib. Install a current scrcpy release. On Fedora the dependency packages are `android-tools`, `libnotify`, `python3-dbus`, and `python3-gobject`. [scrcpy installation for Linux](https://github.com/Genymobile/scrcpy/blob/master/doc/linux.md)

Authorize your phone over USB or pair Android Wireless debugging and connect both devices to the same network. The installer uses the only authorized phone it sees, or keeps the phone already configured. Use `--phone-serial SERIAL` to choose a device if several are attached. [Android Wireless debugging](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi)

Run setup from a Plasma terminal as your desktop user.

```sh
./setup.sh
```

Setup installs the widget, KRunner provider, and reconnect service for your account. It places the widget first on the bottom panel and reloads Plasma when the widget changes. For a preview, run `./setup.sh --dry-run`.

The runner uses standard scrcpy. It also recognizes an existing compatible local navigation build and preserves its audio preferences. Device selection and binary paths are stored per account. [Z0 OS integration](https://github.com/falcon-Z/z0-os)

## Window placement

Open the Phone widget and choose **Window placement**. **Dock left** and **Dock right** open new phone windows against that edge of their monitor, above the panel. You can still move and resize them. **Floating** uses Plasma’s usual window placement and is the default.

## Compact navigation controls

An existing scrcpy navigation build can use the [compact navigation patch](compact-navigation.patch) to reduce the toolbar to 32 pixels and show the current audio output as a phone or monitor icon. Apply the patch to the navigation build’s source tree, rebuild the desktop client, and replace the local navigation executable. The patch expects the version of the navigation build that already has the audio switch.

## KRunner commands

| Command | Action |
| --- | --- |
| `phmirror` | Mirror the full phone screen |
| `ph` or `ph <app>` | Browse or search apps |
| `ph connect` | Check the saved phone connection and attempt to reconnect |
| `ph refresh` | Update the installed app list |
| `ph auto` | Toggle background reconnection |
