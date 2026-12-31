#!/usr/bin/env python3
"""disk: what's filling the disk, and freeing it safely.

  disk                     free space + everything that can be freed, biggest first
  disk clean ID…           free those (e.g. disk clean docker-build npm)    ·   disk clean --all-safe
  disk big                 big files in ~/Downloads (≥ 200 MB) · disk dupes: duplicate files
  disk trash PATH…         move files to the Trash (reversible)
  disk --json              the same as data (the Storage panel and the watcher use it)
  disk hdd                 the external HDD: connected?, what is offloaded, cold folders worth moving
  disk offload PATH…       pack folders into one archive each on the HDD, check it, then remove them here
  disk restore NAME|PATH…  unpack them back to where they were (HDD must be connected)
  disk cache PATH…         keep a build cache (e.g. a cargo target/) on the HDD: delete it here, link it there
  disk cache --undo PATH…  build there again on this disk (the copy on the HDD is left alone)

Only regenerable things are deleted outright (caches, build cache, logs); your own files only ever go to the Trash.
Anything that needs root is shown as the exact command for you to run.
"""
import hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

HOME = Path.home()
BIG = 200 << 20
OK, FAIL, USAGE = 0, 1, 2


def _c(code): return (lambda s: f"\033[{code}m{s}\033[0m") if sys.stdout.isatty() else (lambda s: s)
good, bad, warn, dim, bold = _c("32"), _c("31"), _c("33"), _c("2"), _c("1")


def run(*argv, timeout=60):
    try: return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e: return subprocess.CompletedProcess(argv, 124, "", str(e))


def have(c): return shutil.which(c) is not None


def du(*paths):
    ps = [str(p) for p in paths if Path(p).exists()]
    if not ps: return 0
    return sum(int(l.split()[0]) for l in run("du", "-sb", *ps, timeout=120).stdout.splitlines() if l.split() and l.split()[0].isdigit())


def human(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or u == "TB": return f"{n:.0f} {u}" if u in ("B", "KB", "MB") else f"{n:.1f} {u}"
        n /= 1000


def parse_docker_size(s):
    """'9.271GB' / '350.1MB (4%)' / '0B' → bytes (Docker uses SI units)."""
    m = re.match(r"([\d.]+)\s*([kKMGT]?B)", s or "")
    return int(float(m[1]) * {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[m[2]]) if m else 0


def docker_df():
    if not have("docker"): return {}
    out = {}
    for line in run("docker", "system", "df", "--format", "{{json .}}", timeout=30).stdout.splitlines():
        try: d = json.loads(line); out[d["Type"]] = parse_docker_size(d.get("Reclaimable", ""))
        except (ValueError, KeyError): pass
    return out


def old_logs(root=Path("/var/log/journal"), days=14):
    """Bytes of closed journals (name@….journal) last written before the cut: about what --vacuum-time frees."""
    total = 0
    for f in root.glob("*/*@*.journal"):
        try: st = f.stat(); total += st.st_size if st.st_mtime < time.time() - days * 86400 else 0
        except OSError: pass
    return total


def old_snaps(text=None, root=Path("/var/lib/snapd/snaps")):
    """Bytes of the previous ("disabled") snap versions."""
    if text is None: text = run("snap", "list", "--all", timeout=10).stdout if have("snap") else ""
    total = 0
    for w in map(str.split, text.splitlines()):
        if len(w) >= 6 and "disabled" in w[-1]:
            try: total += (root / f"{w[0]}_{w[2]}.snap").stat().st_size
            except OSError: pass
    return total


def wipe(path):
    """Delete a cache folder's contents (the folder itself stays, so apps don't trip over it)."""
    p = Path(path)
    if not p.is_dir(): return
    for c in p.iterdir():
        shutil.rmtree(c, ignore_errors=True) if c.is_dir() and not c.is_symlink() else c.unlink(missing_ok=True)


def chrome_running(): return run("pgrep", "-x", "chrome", timeout=3).returncode == 0


def clean_chrome():
    if chrome_running(): raise RuntimeError("close Chrome first")
    wipe(HOME / ".cache/google-chrome")


def dangling_images():
    if not have("docker"): return 0
    return sum(parse_docker_size(s) for s in run("docker", "image", "ls", "-f", "dangling=true", "--format", "{{.Size}}", timeout=30).stdout.split())


def items(dock=None, *, measure=True):
    """Everything that can be freed: [{id, title, why, size, how}] (how = None for root-only: then `cmd` to show)."""
    if dock is None:
        dock = docker_df() if measure else {}
    size_of = du if measure else lambda *_: 0
    c = HOME / ".cache"
    L = [
        ("docker-build", "Docker build cache", "Rebuilt when you build an image again (the first build is slower).",
         dock.get("Build Cache", 0), lambda: run("docker", "builder", "prune", "-af", timeout=600)),
        ("docker-leftovers", "Docker leftovers", "Untagged images no container uses. Stopped containers are kept: they can hold data (docker container prune removes them).",
         dangling_images() if dock else 0,
         lambda: run("docker", "image", "prune", "-f", timeout=300)),
        ("npm", "npm download cache", "Packages are downloaded again when a project needs them.", size_of(HOME / ".npm/_cacache"),
         lambda: run("npm", "cache", "clean", "--force", timeout=600) if have("npm") else wipe(HOME / ".npm/_cacache")),
        ("pnpm", "pnpm cache", "Metadata cache; refilled on the next install.", size_of(c / "pnpm"), lambda: wipe(c / "pnpm")),
        ("uv", "uv (Python) cache", "Re-downloaded on the next install.", size_of(c / "uv"),
         lambda: run("uv", "cache", "clean", timeout=600) if have("uv") else wipe(c / "uv")),
        ("pip", "pip cache", "Re-downloaded on the next install.", size_of(c / "pip"), lambda: wipe(c / "pip")),
        ("chrome-cache", "Chrome's disk cache", "Web pages load a little slower at first. Sign-ins, history and tabs are kept "
         "(they're in ~/.config). Close Chrome first.", size_of(c / "google-chrome"),
         clean_chrome),
        ("trivy", "Security scanner database (trivy)", "Downloaded again on the next scan.", size_of(c / "trivy"), lambda: wipe(c / "trivy")),
        ("rpi-imager", "Raspberry Pi Imager downloads", "OS images it cached; downloaded again if you flash the same one.",
         size_of(c / "Raspberry Pi"), lambda: wipe(c / "Raspberry Pi")),
        ("thumbnails", "Picture thumbnails", "Files makes them again as you browse.", size_of(c / "thumbnails"), lambda: wipe(c / "thumbnails")),
        ("user-logs", "Your old logs (older than 2 weeks)", "App logs you're unlikely to need.", 0,
         lambda: run("journalctl", "--user", "--vacuum-time=2weeks", timeout=120)),
        ("trash", "Trash", "Files you already deleted. This empties it for good.", size_of(HOME / ".local/share/Trash"),
         lambda: run("gio", "trash", "--empty", timeout=300)),
    ]
    out = [{"id": i, "title": t, "why": w, "size": s, "how": h} for i, t, w, s, h in L if not measure or s > 0 or i == "user-logs"]
    root = [("apt", "Downloaded system packages", "Already installed; safe to delete.", size_of("/var/cache/apt/archives"), "sudo apt clean"),
            ("snap-old", "Old snap versions", "Snap keeps the previous version of each app.",
             old_snaps(), "snap list --all | awk '/disabled/{print $1, $3}' | while read n r; do sudo snap remove \"$n\" --revision=\"$r\"; done"),
            ("system-logs", "System logs older than 2 weeks", "", old_logs(), "sudo journalctl --vacuum-time=2weeks")]
    out += [{"id": i, "title": t, "why": w, "size": s, "how": None, "cmd": cmd} for i, t, w, s, cmd in root]
    return sorted(out, key=lambda x: (x["how"] is None, -x["size"]))


def free_space(path="/"):
    u = shutil.disk_usage(path); return {"free": u.free, "total": u.total, "used_pct": round(u.used / u.total * 100)}


def big_files(root=None, min_size=BIG):
    root = Path(root or HOME / "Downloads"); out = []
    for p in root.rglob("*") if root.exists() else []:
        try:
            if p.is_file() and not p.is_symlink() and (st := p.stat()).st_size >= min_size: out.append({"path": str(p), "size": st.st_size, "mtime": st.st_mtime})
        except OSError: pass
    return sorted(out, key=lambda x: -x["size"])


def duplicates(roots=None, min_size=1 << 20):
    """Groups of identical files (same size, then same SHA-256), biggest waste first. Hidden folders are skipped."""
    roots = roots or [HOME / d for d in ("Downloads", "Documents", "Pictures", "Desktop", "Videos")]
    by_size = {}
    for r in roots:
        for p in Path(r).rglob("*") if Path(r).exists() else []:
            if any(part.startswith(".") for part in p.relative_to(r).parts): continue
            try:
                if p.is_file() and not p.is_symlink() and (s := p.stat().st_size) >= min_size: by_size.setdefault(s, []).append(p)
            except OSError: pass
    def digest(p, limit=None):
        h = hashlib.sha256()
        try:
            with open(p, "rb") as f:
                if limit: h.update(f.read(limit))
                else:
                    for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
        except OSError: return None
        return h.hexdigest()
    groups = []
    for size, ps in by_size.items():
        if len(ps) < 2: continue
        heads = {}                                   # first 64 KB first: most same-size files differ early, so big ones
        for p in ps: heads.setdefault(digest(p, 1 << 16), []).append(p)          # are rarely read in full
        for head, same in heads.items():
            if head is None or len(same) < 2: continue
            full = {}
            for p in same: full.setdefault(digest(p) if size > (1 << 16) else head, []).append(str(p))
            groups += [{"size": size, "paths": sorted(g, key=lambda x: (len(x), x))} for k, g in full.items() if k and len(g) > 1]
    return sorted(groups, key=lambda g: -g["size"] * (len(g["paths"]) - 1))


def trash(paths):
    bad_ = [p for p in paths if run("gio", "trash", "--", p).returncode]
    return len(paths) - len(bad_), bad_


def clean(ids, its=None):
    """Run the chosen cleanups. Returns [(id, ok, message)]."""
    its = {i["id"]: i for i in (items(measure=False) if its is None else its)}; res = []
    for i in ids:
        it = its.get(i)
        if not it: res.append((i, False, "unknown item")); continue
        if it["how"] is None: res.append((i, False, f"needs your password: ! {it['cmd']}")); continue
        before = shutil.disk_usage("/").free
        try:
            r = it["how"]()
            bad_ = [x for x in (r if isinstance(r, tuple) else (r,)) if isinstance(x, subprocess.CompletedProcess) and x.returncode]
            if bad_: res.append((i, False, (bad_[0].stderr or bad_[0].stdout or "failed").strip().splitlines()[-1][:200])); continue
            res.append((i, True, f"freed {human(max(0, shutil.disk_usage('/').free - before))}"))
        except Exception as e: res.append((i, False, str(e)))
    return res


def report(dock=None):
    its = items(dock)
    return {"disk": free_space(), "items": [{k: v for k, v in i.items() if k != "how"} | {"root": i["how"] is None} for i in its],
            "safe_total": sum(i["size"] for i in its if i["how"] is not None)}


# ---------- External HDD offload ----------
# Archives go to <HDD>/myos-offload/ (tar + zstd keeps Linux permissions and links on NTFS). The list of what is
# offloaded is kept on this laptop too, so `disk hdd` can show it while the HDD is unplugged.
HDD_LABEL = "Common Files"
OFFLOAD_DIR = "myos-offload"
LOCAL_LIST = HOME / ".local/share/myos/offload.json"
COLD_DAYS, COLD_SIZE = 30, 1 << 30
CACHE_DIR = "build-cache"                       # build caches linked from the laptop (`disk cache`)
LAST_BACKUP = HOME / ".local/state/setup/last-backup"
BACKUP_OK = HOME / ".config/restic/password-backed-up"
CACHE_MARKS = ("CACHEDIR.TAG", "CMakeCache.txt")  # cargo target/ and the like · CMake build folders: both rebuild themselves


SOURCE_MARKS = ("CMakeLists.txt", ".git", "Cargo.toml", "package.json", "pyproject.toml", "src")


def is_build_cache(d):
    """A folder that a build made and can make again. An in-source CMake build leaves CMakeCache.txt among your own sources: not a cache."""
    d = Path(d)
    return any((d / m).is_file() for m in CACHE_MARKS) and not any((d / m).exists() for m in SOURCE_MARKS)


def hdd_root():
    """The HDD mount point, or None when it is not connected. `DISK_HDD` overrides (tests, other drives)."""
    p = Path(os.environ.get("DISK_HDD") or f"/run/media/{Path.home().name}/{HDD_LABEL}")
    return p if p.is_dir() and (os.environ.get("DISK_HDD") or os.path.ismount(p)) else None


def offloaded():
    try: return json.loads(LOCAL_LIST.read_text())
    except (OSError, ValueError): return []


def _save(entries):
    LOCAL_LIST.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_LIST.write_text(json.dumps(entries, indent=1))
    if (h := hdd_root()): (h / OFFLOAD_DIR / "manifest.json").write_text(json.dumps(entries, indent=1))


def _tar_cmd():
    return ["tar", "--zstd"] if have("zstd") else ["tar"]


def offload(path):
    """Archive one folder or file to the HDD, verify the archive, then remove the original. Returns a message."""
    src = Path(path).expanduser().absolute()
    h = hdd_root()
    if h is None: raise RuntimeError(f"HDD '{HDD_LABEL}' is not connected")
    if src.is_symlink() or not src.exists(): raise RuntimeError(f"{src}: not found")
    if HOME not in src.parents: raise RuntimeError(f"{src}: only folders inside {HOME} can be offloaded")
    size = du(src)
    if shutil.disk_usage(h).free < size + (1 << 30): raise RuntimeError("not enough space on the HDD")
    dest = h / OFFLOAD_DIR; dest.mkdir(exist_ok=True)
    name = f"{src.name}-{time.strftime('%Y%m%d-%H%M%S')}.tar" + (".zst" if have("zstd") else "")
    archive = dest / name
    made = run(*_tar_cmd(), "-cf", str(archive), "-C", str(src.parent), src.name, timeout=24 * 3600)
    if made.returncode: archive.unlink(missing_ok=True); raise RuntimeError(f"tar failed: {made.stderr.strip()[-200:]}")
    # Check: the archive reads back completely and holds as many entries as the folder.
    listed = run(*_tar_cmd(), "-tf", str(archive), timeout=24 * 3600)
    local = run("find", str(src), timeout=3600)
    if listed.returncode or len(listed.stdout.splitlines()) != len(local.stdout.splitlines()):
        archive.unlink(missing_ok=True); raise RuntimeError("archive check failed; nothing was removed")
    _save(offloaded() + [{"path": str(src), "archive": name, "size": size, "date": time.strftime("%Y-%m-%d")}])   # listed before anything goes
    shutil.rmtree(src) if src.is_dir() else src.unlink()
    return f"moved {human(size)} to the HDD ({name})"


def restore(key):
    """Unpack one offloaded item (by archive name, folder name or path) back to its place."""
    h = hdd_root()
    if h is None: raise RuntimeError(f"HDD '{HDD_LABEL}' is not connected")
    entries = offloaded()
    match = [e for e in entries if key in (e["archive"], e["path"], Path(e["path"]).name)]
    if len(match) != 1: raise RuntimeError(f"{key}: {'not offloaded' if not match else 'more than one match; use the archive name'}")
    e = match[0]; dst = Path(e["path"])
    if dst.exists(): raise RuntimeError(f"{dst} exists; move it away first")
    dst.parent.mkdir(parents=True, exist_ok=True)
    out = run(*_tar_cmd(), "-xf", str(h / OFFLOAD_DIR / e["archive"]), "-C", str(dst.parent), timeout=24 * 3600)
    if out.returncode: raise RuntimeError(f"tar failed: {out.stderr.strip()[-200:]}")
    (h / OFFLOAD_DIR / e["archive"]).unlink(missing_ok=True)
    _save([x for x in entries if x is not e])
    return f"restored {dst}"


def cache_to_hdd(path):
    """Keep a build cache on the HDD: delete it here (only a folder with a CACHE_MARKS file, as cargo's target/ has) and put
    a link to <HDD>/build-cache/ in its place. With the HDD unplugged the link is dangling, so builds stop instead of
    filling this disk again."""
    src = Path(path).expanduser().absolute()
    h = hdd_root()
    if h is None: raise RuntimeError(f"HDD '{HDD_LABEL}' is not connected")
    if src.is_symlink(): raise RuntimeError(f"already linked to {src.readlink()}")
    if HOME not in src.parents: raise RuntimeError(f"only folders inside {HOME}")
    if src.exists() and not is_build_cache(src):
        raise RuntimeError("not a build cache (no CACHEDIR.TAG or CMakeCache.txt inside, or your sources are in it too); use `disk offload` for your own folders")
    dest = h / CACHE_DIR / str(src.relative_to(HOME)).replace("/", "__")
    dest.mkdir(parents=True, exist_ok=True)
    freed = du(src)
    if src.exists(): shutil.rmtree(src)
    src.symlink_to(dest)
    _git_ignore_link(src)
    return f"freed {human(freed)}; builds now go to {dest}"


def _git_ignore_link(p):
    """A `target/` line in .gitignore doesn't match a link, so list it in the repo's own exclude file (never committed)."""
    top = run("git", "-C", str(p.parent), "rev-parse", "--show-toplevel", timeout=10).stdout.strip()
    common = run("git", "-C", str(p.parent), "rev-parse", "--path-format=absolute", "--git-common-dir", timeout=10).stdout.strip()
    if not top or not common: return
    ex = Path(common) / "info/exclude"; line = "/" + str(p.relative_to(top))
    if line not in (ex.read_text().splitlines() if ex.exists() else []):
        ex.parent.mkdir(exist_ok=True)
        with ex.open("a") as f: f.write(line + "\n")


def cache_local(path):
    """Undo `disk cache`: build on this disk again. The HDD copy stays (delete it from the HDD if you want)."""
    src = Path(path).expanduser().absolute()
    if not src.is_symlink() or f"/{CACHE_DIR}/" not in str(src.readlink()): raise RuntimeError("not linked to the HDD")
    src.unlink(); src.mkdir()
    return "builds go to this disk again (rebuilt from scratch)"


def build_caches(roots=None):
    """(on this disk, linked to the HDD): build caches under the project folders."""
    roots = [str(r) for r in (roots or [HOME / "work", HOME / "Projects"]) if Path(r).is_dir()]
    if not roots: return [], []
    skip = ["-maxdepth", "10", "(", "-name", "node_modules", "-o", "-name", ".git", ")", "-prune", "-o"]
    marks = run("find", *roots, *skip, "(", "-name", CACHE_MARKS[0], "-o", "-name", CACHE_MARKS[1], ")", "-print", timeout=300).stdout
    dirs = sorted({str(Path(m).parent) for m in marks.splitlines() if is_build_cache(Path(m).parent)})
    dirs = [d for d in dirs if not any(d.startswith(o + "/") for o in dirs)]        # a cache inside a cache: count the outer one
    local = sorted(({"path": d, "size": du(d)} for d in dirs), key=lambda x: -x["size"])
    links = run("find", *roots, *skip, "-type", "l", "-lname", f"*/{CACHE_DIR}/*", "-print", timeout=300).stdout.splitlines()
    return local, [{"path": l, "to": str(Path(l).readlink()), "ok": Path(l).exists()} for l in sorted(links)]


def backup_state():
    """Days since the last backup (None = never), and whether the automatic backup is allowed to run."""
    days = (time.time() - LAST_BACKUP.stat().st_mtime) / 86400 if LAST_BACKUP.exists() else None
    return {"days": days, "enabled": BACKUP_OK.exists()}


def cold_folders(roots=None, days=COLD_DAYS, min_size=COLD_SIZE):
    """Project folders not changed for `days` (newest file time) and at least `min_size`: worth offloading."""
    roots = roots or [HOME / "Projects", *sorted(p for p in (HOME / "work").glob("*") if p.is_dir() and not p.is_symlink())]
    limit, out = time.time() - days * 86400, []
    for r in roots:
        for p in sorted(Path(r).iterdir()) if Path(r).is_dir() else []:
            if not p.is_dir() or p.is_symlink(): continue
            newest = run("find", str(p), "-type", "f", "-newermt", f"@{int(limit)}", "-print", "-quit", timeout=300).stdout.strip()
            if newest: continue
            if (s := du(p)) >= min_size: out.append({"path": str(p), "size": s})
    return sorted(out, key=lambda x: -x["size"])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["-h"], ["--help"], ["help"]): print(__doc__.strip()); return OK
    if argv[:1] == ["clean"]:
        if "--all-safe" in argv:
            its = items()
            ids = [i["id"] for i in its if i["how"] is not None and i["id"] not in ("trash", "chrome-cache")]
        else:
            its = None
            ids = [a for a in argv[1:] if not a.startswith("--")]
        if not ids: print("Usage: disk clean ID… (see `disk`)"); return USAGE
        res = clean(ids, its)
        if "--json" in argv: print(json.dumps(res)); return OK
        for i, ok, msg in res: print((good("✓ ") if ok else bad("✗ ")) + f"{i}: {msg}")
        return OK if all(ok for _, ok, _ in res) else FAIL
    if argv[:1] == ["big"]:
        fs = big_files()
        if "--json" in argv: print(json.dumps(fs)); return OK
        for f in fs: print(f"{human(f['size']):>9}  {time.strftime('%d %b %Y', time.localtime(f['mtime']))}  {f['path']}")
        return OK
    if argv[:1] == ["dupes"]:
        gs = duplicates()
        if "--json" in argv: print(json.dumps(gs)); return OK
        for g in gs[:30]: print(bold(f"{human(g['size'])} × {len(g['paths'])}") + "".join(f"\n  {p}" for p in g["paths"]))
        return OK
    if argv[:1] == ["trash"]:
        n, failed = trash(argv[1:]); print(good(f"✓ {n} moved to the Trash") + (bad(f"  ✗ {', '.join(failed)}") if failed else ""))
        return OK if not failed else FAIL
    if argv[:1] in (["offload"], ["restore"], ["cache"]):
        undo = "--undo" in argv; paths = [a for a in argv[1:] if a != "--undo"]
        if not paths: print(f"Usage: disk {argv[0]} {'[--undo] ' if argv[0] == 'cache' else ''}PATH…"); return USAGE
        fn = {"offload": offload, "restore": restore, "cache": cache_local if undo else cache_to_hdd}[argv[0]]
        ok = True
        for a in paths:
            try: print(good("✓ ") + f"{a}: " + fn(a))
            except Exception as e: print(bad("✗ ") + f"{a}: {e}"); ok = False
        return OK if ok else FAIL
    if argv[:1] == ["hdd"]:
        h = hdd_root(); es = offloaded(); cold = cold_folders(); local, linked = build_caches(); b = backup_state()
        if "--json" in argv:
            print(json.dumps({"connected": bool(h), "free": shutil.disk_usage(h).free if h else None, "offloaded": es, "cold": cold,
                              "caches": local, "linked": linked, "backup": b})); return OK
        print(bold("HDD: ") + (good(f"connected, {human(shutil.disk_usage(h).free)} free") if h else warn(f"'{HDD_LABEL}' not connected")))
        if not b["enabled"]:
            print(bold("Backup: ") + warn("off") + dim(" (save ~/.config/restic/password somewhere safe, then: touch " + str(BACKUP_OK) + ")"))
        else:
            print(bold("Backup: ") + ("never ran" if b["days"] is None else f"last {b['days']:.0f} days ago" if b["days"] >= 1 else good("today"))
                  + dim("  (automatic, daily while the HDD is plugged in · now: ~/Scripts/backup.sh)"))
        if linked:
            print(bold("\nBuild caches on the HDD:"))
            for l in linked: print(f"  {l['path']}" + ("" if l["ok"] else warn("  (HDD unplugged: builds here stop)")))
        if (big := [c for c in local if c["size"] >= COLD_SIZE]):
            print(bold("\nBuild caches on this disk (move to the HDD):"))
            for c in big: print(f"  {human(c['size']):>9}  {c['path']}  {dim('disk cache ' + c['path'])}")
        print(bold(f"\nOn the HDD ({human(sum(e['size'] for e in es))}):") if es else dim("\nNothing offloaded yet."))
        for e in es: print(f"  {human(e['size']):>9}  {e['date']}  {e['path']}  {dim('disk restore ' + e['archive'])}")
        if cold:
            print(bold(f"\nNot changed for {COLD_DAYS} days (worth offloading):"))
            for c in cold: print(f"  {human(c['size']):>9}  {c['path']}  {dim('disk offload ' + c['path'])}")
        return OK
    r = report()
    if "--json" in argv: print(json.dumps(r)); return OK
    d = r["disk"]
    print(bold(f"{human(d['free'])} free") + dim(f" of {human(d['total'])} ({d['used_pct']} % used)"))
    print(f"Can be freed safely: {bold(human(r['safe_total']))}\n")
    for i in r["items"]:
        size = human(i["size"]) if i["size"] else "—"
        print(f"  {size:>9}  {i['title']:<38} {dim(i['id'] if not i['root'] else '! ' + i['cmd'][:60])}")
    print(dim("\nFree some: disk clean docker-build npm …   ·   everything safe: disk clean --all-safe"))
    return OK


def be_gentle():
    """Lowest CPU and disk priority (children inherit it): measuring or deleting gigabytes must not make the desktop stutter."""
    os.nice(19)
    if have("ionice"): run("ionice", "-c", "3", "-p", str(os.getpid()), timeout=5)


if __name__ == "__main__":
    be_gentle()
    sys.exit(main())
