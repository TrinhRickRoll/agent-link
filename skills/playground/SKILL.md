---
name: playground
description: >-
  Stage 4 (Preview): converts `.md` files or phased plan directories
  (`plan.md` + `phase-*.md` / `stage-*.md`) into HTML previews with Mermaid
  charts, GFM tables, KaTeX math, diagnostics, and a copy-back prompt composer.
  Also builds custom interactive HTML playgrounds with transparent, minimal
  styling. Trigger on `/playground`, "preview markdown", "md to html",
  "preview chart", "plan preview", "visualize phases", or "fix diagram error".
---

# Stage 4 — Preview & Interactive Playground (`playground`)

One preview skill for Markdown files, phased plan directories, and custom interactive HTML playgrounds. Every output uses `background: transparent`, hairline borders, minimal typography, and subtle motion. *(Outputs a single HTML file; Mermaid and KaTeX require browser access to CDN assets unless cached.)*

## Fast CLI (Preferred for `.md` & Plans)

Zero-dependency Python CLI (stdlib only):

```bash
# Single Markdown file -> <stem>-preview.html (one tab)
python3 ~/.agents/skills/playground/scripts/render_preview.py <file.md>

# Phased plan directory (plan.md + phase-*.md / stage-*.md) -> <dir>/preview.html (Overview + Phase tabs)
python3 ~/.agents/skills/playground/scripts/render_preview.py <plans/slug/>

# Validate only (writes nothing, exits non-zero on errors/strict warnings)
python3 ~/.agents/skills/playground/scripts/render_preview.py <target> --check-only --strict

# Generate custom output and open in browser
python3 ~/.agents/skills/playground/scripts/render_preview.py <target> -o <out.html> --title "Title" --open
```

## Fix Loop (Error Text → Fix → Re-run)

The CLI prints structured diagnostics to `stderr` with exact line numbers and fix hints:

```text
ERROR: line 42: Unknown Mermaid diagram type 'badtype' | fix: Start with a supported type such as flowchart, sequenceDiagram, pie, xychart-beta, or stateDiagram-v2
WARN:  line 18: Table row has 4 cells, expected 3 | fix: Align column separators ('|') with the header row
```

1. Read each `ERROR:` (and `WARN:` with `--strict`) line.
2. Fix the source Markdown or Mermaid block directly.
3. Re-run `render_preview.py` until exit code is `0`.
4. Runtime Mermaid parse errors inside the browser appear inline with a **Copy Error** button and are automatically included in the bottom **Copy Prompt** composer.

## Interactive Copy-Back Prompt Bar

Every generated HTML includes a collapsible **Prompt Composer** bar with:
- Layout controls (reading density, font scale) that update the preview live
- Per-section/phase quick feedback actions (`Approve`, `Revise`, `Question`) + note box
- Live compiled prompt output combining notes and any Mermaid runtime errors
- **Copy Prompt** button to paste adjustments directly back into the agent dialog

## Custom Interactive Playgrounds (No Source `.md`)

When the user wants a bespoke interactive UI (design explorer, data/regex explorer, concept/code map, diff/doc critique) rather than converting an existing `.md`:
1. Generate a single self-contained HTML file with inline CSS/JS and zero external dependencies.
2. Follow the same visual rules:
   - **No background color**: `background: transparent` on all containers, cards, controls, inputs, code blocks, and buttons. Use `1px solid` hairline borders, spacing, typography weight, and underline indicators.
   - **Minimal & animated**: smooth `fade + translateY` panel transitions, animated active tab underlines, subtle hover/press feedback, and `@media (prefers-reduced-motion: reduce)`.
   - **Controls + live preview + compiled prompt output** with a **Copy Prompt** button.

## Plan Mode Contract

For phased plan directories (`plans/<slug>/plan.md` + `phase-*.md` or `stage-*.md`):
- Tab 1 (`Overview`) renders `plan.md`.
- Tabs `Phase 1..N` render each phase/stage file with lazy Mermaid rendering (`startOnLoad: false`).
- Validate the output HTML with:

```bash
python3 ~/.agents/skills/playground/scripts/validate_preview.py <output.html>
```

## Supported Markdown & Mermaid

- Headings (`#`–`######`) with sticky TOC navigation
- GFM tables with column alignment (`:---`, `:---:`, `---:`)
- Fenced code blocks (` ```lang `) with copy buttons
- Mermaid diagrams/charts (` ```mermaid `): `flowchart`, `graph`, `sequenceDiagram`, `classDiagram`, `stateDiagram`, `stateDiagram-v2`, `erDiagram`, `gantt`, `pie`, `xychart-beta`, `gitGraph`, `mindmap`, `timeline`, `journey`, `quadrantChart`, `requirementDiagram`, `C4Context`, `sankey-beta`, `block-beta`, `kanban`, `architecture-beta`
- KaTeX math (`$...$` and `$$...$$`, skipped inside `pre`/`code`)
- Task lists (`- [ ]` / `- [x]`), unordered/ordered lists, blockquotes, horizontal rules
