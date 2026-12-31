# Security workbench

**Super+H** opens one searchable list of 67 tools and their workbench actions. The title shows the active
engagement. Search for a tool name, such as `tshark`, or an action, such as **certificate**, **APK**, **SMB dialects**,
or **secret scan**. A tool row opens its actions. An action row goes straight to the relevant picker or terminal.
Rows show missing executables and other known prerequisites. **Start: Security lab** opens the same menu
from the workbench-installed layout.

### Start with evidence

1. Choose **Start or choose an engagement…** and create or select a job under `~/Engagements/`.
2. Put original captures, binaries, APKs, rules, and project checkouts in its `loot/` folder. Use `scans/` for prior
   results. A file picker shows paths relative to the folder and passes the selected absolute path to the tool.
3. Try **tshark · Summarize protocols in a saved capture** or **binary-hardening**. The terminal starts in the
   engagement folder, displays the exact output paths, and keeps the window available for review.

The timeline in `log.md` records the action, input or endpoint, exit status, and links to the output. Consecutive
runs get unique filenames. Structured results such as Nmap XML, LDAP LDIF, iPerf JSON, and derived PCAPNG files
are linked alongside the transcript. APK decode trees and generated SBOMs get their own paths under `loot/`.
Saved JSON and JSONL can be formatted with jq. Text reports open in a restricted pager.

Useful supplementary actions include capture metadata, a first-1,000-packet slice, capture merging, local
capture-permission checks, ELF headers, binary hardening, PEM certificate metadata, redacted secret checks,
local Metasploit database status, and the isolated VM network status. The Trivy and Grype cards look for cached
database metadata and display a date when available. Java is checked for Android decompilation. Volatility
requires symbols matching the captured OS. The wireless report checks the interface type, bus, driver, and
monitor-mode support. Hashcat’s backend inventory checks the GPU runtime separately from executable presence.

### Run an authorized check

Use **Engagements… → Add authorized scope…**. The scope picker offers the same option when a recipe has
no compatible target yet. Review the entry and choose **I confirm this is authorized**. The CLI also asks for
confirmation when adding entries.

| Scope entry | Use |
|---|---|
| `10.66.0.12` or `10.66.0.0/24` | Numeric host or network. Single-host recipes require an individual host. LAN discovery accepts a single IPv4 address or a range no larger than a /24. |
| `lab.example` | Name and its subdomains. Choose a concrete name for a DNS check or add the exact URL for an HTTP check. |
| `https://lab.example:8443/status` | Exact HTTP(S) endpoint, including its port and path. |
| `ldap://10.66.0.12:389` | Anonymous Root DSE query to a numeric LDAP(S) endpoint. LDAPS needs a trusted certificate covering that IP. |
| `lab.example=10.66.0.12` | Explicit address for a name, with the IP or containing network authorized separately. Add one pin per selected name. |
| `resolver=10.66.0.53` | Explicit lab DNS server for A, MX, and TXT queries. Authorize its IP separately. |

Select an entry and review the displayed command and endpoint. Press **Enter** in the terminal to execute.
Edits are parsed into arguments and checked again. A changed command or destination needs a fresh confirmation.
The CLI accepts the same recipe IDs and scope rules.

```sh
seclab new home-lab
seclab scope add 10.66.0.12 10.66.0.53 resolver=10.66.0.53 lab.example lab.example=10.66.0.12
seclab recipes
seclab preview web-headers
seclab run nmap-quick 10.66.0.12
seclab run ldap-rootdse ldap://10.66.0.12:389
```

Named endpoints use their explicit pins instead of implicit DNS lookups. HTTP checks keep the URL host for
HTTP Host and TLS verification, bypass proxies, and stop at the selected response. DNS checks send a
non-recursive question to the scoped resolver. A cache miss or refusal can be a valid result. SMB checks
are limited to anonymous share inventory or one host’s dialect negotiation. Masscan has a configuration
preview. The WordPress check requests only headers for `readme.html` below the selected base path.

`web-dirs`, `web-nikto`, `web-fingerprint` and `nmap-vuln` run as before, now against one in-scope host or web address and after the same
review step. A plain host or IP means its `http://` page; a network is refused. The menu uses local interface and neighbor state for ARP diagnostics and saved reports for route
traces. Mobile cards use client provenance and existing device evidence. Trace cards open saved traces.
Wireless, exploitation-framework, and credential tools offer local diagnostics, provenance, or saved
evidence. ZAP opens a working session copy in Safe mode with unsolicited requests disabled.

`seclab list` and `seclab check` inventory the catalogue. `seclab open TOOL` opens a tool card directly.
Explicit arguments such as `seclab nmap --help` still pass through to that tool. The workbench scope gate
covers `seclab run`; use the engagement’s rules of engagement when invoking a tool directly.

## Findings and the report

```sh
seclab finding "Default credentials on the admin panel" -s high -t 10.66.0.12   # findings/001-….md (opens $EDITOR)
seclab findings                # every finding, worst first
seclab report                  # report.md + report.html + report.pdf in the engagement folder
```
Each finding is one Markdown file with `title`, `severity` (critical/high/medium/low/info), `target` and `status` at the
top and Description / Evidence / Impact / Remediation below. The report has: authorization, window and rules (from
`notes.md`), a summary table by severity, the scope, every finding worst first, the timeline from `log.md` and the list of
saved scan files. The PDF is printed by headless Chrome; `seclab report --md` writes only the Markdown.

## Wireless, CTF, lab network

- `seclab wifi`: every Wi-Fi radio, built-in card or USB adapter, and whether it does monitor mode. Wireless testing wants a
  **USB adapter**: monitor mode on the built-in card (Realtek rtw89) disconnects your Wi-Fi. `seclab wifi layout` (or the
  **Wireless** layout in Super + Space) opens the adapter report and two terminals on an empty workspace.
- `seclab ctf NAME`: `~/CTF/NAME/` with a challenge table in `notes.md`, `files/`, `exploits/`, `loot/`, then VS Code, two
  terminals and a browser on an empty workspace (`--no-open` to only make the folder).
- `seclab lab up`: an **isolated** libvirt network `seclab-lab` (10.66.0.0/24, DHCP .100–.200, no forwarding: VMs reach each
  other and this laptop, never the LAN or the Internet). Pick it in virt-manager for vulnerable target VMs and add
  `10.66.0.0/24` to the engagement scope. It doesn't start at boot. `seclab lab` shows it and the VMs' addresses;
  `seclab lab down` stops it, `seclab lab remove` deletes it. With the firewall on, the VMs can reach only the laptop ports you opened for every network (e.g. the phone link's 1714–1764).

## Install and rebuild

```sh
bash scripts/install-security.sh           # menu, Super+H, and Super+Space layouts; no sudo
bash scripts/phase6b-security-extras.sh --user re
bash scripts/phase6b-security-extras.sh all # run in your terminal; includes sudo prompts
bash scripts/security-check.sh             # exit status = missing commands (capped at 125)
```

The core bootstrap also installs the workbench after the desktop and AI phases. Extra packages remain an explicit category installation.

Categories: `wireless`, `recon`, `web`, `re`, `forensics`, `cloud`, `frameworks`, `wordlists`, `all`. `--user` skips privileged packages. Existing commands are preserved. APT failures are logged and installation continues; the final catalogue check returns failure for missing commands. `setup.log` records actions. SecLists is an explicit `wordlists`/`all` download and can be large. Optional debugger extensions such as pwndbg are not auto-injected into GDB.

JADX, Cutter and cloud binaries use versioned upstream downloads with SHA-256 pins in `config/security/releases.json`. enum4linux-ng uses pinned upstream source and an isolated Python environment; its direct dependencies are pinned, but transitive dependencies are resolved by uv. These checks detect changed downloads; they are not independent vendor signature verification. Release URLs come from the official [JADX releases](https://github.com/skylot/jadx/releases), [Cutter releases](https://github.com/rizinorg/cutter/releases), and [enum4linux-ng repository](https://github.com/ParrotSec/enum4linux-ng). Update pins deliberately when upgrading.

Metasploit installation expects the Rapid7 repository to be configured already (as it is on this laptop); a fresh machine needs the vendor repository first. Ghidra and ZAP use the existing snap route. Core tools remain the responsibility of `phase6-ai-security-lab.sh`. The extras script does not enable services or modify wireless interfaces.

## Verification for this revision — 2026-12-31

Command options were checked against installed command help, installed manuals, or bundled help. BIND’s
help command could not initialize a socket in the sandbox, so its installed `dig(1)` manual supplied the
flag checks. Cutter’s AppImage could not open its Qt help in the sandbox. Its embedded parser describes
the positional filename. ZAP’s installed help and settings classes document `-silent`, `-session`, and
`view.mode=safe`. WhatWeb’s packaged launcher failed loading a Ruby file, so the card offers saved review
and the fixed HTTP header check. Gitleaks on this laptop uses `detect --no-git --redact`.

Tests cover scope, address pinning, typed endpoints, argument quoting, engagement setup, and evidence links.
A terminal fixture verified the Enter gate with a fake command. A synthetic offline capture exercised
`capinfos`, `tshark`, and `editcap`. GUI startup, real target behavior, device permissions, DB readiness,
GPU backends, and cache compatibility remain unverified. Keep source evidence restricted and use a working
copy for tools that save project or session state.

In Super+Space, **Security tool:** cards open that tool's action list (`seclab open NAME`) and **Security recipe:** cards open the
command for review (`seclab preview ID`).

## Restore desktop changes

Changed-file backups are under `~/.local/state/setup/workbench-backups/<timestamp>/`, with paths relative to your home. Restore only the files listed there, then run `hyprctl reload`. The installer checks for a conflicting Super+H binding before changing anything; it atomically replaces files and preserves unrelated desktop settings. A second identical install makes no file changes. Vendor tools live under `~/.local/share/security/`, with launchers under `~/.local/bin/`.
