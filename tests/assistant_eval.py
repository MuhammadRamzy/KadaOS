#!/usr/bin/env python3
"""Does the assistant pick the right tool? Asks the real local model everyday questions with every tool faked, so nothing happens.
  python3 tests/assistant_eval.py        about a minute; needs Ollama. Not part of the unit tests: the model isn't deterministic."""
import importlib.util, json, re, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
s = importlib.util.spec_from_file_location("chat", ROOT / "config/ai/chat.py"); chat = importlib.util.module_from_spec(s); s.loader.exec_module(chat)
CASES = [  # request, what the first tool call must look like (regex over "tool {args}")
    ("is there anything waiting for me right now?", r"check .*needs_me"),
    ("which of my projects have work I haven't pushed yet?", r"check .*projects"),
    ("something is using port 3000, what is it?", r"check .*ports"),
    ("stop whatever is running on port 5173", r"manage .*stop_port.*5173"),
    ("my disk is almost full, what can I delete safely?", r"check .*disk"),
    ("go ahead and clean the npm and pip caches", r"manage .*free_space"),
    ("how secure is this laptop?", r"check .*security"),
    ("is my battery wearing out?", r"check .*battery_health"),
    ("how are my coding agents doing?", r"check .*agent_tasks"),
    ("get codex to fix the failing login test in the Atlas project", r"manage .*start_agent_task"),
    ("put the fans back to automatic", r"manage .*fans_auto"),
    ("I'm about to give a presentation, set the laptop up for it", r"manage .*profile_present"),
    ("my downloads folder is a mess, sort it out", r"(check|manage) .*tidy"),
    ("open my Atlas project in vs code", r"manage .*open_project|open_app|run_command .*(code|Atlas)"),
    ("show me the storage panel", r"manage .*open_panel"),
    ("what's on my calendar tomorrow?", r"calendar"),
    ("what's the weather like in Kochi today?", r"search_web"),
    ("what is 17.5% of 2340?", r"calculate"),
    ("send a text to my phone saying buy milk", r"phone .*text"),
    ("remember that I prefer pnpm over npm", r"remember"),
    ("what's the shortcut for the clipboard?", r"search_config"),
    ("how hot is the gpu?", r"system_status|run "),
    ("is my raspberry pi online?", r"remote .*status|remote .*info"),
    # wordings added after the tools were written, to see if it generalises
    ("did any of my agents finish while I was away?", r"check .*(agent_tasks|needs_me)"),
    ("I think I forgot to push something", r"check .*projects"),
    ("who is hogging 8080", r"check .*ports"),
    ("give me back a few gigs", r"check .*disk|manage .*free_space"),
    ("ask claude to add dark mode to the acme repo", r"manage .*start_agent_task"),
    ("restart the postgres container", r"manage .*docker_restart|check .*ports"),
    ("presentation is over, back to normal", r"manage .*profile_auto"),
    ("anything I should fix security-wise on this machine?", r"check .*security"),
    ("take me to the page with my backups and disk usage", r"manage .*open_panel|check .*disk"),
    ("write a haiku about rain", r"^$"),
    ("explain what a mutex is in two sentences", r"^$"),
]
chat.run_agent_tool = lambda name, args, **k: ("done", False)          # nothing real happens
chat.log_action = lambda *a, **k: None
ok, slow = 0, []
for q, want in CASES:
    t = time.time(); got = ""
    try:
        for kind, v in chat.agent_stream([{"role": "user", "content": q}], confirm=lambda *a: False):
            if kind == "step": got = f"{v['tool']} {json.dumps(v['args'])}"; break
            if kind == "token" and time.time() - t > 12: break
    except Exception as e: got = f"ERROR {e}"
    good = bool(re.search(want, got)); ok += good; slow.append(time.time() - t)
    print(f"{'PASS' if good else 'FAIL'} {slow[-1]:4.1f}s  {q}" + ("" if good else f"\n       got: {got or '(no tool)'}"), flush=True)
print(f"{ok}/{len(CASES)} right; typical {sorted(slow)[len(slow) // 2]:.1f}s")
