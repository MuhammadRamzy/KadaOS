# 0023 · Native control center; SwayNC only shows notifications

Date: 2026-12-31 · Status: accepted

**Context.** The control center was SwayNC's button grid: 19 same-looking buttons. Only four showed a state, none could say
*which* network or device, and the grid could not be changed without editing the theme generator.

**Decision.** Super+N opens a `control` page in the resident panel app (`config/desktop/panel.py`). It reads live state with
the normal command-line tools every 3 s, only while open. Switching goes through `cc-toggle.sh`, which now returns real errors.
What shows and in which order is the user's choice (`~/.config/myos/control-center.json`). SwayNC keeps popups, Do not disturb
and the notification list (bell, Super+Ctrl+N), because it offers no way to read its list from outside.

**Consequences.** Adding a tool is one line in `CC_SHORTCUTS`; tools that aren't installed hide themselves, so the Hydration
installer no longer edits SwayNC's config. If the panel can't start, SwayNC still works on its own.
