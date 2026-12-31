<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/kadaos-banner-dark.svg">
  <img alt="KadaOS: a thattukada setup. All you want, all you can desire, open late." src="docs/assets/brand/kadaos-banner.svg" width="100%">
</picture>

**An Ubuntu + Hyprland workstation that serves everything from one counter.**<br>
A calm desktop, a local AI assistant, a security workbench, developer tools, your Pis and your phone,<br>
and one search box that reaches all of it. Installed with one command.

[![License: MIT](https://img.shields.io/badge/license-MIT-5b9cff)](LICENSE)
[![Ubuntu 24.04–26.04](https://img.shields.io/badge/Ubuntu-24.04%20%E2%80%93%2026.04-2c2c31)](#before-you-order)
[![Hyprland](https://img.shields.io/badge/desktop-Hyprland-2c2c31)](https://hypr.land)
[![Local AI](https://img.shields.io/badge/AI-on--device-2c2c31)](#pazhampori-the-local-ai-layer)
[![Tests](https://img.shields.io/badge/checks-1100%2B-5b9cff)](docs/TESTING.md)

[Install](#one-command-install) · [The menu](#whats-on-the-menu) · [See it](#the-counter) · [Guides](docs/INDEX.md) · [Adapt it](docs/ADAPTING.md) · [**Build your own with your agent**](docs/BUILD_WITH_YOUR_AGENT.md) · [FAQ](#faq)

<br>

<img src="docs/assets/screens/hero.jpg" alt="The assistant, the Super + Space search box and the control center on the KadaOS desktop" width="100%">

</div>

---

A *thattukada* is the roadside tea stall you find all over Kerala: a small counter, open late, that somehow serves
everything from a glass of tea to a full meal, fast, to whoever walks up. KadaOS is that, for a Linux workstation.
It started as one developer's daily setup (a laptop that does web development, embedded work, security research and
runs several AI agents at once) and grew into something anyone can install, take apart and make their own.

It's opinionated where it saves you time and switchable everywhere else: every feature has an off switch, every
setting lives in a file you can edit, and nothing leaves your machine unless you send it.

> **New in 1.2.1**: a calendar page that syncs with Google and takes plain words, meeting reminders with a Join button, and notification buttons that
> work even over an open panel. Since 1.2: the control center, the security lab, and an assistant that finishes what it starts.
> [Everything that changed](CHANGELOG.md)

## Two ways to use it

**Let your agent build yours.** You don't need to install anything of mine. Tell Claude Code, Codex, Cursor or any other agent:

> Read https://github.com/MuhammadRamzy/KadaOS, starting with docs/BUILD_WITH_YOUR_AGENT.md. I don't want to install it. Look at my
> machine, then build me my own version of **the search box and the safe disk cleaner**. Show me the plan first.

[The catalogue](docs/BUILD_WITH_YOUR_AGENT.md#the-catalogue) lists every idea with its code, what it depends on, and what must stay for it to be safe.

**Or install mine**, all of it or a few dishes:

## One command install

```sh
git clone https://github.com/MuhammadRamzy/KadaOS ~/KadaOS
cd ~/KadaOS && ./kada
```

`./kada` opens the menu below. Pick an order, or go à la carte; it shows what each dish costs (disk, time) before anything
runs, asks for your password once, and tells you what it served. Unattended: `./kada --order chaya-kadi --yes`.

<details>
<summary><b>What the installer does (and doesn't)</b></summary>

- Runs plain, readable scripts from [`scripts/`](scripts). Each one is safe to run again: it skips what's installed,
  backs up any config it replaces (to `~/.config/setup-backups/`), and logs to `setup.log`.
- Uses official sources only: Ubuntu's archive, vendor apt repositories (Docker, VS Code, Antigravity…), and each tool's
  own official installer where that's the vendor's supported way (uv, rustup, fnm and bun install into your home folder;
  Ollama's script installs its service). Read [`scripts/`](scripts) before you run it; it's meant to be read.
- Detects your hardware instead of assuming it: hybrid Intel + NVIDIA graphics, refresh rates, batteries, Wi-Fi cards.
- Never uploads anything. The assistant, dictation, OCR and search run on your machine.
- `./kada --dry-run --order sadhya` shows exactly which scripts would run.

</details>

## What's on the menu

| Order | You get |
|---|---|
| ☕ **Chaya** | Just tea: the Hyprland desktop, the Graphite theme, the bar, Super + Space and the native panels. The light start. |
| 🍪 **Chaya & Kadi** | Tea and a snack: Chaya plus a password vault, a leak scan before every commit, and network trust levels. |
| 🖤 **Kattan Chaya** | Strong black tea: the security workbench (60+ tools, scoped recipes, reports, an isolated lab network). |
| 🫓 **Porotta Special** | The developer kit (Python, Node, Rust, Go, Java, VS Code, Docker) and the coding agents with a task board. |
| 🍌 **Pazhampori** | The crowd favourite: the local AI layer. An assistant, dictation, OCR and search by meaning, all on-device. |
| 🍳 **Omelette, made to order** | Remote devices and embedded boards over SSH and serial, plus the phone link. |
| 🍛 **Full Sadhya** | The feast: everything above, plus ROS 2 for robotics. |

À la carte: `./kada --items desktop,dev,ai` (what a dish needs is added for you). The whole board: `./kada --list`.

## One shortcut: Super + Space

<table>
<tr>
<td width="55%"><img src="docs/assets/screens/launcher.png" alt="Super+Space with suggestions for right now"></td>
<td>

Hundreds of shortcuts are no use if you have to remember them. In KadaOS you remember one.
Press **Super + Space** and type what you want:

- **an app, a feature, a setting, a file, a project**: it opens
- **a plan**: `meeting with Ali tomorrow 3pm` goes in your calendar, `timer 10 min tea` rings
- **plain words**: *"make the screen dimmer"*. The local AI suggests the action (it never runs anything without your Enter)
- **commands with values**: `volume 30`, `wifi off`, `kill 3000`, `12*7`, `10 km to mi`
- **anything else**: Enter searches the web, in the browser window you already have open
- `? question` asks the assistant · `> command` runs it in a terminal

Every keyboard shortcut is in there too, with its keys shown, so you learn them by using them.
What you pick often rises to the top; typos are fine.

</td>
</tr>
</table>

<table>
<tr>
<td><img src="docs/assets/screens/launcher-calendar.png" alt="Typing a meeting adds it to the calendar"></td>
<td><img src="docs/assets/screens/launcher-shortcut.png" alt="Shortcuts with their keys"></td>
</tr>
</table>

## The counter

Every panel is a native window that opens from the bar, a shortcut or Super + Space. The pictures are the real apps with made-up data.

### Every day

<table>
<tr>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-control.png" alt="Control center"><br><b>Control center</b><br>Super + N. Switches that show the real state, sound, brightness, power, music and your own choice of shortcuts.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-calendar.png" alt="Calendar"><br><b>Calendar</b><br>Your Google calendar, both ways. Type "lunch with Ali tomorrow 1pm", join calls, get reminded. Timers and alarms too.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/chat.png" alt="The assistant"><br><b>The assistant</b><br>Super + Z. A local model that reads your screen, files and laptop freely, and asks before it changes anything.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-phone.png" alt="Phone link"><br><b>Phone link</b><br>Files, links and clipboard both ways, ring your phone, mirror it, and alerts that reach you anywhere.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-sound.png" alt="Sound"><br><b>Sound</b><br>Outputs, microphones and a volume for every app that is playing.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-clipboard.png" alt="Clipboard"><br><b>Clipboard</b><br>Everything you copied: search it, filter it, pin what you paste often.</td>
</tr>
</table>

### For the work

<table>
<tr>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-projects.png" alt="Projects"><br><b>Projects</b><br>Every repo at a glance: uncommitted work, commits that exist only here, failing CI, open PRs.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-tasks.png" alt="Agent tasks"><br><b>Agent tasks</b><br>Hand a task to Claude Code or Codex. It works on its own branch while you do something else; review, then merge.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-services.png" alt="Services"><br><b>Services</b><br>Dev servers and the ports they hold, Docker containers by project: open, stop, start, follow logs.</td>
</tr>
</table>

<table>
<tr>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-remote.png" alt="Remote devices"><br><b>Remote devices</b><br>Raspberry Pis and boards over SSH: health, terminal, VS Code, files, serial console, who's on the network.</td>
<td width="67%" valign="top"><img src="docs/assets/screens/security-lab.png" alt="Security lab"><br><b>Security lab</b><br>Super + H. 67 tools with ready actions. You see the command before it runs, targets stay inside the scope you were authorized for, and evidence is saved for the report.</td>
</tr>
</table>

### Keeping the laptop healthy

<table>
<tr>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-storage.png" alt="Storage"><br><b>Storage</b><br>What's using your disk and what's safe to free. Caches in one click; your files only ever go to the Trash.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-security.png" alt="Security checkup"><br><b>Security checkup</b><br>Firewall, open ports, disk encryption, updates, keys and logins in plain words, worst first, with the fix.</td>
<td width="33%" valign="top"><img src="docs/assets/screens/panel-battery.png" alt="Battery health"><br><b>Battery health</b><br>How your battery is ageing, with a daily history, a projection and what actually makes it last.</td>
</tr>
</table>

<details>
<summary><b>Everything else in the kitchen</b></summary>

**Desktop**: Hyprland with a calm Graphite theme · auto-hiding bar with live status · more panels (Wi-Fi, Bluetooth, System with what
uses your memory, a "what needs me" inbox) · a warning with a Close button before memory runs out · screen recording with a bar timer · screenshots with annotation ·
work profiles (AI work, battery saver, presenting) · external monitor layouts remembered per set of displays ·
the KadaOS mark on the bar, lock screen and (if you like) the boot and login screens · water-break reminders that count real screen time · a "while you were away" summary · Downloads tidy rules (off until you
turn them on).

**Development**: `new-project` makes folders that load their own tools, `.env` and virtualenv when you `cd` in (direnv,
mise, uv) · `job` runs heavy builds in a memory box so the desktop never freezes · Docker with a services view ·
work layouts ("chrome and two terminals" tiles on an empty workspace).

**Agents**: Claude Code, Codex and Antigravity side by side in tmux sessions · the agent task board (worktree per task) ·
`agent-review` asks a *different* agent for a second opinion · repos made "multi-agent ready" with shared rules and handoffs.

**Security**: firewall, AppArmor, unattended upgrades, fail2ban · `secret-scan` before every commit (gitleaks) · KeePassXC ·
network trust levels (random MAC, encrypted DNS, no incoming connections on public Wi-Fi) · USB guard against BadUSB ·
`seclab` engagements with an enforced scope, recipes, findings and a PDF report · Wi-Fi adapter detection · CTF workspaces ·
an isolated VM network for lab targets.

**AI, all on your machine** (Ollama): the assistant · AI on selected text · dictation in any app · OCR (English + Malayalam) ·
search your files by meaning · a private metasearch engine for web answers · the launcher's plain-language understanding.

**Space** (`./kada --items space`): satellite passes for your location, recording with an RTL-SDR, decoding, Gpredict set up for you.

**Embedded and robotics**: `board` for SSH devices (setup, keys, health, mount, push/pull, background jobs, alerts) ·
serial console · ROS 2 Lyrical natively plus an isolated Space ROS image.

**Phone** (Android): KDE Connect on Wi-Fi, the USB cable as a fallback, ntfy for alerts anywhere.

</details>

## Before you order

- **Ubuntu 24.04 to 26.04**, x86-64, with **15 GB** free (the Full Sadhya with AI models wants about 25 GB).
- Built and tested on an HP OMEN 16 (Intel + RTX 5050, 16 GB RAM). Other laptops and desktops work; hardware-specific parts
  (hybrid graphics, panel refresh rates, battery care, NVIDIA encoding) are detected and skipped when they don't apply.
- The local AI is happiest with an NVIDIA GPU (8 GB) or a fast CPU and 16 GB of RAM. Everything else runs on modest machines.
- GNOME stays installed as a fallback session: pick it at the login screen any time.

## Make it yours

KadaOS is one person's workflow, written so you can change it. [Adapting KadaOS](docs/ADAPTING.md) covers the usual edits:
your colours, your shortcuts, your apps in the launcher, the assistant's model, what runs at login, and how to turn
any feature off. The theme is generated from one palette in [`scripts/theme.py`](scripts/theme.py); every dotfile is in
[`config/`](config).

`bash scripts/desktop-check.sh` tells you if the desktop matches the repo; `bash tests/run-all.sh` runs 1,100+ checks of
every script, app and screen (off-screen, safe while you work). See [Testing](docs/TESTING.md).

## FAQ

<details><summary><b>Will it mess up my current setup?</b></summary>

Configs it replaces are backed up first (`~/.config/setup-backups/<time>/`), GNOME stays as a login option, and every script
is idempotent. Start with **Chaya** if you want to try the desktop before ordering more.
</details>

<details><summary><b>Does anything get sent to the cloud?</b></summary>

Not by the AI: the assistant, dictation, OCR, file search and the launcher's understanding use local models through Ollama. These talk to
the internet only when you use them, with your own accounts: coding agents (Claude Code, Codex), web search, phone alerts (ntfy), Google Drive,
and the calendar if you connected one in GNOME's Online Accounts.
</details>

<details><summary><b>How do I undo a feature?</b></summary>

Each guide ends with its undo, and most features have an off switch in Super + Space. For the system-level ones:
[Network trust](docs/NETWORK_TRUST.md), [USB guard](docs/USB_GUARD.md), [Secrets](docs/SECRETS.md).
</details>

<details><summary><b>Why "Kada"?</b></summary>

Because a good thattukada has everything you need, nothing you don't, and it's open when you are.
</details>

## Contributing and security

It's a personal setup first, so changes that make it more adaptable are the most welcome: see
[CONTRIBUTING.md](CONTRIBUTING.md). Found a security problem? Please report it privately: [SECURITY.md](SECURITY.md).

<div align="center">
<br>
<sub>MIT licensed · Made in Kerala, served everywhere</sub>
</div>
