# Z0 COSMIC Obsidian

This folder keeps a copy of the active COSMIC dark theme. Its surfaces stay
pitch black, with subdued zinc-gray selections and neutral gray controls, and
light text for readability.

## Theme files

- `cosmic-theme/Dark/v2/` contains the active COSMIC dark-theme values.
- `cosmic-theme/Dark.Builder/v2/` contains matching theme-editor values.
- `cosmic-theme/Z0-Obsidian.ron` is the matching COSMIC Tweaks color scheme.

The active palette uses black desktop surfaces, zinc-gray active controls and
file selections, light text, and dark glass surfaces for drawers and dialogs.
The Tweaks preset enables medium frost for windows, the system interface, panels,
and applets.

The active settings live under `~/.config/cosmic/`. To restore this snapshot,
back up those two directories first, then copy the matching `v2` folders into:

```text
~/.config/cosmic/com.system76.CosmicTheme.Dark/
~/.config/cosmic/com.system76.CosmicTheme.Dark.Builder/
```

COSMIC reads each setting from its own file. Sign out and back in if an open
application does not pick up a restored theme immediately.

## Typography

GTK and desktop font preferences use Inter at 16 pt, with Noto Sans Mono at
16 pt for monospace text. COSMIC's interface and monospace font-family settings
are saved in `cosmic-theme/typography/`. COSMIC does not currently expose a
global interface font-size setting; its native apps keep their own sizing.
