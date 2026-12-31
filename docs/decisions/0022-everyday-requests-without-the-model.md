# 0022 · Everyday requests don't go through the model

2026-12-30 · Claude · accepted

**Problem.** The assistant failed at alarms, music and opening apps. A 9B model had to pick a tool, fill its arguments and
explain the result inside a 12k context that untrimmed tool output could overflow; empty answers followed.

**Decision.** `everyday.route()` (plain code) handles alarms, apps and music first, for chat, voice and the launcher.
Everything else goes to the model, with trimmed tool results and one retry when it says nothing.
Alarms are systemd user timers (`Persistent=true`), checked as active before saying "Set".
Web search (SearXNG) runs on rootless Podman: the docker group equals root and you are kept out of it.
yt-dlp comes from `uvx` because Ubuntu's version gets blocked by YouTube.

**Limits.** English phrasing only. Alarms can't wake a sleeping laptop.
