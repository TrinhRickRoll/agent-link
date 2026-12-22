# RickRoll-Agent

Multi-agent tooling for coding-agent CLIs (Antigravity/agy, Codex, Claude) running in
[Herdr](https://herdr.dev) panes.

| Path | What |
| --- | --- |
| `skills/agent-link/` | Skill + `agent-link` CLI: file-backed message channel between agents, split-pane spawning, shared context threads |
| `global/shared-context.md` | Global protocol every CLI loads: `AGENTS.md` project map, task threads, helper reuse |
| `install.sh` | Idempotent wiring into `~/.agents/skills`, each CLI's skill dir, `~/.local/bin`, and global rules |

## Install

```bash
~/RickRoll-Agent/install.sh
```

It links skills into `~/.agents/skills` and the Antigravity/Codex/Claude skill dirs,
puts `agent-link` on PATH, symlinks the protocol into `~/.gemini/config/rules/`, and
maintains a `<!-- rickroll-agent -->` block in `~/.claude/CLAUDE.md` (import) and
`~/.codex/AGENTS.md` (inline copy; re-run after editing the protocol).

## Quick use

```bash
agent-link peers
agent-link thread new my-task -m "goal..."
agent-link spawn --kind codex --name reviewer --direction right
agent-link send reviewer --thread my-task --wait -f plans/x/plan.md
agent-link close reviewer
```

Channel files live in `/tmp/agent-link/` (writable by sandboxed CLIs; cleared on reboot).
Don't send secrets through it.
