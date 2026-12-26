# RickRoll-Agent

Multi-agent tooling for coding-agent CLIs (Antigravity/agy, Codex, Claude) running in
[Herdr](https://herdr.dev) panes, with persistent local SQLite + FTS5 shared memory.

| Path | What |
| --- | --- |
| `skills/agent-link/` | Skill + `agent-link` CLI + `memory_store.py` (SQLite + FTS5) |
| `global/shared-context.md` | Global protocol loaded by Antigravity, Claude, and Codex |
| `tests/test_agent_link.py` | Isolated automated tests using temp DBs and a fake Herdr CLI |
| `install.sh` | Idempotent wiring into `~/.agents/skills`, each CLI's skill dir, `~/.local/bin`, and global rules |

## Install

```bash
~/RickRoll-Agent/install.sh
```

It links skills into `~/.agents/skills` and the Antigravity/Codex/Claude skill dirs,
puts `agent-link` on PATH, symlinks the protocol into `~/.gemini/config/rules/`, and
maintains a `<!-- rickroll-agent -->` block in `~/.claude/CLAUDE.md` (import) and
`~/.codex/AGENTS.md` (inline copy; re-run after editing the protocol). Re-running
preserves existing CLI configuration and local memory.

## Quick use

Use `--role` to select the worker CLI. The roles `scout`, `planner` and `coder` select
`agy`. The roles `plan-reviewer`, `reviewer` and `tester` select `codex`. Custom roles
require `--kind`. A conflicting kind is rejected before a pane opens. Only when the
user explicitly requests a different CLI, supply both flags, for example
`agent-link spawn --task my-task --role scout --kind codex --override-kind`.
Repeat both flags when requesting reuse of that override.

```bash
agent-link peers
agent-link thread new my-task -m "goal..."
agent-link spawn --role reviewer --task my-task --name reviewer
agent-link send reviewer --thread my-task --wait -m "Review path. First line: APPROVE or CHANGES."
agent-link thread close my-task        # flush pending captures & close idle task panes
```

Use the default automatic split to fit the largest eligible pane. For task workers,
use `send --thread <task> --wait` or collect the asynchronous result with `wait`.
After validation and capture, idle task-created scouts and executors (`coder` or
`executor`) with no unresolved issues close automatically. Keep planners, plan
reviewers, reviewers and testers until explicit task closure. Reuse open workers
and respawn completed executors with the same thread for fixes. Never close user
panes. If folder trust is requested, let the user decide in the pane and retry
after approval. A missing or invalid reply gets one correction request within
the timeout. Report any remaining failure.

## Persistent memory and recovery

- **Data location**: `~/.local/share/agent-link/memory.db` (mode `0600` in a `0700` dir,
  outside repos and `/tmp`). Override with `AGENT_LINK_DATA_DIR` or `AGENT_LINK_MEMORY_DB`.
- **Temporary channels**: `/tmp/agent-link/` (request/reply files and generated `context.md`).
  Regenerate after reboot or cleanup with `agent-link thread resume <task>`.
- **Memory commands**:
  - `agent-link memory add --type verified_fix --task <t> --summary "..." --evidence path:line`
  - `agent-link memory search "query" --limit 5`
  - `agent-link memory status`
  - `agent-link memory forget <id>` (removes record and FTS5 entry)
  - `agent-link memory rebuild` (rebuilds FTS5 from saved active records)
- **Privacy & exclusions**: Secrets, tokens, private keys, `.env` dumps, raw diffs, and
  oversized summaries are rejected before storage or indexing. Proposals stay separate from
  accepted decisions; `verified_fix` requires `--evidence`.
- **Backup & rollback**: Copy `~/.local/share/agent-link/memory.db` before upgrades or
  migrations. To roll back, restore the backup copy and check out the previous commit.
- **Visible pane recovery**:
  - Exit code `3` (blocked): inspect with `agent-link read <peer>` using the reported pane
    and message IDs.
  - Exit code `4` (timeout): resume with `agent-link wait <msg-id> <peer>`.
  - If Herdr is unavailable (`HERDR_ENV != 1`) or splitting fails, dispatch pauses instead
    of switching to hidden agents.

## Tests

```bash
python3 -B -m unittest discover -s tests -v
git diff --check
```

## Optional Add-Ons and Health Check

Core `install.sh` is strictly offline and never downloads packages or edits MCP configs.

- **Health check (`scripts/doctor.py`):** read-only inspection of symlinks, rule blocks,
  and optional tools. Never invokes `pnpm` or reads `.env` contents.
  ```bash
  python3 scripts/doctor.py --json
  python3 scripts/doctor.py --check-live   # optional localhost probe for agentmemory
  ```
- **Opt-in `docmd` MCP (`scripts/setup-docmd.sh`):** registers or removes a managed
  stdio `docmd mcp` entry in a JSON MCP config while preserving unrelated keys. Resolves
  `--docs-dir` and `--out-dir` to absolute paths at setup time, rejects non-JSON configs,
  and refuses to overwrite or remove foreign/modified `docmd` entries.
  - Typical JSON config paths: Claude (`~/.claude.json` or project `.mcp.json`),
    Antigravity (configured MCP JSON path). Codex TOML configs are not auto-edited by
    this helper.
  ```bash
  scripts/setup-docmd.sh --enable --dry-run --config /path/to/mcp.json --docs-dir ./docs --out-dir /tmp/docmd-out
  scripts/setup-docmd.sh --disable --config /path/to/mcp.json
  ```
  - Optional live check (skip if `docmd` is not installed): build a fixture docs dir into
    a temp `--out-dir`, verify `llms.txt`, query a known phrase via `docmd mcp`, and
    confirm source Markdown files are unchanged.
- **Opt-in `agentmemory` (`scripts/setup-agentmemory.sh`):** keeps `agent-link` as the
  source of truth for tasks, decisions, and review verdicts. Refuses to overwrite or
  remove foreign/modified `agentmemory` or `agentmemoryHooks` entries, and rejects
  wrong-client rollback.
  - **Hook capability status:** automatic hooks remain **disabled by default for every
    client** (`VERIFIED_CLIENTS = set()`) until a real client adapter demonstrably runs
    from any working directory and blocks capture on filter failure.
  - `--filter-event` scans nested dicts/lists, matches the full `.env*` prefix on original
    and resolved paths, fails closed on path resolution errors, blocks `Bearer` and token
    patterns, credentials, raw transcripts, and `/tmp/agent-link/` paths, rejects unknown
    event shapes, and forwards only approved fields (`path`, `content`).
  ```bash
  scripts/setup-agentmemory.sh --enable --dry-run --client claude --config /path/to/config.json
  scripts/setup-agentmemory.sh --disable --client claude --config /path/to/config.json
  ```

### Rollback
- Re-run `--disable` on either opt-in helper to remove only its managed entries.
- Restore `~/.local/share/agent-link/memory.db` from backup if reverting a core upgrade.

## Semantic retrieval status

Initial release ships with local SQLite + FTS5 only (no embedding model, sqlite-vec, or
Serena required). `tests/test_agent_link.py` includes a smoke check for FTS5 top-5 recall
and latency. Hybrid semantic search (`sqlite-vec` + `BGE-small-en-v1.5`) is deferred until
real-world paraphrase queries show keyword recall is insufficient.
