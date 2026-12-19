# Z0 OS

Personal Linux workstation setup for GNOME and KDE Plasma.

```sh
curl -fsSL https://setup.z0.quest/install.sh | bash
```

From a checkout, use `./setup.sh`.

Setup detects live sessions automatically. On a live system it applies zoom, accessibility shortcuts, dark mode and disabled hot corners, then stops.

On an installed system, **setup applies your saved desktop preferences immediately**. Rerun the same command to restore changed settings. Setup checks saved values and active KDE shortcuts and reports failed checks. Phone pairing is optional. Choose desktop apps and developer tools together at the end.

Press **Enter** to accept the displayed action or **n** to decline a confirmation.

Preview the walkthrough without changing your settings:

```sh
./setup.sh --dry-run
./setup.sh --live --dry-run
./setup.sh --only phone --dry-run
```

Use `--live` to explicitly select the live profile, for example when previewing it from an installed system.

Run as your desktop user. On installed systems, setup may ask for your sudo password to install dependencies and selected packages. The setup detects existing tools, supports repeated runs and defers account sign-ins. Android Wireless debugging and the KDE Connect/GSConnect clipboard handshake are interactive.

## Installed Fedora KDE

Run setup inside Plasma Wayland. After magnification and dark mode, setup checks and restores Read Aloud, including Fedora dependencies and the Alba voice. Test it by pointing at text and pressing Ctrl+Esc. Tap Ctrl to stop. Setup automatically restores the wallpaper, panel layout, theme, workspaces, keyboard shortcuts and Konsole. It disables mouse hot corners and reloads the running Overview and Window View effects. Tap Super to open KRunner in the center of the screen.

For Dell displays, setup checks DDC/CI support for HDMI and DisplayPort switching. One compatible display is selected automatically. With several, setup reuses the saved monitor when available. If a choice is needed, use **↑ / ↓** to highlight a model and connector, **Enter** to confirm or **s** to skip. Setup saves the selection locally and leaves the input unchanged. Use **Alt+F1** to switch inputs. Rerun `./setup.sh --only monitor` to choose another display.

Run `./setup.sh --only phone` to set up an Android phone. Setup checks authorized ADB connections first. Press **Enter** to use connected phones or type `a` to add another. For USB, allow debugging on the phone and type `u` to check again. For wireless pairing, open **Developer options → Wireless debugging → Pair device with QR code** and scan the terminal code. Type `b` and press Enter during scanning to go back. Only manual pairing asks for a six-digit code.

KDE Connect handles clipboard sharing separately. Setup checks the desktop plugin for a matching paired phone. To test sharing, copy a short message on each device and paste it on the other.

Development setup verifies Node.js, npm and pnpm through Volta before installing selected JavaScript CLIs. Open a new terminal to pick up the updated PATH. Docker Desktop appears once in Applications, with checks for Compose and Buildx.

Type `ph` in KRunner to browse apps, `ph camera` to search, `phmirror` to mirror the screen or `ph connect` to check the connection. The bottom-panel phone icon shows Wi-Fi waves or a USB symbol for the active connection, three dots while connecting and a cross when disconnected. Hover for details. Rerun `./setup.sh --only phone` to restore the widget and runner for a saved device without pairing it again.

### Choose software

On Fedora, the first group offers user-level Flathub, RPM Fusion Free and Nonfree, and multimedia codecs. These are selected by default. The codec option adds GStreamer plugins and extended FFmpeg decoding. Setup keeps the existing FFmpeg stack and avoids forced package removals. Nonfree and codecs require RPM Fusion Free. Flatpak apps require Flathub.

The checklist starts with everything except Claude Code checked. Use **↑ / ↓** to move, **Space** to toggle an item, **A** to select all and **N** to clear all. Press **/** to search, **Enter** to return to the filtered list and **Esc** to clear the filter. Selections persist across searches.

Press **Enter** in the list to start installing. Progress and package output stay in the same terminal. You can minimize it while setup runs. Keep it open until the summary appears. To retry failed items, run `./setup.sh --only applications --only development` and select the pending entries.

Use `--plain` for line-based prompts, screen readers or small terminals. Type numbers such as `1,4,6` to toggle choices, or type `all` or `none`. Set `NO_COLOR=1` to keep keyboard navigation without color.

Use `--only accessibility` to retry the reader, `--only shortcuts` for Super, or `--only appearance` for the theme and screen corners. Add `--verbose` to show individual commands and file writes.

See the [approved setup specification](SETUP.md) for the preferences and categories.

The original desktop-specific installers are still available for restoring the captured desktop configuration and their backup tools:

- [KDE Plasma](kde/README.md), preview with `./kde/setup.sh --dry-run`.
- [GNOME](gnome/README.md), preview with `./gnome/setup.sh --dry-run`.
