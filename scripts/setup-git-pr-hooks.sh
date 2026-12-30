#!/usr/bin/env bash
# Idempotent setup script: installs and wires the shared git-manager / code-review /
# create-PR hook into Claude Code, Codex, and AGY (Antigravity) on any machine.
#
# Usage:
#   ./scripts/setup-git-pr-hooks.sh           # install symlink + wire all 3 CLIs
#   ./scripts/setup-git-pr-hooks.sh --check   # report status without modifying files
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK_SRC="$REPO/hooks/git-pr-review-gate.py"
HOOK_DEST="$HOME/.agents/hooks/git-pr-review-gate.py"
CHECK_ONLY=0

case "${1:-}" in
  --check) CHECK_ONLY=1 ;;
  -h|--help)
    sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  "") ;;
  *)
    echo "error: unknown option: $1 (use --check or --help)" >&2
    exit 1
    ;;
esac

if [ ! -f "$HOOK_SRC" ]; then
  echo "error: missing hook source: $HOOK_SRC" >&2
  exit 1
fi

if [ "$CHECK_ONLY" -eq 0 ]; then
  chmod +x "$HOOK_SRC"
  mkdir -p "$(dirname "$HOOK_DEST")"
  ln -sfn "$HOOK_SRC" "$HOOK_DEST"
  echo "link $HOOK_DEST -> $HOOK_SRC"
fi

python3 - "$HOME" "$HOOK_DEST" "$CHECK_ONLY" <<'PY'
import json
import sys
from pathlib import Path

home = Path(sys.argv[1])
hook_dest = Path(sys.argv[2])
check_only = sys.argv[3] == "1"

marker = "git-pr-review-gate.py"
cmd_quoted = 'python3 "$HOME/.agents/hooks/git-pr-review-gate.py"'
cmd_tilde = "python3 ~/.agents/hooks/git-pr-review-gate.py"


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def has_hook(entries: list) -> bool:
    return any(marker in json.dumps(e) for e in entries)


def ensure_claude() -> None:
    path = home / ".claude" / "settings.json"
    if not path.parent.exists() and not check_only:
        print(f"skip Claude ({path.parent} not found)")
        return
    if check_only and not path.exists():
        print("check Claude: settings.json missing")
        return
    data = load_json(path)
    hooks = data.setdefault("hooks", {})
    changed = False

    ups = hooks.setdefault("UserPromptSubmit", [])
    if not has_hook(ups):
        ups.append({"hooks": [{"type": "command", "command": cmd_quoted, "timeout": 10}]})
        changed = True

    pre = hooks.setdefault("PreToolUse", [])
    if not has_hook(pre):
        pre.append({
            "matcher": "Bash",
            "hooks": [{"type": "command", "command": cmd_quoted, "timeout": 10}],
        })
        changed = True

    if check_only:
        status = "NEEDS_UPDATE" if changed else "OK"
        print(f"check Claude: {status} ({path})")
    elif changed:
        save_json(path, data)
        print(f"updated Claude: {path}")
    else:
        print(f"ok Claude: already configured ({path})")


def ensure_codex() -> None:
    path = home / ".codex" / "hooks.json"
    if not path.parent.exists() and not check_only:
        print(f"skip Codex ({path.parent} not found)")
        return
    if check_only and not path.exists():
        print("check Codex: hooks.json missing")
        return
    data = load_json(path)
    hooks = data.setdefault("hooks", {})
    changed = False

    ups = hooks.setdefault("UserPromptSubmit", [])
    if not has_hook(ups):
        ups.append({"hooks": [{"type": "command", "command": cmd_quoted, "timeout": 10}]})
        changed = True

    pre = hooks.setdefault("PreToolUse", [])
    if not has_hook(pre):
        pre.append({"hooks": [{"type": "command", "command": cmd_quoted, "timeout": 10}]})
        changed = True

    if check_only:
        status = "NEEDS_UPDATE" if changed else "OK"
        print(f"check Codex: {status} ({path})")
    elif changed:
        save_json(path, data)
        print(f"updated Codex: {path}")
    else:
        print(f"ok Codex: already configured ({path})")


def ensure_agy() -> None:
    path = home / ".gemini" / "config" / "hooks.json"
    if not path.parent.exists() and not check_only:
        print(f"skip AGY ({path.parent} not found)")
        return
    data = load_json(path)
    desired = {
        "PreInvocation": [
            {"type": "command", "command": cmd_tilde, "timeout": 10}
        ],
        "PreToolUse": [
            {
                "matcher": "run_command",
                "hooks": [{"type": "command", "command": cmd_tilde, "timeout": 10}],
            }
        ],
    }
    changed = data.get("git-pr-review-gate") != desired
    if changed:
        data["git-pr-review-gate"] = desired

    if check_only:
        status = "NEEDS_UPDATE" if changed else "OK"
        print(f"check AGY: {status} ({path})")
    elif changed:
        save_json(path, data)
        print(f"updated AGY: {path}")
    else:
        print(f"ok AGY: already configured ({path})")


if check_only:
    print(f"check hook: {'OK' if hook_dest.exists() else 'MISSING'} ({hook_dest})")

ensure_claude()
ensure_codex()
ensure_agy()
PY
