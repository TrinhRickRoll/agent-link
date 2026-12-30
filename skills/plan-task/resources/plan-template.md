---
title: "<Feature / Task Title>"
created_at: "<YYYY-MM-DDTHH:mm:ssZ>"
status: draft
feature_type: logic | ui | infra | refactor
branch: "<branch-name-or-tbd>"
---

# Implementation Plan: <Feature / Task Title>

## 1. Brainstorm Summary (Agreed Design)
- **Problem Statement:** <1–2 sentence summary of the validated problem>
- **Success Criteria:**
  - [ ] <Measurable outcome 1>
  - [ ] <Measurable outcome 2>
- **Non-Goals (Out of Scope):**
  - <Explicitly excluded items>
- **Chosen Approach & Logic Flow:**
  - <Summary of chosen option and data flow across target symbols/files>
- **Workflow Chart (Required):**

```mermaid
flowchart TD
  Start["Input / Trigger"] --> Validate{"Valid?"}
  Validate -- "No" --> HandleErr["Error / Fallback Path"]
  Validate -- "Yes" --> Process["Core Logic (Target Symbol)"]
  Process --> Persist["Storage / IPC / State Update"]
  Persist --> Done["Output / User Feedback"]
```

*(Replace with the actual happy path, key decision branches, and failure/recovery paths for this feature.)*

- **Design Trade-off Matrix (Required):**

| Option | Approach Summary | Effort | Risk | Complexity / Maintenance | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Do nothing | Keep current behavior | None | `<Cost of inaction>` | None | Rejected |
| Option A | `<Recommended pragmatic approach>` | `<Low/Med/High>` | `<Low/Med/High>` | `<Low/Med/High>` | **Selected** |
| Option B | `<Scrappy or alternative approach>` | `<Low/Med/High>` | `<Low/Med/High>` | `<Low/Med/High>` | Rejected |

- **Performance Bounds:**
  - <Query limits, indexing, batching, caching, or timeout constraints>
- **Key Edge Cases to Cover in Tests:**
  - `<Edge case 1>`: <Expected handling>
  - `<Edge case 2>`: <Expected handling>

---

## 2. Concurrent Updates (2+ People Editing at the Same Time)
*(Required whenever a feature touches shared remote files, shared state, databases, or physical/remote devices that 2+ people can update concurrently. Omit with a one-line note only if strictly single-user local state.)*

- **Naive Overwrite Race Condition (Rejected):** <Describe how User A and User B read state v1, edit concurrently, and the second write silently drops the first write's changes.>
- **Chosen Strategy:** <e.g., atomic Compare-and-Replace / CAS + 3-way merge with tombstones for shared files/records; short TTL lease + live snapshot recheck for exclusive devices/resources.>
- **Strategy Comparison:**

| Strategy | Lost Updates? | Extra Infra | UX: Non-Overlapping Edits | UX: Same-Item Conflict | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Naive last-write-wins overwrite | Yes | None | Silent data loss | Silent data loss | Rejected |
| `<Alternative strategy>` | `<Yes/No>` | `<Cost>` | `<UX>` | `<UX>` | `<Rejected/Backup>` |
| `<Chosen strategy>` | No | `<Cost>` | Auto-merged cleanly | Explicit conflict prompt / retry | **Selected** |

---

## 3. Phased Implementation (One Phase = One Complete Feature)

> [!IMPORTANT]
> **Vertical-Slice & Phase Gate Rule:** Each phase delivers one complete, shippable, end-to-end feature (core logic + storage/IPC + UI + tests)—not horizontal layers. Enforce strict TDD (Red → Green → Refactor) inside Phase 1 and each feature's logic slice, and pass each phase's cumulative test gate before starting the next feature.

### Phase 1: <Complete Feature 1 Name>
*(End-to-end vertical slice: logic via TDD + storage/IPC + UI + tests)*
- **Objective:** Deliver <Feature 1> end-to-end so it is independently usable and verified.
- **Target Files / Symbols:**
  - `<path/to/test_file>`
  - `<path/to/logic_file>`
  - `<path/to/storage_or_ipc_file>`
  - `<path/to/ui_file>`
- **Tasks:**
  - [ ] Define types, interfaces, and function stubs.
  - [ ] **Red:** Write failing unit tests for the happy path and edge cases (null/invalid input, boundaries, error states, concurrent conflicts if applicable).
  - [ ] **Green & Refactor:** Implement core logic until all Phase 1 unit tests pass.
  - [ ] Wire storage/IPC (with performance bounds and concurrency safeguards) and UI for this feature.
  - [ ] Add integration/UI tests verifying end-to-end behavior for Feature 1.
- **Phase 1 Test Gate:**
  - **Command:** `<unit + integration test command for Phase 1>`
  - **Pass Criteria:** 100% of Feature 1 happy-path, edge-case, and end-to-end tests pass.

### Phase 2: <Complete Feature 2 Name>
*(End-to-end vertical slice: logic via TDD + storage/IPC + UI + tests)*
- **Objective:** Deliver <Feature 2> end-to-end on top of Phase 1.
- **Target Files / Symbols:**
  - `<path/to/test_file>`
  - `<path/to/logic_file>`
  - `<path/to/storage_or_ipc_file>`
  - `<path/to/ui_file>`
- **Tasks:**
  - [ ] **Red:** Write failing unit tests for Feature 2 logic and edge cases.
  - [ ] **Green & Refactor:** Implement Feature 2 logic to pass unit tests.
  - [ ] Wire storage/IPC and UI for Feature 2.
  - [ ] Add integration/UI tests covering Feature 2 end-to-end.
- **Phase 2 Test Gate (Cumulative):**
  - **Command:** `<test command running Phase 2 + Phase 1 tests>`
  - **Pass Criteria:** Phase 2 tests and Phase 1 tests pass with zero regressions.

### Phase 3: <Complete Feature 3 / Hardening & Final Verification>
- **Objective:** Deliver <Feature 3> end-to-end (or finalize production safety, observability, and backward compatibility across all callers).
- **Target Files / Symbols:**
  - `<path/to/feature_or_logging_file>`
- **Tasks:**
  - [ ] **Red / Green / Refactor:** Complete any remaining feature logic via TDD and wire storage/IPC/UI.
  - [ ] Add structured logging / metrics for failure modes, conflicts, and timeouts.
  - [ ] Verify backward compatibility with existing callers and safe rollback path (if applicable).
- **Phase 3 Test Gate (Cumulative):**
  - **Command:** `<full test suite + linter/typecheck command>`
  - **Pass Criteria:** Full test suite, type checks, and caller compatibility checks pass.
