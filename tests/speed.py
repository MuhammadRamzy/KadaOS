#!/usr/bin/env python3
"""How fast is everything? Times each read-only command behind the bar, the panels, Super+Space and the assistant against a budget, prices what
runs all day, and measures the memory of the resident programs. Changes nothing, opens nothing.   python3 tests/speed.py   (~20 s)"""
import glob, json, os, re, resource, subprocess, sys, time
from pathlib import Path
H = Path.home(); B, S, L, M = H / ".local/bin", H / ".config/hypr/scripts", H / ".local/share/local-ai", H / ".local/share/myos"
bad = 0


def report(ok, text):
    global bad; bad += not ok; print(f"  {'PASS' if ok else 'FAIL'} {text}")


def cost(cmd, n=3):
    """(best wall ms, best CPU ms)"""
    wall, cpu = [], []
    for _ in range(n):
        a = resource.getrusage(resource.RUSAGE_CHILDREN); t = time.time()
        try: subprocess.run(cmd, shell=isinstance(cmd, str), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=20)
        except subprocess.TimeoutExpired: pass
        wall.append((time.time() - t) * 1000); b = resource.getrusage(resource.RUSAGE_CHILDREN); cpu.append((b.ru_utime + b.ru_stime - a.ru_utime - a.ru_stime) * 1000)
        if wall[-1] > 3000: break
    return min(wall), min(cpu)


# what a click waits for: (name, command, budget in ms)
CLICK = [("Projects", [B / "projects", "--json"], 1500), ("Services", [B / "services", "--json"], 800), ("Storage", [B / "disk", "--json"], 4000),
         ("Security checkup", [B / "security-check", "--json"], 4000), ("Alarms", [B / "alarm", "ls", "--json"], 300), ("Battery", [B / "battery-health"], 400),
         ("Work profile", [B / "profile", "--json"], 300), ("Agent tasks", [B / "tasks", "ls", "--json"], 400), ("Jobs", [B / "job", "ls"], 400),
         ("Network trust", [B / "trust", "--json"], 500), ("Tidy preview", [B / "tidy"], 400), ("Fans", [S / "fans.sh", "status"], 100), ("Remote devices list", [B / "board", "json", "devices"], 800),
         ("Security lab list", [B / "seclab", "list"], 400), ("Clipboard history", ["cliphist", "list"], 200), ("Window list", ["hyprctl", "clients", "-j"], 50),
         ("New terminal shell", ["zsh", "-ic", "exit"], 400), ("Assistant loads", ["python3", "-c", f"import sys; sys.path.insert(0, '{L}'); import chat"], 600)]


def main():
    print("Clicks (best of 3)")
    for name, cmd, budget in CLICK:
        if not (isinstance(cmd[0], str) or cmd[0].exists()): continue
        w, _ = cost([str(c) for c in cmd]); report(w <= budget, f"{name:22} {w:6.0f} ms  (budget {budget})")
    print("Runs all day (the top bar)")
    cfg = re.sub(r"^\s*//.*$", "", (H / ".config/waybar/config.jsonc").read_text(), flags=re.M); cfg = json.loads(re.sub(r",(\s*[}\]])", r"\1", cfg)); total = 0
    for key, v in (cfg if isinstance(cfg, dict) else cfg[0]).items():
        if isinstance(v, dict) and v.get("exec") and v.get("interval"):
            _, c = cost(v["exec"], 2); share = c / v["interval"] / 10; total += share
            if share > 0.2: print(f"       {key} {share:.2f} % of a core (every {v['interval']} s, {c:.0f} ms)")
    report(total <= 2, f"all bar checks together: {total:.1f} % of one core (budget 2)")
    print("Leftovers and memory")
    seen = {}; orphans = []; ours = {}
    for d in glob.glob("/proc/[0-9]*"):
        try:
            c = open(d + "/cmdline").read().replace("\0", " ").strip(); st = open(d + "/stat").read().rsplit(")", 1)[1].split()
            if re.search(r"record\.sh bar|bar-clock\.sh|bar-status\.py attention", c) and not c.startswith("sh -c") and st[1] == "1": orphans.append(c)
            m = re.search(r"(?:share/(?:myos|local-ai)/([\w-]+\.py))", c)
            if m: r = open(d + "/smaps_rollup").read(); ours[m[1]] = ours.get(m[1], 0) + sum(int(x) for x in re.findall(r"\n(?:Pss|SwapPss): +(\d+)", r)) / 1024
        except (OSError, IndexError): pass
    report(not orphans, f"no leftover bar loops{': ' + ', '.join(orphans) if orphans else ''}")
    for k, v in sorted(ours.items(), key=lambda x: -x[1]): print(f"       {k:24} {v:5.0f} MB (with swap)")
    report(sum(ours.values()) <= 500, f"all our resident programs: {sum(ours.values()):.0f} MB (budget 500)")
    print(f"{'All within budget.' if not bad else f'{bad} over budget.'}"); return bool(bad)


if __name__ == "__main__": sys.exit(main())
