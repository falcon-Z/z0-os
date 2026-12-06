# Z0 OS for KDE Plasma

This is the current Z0 desktop setup, captured from Plasma 6.8 on Fedora KDE. The installer targets Plasma 6 across Linux distributions and uses per-user XDG directories.

## Install

Install your distribution's KDE Plasma desktop, Breeze Qt and GTK themes, Breeze cursors, Konsole, Fish, Python 3.12 or newer, Fontconfig, and GLib's `gdbus` utility. Dolphin, KDE Connect, and the panel's pinned apps use their usual desktop packages. Theme files, fonts, and icons are bundled for offline installation.

Preview the install with `./setup.sh --dry-run`. To apply it, log out of Plasma, switch to a text console with Ctrl+Alt+F3, and sign in as the same user.

```sh
cd ~/projects/z0-os/kde
./setup.sh
```

Sign in to Plasma again after setup completes. Plasma and KWin read the layout and shortcuts when the session starts. The installer replaces the primary screen's panels and sets the wallpaper across existing desktop containments. It keeps the target machine's display IDs, activities, and other monitors' panels. On a fresh account, a one-time login task applies the desktop wallpaper after Plasma creates the desktop.

Setup prints the path of a backup containing every item it changes. To undo the install, run the following from a text console while logged out of Plasma.

```sh
./setup.sh --restore /path/printed/by/setup
```

## Captured settings

- Z0 Monochrome colors across Plasma, Breeze Qt and GTK, and Konsole's window chrome. Light labels sit on graphite menu and dropdown highlights, and selected files and text stay visible when focus moves away.
- Breeze Frosted panels, Breeze window decorations and cursors, Arcticons Dark, Inter and Hack fonts, GTK dark styling, the moon wallpaper and lock screen, and the configured Watch Dogs splash. Arcticons gives the pinned apps and folders white outlines, with Breeze Dark providing fallback icons on Plasma.
- Floating top panel with the global menu, clock and tray. Power Management is under the tray arrow. The 36 px floating bottom dock includes the captured pins and Show Desktop.
- Global shortcuts, two starting virtual desktops with Dynamic Workspaces, centered window placement, and three-column tiling. Panels use a 64% charcoal tint over blur, with denser popups and tooltips for legibility. Konsole uses a 76% tinted background with blur and keeps the text fully opaque.
- Konsole's default Fish profile, Noto Sans Mono at 22 pt, White on Black terminal colors, bar cursor, saved shortcuts, and Fish prompt. The terminal preference also points to Konsole. The Unix account's login shell is independent of this setting.

| Konsole action | Shortcut |
| --- | --- |
| New tab / window | Ctrl+T / Ctrl+N |
| Split left–right / top–bottom / auto | Ctrl+9 / Ctrl+0 / Ctrl+8 |
| Focus a neighboring pane | Ctrl+Arrow |
| Copy / paste | Ctrl+C / Ctrl+V, plus the captured Shift and Insert variants |
| Close session / find | Ctrl+W or Ctrl+Shift+W / Ctrl+F |

The dock keeps the Chrome and ChatGPT pins from the source desktop. Their launchers require the corresponding apps on the target. Display outputs, locale, account settings, app histories, and machine-specific shell paths are outside the snapshot.

## Optional integrations

- Add `--dell-monitor-serial SERIAL` to bind Alt+F1 to the Dell HDMI/DisplayPort toggle. It requires a compatible monitor with DDC/CI enabled and a working `ddcutil` installation. Get the target serial with `ddcutil detect`.
- Add `--read-aloud` to restore the Read Aloud shortcuts and tray widget. Install the [Plasma Read Aloud service](https://github.com/falcon-Z/plasma-read-aloud) on a supported Wayland session first. The option restores the captured 1.2× Alba voice preference. Add that voice to the service if needed.
- Add `--phone-widget` to install Z0 Phone in the bottom-left corner, add the KRunner provider, and set up background reconnection. Authorize one phone with ADB before running setup, or pass `--phone-serial SERIAL`. Use `phmirror` to mirror the full screen and `ph <app>` to launch an app. Z0 OS bundles the Z0 Phone installer so it can use the same files offline. [Z0 Phone requirements and standalone setup](https://github.com/falcon-Z/z0-phone)

Bundled assets retain their upstream attribution. See [asset credits](licenses/README.md).
