# Shared Cross-Agent Skills (`~/.agents/skills/`)

Canonical skill hub shared across Antigravity/Gemini (`~/.gemini/config/skills`), Claude Code (`~/.claude/skills`), and Codex (`~/.codex/skills`) via per-skill symlinks.

Each skill owns one distinct stage or cross-cutting utility:

## 4-Stage Delivery Pipeline

1. **`brainstorm-task`** (Stage 1 — Scope & Design) — Clarify the problem, scout execution paths, compare 2–3 options, and stress-test performance and edge cases.
2. **`plan-task`** (Stage 2 — Plan) — Turn the agreed design into a vertical-slice TDD plan in `plans/YYYY-MM-DD-<slug>.md` with cumulative phase test gates.
3. **`review-plan`** (Stage 3 — Plan Review) — 4-axis adversarial review before coding with `file:line` evidence, options per issue, and read-only fact-checking.
4. **`playground`** (Stage 4 — Preview) — Render `.md` files or phased plan dirs to HTML with Mermaid, KaTeX, diagnostics, and a copy-back prompt composer.

## Helpers

5. **`find-docs`** — Current library/SDK/CLI docs via Context7 (`npx ctx7@latest`, max 3 calls).
6. **`agent-link`** — Multi-CLI message channel and native-first worker routing rules (Herdr panes for cross-CLI handoffs).

## Archived

Retired skills (`interview`, `md-html-preview`, `plan-preview`) and old nested duplicates are stored in `.archive/`.
