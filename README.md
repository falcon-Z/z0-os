# Z0 COSMIC Obsidian

This folder keeps a copy of the active COSMIC dark theme. Its surfaces stay
pitch black, with subdued zinc-gray selections and controls, muted teal accents,
and light text for readability.

## Theme files

- `cosmic-theme/Dark/v2/` contains the active COSMIC dark-theme values.
- `cosmic-theme/Dark.Builder/v2/` contains matching theme-editor values.

The active settings live under `~/.config/cosmic/`. To restore this snapshot,
back up those two directories first, then copy the matching `v2` folders into:

```text
~/.config/cosmic/com.system76.CosmicTheme.Dark/
~/.config/cosmic/com.system76.CosmicTheme.Dark.Builder/
```

COSMIC reads each setting from its own file. Sign out and back in if an open
application does not pick up a restored theme immediately.
