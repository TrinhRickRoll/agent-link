---
title: "<Feature / Task Title>"
created_at: "<YYYY-MM-DDTHH:mm:ssZ>"
status: draft
feature_type: logic | ui | infra | refactor
branch: "<branch-name-or-tbd>"
---

# Brainstorm & Phased TDD Plan: <Feature / Task Title>

## 1. Problem Validation (The "Why" & "What")
- **Problem Statement:** <What exact user or system problem are we solving?>
- **Success Criteria:**
  - [ ] <Measurable outcome 1>
  - [ ] <Measurable outcome 2>
- **Non-Goals (Out of Scope):**
  - <What we are explicitly NOT building in this task>

## 2. Codebase Scout & Core Logic (The "How")
- **Existing Execution Path:**
  - **Target Symbols / Files:** <Files and functions involved>
  - **Upstream Callers:** <Who calls this?>
  - **Downstream Callees & Dependencies:** <What does this call or depend on?>
- **Proposed Logic & Data Flow:**
  - <Step-by-step data flow from input to output>
- **Trade-offs Considered:**
  - *Option A (Chosen - Pragmatic):* <Summary & why>
  - *Option B (Alternative):* <Summary & why rejected>

## 3. Performance & Scale Analysis
- **Bottlenecks / Heaviest Operations:** <DB queries, loops, external API calls, payload size>
- **Bounds & Mitigations:** <Pagination, indexing, caching, batching, or complexity bounds>

## 4. Failure Modes & Edge Cases ("What Could Go Wrong?")
| Scenario / Edge Case | Impact | Handling Strategy |
| :--- | :--- | :--- |
| Null / empty / malformed input | <Impact> | <Validation / fallback> |
| Duplicate request / concurrency | <Impact> | <Idempotency / locking> |
| Downstream timeout / partial failure | <Impact> | <Retry / rollback / circuit breaker> |

## 5. Phased Implementation & TDD Breakdown

> [!IMPORTANT]
> **Execution Rule:** Do not advance to Phase $N+1$ until all tests and verification checks for Phase $N$ pass.

### Phase 1: TDD Foundation & Core Logic Contracts
*(Mandatory first phase for logic features: write failing tests that define expected behavior and edge cases before/with core domain logic)*
- **Goal:** Define contracts/interfaces and write failing unit tests covering happy paths and edge cases from Section 4.
- **Tasks:**
  - [ ] Define data types / interfaces / function signatures (stubs).
  - [ ] Write failing unit tests for happy-path logic.
  - [ ] Write failing unit tests for edge cases (nulls, boundaries, errors).
  - [ ] Implement core domain logic to turn Phase 1 tests green.
- **Phase 1 Verification (TDD Gate):**
  - **Test Command:** `<test command>`
  - **Expected Result:** Red $\rightarrow$ Green for all core logic unit tests.

### Phase 2: Integration & Persistence / Wiring
- **Goal:** Connect the tested core logic to storage, external services, or upstream handlers.
- **Tasks:**
  - [ ] Implement repository / service / API wiring.
  - [ ] Add performance safeguards (indexes, query bounds, timeouts).
- **Phase 2 Verification:**
  - **Test Command:** `<integration test command>`
  - **Expected Result:** All integration tests and Phase 1 regression tests pass.

### Phase 3: Delivery, Observability & Rollout
- **Goal:** Ensure production safety, logging/metrics, and backward compatibility.
- **Tasks:**
  - [ ] Add structured error logging / metrics for failure paths.
  - [ ] Verify backward compatibility / feature flag toggle (if applicable).
- **Phase 3 Verification:**
  - **Test Command:** `<full test suite / lint / build command>`
  - **Expected Result:** Zero regressions across callers and callees; ready for PR.
