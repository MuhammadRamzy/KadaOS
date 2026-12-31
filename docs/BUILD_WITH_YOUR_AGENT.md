# Build your own with your agent

You don't have to install KadaOS to use it. Treat it as a worked example: point your coding agent (Claude Code, Codex, Cursor, Copilot,
Gemini, a local model…) at this repo, say what you want, and let it build *your* version for your machine, your distro and your habits.
Take one idea or twenty. MIT licensed: copy, change, ship.

## Paste this to your agent

```text
Read https://github.com/MuhammadRamzy/KadaOS, starting with docs/BUILD_WITH_YOUR_AGENT.md.
I don't want to install it. I want my own version of: <one or more ideas from the catalogue, or describe it>.

First look at my machine (OS, desktop, shell, hardware, what I already use) without changing anything.
Then tell me in a few lines: what you'd reuse as it is, what you'd write differently for me, what it needs, and how I undo it.
Wait for my OK. Build the smallest version that works, test it, and show me how to change it later.
```

Examples of what to put in the gap:
- "one search box for apps, files, settings and my projects, on KDE"
- "the assistant's safe read-only commands, inside my own chatbot"
- "a disk cleaner that only ever touches caches, as a terminal command on macOS"
- "the agent task board, but for GitHub issues"

## Rules for the agent

1. **Inspect first.** Detect the distro, compositor, init system, GPU and installed tools. This repo assumes Ubuntu, Hyprland, systemd and
   GTK 4; the person in front of you may have none of them.
2. **Take the idea, then the least code.** Most features are one Python file using the standard library. Prefer a tool the person already has.
   Don't clone the repo into their system or run `./kada` unless they ask for KadaOS itself.
3. **Read a file before you run or copy it.** Never run an unknown script with `--help` to see what it does: some start at once. Read its header.
4. **Never run `sudo` yourself.** Give the exact command and say what it changes and how to undo it.
5. **Back up what you replace**, keep every change reversible, and never paste secrets, tokens or personal paths into files.
6. **Keep the boundaries that make a feature safe** (the "Keep" column). They are the design, not decoration.
7. **Prove it.** Leave one runnable check behind for anything with logic, and don't open windows or type into the person's live desktop to test.
8. **Write down what you decided** in the person's own repo, so that their next agent can continue.

## The catalogue

"Code" is where the idea lives, "Ties" is what you'll have to replace elsewhere, "Keep" is what must survive the rewrite.

### Finding and doing things
| Idea | Code | Ties | Keep |
|---|---|---|---|
| One search box for everything, with commands that take values (`volume 30`, `timer 10 min tea`) | [run.py](../config/desktop/run.py) · [test](../tests/test_run.py) | GTK 4 + layer-shell, Hyprland shortcuts | Plain-language matches are only *suggested*; Enter runs them |
| Themed picker for any script (list, grid, input) | [pick.py](../config/desktop/pick.py) | GTK 4 | Reads stdin, prints the choice |
| Panels for Wi-Fi, sound, battery, storage, projects… in one resident app | [panel.py](../config/desktop/panel.py) · [ADR](decisions/0023-native-control-center.md) | GTK 4, NetworkManager, PipeWire | Slow work never runs on the UI thread; questions open *inside* the panel |
| Alarms, timers and reminders in plain words | [alarm.py](../config/desktop/alarm.py) | systemd user timers | Survives a restart |
| Google calendar: see, add in plain words, join, be reminded | [agenda.py](../config/desktop/agenda.py) | evolution-data-server, GNOME Online Accounts | Pass the time zone to `as_timet_with_zone`; never delete invitations from code |
| App layouts from a sentence ("chrome and two terminals") | [flow.py](../config/hypr/scripts/flow.py) · [ADR](decisions/0008-security-workbench-and-layouts.md) | Hyprland | The sentence is data, never a shell command |

### A local assistant that is safe and finishes
| Idea | Code | Ties | Keep |
|---|---|---|---|
| Tool-using chat on a small local model | [chat.py](../config/ai/chat.py) · [tests](../tests/test_chat.py) | Ollama, GTK 4 (the agent loop has no UI in it) | Approval before every change; a forced answer after repeated failures |
| Read-only commands without approval, pipes included | [fai.py](../config/ai/fai.py) (`readonly_plan`) · [ADR](decisions/0024-assistant-looks-freely-asks-to-change.md) · [tests](../tests/test_ai.py) | none: Python only | No shell; every part checked against a list; the must-refuse tests |
| Everyday requests answered by code, not the model | [everyday.py](../config/ai/everyday.py) · [ADR](decisions/0022-everyday-requests-without-the-model.md) | the local commands it calls | Unsure means "let the model have it" |
| Measuring an assistant | [picks the right tool?](../tests/assistant_eval.py) · [does it finish?](../tests/assistant_answers.py) | a running model | Real phrases people typed, not ideal ones |
| Live dictation and OCR in any app | [dictate-live.py](../config/ai/dictate-live.py) · [guide](AI_GUIDE.md) | whisper.cpp, Tesseract, Wayland typing | Audio stays on the machine |
| Sharing the laptop with every agent (MCP) | [mcp-local-tools.py](../config/agents/mcp-local-tools.py) | none beyond the above | Read-only; the person's messages are never exposed |

### Working with several coding agents
| Idea | Code | Ties | Keep |
|---|---|---|---|
| Hand over a task; it works on its own branch | [tasks.py](../config/desktop/tasks.py) · [guide](TASKS.md) | git worktrees, tmux | The person reviews before merging |
| Shared rules and handoffs for all agents | [global-rules.md](../config/agents/global-rules.md) · [guide](AGENTS_GUIDE.md) | none | One rules file, linked for each agent |
| Every repo at a glance: uncommitted, unpushed, failing CI | [projects.py](../config/desktop/projects.py) | git, `gh` | Never pushes by itself |

### Keeping a laptop healthy
| Idea | Code | Ties | Keep |
|---|---|---|---|
| What fills the disk and what is safe to free | [disk.py](../config/desktop/disk.py) · [guide](STORAGE.md) | apt, snap, Docker caches | Only caches are deleted; personal files go to the Trash |
| Heavy builds that can't freeze the desktop | [job.py](../config/desktop/job.py) · [guide](JOBS.md) | systemd scopes | A memory limit per job |
| Security checkup in plain words, worst first | [security.py](../config/desktop/security.py) · [guide](SECURITY_CHECKUP.md) | Ubuntu tools | Read-only: it shows the fix, it doesn't apply it |
| Battery ageing from a daily sample | [battery.py](../config/desktop/battery.py) | Linux `power_supply` | No projection without enough history |
| Downloads sorted by kind, with undo | [tidy.py](../config/desktop/tidy.py) | none | Off by default; preview first |
| Trust levels per Wi-Fi network | [trust.py](../config/network/trust.py) · [guide](NETWORK_TRUST.md) | NetworkManager, ufw | Unknown networks count as public |
| Leak scan before every commit | [secret-scan.py](../config/git/secret-scan.py) · [guide](SECRETS.md) | gitleaks | Never prints the secret |

### Devices and labs
| Idea | Code | Ties | Keep |
|---|---|---|---|
| Raspberry Pis and servers: health, jobs, logs over SSH | [board.py](../config/remote/board.py) · [guide](REMOTE.md) | OpenSSH | Changes ask first |
| Phone link: files, clipboard, ring, alerts | [phone.py](../config/phone/phone.py) · [guide](PHONE.md) | KDE Connect, adb, ntfy | Sending asks first |
| Security lab: every tool with ready actions, scoped targets, evidence and report | [seclab](../config/security/seclab) · [actions](../config/security/actions.json) · [guide](SECURITY_LAB.md) | the tools themselves | Nothing outside the written scope; the command is shown before it runs; only systems you may test |

### Look
| Idea | Code | Ties | Keep |
|---|---|---|---|
| A whole desktop themed from one palette | [theme.py](../scripts/theme.py) · [ADR](decisions/0002-generated-theme.md) | the apps it writes configs for | Edit the generator, never the output |
| Testing every window off-screen: readable text, keyboard, freezes | [ui_audit.py](../tests/ui_audit.py) · [guide](TESTING.md) | GTK 4 broadway | Runs in a sandbox, never on the live desktop |

## If you do want all of it
`./kada --list` shows the menu and `./kada --dry-run --items desktop,ai` prints the exact scripts without running anything. Then read
[Adapting KadaOS](ADAPTING.md). The reasons behind the design are in [decisions/](decisions/).
