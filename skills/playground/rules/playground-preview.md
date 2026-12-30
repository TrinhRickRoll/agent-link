---
description: Trigger the unified playground skill for Markdown/plan HTML previews, Mermaid charts, and interactive copy-back UIs.
---

# Playground Preview Rule

When the user asks to convert Markdown to HTML, preview a plan/chart/diagram, fix a Mermaid error, or build an interactive HTML playground:

1. Activate the `playground` skill (`~/.agents/skills/playground/SKILL.md`).
2. Prefer the zero-dependency CLI for existing `.md` files or phased plan directories:
   - `python3 ~/.agents/skills/playground/scripts/render_preview.py <file.md | plans/slug/>`
   - Fix any `ERROR:` lines (and `WARN:` when strict) until exit code is `0`.
   - Validate generated HTML with `python3 ~/.agents/skills/playground/scripts/validate_preview.py <output.html>`.
3. For custom interactive HTML playgrounds, keep **no background color** (`background: transparent`), hairline borders, subtle purposeful animation (`prefers-reduced-motion` aware), and a **Copy prompt** output composer.
