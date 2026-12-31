"""Add a notification-only permission hook to the existing Codex and Claude configs."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def install(path):
    config = json.loads(path.read_text()) if path.exists() else {}
    groups = config.setdefault("hooks", {}).setdefault("PermissionRequest", [])
    command = '"$HOME/.local/bin/border-signal" attention >/dev/null 2>&1 || true'
    group = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
    if group in groups:
        return
    groups.append(group)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        json.dump(config, temporary, indent=2)
        temporary.write("\n")
    Path(temporary.name).replace(path)


if __name__ == "__main__":
    for relative in (".codex/hooks.json", ".claude/settings.json"):
        install(Path.home() / relative)
