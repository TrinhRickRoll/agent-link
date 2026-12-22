# Shared Context Protocol (all agent CLIs)

Every agent CLI (Antigravity, Codex, Claude...) starts with an empty context. These rules
make each new session or spawned helper reuse what earlier agents already learned instead
of re-reading the repo. Source of truth: `~/RickRoll-Agent/global/shared-context.md`.

## 1. Project map: `AGENTS.md` at the repo root

- At the start of a task in a repo, read the root `AGENTS.md` (Claude: `CLAUDE.md`, which
  should be a symlink to it) before exploring. Use its map to jump straight to the right files.
- If it has no `## Project Map` section, or the map is clearly stale, and you had to
  explore to orient yourself, add or fix a short map before you finish:
  entry points, main folders and what lives there, how to run build/test/lint, and
  non-obvious conventions. Keep it under ~40 lines; paths, not prose.
- Never put secrets, tokens, or personal data in it. Don't rewrite other people's rules in it.

## 2. Task threads: `agent-link thread`

When more than one agent works on the same task (plan → review → fix), keep a thread:

- `agent-link thread new <task> -m "<goal>"` creates
  `/tmp/agent-link/threads/<task>/context.md` (Goal, Decisions, Key files, Log).
- Send every message for that task with `agent-link send <peer> --thread <task> ...`.
- Receiver: read `context.md` first and trust its Decisions and Key files; open a file
  only when you need detail it doesn't give. Before replying, append new durable findings
  (path:line refs, ≤10 bullets) to the Log. Don't rewrite other sections.
- Sender: after each round, move settled points into Decisions and update Key files.

## 3. Reuse helpers; don't respawn

- Keep one named helper (e.g. `reviewer`) alive for the whole task:
  `agent-link spawn --kind codex --name reviewer` returns the live one if it already exists.
- Follow-up rounds send only the delta (new diff, answers to findings), not the whole story.
- Close helpers you spawned when the task ends: `agent-link close reviewer`.

## 4. Send pointers, not dumps

- In requests, reference exact paths and line ranges, `git diff` / `git diff --staged`,
  or plan files instead of asking the peer to "look around the repo".
