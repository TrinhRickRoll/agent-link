---
trigger: always_on
---

# Shared Context Protocol (all agent CLIs)

Every agent CLI (Antigravity, Codex, Claude...) starts with an empty context. These rules
make each new session or spawned worker resume with the same decisions, progress, and
relevant prior fixes instead of re-reading the repo. Source of truth:
`~/RickRoll-Agent/global/shared-context.md`.

<!-- sync:start:authority -->
Authority order: **active user instructions and corrections > current repository files >
current task state > retrieved historical memories**. Treat retrieved memories as reference
material; verify stale or conflicting notes against the current checkout.
<!-- sync:end:authority -->

## 1. Project map: `AGENTS.md` at the repo root

- At the start of a task in a repo, read the root `AGENTS.md` (Claude: `CLAUDE.md`, a
  relative symlink to `AGENTS.md`) before exploring. Use its map to jump straight to the
  right files.
- If it has no `## Project Map` section, or the map is clearly stale, and you had to
  explore to orient yourself, add or fix a short map before you finish: entry points, main
  folders, how to run build/test/lint, and non-obvious conventions. Keep it under 40 lines;
  paths, not prose.
- Never put secrets, tokens, or personal data in it. Preserve existing rules.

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

## 2. How each CLI loads this protocol and resumes context

- **Antigravity**: loads `~/.gemini/config/rules/shared-context.md` (symlinked here).
- **Claude**: imports this file via `@.../global/shared-context.md` in `~/.claude/CLAUDE.md`.
- **Codex**: loads the inline RickRoll-Agent block in `~/.codex/AGENTS.md`.
- On coordinator task start or resume, run:
  - `agent-link thread new <task> -m "<goal>"` (new task), or
  - `agent-link thread resume <task>` (re-hydrate `context.md` from persistent SQLite memory,
    even if `/tmp/agent-link/threads/<task>` was cleared).
- For related prior knowledge, run `agent-link memory search "<query>"` or let
  `agent-link send --thread <task>` attach scoped historical context automatically.

## 3. Native delegation and cross-CLI coordination

- The main pane acts as the **coordinator**: it answers simple questions directly, records
  the task goal, assigns work, curates accepted decisions in shared context, and closes the
  task when finished.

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

- Always scope Herdr workers with `--task` and `--role`:
  `agent-link spawn --kind codex --role reviewer --task <task> --name reviewer`.
- Follow-up rounds reuse the same verified pane and send only the delta (new diff, answers
  to findings). Do not send work to a busy or unrelated pane.
- If Herdr is unavailable or splitting fails, explain the failure and pause dispatch. Never
  silently fall back to hidden agents.

Use the default automatic split to fit the largest eligible pane. For task workers,
use `send --thread <task> --wait` or collect the asynchronous result with `wait`.
After validation and capture, idle task-created scouts and executors (`coder` or
`executor`) with no unresolved issues close automatically. Keep planners, plan
reviewers, reviewers and testers until explicit task closure. Reuse open workers
and respawn completed executors with the same thread for fixes. Never close user
panes. If folder trust is requested, let the user decide in the pane and retry
after approval. A missing or invalid reply gets one correction request within
the timeout. Report any remaining failure.

### Ambiguity check and auto `agent-link` dispatch (AGY -> Codex)

- **Auto-trigger on user requests:** When the user asks to **review**, **check**,
  **verify**, **test**, or **plan-review** (or requests a Codex opinion on a scout or
  change), **automatically dispatch to Codex via `agent-link` in Herdr** according to
  the routing table below. Do **not** silently replace an assigned Codex role with a
  same-CLI subagent (`invoke_subagent`) or skip `agent-link` by answering solo.
- **Ambiguity check during reasoning:** When AGY hits ambiguity or uncertainty while
  thinking or working (unclear requirements, competing interpretations, or low
  confidence in an answer or approach), send a quick confirmation check to **Codex**
  via `agent-link` in Herdr before proceeding or finalizing.
- **How to dispatch:**
  - Start or resume the task thread if needed (`agent-link thread new <task> -m "<goal>"`
    or `agent-link thread resume <task>`).
  - Reuse an idle Codex pane in the same Herdr workspace holding the context, or spawn
    one scoped to the task (`agent-link spawn --kind codex --role <role> --task <task> --name <name>`).
  - Send only the concise prompt, relevant paths/diffs/evidence, and candidate options
    (`agent-link send <pane> -t <task> -w -m "<scope or question>"`).
  - Keep `scout`/`planner`/`coder` on AGY (direct or native `invoke_subagent`), unless
    the user asks for a Codex cross-check.
- If Herdr or Codex is unavailable, report the limitation and pause instead of
  silently guessing or falling back to a hidden agent.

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
  language first with the IT/engineering term in parentheses when helpful. For subagents
  (`roadmap.json` and code contracts), use exact IT/engineering terms: real symbol names,
  types, input/output contracts, failure modes, and exact test commands.
- The planner writes an ordered JSON array in the thread directory as `roadmap.json`.
  Each entry has a unique `role` such as `coder-api`, literal repo-relative write paths
  in `files`, earlier prerequisite roles in `after` (empty array for ready tasks), and
  nonempty strings `steps`, `acceptance`, `tests`, `rules` (plus optional `goal` and
  `contracts` strings when helpful). Put execution logic first and keep `rules` concise
  (short mandatory constraints and rule sources). Assign shared contracts, lockfiles and
  generated outputs to one owner. Order any dependent reads or unavoidable shared writes.
  Include integration checks in the reply.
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

## 4. Persistent memory and structured replies

- Temporary files live in `/tmp/agent-link/threads/<task>/`. Durable memory lives in a
  user-private SQLite+FTS5 database outside the repo and `/tmp`
  (`~/.local/share/agent-link/memory.db` by default).
- Herdr receivers write their complete answer to the per-message `reply.md` and include a
  structured summary (`Progress`, `Decisions proposed`, `Evidence`, `Tests`,
  `Unresolved issues`). Receivers do **not** edit the shared `context.md`; only the
  coordinator promotes settled points into accepted Decisions and Key files.
- Never store secrets, tokens, `.env` contents, raw transcripts, or full diffs in channel
  files or memory. Keep proposals separate from accepted decisions, and require evidence
  paths for verified fixes.

## 5. Keep assignments focused

- Reference exact paths and line ranges, `git diff` / `git diff --staged`, or plan files
  instead of asking a worker to "look around the repo".

## 6. Public GitHub repositories

- Only the repository owner may update or push directly to a public GitHub repository.
- Non-owners / visitors are **pull-only** on upstream: fork the repository first and propose
  changes via pull request.
