# Z0 OS setup specification

The setup provides an interactive walkthrough for a Linux desktop user. It detects the distribution, desktop environment, existing software, and whether the session is a live environment. GNOME and KDE Plasma are the first supported desktops.

The public repository is `falcon-Z/z0-os`. A hosted bootstrap script will download a version of the setup from this repository. The walkthrough runs in the user's terminal and can be resumed or repeated. Each stage reports what it will change before applying changes.

## 1. Accessibility

Apply this stage first, including in a live environment, without administrator permissions.

- Enable dark mode.
- Configure the magnifier shortcuts without starting screen magnification or interrupting an already magnified session.
- Super + Numpad Plus increases magnification; Super + Numpad Minus decreases it.
- Super + Numpad Multiply toggles magnification on GNOME and returns to actual size on KDE, which provides separate zoom-in and reset actions.
- Configure GNOME mouse tracking to Push, caret tracking to None, and keyboard focus tracking to None. Preserve the current GNOME magnification factor.
- Configure KDE's existing Push mouse tracking and 1.5× zoom increment first, then reload KWin to apply them to the current session before configuring keyboard shortcuts. Report a reload failure separately. Any sign-out notice concerns loading new global shortcuts.
- On installed systems, install and start Read Aloud in user space when supported. Restore the Alba voice, 1.2× speed and its existing shortcuts. Report unavailable dependencies and any required session restart.

## 2. Desktop appearance

- Apply the bundled moon wallpaper and Inter 14 pt system font where supported.
- Enable dynamic workspaces. KDE uses the bundled Dynamic Workspaces script; GNOME uses its native workspaces setting.
- Apply the saved KDE panel and dock layout, Z0 Monochrome palette, Breeze Frosted theme, Arcticons Dark icons and Breeze cursor on installed KDE systems.
- Configure Blur My Shell on installed GNOME systems.
- Offer visual themes, icons, cursors and layout customization as optional choices in a live session.

The user's existing animation settings, display configuration and KWin custom tiling configuration are preserved.

## 3. Keyboard shortcuts

- KDE: Super opens KRunner, Super+A and Super+Shift+A walk through activities. The Plasma application launcher and Alt+F3 window operations menu shortcuts are disabled.
- Dell monitor: Alt+F1 switches inputs. KDE uses its native brightness controls with Alt+F2 and Alt+F3 bindings. GNOME uses its existing Dell integration, including brightness step shortcuts and slider.
- Accessibility and terminal shortcuts are configured in their respective stages.

## 4. Terminal and shell

Configure the desktop's native terminal: Ptyxis on GNOME and Konsole on KDE.

- Use Fish as the terminal profile's startup command. Preserve the account login shell.
- Restore the user's captured Fish prompt.
- Use Fira Code 22 pt, white-on-black colors and an I-beam cursor on both desktops.
- Preserve terminal blur and opacity preferences when the appearance stage is selected.
- Apply approved terminal shortcuts, including copy (GNOME Ctrl+Z, KDE Ctrl+C), paste Ctrl+V, new tab Ctrl+T, new window Ctrl+N, close tab Ctrl+W and find Ctrl+F.
- Preserve existing pane-splitting and pane-navigation shortcuts.

## 5. Applications

Install the following where supported. Prefer a user-level installation when available.

- Google Chrome
- ChatGPT Desktop
- Docker Desktop
- Cloudflare WARP
- Antigravity
- Postman
- Bitwarden
- Todoist
- Visual Studio Code
- Official Notion Linux Flatpak (`https://app.linux-packages.notion.com/notion.flatpakref`)
- Kooha
- GNOME Extension Manager and GNOME Tweaks (GNOME only)

Bundled desktop accessories, LibreOffice, Calculator, Mahjongg, Obsidian and Herdr are excluded from installation.

## 6. Development tools

- Git and GitHub CLI
- Volta, Node.js, npm, pnpm
- Python 3
- Docker Engine, Docker Compose and Buildx
- Codex CLI
- Claude Code (optional)
- Wrangler and Cloudflare CLI
- Neon CLI and WorkOS CLI
- curl, wget, jq, ripgrep, bat, tmux

Configure Fish PATH and offer Git identity configuration. Account sign-ins may be deferred and are skipped during initial setup.

## 7. Desktop integrations

GNOME: install Blur My Shell, Clipboard Manager, AppIndicator Support, Launch New Instance and GSConnect. Configure applicable saved preferences.

KDE: use its native clipboard manager, system tray, KWin effects and KDE Connect. Add the bundled Dynamic Workspaces script and optional Breeze Frosted theme.

Read Aloud is part of accessibility. Z0 Phone is part of phone setup.

## 8. Hardware and phone setup

- Detect supported Dell monitors and offer the input switching integration. Use native KDE brightness support and the existing GNOME DDC/CI integration.
- Install or locate ADB and scrcpy.
- Provide an interactive phone setup for each Android device. Detect existing pairings, show the phone pairing instructions, and ask the user to confirm pairing on the device.
- Display an Android Wireless debugging QR code, discover the transient pairing service, pair the device and verify the ADB connection. Provide the numeric pairing-code flow when QR pairing is unavailable.
- Pair the phone with KDE Connect on KDE or GSConnect on GNOME. Enable the clipboard plugin and guide the user through enabling its phone-side counterpart. Verify clipboard synchronization in both directions with user confirmation where the phone requires manual clipboard sharing.
- Configure Z0 Phone, application search, mirroring and automatic reconnect. Identify devices by their hardware identifiers, support repeated pairing for multiple phones and provide a way to choose which phone to mirror or use for application search.
- Keep device-specific pairing keys, addresses, account credentials and settings in the user's local configuration directory.

## 9. Walkthrough and completion

Detect live sessions automatically using runtime markers and kernel boot options. In a live session, apply accessibility settings automatically without a stage confirmation, reload KDE magnifier settings into the current session, apply dark mode and stop. Defer new KDE shortcuts that may need sign-out, Read Aloud installation, appearance, terminal, applications, development tools, integrations, monitor and phone setup until the OS is installed. Live mode always runs accessibility only, even when another category is requested with `--only`. If no live marker is detected, ask the user to select Live or Installed setup before changes. Installed mode retains the full interactive walkthrough below. `--live` remains available as an explicit override for previews and automation.

1. Detect the environment and offer the appropriate setup mode.
2. Configure accessibility immediately.
3. Walk through appearance, keyboard shortcuts and terminal settings.
4. Walk through application and developer-tool selections.
5. Set up desktop integrations and hardware, including interactive phone pairing and verification.
6. Report what was applied, skipped or is pending. Offer to perform deferred account sign-ins separately.
7. Report any required sign-out or restart and how to resume afterward.

The initial accessibility stage and live-session setup must work without root. System-level installations that need administrator access (for example, Docker Engine or Cloudflare WARP) may prompt for administrator permission using sudo in the installed-system walkthrough. The user enters the password directly when prompted. No administrator credentials are stored by the setup.
