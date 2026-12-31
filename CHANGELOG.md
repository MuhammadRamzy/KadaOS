# Changelog

## 1.2.1 · 2026-12-31 · The alarm that listens

- **Notification buttons work over an open panel**: Hyprland gave every click to the panel underneath, so Stop and Snooze on a ringing alarm
  did nothing. The panel now lets go of the pointer while a notification shows.
- **Calendar times are right**: events were read without their time zone and shown hours off. If you use 1.2 or older, update.
- **A real calendar page**: add events in plain words ("lunch with Ali tomorrow 1pm"), pick a day, join calls, delete, sync with Google. Also in
  Super + Space, the assistant (asks first) and the terminal (`agenda`). Reminders pop up as set in your calendar.

## 1.2 · 2026-12-31 · Bring your own cook

- **Build your own with your agent**: `docs/BUILD_WITH_YOUR_AGENT.md` and `llms.txt`. A prompt to paste, rules for the agent, and a catalogue of
  every idea with its code, dependencies and safety boundaries. Installing KadaOS is now optional.
- **The assistant finishes**: read-only commands run at once (checked part by part, never through a shell), changes ask first, and it always ends
  with an answer. It reads and writes files, manages projects, ports, disk space, Downloads and coding agents, and answers common questions instantly.
- **Security lab** (Super + H): 67 tools, each with ready actions; the command is shown before it runs, targets stay in scope, evidence is saved.
- **Native control center** (Super + N) and top-bar panels for sound, system, battery, Wi-Fi, calendar and the assistant.
- **Nothing freezes**: questions open inside the panel, slow work runs in the background, clearing space can be stopped.
- **Lighter**: windows no longer load the NVIDIA driver on two-GPU laptops, the bar's checks cost about half as much, and `python3 tests/speed.py`
  checks every feature's speed and memory against a budget.
- Phone outbox and file browsing, clipboard pins, unpushed work in Projects, undo for Downloads tidy, a fan switch for HP laptops (`./kada --items fans`).

## 1.1.1 · 2026-11-27 · Fixing the shop front

- **Login**: GNOME's top bar is back to its normal size (the big clock had stretched it, and the system menu with it);
  the chosen name sits on a glass row. The glass backdrop stays.
- **Boot**: the splash is the mark as glass with its cursor glowing and breathing, matching the login; the extra
  wordmark is gone.
- **No more splash flicker**: the boot screen used to appear, go dark and appear again when the graphics driver took
  over. `phase17-brand.sh` now loads the display's driver (Intel or AMD) inside the boot image (early KMS) so it shows once.
  Rerun `bash scripts/phase17-brand.sh` to get it; `undo` removes it too.

## 1.1 · 2026-11-27 · The front of the shop

New screens, a quieter way to get your attention, and a lot less CPU.

- **Lock and login screens**: the KadaOS backdrop (the mark drawn as glass, its cursor glowing), a big 12-hour clock,
  and the same input as Super + Space. The login (GDM) has no avatar cards; the boot screen is a new graphite splash with
  a softly blinking cursor. Optional and fully reversible: `bash scripts/phase17-brand.sh` (`undo` restores the theme
  that was selected before).
- **Border signals** (`border-signal`): the window outline as a quiet signal. A look-away reminder after 20 minutes at
  the screen, an amber flash on a window that needs you, a low-battery breath, and `border-signal done|fail` for your
  scripts and agents. Never while fullscreen or locked.
- **Browsers**: Chrome tuned through `~/.config/chrome-flags.conf` (touchpad swipes, hardware video decoding), plus Zen
  for tab-heavy work (checksum-verified install, Super + Alt + B, import from one Chrome profile).
- **Top bar** (auto-hide): slides in after the cursor rests at the edge; its watcher went from ~40% of a CPU core to 0.4%.
- Fixes: Super + Space now always takes typing after reopening; the Storage panel's clean-up reports real results.

## 1.0 · 2026-11-27 · Opening day

The first public serving.

- `./kada`: the installer menu with seven orders and à la carte, dependency-aware, dry-run and unattended modes.
- **Super + Space**: one search for everything: apps, every feature and shortcut (keys shown), settings, config files,
  projects, files, clipboard history, commands with values, plain-language understanding through the local AI, and a web
  search in the browser you already have open. Learns what you pick.
- Desktop: Hyprland with the Graphite theme, native GTK4 panels (Wi-Fi, Bluetooth, clipboard, calendar, inbox, storage,
  security, battery, projects, services, agent tasks, remote devices, phone), screen recording, work profiles, monitor
  layouts, hydration reminders, Downloads tidy.
- Development: `new-project`, `job`, services view, work layouts; coding agents with the task board and `agent-review`.
- Security: hardening, `secret-scan` + gitleaks, KeePassXC, network trust levels, USB guard, `seclab` engagements with
  scope, recipes, findings and PDF reports, Wi-Fi adapter detection, CTF workspaces, an isolated lab network.
- Local AI: assistant, dictation, OCR, search by meaning, private metasearch.
- Embedded and robotics: `board` (SSH devices, serial, health, jobs, alerts), ROS 2 Lyrical, Space ROS.
- Phone link: KDE Connect, USB cable fallback, ntfy alerts.
- The KadaOS mark: bar, Super + Space, lock screen, app icon, and (optional) the boot and login screens.
- 1,100+ automated checks, including every app rendered off-screen.
