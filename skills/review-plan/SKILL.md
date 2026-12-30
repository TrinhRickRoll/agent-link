---
name: review-plan
description: >-
  Stage 3 (Plan Review): 4-axis adversarial review (Architecture, Code Quality,
  Tests, Performance) before coding, with `file:line` evidence, 2–3 options per
  issue, and a read-only fact-check pass. Trigger on reviewing a plan, gating
  Phase 1, or `/review-plan`.
---

# Adversarial Plan Review (`review-plan`)

Use this skill **before writing code** to critique a `plans/*.md` draft. Do **not** use Codex `/review` for this stage (that is for git diffs after coding).

Adapted from `FlorianBruniaux/claude-code-ultimate-guide` (`examples/skills/review-plan/SKILL.md`) for non-blocking `agent-link` planner ↔ reviewer ↔ verifier workflows.

## Engineering Preferences
- **DRY:** flag needless duplication aggressively.
- **Tested:** prefer thorough edge-case and failure-path tests over minimal happy-path coverage.
- **Right-sized:** flag both under-engineering (fragile/hacky) and over-engineering (premature abstraction).
- **Explicit over clever:** clear invariants and failure handling over implicit magic.
- **Repo-grounded:** verify every claim against the actual checkout; override defaults with project `CLAUDE.md` / `AGENTS.md` rules when present.

## Scope Depth
- **Big change** (multi-module, shared state, or new architecture): review all 4 axes, up to **4 top issues per axis**.
- **Small change** (localized single-feature edit): up to **1 top issue per axis**.

## 4 Review Axes

1. **Architecture:** component boundaries, dependency/coupling risks, data flow bottlenecks, scaling/single points of failure, concurrency/race conditions, and auth/security boundaries.
2. **Code Quality:** module placement, DRY violations, error handling, missing edge cases, tech-debt hotspots, over- or under-engineering.
3. **Tests:** unit/integration/e2e gaps, assertion strength, boundary/null/error/concurrency coverage, untested failure paths, cumulative phase gate accuracy.
4. **Performance:** N+1 queries, unbounded loops/payloads, memory concerns, missing indexes/timeouts, caching or batching opportunities.

Also check Section 1 of the plan: confirm it includes a **Mermaid workflow chart** (with failure/recovery paths), a **Design Trade-off Matrix** (including *"do nothing"*), and flags any **independent tasks with disjoint files** that should run in parallel (`after: []` in `roadmap.json` / separate git worktrees, max 2 active writers) instead of one linear queue.

## Output Format (Single Structured Report)

Start line 1 with the **bare verdict** (`APPROVE` or `CHANGES`) so automated consumers can parse it:

```markdown
APPROVE | CHANGES

## Plan Review: <plan path>

### Findings
| # | Axis | Severity | Finding (with `file:line`) | Options (Effort / Risk / Impact / Maintenance) | Recommended Option |
| :- | :--- | :--- | :--- | :--- | :--- |
| 1 | Architecture | High | `<concrete issue at path:line>` | A: Do nothing (...) / B: ... / C: ... | `<B + why>` |
```

Rules for every finding:
- Cite concrete `file:line` references (or mark explicitly as *new file*).
- Give 2–3 options including **"do nothing"** when reasonable, with effort, risk, impact, and maintenance burden.
- State the recommended option and why.
- Do not silently invent priority, timeline, or product scope changes — flag those for user decision.

## Anti-Hallucination Fact-Check Pass (Read-Only Verifier)

After the reviewer emits its report, the **coordinator** dispatches a read-only verifier (in `agent-link`, reuse the `scout` role) to check every **factual / code-level claim** and all `High` / `Critical` findings against the actual repository (skipping pure style opinions):

| # | Tag | Evidence (`file:line` or command output) | Action |
| :- | :--- | :--- | :--- |
| 1 | `VERIFIED` | `<actual snippet confirms claim>` | Keep — planner must address |
| 2 | `FALSE_POSITIVE` | `<actual code shows helper/guard already exists>` | Drop — do not revise for this |
| 3 | `UNVERIFIED` | `<needs runtime check or human decision>` | Escalate to user |

Only `VERIFIED` findings drive plan revisions. `UNVERIFIED` product/architecture decisions go to the user before implementation starts.
