# Z0 OS for KDE Plasma

This is the current Z0 desktop setup, captured from Plasma 6.8 on Fedora KDE. The installer targets Plasma 6 across Linux distributions and uses per-user XDG directories.

## Install

Install your distribution's KDE Plasma desktop, Breeze Qt and GTK themes, Breeze cursors, Konsole, Fish, Python 3.12 or newer, Fontconfig, and GLib's `gdbus` utility. Dolphin, KDE Connect, and the panel's pinned apps use their usual desktop packages. Theme files, fonts, and icons are bundled for offline installation.

Preview the install with `./setup.sh --dry-run`. To apply it, log out of Plasma, switch to a text console with Ctrl+Alt+F3, and sign in as the same user.

```sh
cd ~/projects/z0-os
./setup.sh
```

Sign in to Plasma again after setup completes. Plasma and KWin read the layout and shortcuts when the session starts. The installer replaces the primary screen's panels and sets the wallpaper across existing desktop containments. It keeps the target machine's display IDs, activities, and other monitors' panels. On a fresh account, a one-time login task applies the desktop wallpaper after Plasma creates the desktop.

Setup prints the path of a backup containing every item it changes. To undo the install, run the following from a text console while logged out of Plasma.

```sh
./setup.sh --restore /path/printed/by/setup
```

## Captured settings

- Breeze Moonlight colors, including the `#595959` file selection highlight, and Breeze Pitch Black for Konsole's window chrome.
- Breeze Frosted panels, Breeze window decorations and cursors, Tela Circle Nord icons, Inter and Hack fonts, GTK dark styling, the moon wallpaper and lock screen, and the configured Watch Dogs splash.
- Floating top panel with the global menu, clock and tray. Floating bottom dock with the captured pins and Show Desktop.
- Global shortcuts, two starting virtual desktops with Dynamic Workspaces, centered window placement, three-column tiling, blur, dimming, translucency, and the frosted app-window rule.
- Konsole's default Fish profile, Noto Sans Mono at 22 pt, White on Black terminal colors, bar cursor, saved shortcuts, and Fish prompt. The terminal preference also points to Konsole. The Unix account's login shell is independent of this setting.

| Konsole action | Shortcut |
| --- | --- |
| New tab / window | Ctrl+T / Ctrl+N |
| Split left–right / top–bottom / auto | Ctrl+9 / Ctrl+0 / Ctrl+8 |
| Focus a neighboring pane | Ctrl+Arrow |
| Copy / paste | Ctrl+C / Ctrl+V, plus the captured Shift and Insert variants |
| Close session / find | Ctrl+W or Ctrl+Shift+W / Ctrl+F |

The dock keeps the Chrome and ChatGPT pins from the source desktop. Their launchers require the corresponding apps on the target. Display outputs, locale, account settings, app histories, and machine-specific shell paths are outside the snapshot.

## Optional shortcuts

- Add `--dell-monitor-serial SERIAL` to bind Alt+F1 to the Dell HDMI/DisplayPort toggle. It requires a compatible monitor with DDC/CI enabled and a working `ddcutil` installation. Get the target serial with `ddcutil detect`.
- Add `--read-aloud` to restore the Read Aloud shortcuts and tray widget. Install the [Plasma Read Aloud service](https://github.com/falcon-Z/plasma-read-aloud) on a supported Wayland session first. The option restores the captured 1.2× Alba voice preference. Add that voice to the service if needed.

Bundled assets retain their upstream attribution. See [asset credits](licenses/README.md).
