#!/usr/bin/env bash
# Idempotent offline installer: wires RickRoll-Agent skills and the shared-context
# protocol into Antigravity, Codex and Claude. Safe to re-run after pulling changes.
# Preflights every parent dir, symlink target, rule target, and standalone marker
# line before mutating any file. Preserves unrelated bytes (including CRLF/LF).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HUB="$HOME/.agents/skills"
SKILL_DIRS=("$HOME/.gemini/config/skills" "$HOME/.codex/skills" "$HOME/.claude/skills")
PROTOCOL="$REPO/global/shared-context.md"
MARK="<!-- rickroll-agent -->"

# Collect planned symlink pairs as "source<TAB>dest".
LINKS=()
for skill in "$REPO"/skills/*/; do
  name="$(basename "$skill")"
  LINKS+=("${skill%/}"$'\t'"$HUB/$name")
  for d in "${SKILL_DIRS[@]}"; do
    [ -d "$d" ] && LINKS+=("$HUB/$name"$'\t'"$d/$name")
  done
done
LINKS+=("$REPO/skills/agent-link/scripts/agent-link"$'\t'"$HOME/.local/bin/agent-link")
LINKS+=("$PROTOCOL"$'\t'"$HOME/.gemini/config/rules/shared-context.md")

# 0. Strict preflight before mutating anything.
LINK_DESTS=()
for entry in "${LINKS[@]}"; do
  LINK_DESTS+=("${entry#*$'\t'}")
done

python3 - "$HOME" "$MARK" "$HOME/.claude/CLAUDE.md" "$HOME/.codex/AGENTS.md" "${LINK_DESTS[@]}" <<'PY'
import pathlib, sys

home = pathlib.Path(sys.argv[1])
mark = sys.argv[2]
rule_targets = [pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4])]
link_dests = [pathlib.Path(p) for p in sys.argv[5:]]

errors: list[str] = []

def check_parents(path: pathlib.Path) -> None:
    cur = path.parent
    while cur != home and cur != cur.parent:
        if cur.is_symlink() and not cur.is_dir():
            errors.append(f"conflict: parent symlink {cur} is dangling or not a directory")
            return
        if cur.exists() and not cur.is_dir():
            errors.append(f"conflict: parent path {cur} exists and is not a directory")
            return
        cur = cur.parent

for dest in link_dests:
    check_parents(dest)
    if (dest.exists() or dest.is_symlink()) and not dest.is_symlink():
        errors.append(f"conflict: {dest} exists and is not a symlink")

for target in rule_targets:
    check_parents(target)
    if target.is_symlink():
        errors.append(f"conflict: rule target {target} is a symlink; refusing to modify")
        continue
    if target.exists() and not target.is_file():
        errors.append(f"conflict: rule target {target} exists and is not a regular file")
        continue
    if target.is_file():
        raw = target.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"malformed encoding in {target}")
            continue
        lines = text.splitlines(keepends=True)
        marker_idxs = [i for i, ln in enumerate(lines) if ln.rstrip("\r\n") == mark]
        if len(marker_idxs) not in (0, 2):
            errors.append(
                f"malformed standalone marker in {target}: expected 0 or 2 standalone lines of {mark}, found {len(marker_idxs)}"
            )

if errors:
    for e in errors:
        print(e, file=sys.stderr)
    print("preflight failed; no files were modified", file=sys.stderr)
    sys.exit(1)
PY

link() {
  mkdir -p "$(dirname "$2")"
  ln -sfn "$1" "$2"
  echo "link $2 -> $1"
}

# 1. Apply symlinks (skills, agent-link CLI, Antigravity global rule).
for entry in "${LINKS[@]}"; do
  src="${entry%%$'\t'*}"
  dest="${entry#*$'\t'}"
  link "$src" "$dest"
done

# 2. Apply marked protocol blocks preserving exact bytes (CRLF/LF & trailing lines) outside the block.
upsert_block() { # file, block-body
  python3 - "$1" "$2" "$MARK" <<'PY'
import pathlib, sys

path = pathlib.Path(sys.argv[1])
body = sys.argv[2]
mark = sys.argv[3]

path.parent.mkdir(parents=True, exist_ok=True)
raw = path.read_bytes() if path.exists() else b""
text = raw.decode("utf-8")
lines = text.splitlines(keepends=True)
marker_idxs = [i for i, ln in enumerate(lines) if ln.rstrip("\r\n") == mark]
if len(marker_idxs) not in (0, 2):
    print(f"malformed standalone marker in {path}: found {len(marker_idxs)}", file=sys.stderr)
    sys.exit(1)

block_text = f"{mark}\n{body.rstrip()}\n{mark}\n"
if len(marker_idxs) == 2:
    start, end = marker_idxs[0], marker_idxs[1]
    eol = "\r\n" if lines[end].endswith("\r\n") else "\n"
    if not lines[end].endswith(("\n", "\r\n")):
        block_text = f"{mark}\n{body.rstrip()}\n{mark}"
    elif eol == "\r\n":
        block_text = f"{mark}\r\n{body.rstrip()}\r\n{mark}\r\n"
    new_text = "".join(lines[:start]) + block_text + "".join(lines[end + 1:])
else:
    sep = "" if not text else ("\n" if text.endswith("\n") else "\n\n")
    if text and not text.endswith("\n"):
        sep = "\n\n"
    elif text and not text.endswith(("\n\n", "\r\n\r\n")):
        sep = "\n"
    new_text = text + sep + block_text

path.write_bytes(new_text.encode("utf-8"))
print(f"block {path}")
PY
}

upsert_block "$HOME/.claude/CLAUDE.md" "@$PROTOCOL"
upsert_block "$HOME/.codex/AGENTS.md" "$(cat "$PROTOCOL")"

echo "done"
