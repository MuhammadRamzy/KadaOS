#!/usr/bin/env python3
"""Login screen with one person on the machine: open straight on the password box (GNOME has no setting for it).

  greeter-patch.py OUTDIR

Takes GNOME Shell's own gdm/loginDialog.js out of the installed shell, adds three lines after the user list loads, and
writes it to OUTDIR. Only the greeter reads it (G_RESOURCE_OVERLAYS on org.gnome.Shell@gdm, set by phase17). Runs as
root from phase17 and after every apt run, so an upgraded GNOME gets a fresh copy. If the code it hooks has changed,
the copy is removed and GDM uses its stock list again: never a broken login. Cancel still goes back to the list.
"""
import glob, os, subprocess, sys

RESOURCE = "/org/gnome/shell/gdm/loginDialog.js"
ANCHOR = "            this._userList.addUser(users[i]);\n\n        this._updateDisableUserList();\n"
ADDED = """
        // KadaOS (config/brand/greeter-patch.py): one person -> straight to their password, once
        if (this._userList.numItems() === 1 && this._userSelectionBox.visible && !this._disableUserList)
            this._onUserListActivated(this._userList._items.values().next().value);
"""


def patch(src):
    return src.replace(ANCHOR, ANCHOR + ADDED) if src.count(ANCHOR) == 1 else None


def stock_source():
    for lib in sorted(glob.glob("/usr/lib/gnome-shell/libshell-*.so"), reverse=True):
        r = subprocess.run(["gresource", "extract", lib, RESOURCE], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout: return r.stdout
    return ""


def main(argv):
    if len(argv) != 2: print(__doc__.strip()); return 2
    target = os.path.join(argv[1], "loginDialog.js")
    new = patch(stock_source())
    if new is None:
        if os.path.exists(target): os.remove(target)
        print("greeter-patch: GNOME's login code changed; stock login list kept", file=sys.stderr); return 1
    os.makedirs(argv[1], exist_ok=True)
    with open(target + ".new", "w") as f: f.write(new)
    os.chmod(target + ".new", 0o644)
    os.replace(target + ".new", target)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
