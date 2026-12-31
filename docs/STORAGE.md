# Disk space (`disk` and the Storage panel)

Open **Storage** in the control center (`myos-panel storage`), or run `disk` in a terminal.

- **Free up N GB**: one click frees caches and build leftovers that come back by themselves when needed (Docker build
  cache, npm / pnpm / uv / pip caches, the security scanner database, Raspberry Pi Imager downloads, thumbnails, old
  logs). It never empties the Trash and never touches Chrome's cache while Chrome is open (those have their own buttons).
- **Each item** has its own **Free** button and says what happens if you free it.
- **Needs your password**: apt's package cache, old snap versions, system logs. The panel copies the exact command.
- **Your files**: big files in Downloads and duplicate files (same content, compared by hash) only ever go to the
  **Trash**, so you can restore them from Files → Trash.

When the disk gets low, the watcher's warning says how much can be freed and has a **Review** button that opens this page.

```sh
disk                          # free space + what can be freed
disk clean docker-build npm   # free those   ·   disk clean --all-safe
disk big · disk dupes         # big files in Downloads · duplicates
disk trash FILE…              # to the Trash
```

## Tidy Downloads (`tidy`, off until you turn it on)
`tidy` shows what it would do: images → Downloads/Images, PDFs and office files → Documents, archives, installers, video,
audio and code into their own folders. Only files older than a day; unfinished downloads, hidden files and folders are left
alone; a name clash becomes "name (2)". `tidy --apply` does it now; `tidy on` once a day (a notification says what moved),
`tidy off` stops, `tidy undo` puts the last batch back. The Storage panel has all of this as buttons. Rules: `~/.config/myos/tidy.json` (`tidy rules`); old installers can go to the Trash after N days
(`trash_installers_after_days`, 0 = never).

## External HDD (`disk hdd`, `disk offload`, `disk restore`)
Move folders you do not use now to the external HDD ("Common Files") and bring them back later.

- `disk hdd` shows if the HDD is connected, what is on it, and project folders not changed for 30 days (≥ 1 GB).
- `disk offload PATH…` packs each folder into one archive in `myos-offload/` on the HDD (tar + zstd keeps permissions
  and links on NTFS). It reads the archive back and compares the entry count. Only then does it remove the folder here.
- `disk restore NAME` unpacks it back to the same place and removes the archive. The HDD must be connected.
- The list of offloaded folders is also kept on the laptop (`~/.local/share/myos/offload.json`), so `disk hdd` works
  with the HDD unplugged. A copy is on the HDD (`myos-offload/manifest.json`).
- `disk hdd` also shows whether the backup is on, build caches already on the HDD, and big build caches still on this
  disk. It looks under `~/work` and `~/Projects`.

### Build caches on the HDD (`disk cache`)
`disk cache PATH` deletes a build cache here and links the folder to `<HDD>/build-cache/`, so later builds write to the HDD.
It only accepts folders that rebuild themselves: a `CACHEDIR.TAG` inside (cargo `target/`) or a `CMakeCache.txt`
(CMake build folders). Your own folders are refused; use `disk offload` for those. The link is added to the repo's
`.git/info/exclude`, so `git status` stays clean. With the HDD unplugged, builds in that folder stop with
`failed to create directory`; plug the HDD in (udiskie mounts it) and build again. `disk cache --undo PATH` builds on
this disk again; the copy on the HDD stays until you delete it. Builds on the HDD are slower (USB, spinning disk, NTFS).

### Ejecting and repairing the HDD (`drive`)
Always eject before unplugging: Super+Space → "Eject the external drive", `drive eject`, or the button on the "Backup finished"
notification. Unplugged while mounted, NTFS stays marked dirty and Linux won't open it. A notification then offers **Repair**
(`drive repair`, asks for your password). It clears the mark; for a full check run `chkdsk X: /f` once in Windows.

### Backup (restic, encrypted, automatic)
`~/Scripts/backup.sh` backs up Projects, `~/work`, Documents, this repo, `.ssh` and a few configs to
`<HDD>/myos-backup/restic`. Build caches are skipped. It checks that the mounted drive is the expected one
(`~/.config/setup/hdd-uuid`). The `myos-backup.timer` runs it once a day whenever the HDD is plugged in. It stays off
until you save `~/.config/restic/password` outside this laptop and then `touch ~/.config/restic/password-backed-up`:
without that password the backup cannot be read. Restore drill: `~/Scripts/verify-backups.sh`. Status: `disk hdd`.
