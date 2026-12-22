#!/usr/bin/env bash
# Idempotent installer: wires RickRoll-Agent skills and the shared-context protocol
# into Antigravity, Codex and Claude. Safe to re-run after pulling changes.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HUB="$HOME/.agents/skills"
SKILL_DIRS=("$HOME/.gemini/config/skills" "$HOME/.codex/skills" "$HOME/.claude/skills")
PROTOCOL="$REPO/global/shared-context.md"

link() { mkdir -p "$(dirname "$2")"; ln -sfn "$1" "$2"; echo "link $2 -> $1"; }

# 1. Skills: repo -> ~/.agents/skills hub -> each CLI's skill dir.
for skill in "$REPO"/skills/*/; do
  name="$(basename "$skill")"
  link "${skill%/}" "$HUB/$name"
  for d in "${SKILL_DIRS[@]}"; do
    [ -d "$d" ] && link "$HUB/$name" "$d/$name"
  done
done

# 2. CLI on PATH.
link "$REPO/skills/agent-link/scripts/agent-link" "$HOME/.local/bin/agent-link"

# 3. Global protocol.
#    Antigravity loads every file in its rules dir.
link "$PROTOCOL" "$HOME/.gemini/config/rules/shared-context.md"

#    Claude and Codex: a marked block that is replaced on every run.
upsert_block() { # file, block-body
  python3 - "$1" "$2" <<'PY'
import re, sys, pathlib
path, body = pathlib.Path(sys.argv[1]), sys.argv[2]
mark = "<!-- rickroll-agent -->"
block = f"{mark}\n{body.rstrip()}\n{mark}\n"
text = path.read_text() if path.exists() else ""
pat = re.compile(re.escape(mark) + r".*?" + re.escape(mark) + r"\n?", re.S)
text = pat.sub(lambda _: block, text) if pat.search(text) else text.rstrip("\n") + ("\n\n" if text else "") + block
path.write_text(text)
print(f"block {path}")
PY
}
upsert_block "$HOME/.claude/CLAUDE.md" "@$PROTOCOL"      # Claude supports @imports
upsert_block "$HOME/.codex/AGENTS.md" "$(cat "$PROTOCOL")" # Codex has no imports: inline copy

echo "done"
