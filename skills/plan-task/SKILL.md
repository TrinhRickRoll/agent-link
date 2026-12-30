---
name: plan-task
description: >-
  Stage 2 (Plan): turns an agreed design into a vertical-slice, TDD-driven
  implementation plan saved to `plans/YYYY-MM-DD-<feature-slug>.md` with
  cumulative per-phase test gates. Trigger on "create a plan", "split into
  phases", or `/plan-task`.
---

# Stage 2 — Phased TDD Plan (`plan-task`)

Turn an agreed design (from `brainstorm-task` or a `brief.md` if present) into a vertical-slice implementation plan using [resources/plan-template.md](./resources/plan-template.md).

> **Routing:** Coordinator follows `agent-link` role and transport rules. Assigned workers return their result directly. Do not swap assigned roles without explicit user authorization.

## Core Rules

1. **Clear design first:** If problem, approach, performance bounds, or edge cases are still open, run `brainstorm-task` checks (or confirm with the user) before slicing phases. Section 1 must include a **Mermaid workflow chart** (happy, branch, and failure/recovery paths) and a **Design Trade-off Matrix** (2–3 options including *"do nothing"*).
2. **Dual-audience wording:** Plain language first (engineering term in parentheses) for goals, trade-offs, and summaries; exact file paths, symbols, contracts, failure modes, and test commands for coders.
3. **Vertical slices:** Each phase delivers one complete end-to-end feature (logic + storage/IPC + UI + tests) with checkout-verified file paths and symbols.
4. **TDD inside Phase 1 (and each logic slice):** Define stubs → **Red** (failing happy + edge unit tests) → **Green & Refactor** before wiring storage/IPC/UI. Skip only for zero-logic tasks (state why).
5. **Cumulative test gate per phase:** Exact test command for the new feature plus prior features, with pass criteria.
6. **Concurrent updates (shared state/devices only):** Show the naive-overwrite race, chosen strategy (e.g., CAS + 3-way merge or TTL lease), and compact strategy table.
7. **Parallelize independent work:** When tasks have disjoint literal `files` and no dependency, emit separate `roadmap.json` entries with `after: []` (separate git worktrees when landing separate commits; max 2 active writers; never build while another agent edits that worktree).
8. **Output path:** Save to `plans/YYYY-MM-DD-<feature-slug>.md` with ISO-8601 `created_at` frontmatter.

## Workflow

1. Consume `brief.md` (if present) and verify exact file paths, symbols, and test commands in the repo.
2. Fill [resources/plan-template.md](./resources/plan-template.md) and write the plan file.
3. Link the plan. Stop at the draft for plan-only requests; for rollouts, route the same plan through **Stage 3 (`review-plan`)** and require `APPROVE` before **Phase 1 (TDD)**. Optionally offer `playground` (`/playground`) for HTML preview (a preview alone does not grant approval; `render_preview.py` renders a single `.md` file as one tab, or a `plans/<slug>/` directory with `plan.md` + `phase-*.md` as multi-tab).
