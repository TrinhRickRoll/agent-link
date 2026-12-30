---
name: brainstorm-task
description: >-
  Stage 1 (Scope & Design): clarifies the problem, scouts the codebase execution
  path, compares 2–3 approaches, and stress-tests performance and edge cases
  before planning. Does not slice phases or write code. Trigger on "brainstorm",
  "scope this", "think through a feature", or `/brainstorm-task`.
---

# Stage 1 — Scope & Design (`brainstorm-task`)

Clarify the problem and lock in one design direction before planning. Do **not** slice phases or write code.

> **Routing:** Coordinator follows `agent-link` role and transport rules. Assigned workers return their result directly.

## Workflow

1. **Scout the execution path:** locate target symbols (project map, memory, targeted search); trace **callers**, **callees/dependencies**, and **prior art**.
2. **Define the problem:** restate the pain point in 1–2 sentences, success criteria, and explicit **non-goals**. If load-bearing unknowns remain after scouting, ask one batched round via `ask_question`.
3. **Compare 2–3 options:** pragmatic (usually recommended), simpler/scrappy, and alternative/long-term (if applicable). Show the input → processing → output flow for the recommended option.
4. **Stress-test:**
   - **Performance/scale:** heaviest operation ($N+1$, loops, network, payload) and how to bound it.
   - **Edge cases/failures:** null/empty/malformed input, concurrency/idempotency, downstream timeout/partial failure.
5. **Hand off:** record the chosen design. Stop here if brainstorming only; proceed to `plan-task` if planning was already requested (otherwise ask before starting).
