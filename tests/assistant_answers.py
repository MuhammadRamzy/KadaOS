#!/usr/bin/env python3
"""Does the assistant finish? Asks the real local model questions that once ended in silence or a pile of commands. Read-only tools really run;
anything needing approval is declined.  python3 tests/assistant_answers.py [path/to/chat.py [words in the question]]   (needs Ollama; a minute or two)"""
import importlib.util, re, sys, time
from pathlib import Path
src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "config/ai/chat.py"
s = importlib.util.spec_from_file_location("chat", src); chat = importlib.util.module_from_spec(s); s.loader.exec_module(chat)
chat.log_action = lambda *a, **k: None
ASK = ["can clean the disk by removing unecessary stuff", "can you give details of the ornith model which is set up locally", "oi can you check whether my os is up to date",
       "what are the mac addresses of this laptop", "is claude code installed on this system, and which version?", "what display do I have and what resolution is it running at?",
       "what are the 5 biggest folders in my Downloads?", "why is my fan noisy right now?"]
if len(sys.argv) > 2: ASK = [q for q in ASK if sys.argv[2] in q]
silent = steps = bad = 0; t0 = time.time()
for q in ASK:
    t = time.time(); text, st = "", []
    try:
        for kind, v in chat.agent_stream([{"role": "user", "content": q}], confirm=lambda *a: False, runner=lambda c: None):
            if kind == "token": text += v
            elif kind == "step": st.append(v)
    except Exception as e: text = f"ERROR {e}"
    f = sum(x["status"] != "done" for x in st); steps += len(st); bad += f; mute = not text.strip() or bool(re.search(r"^ERROR|declined|(?:couldn.t|wasn.t able|can.t|don.t have) ", text[:220])); silent += mute
    print(f"{'NO ANSWER' if mute else 'ok    '} {time.time() - t:5.1f}s {len(st)} steps ({f} wasted)  {q}\n        {' | '.join((x['args'].get('command') or x['label'])[:150] + ('' if x['status'] == 'done' else '  !!') for x in st)}\n        -> {' '.join(text.split())[:260]}", flush=True)
print(f"{len(ASK) - silent}/{len(ASK)} answered · {steps} steps, {bad} wasted · {time.time() - t0:.0f}s")
sys.exit(bool(silent))
