# 0024 · The assistant looks freely and asks before it changes anything

Date: 2026-12-31 · Status: accepted · Extends [0006](0006-ai-diagnostic-boundaries.md)

**Context.** `run` accepted one plain command and refused every pipe or `2>/dev/null`. The local model writes those almost every time, so looking
at something became an approval request. After a few of them it gave up: many commands, no answer.

**Decision.** `fai.readonly_plan` splits a command line itself and checks every part against lists of read-only programs and options
(`DIAGNOSTICS`, `LOOK`, `FIND`, and `FILTERS` after a pipe). Python starts the parts directly; no shell sees the text, so there is no quoting to get
around. Redirects, variables, `$(...)` and secret places are refused. In the chat, safe parts run and refused parts are reported; for other agents
(MCP) one refused part refuses the whole line. Everything else still needs the user's approval. Files are read and written with their own tools:
only in the home folder, never where passwords or keys may live; writing asks first and keeps the old version. After two refusals by the user or
three failed steps in a row, the assistant must answer with what it knows.

**Consequences.** Adding a program to a list is a security decision: it must not write, start other programs, or print secrets with any allowed
option. `tests/test_ai.py` holds the must-refuse cases. `tests/assistant_answers.py` and `tests/assistant_eval.py` measure whether it finishes and
picks the right tool; they need the real model, so they are not part of the offline tests.
