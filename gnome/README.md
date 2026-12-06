# Z0 OS for GNOME

Run setup as the desktop user in a GNOME session. It requires Python 3 with PyGObject, dconf, GLib's `gsettings`, Fontconfig, Ptyxis, and Fish. Install Blur My Shell separately if you want the captured terminal blur. The checkout includes the wallpaper and fonts.

```sh
./gnome/setup.sh --dry-run
./gnome/setup.sh
```

The installer applies GNOME dark mode and the moon wallpaper. It restores the magnifier and its shortcuts, with caret and focus tracking disabled. Ptyxis uses 22 pt Fira Code, the I-beam cursor, Fish, the white-on-black XTerm palette, and the captured shortcuts. Blur My Shell uses its existing dynamic opacity behavior for Ptyxis. The installer also sets the saved dark palette for KDE apps.

Keep GNOME in dark mode. Preserve the `prefer-dark` value of `org.gnome.desktop.interface color-scheme` when changing appearance settings.

## Phone search and mirroring

For a phone already paired with the KDE setup, reuse the configured ADB device and scrcpy runner.

```sh
./gnome/setup.sh --phone --dry-run
./gnome/setup.sh --phone
```

Press Super, type `kdeconnect WhatsApp`, and press Enter on the WhatsApp result. Other app names work the same way. `ph WhatsApp` is the KDE shortcut for the same action. Use `phmirror` to mirror the full screen or `ph refresh` to update the phone app list.

Unlock the phone and connect it by USB or Android Wireless debugging to open apps. The search provider uses a per-user directory already in the GNOME session's `XDG_DATA_DIRS`. On Fedora this is the user's Flatpak export directory. The normal GNOME setup includes phone search when the phone runner is already configured.

## Dell monitor controls

Install Fedora's `ddcutil` package and enable DDC/CI in the Dell monitor menu. GNOME setup also uses Zenity and Notify Send. Fedora's ddcutil udev rule grants access to the display bus on the active seat. A reboot applies the rule to an existing display after a fresh package install.

```sh
./gnome/setup.sh --dell-monitor --dry-run
./gnome/setup.sh --dell-monitor
```

The normal GNOME setup installs these controls when it finds a saved Dell configuration or detects a single connected Dell P2725H with `ddcutil` available. Use `--dell-monitor` to install just the Dell controls. Open **Dell Monitor Brightness** from Super search to set a specific level with a slider.

| Shortcut | Action |
| --- | --- |
| Alt+F1 | Toggle HDMI and DisplayPort |
| Alt+F2 or Brightness Down | Lower hardware brightness by 5 percentage points |
| Alt+F3 or Brightness Up | Raise hardware brightness by 5 percentage points |
| Shift+Brightness Down or Up | Adjust hardware brightness by 1 percentage point |

Alt+F2 replaces GNOME's Run Command shortcut. The brightness shortcuts show the resulting level in a notification. The helpers match the Dell serial to its connected display bus so switching and brightness changes can skip the full monitor scan. If the alternate monitor input has no signal, use the monitor's input menu to switch back.

## Backup and restore

```sh
./gnome/setup.sh --backup
./gnome/setup.sh --restore /path/printed/by/setup
```

An install prints a rollback directory containing the settings and files it changed. The separate `--backup` command saves a private `~/z0-gnome-backup-*` snapshot with the user dconf database, desktop configuration, fonts, wallpapers, and installed user extensions. Restoring that snapshot merges its settings and files into the same home and XDG directories. The snapshot also archives WirePlumber state and service status under `runtime/` for reference. Keep the private snapshot outside Git.

Shared wallpaper and Inter font assets are in the [KDE payload](../kde/payload). Fira Code is bundled under its [SIL Open Font License](payload/fira-code/OFL.txt).
