# Z0 OS

Personal Linux workstation setup for GNOME and KDE Plasma.

```sh
curl -fsSL https://setup.z0.quest/install.sh | bash
```

From a checkout, use `./setup.sh`.

The command automatically detects live Linux sessions and immediately applies accessibility settings, then stops. On KDE, it configures Push tracking and the 1.5× zoom increment, reloads and verifies the running Zoom effect, activates the magnifier shortcuts through KDE’s shortcut service, and applies dark mode. Read Aloud installation and all other setup are deferred until the OS is installed. If no live-session marker is found, it asks you to choose Live or Installed setup.

Preview the walkthrough without changing your settings:

```sh
./setup.sh --dry-run
./setup.sh --live --dry-run
./setup.sh --only phone
```

Use `--live` to explicitly select the live profile, for example when previewing it from an installed system.

Run as your desktop user. Accessibility comes first and does not require administrator permissions. On installed systems, selected system packages may prompt for your password through sudo. The setup detects existing tools, supports repeated runs and defers account sign-ins. Android Wireless debugging and the KDE Connect/GSConnect clipboard handshake are interactive.

See the [approved setup specification](SETUP.md) for the preferences and categories.

The original desktop-specific installers are still available for restoring the captured desktop configuration and their backup tools:

- [KDE Plasma](kde/README.md), preview with `./kde/setup.sh --dry-run`.
- [GNOME](gnome/README.md), preview with `./gnome/setup.sh --dry-run`.
