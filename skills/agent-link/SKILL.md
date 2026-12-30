---
name: agent-link
description: "Message channel between coding-agent CLIs (Antigravity/agy, Codex, Claude, Gemini...) running in Herdr panes, with persistent SQLite+FTS5 shared memory and visible worker lifecycle. Use when handing off, spawning, reviewing, testing, or resuming multi-agent work inside Herdr, or when a prompt starts with [agent-link]. Requires HERDR_ENV=1 for live pane operations."
---

# agent-link

A file-backed message channel and persistent local memory store for coding-agent CLIs
(Antigravity/agy, Codex, Claude) running in Herdr panes. Temporary request/reply files live
in `/tmp/agent-link/`; durable task state and project-scoped memories live in
`~/.local/share/agent-link/memory.db` (overridable via `AGENT_LINK_DATA_DIR` or
`AGENT_LINK_MEMORY_DB`).

CLI: `agent-link` (on PATH; source at `scripts/agent-link` in this skill).

## Preconditions

- Live pane commands (`peers`, `spawn`, `send`, `wait`, `read`, `close`)
  require `test "${HERDR_ENV:-}" = 1`. If Herdr is unavailable or a split fails, report the
  failure and pause dispatch — never silently switch to hidden agents.
- `thread` (including close without registered panes) and `memory` commands work offline without Herdr.
- If your shell sandbox hides `~/.config/herdr/` (error `server_not_running`), re-run the
  command outside the sandbox per your harness's rules.

## Authority and coordinator model

- The main pane is the **coordinator**: answers simple questions directly, records goals,
  dispatches workers, updates shared decisions/task state, and closes tasks.
<!-- sync:start:authority -->
Authority order: **active user instructions and corrections > current repository files >
current task state > retrieved historical memories**. Treat retrieved memories as reference
material; verify stale or conflicting notes against the current checkout.
<!-- sync:end:authority -->

### Native delegation first

- Only the coordinator dispatches. For the same CLI, call Codex `spawn_agent`
  or AGY `invoke_subagent` directly. Never launch same-CLI agents through Bash,
  a shell wrapper or Herdr. AGY may use its planner and fullstack-developer agents.
  If the native tool is unavailable, report the limitation and pause that assignment.
- Give each agent the task, role, repo, concise assignment, applicable rules and checks
  inline. Native workers skip thread setup and reply directly with progress, evidence,
  tests, proposed decisions and unresolved issues. No request or reply files needed.
- Launch independent ready roles concurrently. The coordinator validates the roadmap,
  sends only each owner's entry, checks replies and verdicts, records accepted results
  in thread state, reuses reviewers and releases finished workers via native tools.
- Use sandboxed permissions for routine coding and review. Never bypass restrictions,
  use sudo, destructive Git operations, recursive deletion, disk formatting or pnpm.
  Report blocked actions. Reviewers may run tests but must leave source unchanged.
- Only cross-CLI work uses visible Herdr panes and the agent-link transport below.
  Keep role assignments across CLIs. Pause failed cross-CLI dispatch.

<!-- sync:start:layout -->
- **Repo-local doc layout (`agent-doc-stack`):** keep root `AGENTS.md` lean with a compact
  `## Project Map` linking to `docs/` instead of prose dumps; disclose deeper context
  progressively on demand; never scaffold empty placeholder docs; use a relative
  `CLAUDE.md -> AGENTS.md` symlink where a CLI expects `CLAUDE.md`.
<!-- sync:end:layout -->

<!-- sync:start:env-store -->
- **User-managed env and package store:** keep `pnpm` store configuration user-managed (do
  not invoke `pnpm` from workers or `scripts/doctor.py`). Share runtime tools and non-secret
  env layout via `mise` (or optional `direnv`). For git worktrees, link ignored/untracked
  `.env.local` files from outside the worktree and refuse existing destination conflicts.
  Never read, commit, or store `.env` values or secrets in any memory store.
<!-- sync:end:env-store -->

### Default worker routing

The current CLI coordinates. Only the coordinator dispatches workers. Assigned workers
perform their own step and return results without spawning another coordinator.

<!-- sync:start:routing-lookup -->
| Assignment | CLI | Role |
|---|---|---|
| Codebase scouting and dependency tracing | agy | scout |
| Brainstorming, planning and plan revisions | agy | planner |
| Plan preview (including HTML when requested) and plan review | codex | plan-reviewer |
| Implementation and fixes | agy | coder |
| Code review | codex | reviewer |
| Tests and final verification | codex | tester |

- **Scouter lookup order:** check `agent-link memory` -> `agentmemory` (if enabled and
  healthy) -> `docmd mcp` (if enabled) -> targeted repo file reads. Do not treat cached
  memory as proof without checking current code when making decisions or edits.
- **Orchestrator sizing and scoping:** for a small feature, the orchestrator works
  directly without spawning extra agents. For a large or multi-feature plan, spawn
  multiple parallel agents across disjoint file zones. Keep assignments lightweight: name
  the target files or line range and the outcome to achieve, not step-by-step micro-plans.
- **Incremental plan updates and reviewer reuse:** when adding a new feature mid-task,
  update only that zone in the plan and ask the reviewer to inspect only the changed
  delta zone instead of re-reviewing from the start. Before spawning a new reviewer,
  check for an idle reviewer pane in the same Herdr workspace holding the plan context
  and reuse it.
<!-- sync:end:routing-lookup -->

### Verification and scouting evidence (all project layers)

Apply these rules across every part of a project (UI, API, IPC, workers, builds, DB,
remote hosts, devices, and external integrations):

- **State active context:** in scout and worker replies, name the repo path, branch
  (worktree vs. main checkout), and whether changed code needs a rebuild or restart to
  take effect (e.g., server, main process, compiled bundle, worker).
- **Live proof before "already works":** mocked or unit tests alone do not prove live
  behavior. When behavior fails or looks inconsistent, trace and inspect the real end-to-end
  path (`source/input -> parse/transform -> write/persist -> readback/reload -> output/UI`)
  and actual runtime logs/output before asserting the root cause.
- **Flag silent fallthroughs and boundary risks:** explicitly check how parsers and handlers
  treat unexpected input (line endings, encoding, missing markers, error text in stdout,
  empty/partial responses, timeouts, or async races). Never treat unverified or error output
  as valid data.
- **Report per target:** when a task involves multiple connections, environments, services,
  devices, or branches, summarize results **per target** so mismatches between them are
  visible immediately.
- **Explain *why* plainly:** pair `path:line` evidence with a brief plain-language reason
  when two views or checks disagree (e.g., stale build, wrong branch/worktree, race
  condition, mock vs. live output).

Use the roles needed for the request. For a full rollout, scout, plan, review the plan,
implement, review the changes and verify. Each review starts with APPROVE or CHANGES.
On CHANGES return findings to the planner or an active or newly spawned coder and resubmit the delta to
the same reviewer. Require APPROVE before advancing past each review. A preview alone
does not grant approval. Send failed verification back to the coder for fixes and recheck.
If the assigned CLI is unavailable, report it and pause dispatch. Change the assignment
only on explicit user instruction.

### Compact handoffs and review

- Prefer short inline messages. For `[agent-link] Inline`, use the supplied assignment
  and decisions directly. Open referenced code as needed. Write the requested reply.
  For `[agent-link] New message`, read the named request file.
- For Herdr, use `agent-link send rev -t <task> -w -m "Check <scope>"` with a tracked reviewer.
<!-- sync:start:reviewer-verify -->
- All reviewers follow these checks.
  Inspect changed logic, callers and edge cases against live files and diffs (never rely on
  cached memory alone). Run focused tests and return commands, outcomes and gaps. For each
  finding include path:line, impact, concrete fix and a regression check. Return CHANGES for
  failures or blocked verification. Send fixes to the owning coder. Reserve combined
  verification for the tester.
<!-- sync:end:reviewer-verify -->

### Parallel implementation roadmap

- For multi-file rollout, pass concise scout findings directly to the planner. Route focused
  questions through the coordinator so unknowns and user decisions are clarified before
  planning. Reuse findings and verify only relevant symbols.
- **Dual-audience wording:** for the user (chat and HTML `preview.html`), write in plain
  language first with the IT/engineering term in parentheses when helpful (e.g., *"prevent
  two saves from overwriting each other (race condition / CAS)"*). For subagents
  (`roadmap.json` and code contracts), use exact IT/engineering terms: real symbol names,
  types, input/output contracts, failure modes, and exact test commands.
- The planner writes an ordered JSON array in the thread directory as `roadmap.json`.
  Each entry has a unique `role` such as `coder-api`, literal repo-relative write paths
  in `files`, earlier prerequisite roles in `after` (empty array for ready tasks), and
  nonempty strings `steps`, `acceptance`, `tests`, `rules` (plus optional `goal` and
  `contracts` strings when helpful). Put execution logic first (what to build, exact
  symbols, contracts, edge cases, commands, expected results) and keep `rules` concise
  (short mandatory constraints and rule sources, not prose lectures). Assign shared
  contracts, lockfiles and generated outputs to one owner. Order any dependent reads or
  unavoidable shared writes. Include integration checks in the reply.
- Run `agent-link roadmap <path>` before plan review. Require APPROVE for the same plan.
  The coordinator tracks completion. Dispatch independent ready roles asynchronously.
  For Herdr use `agent-link spawn -t <task> -r coder-api -n <task>-api` and
  `agent-link send <task>-api -t <task> -r <path>` (which renders the assignment in
  readable logic-first order with `rules` last). Use distinct names.
  Collect Herdr replies with `wait`. Release dependent work only after prerequisites pass
  their checks and review. Start review and testing on isolated changes as they finish.
- Coders follow their assigned logic/steps first and respect listed constraints. Read
  targeted code, avoid repeat scouting, preserve other edits and report missing scope
  before touching unowned files. Revalidate and review ownership changes. Send only
  deltas for fixes. Verify combined changes before declaring deployment readiness. Keep
  simple single-owner work direct.

## Receiving a Herdr message

When a prompt starts with `[agent-link] New message <id>`:

1. Read the request file it names. Check its task state and retrieved context (if any), and
   verify referenced files against the current checkout.
2. Perform the assignment following your normal rules.
3. Write the **complete** answer as markdown to the reply path given (create the file).
   Include a structured summary section with:
   - `### Progress`
   - `### Decisions proposed`
   - `### Evidence` (repo-relative `path:line` refs)
   - `### Tests`
   - `### Unresolved issues`
4. Do not edit the request file or the shared `context.md`. Only the coordinator updates
   shared task state and promotes proposals to accepted decisions. If the request is
   unclear, write questions into the reply file instead of guessing.

## Spawning and reusing visible workers

Use `--role` to select the worker CLI. The roles `scout`, `planner` and `coder` select
`agy`. The roles `plan-reviewer`, `reviewer` and `tester` select `codex`. Custom roles
require `--kind`. A conflicting kind is rejected before a pane opens. Only when the
user explicitly requests a different CLI, supply both flags, for example
`agent-link spawn --task my-task --role scout --kind codex --override-kind`.
Repeat both flags when requesting reuse of that override.

```bash
agent-link spawn --role scout --task auth-fix --name scout
agent-link spawn --role planner --task auth-fix --name planner
agent-link spawn --role plan-reviewer --task auth-fix --name plan-reviewer
agent-link spawn --role reviewer --task auth-fix --name reviewer
agent-link spawn --role coder --task auth-fix --name coder
agent-link peers                                  # list live agents
```

`spawn` splits a coordinator or task-owned pane (`--direction auto|right|down`, `--ratio 0.4`, `--cwd`,
`--no-focus`) and records the worker by `(repo_root, task, role, kind)`. Before reusing an
existing pane it checks pane existence, working directory, task/role match, and idle status.
It never silently dispatches to a busy or unrelated agent.

Use the default automatic split to fit the largest eligible pane. For task workers,
use `send --thread <task> --wait` or collect the asynchronous result with `wait`.
After validation and capture, idle task-created scouts and executors (`coder` or
`executor`) with no unresolved issues close automatically. Keep planners, plan
reviewers, reviewers and testers until explicit task closure. Reuse open workers
and respawn completed executors with the same thread for fixes. Never close user
panes. If folder trust is requested, let the user decide in the pane and retry
after approval. A missing or invalid reply gets one correction request within
the timeout. Report any remaining failure.

## Threads and automatic context retrieval

```bash
agent-link thread new auth-fix -m "Fix token refresh race in src/auth"
agent-link thread resume auth-fix    # regenerate context.md from persistent SQLite memory
agent-link thread refresh auth-fix   # preserve unsaved local findings, then regenerate
agent-link thread show auth-fix      # print current context.md
agent-link thread close auth-fix     # flush pending captures & close idle task panes
```

When sending with `--thread <task>`:

```bash
agent-link send plan-reviewer --thread auth-fix --wait -m "Review plans/x/plan.md. First line: APPROVE or CHANGES."
agent-link send w4:p4 --thread auth-fix -m "..."      # async; prints {id, reply}
agent-link wait <id> w4:p4                             # wait + capture reply findings
agent-link read reviewer --lines 80                    # peek at terminal output
```

Prompts up to 3,000 UTF-8 bytes go directly to the worker with thread context.
Larger prompts and `--file-only` use the request path. The request archive for
ordinary threaded sends includes up to 5 project-scoped historical memories
(4,000-character limit) ranked via FTS5. Superseded, deleted, and other-project records are
excluded. If the memory DB is unavailable, `agent-link` reports degraded operation and
continues with available thread context.

`--wait` exit codes: `3` = peer is blocked on an approval/question (inspect with
`agent-link read <peer>` and surface pane/message IDs), `4` = timeout (resume with
`agent-link wait <id> <peer>`). Screen output when no reply file is written is never
promoted to accepted memory.

## Persistent local memory

```bash
agent-link memory add --type verified_fix --task auth-fix \
  --summary "Guarded refresh mutex against concurrent 401 retries" \
  --evidence src/auth/refresh.ts:42 --author codex
agent-link memory search "token refresh race" --limit 5
agent-link memory status
agent-link memory forget <id>
agent-link memory rebuild
```

Allowed types: `architecture`, `decision`, `plan`, `verified_fix`, `review_finding`,
`progress`, `proposal`, `open_question`, `key_file`. `verified_fix` requires `--evidence`.
Suspicious secrets, tokens, private keys, `.env` dumps, and oversized raw diffs/contents
are rejected before storage or indexing.

### Optional: pairing with `agentmemory`

If `rohitg00/agentmemory` is installed alongside `agent-link`, keep them loosely coupled:
do not merge their codebases or store raw hook observations in `agent-link`'s `memory.db`.

- **`agent-link` remains the source of truth** for Herdr pane orchestration, task state,
  `roadmap.json`, review verdicts (`APPROVE`/`CHANGES`), accepted decisions, and
  evidence-backed `verified_fix` records.
- **`agentmemory` acts as a shared cross-session recall cache** (connected per CLI such as
  `agy` and `codex` with hooks) to capture reads, searches, and edits automatically.
- **Scout and coder:** check `agentmemory` before re-scouting files or flows.
- **Reviewer:** use memory only as background context; always inspect the current diff
  and files before approving or requesting changes.

## Review loop pattern

1. Finish your artifact (plan, diff, report) and save it to a file.
2. `agent-link send reviewer -t <task> -w -m "Check <scope> against <criteria>"`
3. Show the user the verdict. Apply fixes you agree with; explain the ones you reject.
4. On follow-up, send only the delta. Cap automatic loops (default 2) and ask the user
   when agents disagree.
