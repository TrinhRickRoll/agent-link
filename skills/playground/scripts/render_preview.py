#!/usr/bin/env python3
"""Zero-dependency Markdown / phased-plan -> minimal, no-background, animated HTML preview."""

from __future__ import annotations

import argparse
import html
import re
import sys
import webbrowser
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

VOID_TAGS = {
    "meta", "link", "br", "hr", "img", "input", "source",
    "area", "base", "col", "embed", "param", "track", "wbr",
}

MERMAID_HEADERS = {
    "flowchart", "graph", "sequenceDiagram", "classDiagram",
    "stateDiagram", "stateDiagram-v2", "erDiagram", "gantt",
    "pie", "xychart-beta", "gitGraph", "mindmap", "timeline",
    "journey", "quadrantChart", "requirementDiagram",
    "C4Context", "C4Container", "C4Component", "C4Dynamic", "C4Deployment",
    "sankey-beta", "block-beta", "zenuml", "packet-beta",
    "kanban", "architecture-beta",
}

UNQUOTED_LABEL_RE = re.compile(r'([A-Za-z0-9_-]+)\[([^"\[\]\n]+)\]')
SPECIAL_LABEL_CHARS = set("(){}:/&<>")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
UL_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
TASK_RE = re.compile(r"^\[([ xX])\]\s+(.*)$")
OL_RE = re.compile(r"^(\s*)\d+\.\s+(.*)$")
BLOCKQUOTE_RE = re.compile(r"^>\s?(.*)$")
ALIGN_CELL_RE = re.compile(r"^:?-{3,}:?$")


@dataclass
class Diagnostic:
    level: str
    line: int
    message: str
    fix: str
    source: str = ""

    def format(self) -> str:
        prefix = f"{self.source}:" if self.source else ""
        return f"{self.level}: {prefix}line {self.line}: {self.message} | fix: {self.fix}"


@dataclass
class TabDoc:
    tab_id: str
    label: str
    source_name: str
    body_html: str
    toc: list[tuple[int, str, str]]


def slugify(text: str, seen: dict[str, int]) -> str:
    clean = re.sub(r"<[^>]+>", "", text)
    clean = re.sub(r"[^a-zA-Z0-9\s-]", "", clean).strip().lower()
    slug = re.sub(r"[\s-]+", "-", clean) or "section"
    count = seen.get(slug, 0)
    seen[slug] = count + 1
    return f"{slug}-{count}" if count else slug


def render_inline(text: str) -> str:
    placeholders: dict[str, str] = {}

    def stash(value: str) -> str:
        key = f"\x00PH{len(placeholders)}\x00"
        placeholders[key] = value
        return key

    text = re.sub(r"`([^`]+)`", lambda m: stash(f"<code>{html.escape(m.group(1))}</code>"), text)
    text = re.sub(
        r"(?<!\$)\$(?!\s|\$)([^$\n]+?)(?<!\s)\$(?!\$)",
        lambda m: stash(f"${html.escape(m.group(1))}$"),
        text,
    )
    text = html.escape(text, quote=False)
    text = re.sub(
        r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)",
        lambda m: f'<img src="{html.escape(m.group(2), quote=True)}" alt="{html.escape(m.group(1), quote=True)}" loading="lazy">',
        text,
    )
    text = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: f'<a href="{html.escape(m.group(2), quote=True)}">{m.group(1)}</a>',
        text,
    )
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", text)
    text = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"(?<!_)_([^_\n]+)_(?!_)", r"<em>\1</em>", text)

    for key, value in placeholders.items():
        text = text.replace(key, value)
    return text


def split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(stripped):
        ch = stripped[i]
        if ch == "\\" and i + 1 < len(stripped) and stripped[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def is_table_separator(line: str) -> list[str] | None:
    if "|" not in line and "-" not in line:
        return None
    cells = split_table_row(line)
    if not cells or not all(ALIGN_CELL_RE.match(c) for c in cells):
        return None
    return [
        "center" if (c.startswith(":") and c.endswith(":")) else ("right" if c.endswith(":") else "left")
        for c in cells
    ]


def lint_mermaid(block_lines: list[str], start_line: int, source: str, diags: list[Diagnostic]) -> None:
    non_empty = [
        (start_line + idx, raw.strip())
        for idx, raw in enumerate(block_lines, start=1)
        if raw.strip() and not raw.strip().startswith("%%")
    ]
    if not non_empty:
        diags.append(
            Diagnostic(
                "ERROR", start_line, "Empty Mermaid diagram block",
                "Add a valid diagram header (e.g. 'flowchart LR') or remove the block", source,
            )
        )
        return

    header_line, header_text = non_empty[0]
    first_token = header_text.split()[0]
    if first_token not in MERMAID_HEADERS:
        diags.append(
            Diagnostic(
                "ERROR", header_line, f"Unknown Mermaid diagram type '{first_token}'",
                "Start with flowchart, sequenceDiagram, pie, xychart-beta, stateDiagram-v2, etc.", source,
            )
        )

    for lineno, stripped in non_empty:
        if stripped.count('"') % 2 != 0:
            diags.append(
                Diagnostic(
                    "ERROR", lineno, f"Unbalanced double quote in Mermaid line: {stripped}",
                    "Close the double quote on this line", source,
                )
            )
        for match in UNQUOTED_LABEL_RE.finditer(stripped):
            node_id, label = match.group(1), match.group(2)
            if any(ch in SPECIAL_LABEL_CHARS for ch in label):
                diags.append(
                    Diagnostic(
                        "WARN", lineno, f"Unquoted Mermaid label contains special chars: {node_id}[{label}]",
                        f'Wrap label in double quotes: {node_id}["{label}"]', source,
                    )
                )


def parse_markdown(
    md_text: str, source_name: str = "", id_prefix: str = ""
) -> tuple[str, list[tuple[int, str, str]], dict[str, int], list[Diagnostic]]:
    lines = md_text.splitlines()
    out: list[str] = []
    toc: list[tuple[int, str, str]] = []
    diags: list[Diagnostic] = []
    seen_slugs: dict[str, int] = {}
    stats = {"mermaid": 0, "tables": 0, "code_blocks": 0, "math_blocks": 0}

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        lineno = i + 1

        if not line.strip():
            i += 1
            continue

        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(2)
            fence_char = marker[0]
            fence_len = len(marker)
            info = fence_match.group(3).strip()
            lang = info.split()[0].lower() if info else ""
            block_lines: list[str] = []
            i += 1
            closed = False
            while i < n:
                end_match = FENCE_RE.match(lines[i])
                if (
                    end_match
                    and end_match.group(2)[0] == fence_char
                    and len(end_match.group(2)) >= fence_len
                    and not end_match.group(3).strip()
                ):
                    closed = True
                    i += 1
                    break
                block_lines.append(lines[i])
                i += 1
            if not closed:
                diags.append(
                    Diagnostic(
                        "ERROR", lineno, f"Unclosed fenced code block ({marker}{info})",
                        f"Add a closing '{marker}' line", source_name,
                    )
                )
            if lang == "mermaid":
                stats["mermaid"] += 1
                lint_mermaid(block_lines, lineno, source_name, diags)
                raw = html.escape("\n".join(block_lines), quote=False)
                out.append(
                    f'<figure class="diagram-card" data-source="{html.escape(source_name, quote=True)}" data-source-line="{lineno}">'
                    f'<div class="mermaid">{raw}</div>'
                    f'<div class="mermaid-error" hidden></div>'
                    f"</figure>"
                )
            else:
                stats["code_blocks"] += 1
                code_escaped = html.escape("\n".join(block_lines), quote=False)
                lang_label = html.escape(lang or "text", quote=True)
                cls = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
                out.append(
                    f'<div class="code-wrap">'
                    f'<div class="code-bar"><span>{lang_label}</span>'
                    f'<button type="button" class="btn-ghost" data-copy-code>Copy</button></div>'
                    f"<pre><code{cls}>{code_escaped}</code></pre>"
                    f"</div>"
                )
            continue

        if line.strip().startswith("$$"):
            stats["math_blocks"] += 1
            stripped = line.strip()
            if stripped.endswith("$$") and len(stripped) > 4:
                out.append(f'<div class="math-block">{html.escape(stripped, quote=False)}</div>')
                i += 1
                continue
            math_lines = [line]
            i += 1
            closed = False
            while i < n:
                math_lines.append(lines[i])
                if lines[i].strip().endswith("$$"):
                    closed = True
                    i += 1
                    break
                i += 1
            if not closed:
                diags.append(
                    Diagnostic("ERROR", lineno, "Unclosed display math block ($$)", "Add a closing '$$' line", source_name)
                )
            out.append(f'<div class="math-block">{html.escape(chr(10).join(math_lines), quote=False)}</div>')
            continue

        heading_match = HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            raw_title = heading_match.group(2).strip()
            slug = f"{id_prefix}{slugify(raw_title, seen_slugs)}"
            if level <= 3:
                toc.append((level, slug, raw_title))
            out.append(f'<h{level} id="{slug}">{render_inline(raw_title)}</h{level}>')
            i += 1
            continue

        if HR_RE.match(line):
            out.append("<hr>")
            i += 1
            continue

        if "|" in line and i + 1 < n:
            aligns = is_table_separator(lines[i + 1])
            if aligns is not None:
                stats["tables"] += 1
                header_cells = split_table_row(line)
                if len(header_cells) != len(aligns):
                    diags.append(
                        Diagnostic(
                            "WARN", lineno,
                            f"Table header has {len(header_cells)} cells, separator has {len(aligns)}",
                            "Match '|' columns between header and separator rows", source_name,
                        )
                    )
                col_count = len(aligns)
                thead = "".join(
                    f'<th style="text-align:{aligns[idx] if idx < col_count else "left"}">{render_inline(cell)}</th>'
                    for idx, cell in enumerate(header_cells)
                )
                body_rows: list[str] = []
                i += 2
                while i < n and lines[i].strip() and "|" in lines[i]:
                    row_cells = split_table_row(lines[i])
                    if len(row_cells) != col_count:
                        diags.append(
                            Diagnostic(
                                "WARN", i + 1,
                                f"Table row has {len(row_cells)} cells, expected {col_count}",
                                "Align '|' separators with the header row", source_name,
                            )
                        )
                    tds = "".join(
                        f'<td style="text-align:{aligns[idx] if idx < col_count else "left"}">{render_inline(cell)}</td>'
                        for idx, cell in enumerate(row_cells)
                    )
                    body_rows.append(f"<tr>{tds}</tr>")
                    i += 1
                out.append(
                    f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead>'
                    f'<tbody>{"".join(body_rows)}</tbody></table></div>'
                )
                continue

        if BLOCKQUOTE_RE.match(line):
            quote_lines: list[str] = []
            while i < n:
                bm = BLOCKQUOTE_RE.match(lines[i])
                if not bm:
                    break
                quote_lines.append(bm.group(1))
                i += 1
            inner_html, _, inner_stats, inner_diags = parse_markdown(
                "\n".join(quote_lines), source_name=source_name, id_prefix=f"{id_prefix}q-"
            )
            for k in stats:
                stats[k] += inner_stats[k]
            for d in inner_diags:
                diags.append(Diagnostic(d.level, lineno + d.line - 1, d.message, d.fix, d.source))
            out.append(f"<blockquote>{inner_html}</blockquote>")
            continue

        if UL_RE.match(line):
            items: list[str] = []
            while i < n:
                um = UL_RE.match(lines[i])
                if not um:
                    break
                item_text = um.group(2).strip()
                tm = TASK_RE.match(item_text)
                if tm:
                    checked = " checked" if tm.group(1).lower() == "x" else ""
                    items.append(
                        f'<li class="task-item"><input type="checkbox" disabled{checked}> {render_inline(tm.group(2))}</li>'
                    )
                else:
                    items.append(f"<li>{render_inline(item_text)}</li>")
                i += 1
            out.append(f'<ul>{"".join(items)}</ul>')
            continue

        if OL_RE.match(line):
            items = []
            while i < n:
                om = OL_RE.match(lines[i])
                if not om:
                    break
                items.append(f"<li>{render_inline(om.group(2).strip())}</li>")
                i += 1
            out.append(f'<ol>{"".join(items)}</ol>')
            continue

        para_lines: list[str] = []
        while i < n and lines[i].strip():
            cur = lines[i]
            if (
                HEADING_RE.match(cur)
                or FENCE_RE.match(cur)
                or HR_RE.match(cur)
                or BLOCKQUOTE_RE.match(cur)
                or UL_RE.match(cur)
                or OL_RE.match(cur)
                or cur.strip().startswith("$$")
                or ("|" in cur and i + 1 < n and is_table_separator(lines[i + 1]) is not None)
            ):
                break
            para_lines.append(cur.strip())
            i += 1
        out.append(f'<p>{render_inline(" ".join(para_lines))}</p>')

    return "\n".join(out), toc, stats, diags


class HtmlBalanceChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if not self.stack:
            raise AssertionError(f"Unexpected closing tag </{tag}>")
        top = self.stack.pop()
        if top != tag:
            raise AssertionError(f"Mismatched closing tag </{tag}>, expected </{top}>")


def discover_plan_files(plan_dir: Path) -> list[tuple[str, str, Path]]:
    items: list[tuple[str, str, Path]] = []
    plan_md = plan_dir / "plan.md"
    if plan_md.is_file():
        items.append(("overview", "Overview", plan_md))
    phase_files = sorted(
        list(plan_dir.glob("phase-*.md")) + list(plan_dir.glob("stage-*.md")),
        key=lambda p: p.name.lower(),
    )
    for idx, p in enumerate(phase_files, start=1):
        label = re.sub(r"^(phase|stage)-0*(\d+).*", lambda m: f"{m.group(1).title()} {m.group(2)}", p.stem, flags=re.I)
        items.append((f"phase-{idx}", label, p))
    if not items:
        md_files = sorted(plan_dir.glob("*.md"), key=lambda p: p.name.lower())
        for idx, p in enumerate(md_files, start=1):
            tid = "overview" if idx == 1 else f"tab-{idx}"
            items.append((tid, p.stem.replace("-", " ").title(), p))
    return items


def build_html(title: str, tabs: list[TabDoc], show_prompt: bool, is_plan: bool) -> str:
    safe_title = html.escape(title, quote=False)
    tab_buttons_html = ""
    if len(tabs) > 1 or is_plan:
        btns = []
        for idx, tab in enumerate(tabs):
            active = "true" if idx == 0 else "false"
            btns.append(
                f'<button type="button" role="tab" aria-selected="{active}" data-tab="{tab.tab_id}">'
                f"{html.escape(tab.label, quote=False)}</button>"
            )
        tab_buttons_html = (
            '<nav class="tablist-wrap" aria-label="Document sections">'
            '<div class="tablist" role="tablist">'
            + "".join(btns)
            + '<span class="tab-ink" aria-hidden="true"></span>'
            "</div></nav>"
        )

    panels_html = []
    for idx, tab in enumerate(tabs):
        hidden = "" if idx == 0 else " hidden"
        toc_items = "".join(
            f'<a class="toc-l{lvl}" href="#{slug}">{html.escape(re.sub(r"<[^>]+>", "", lbl), quote=False)}</a>'
            for lvl, slug, lbl in tab.toc
        )
        toc_block = f'<aside class="toc-col"><div class="toc-label">{html.escape(tab.source_name, quote=False)}</div><nav class="toc">{toc_items}</nav></aside>' if toc_items else ""
        panels_html.append(
            f'<section role="tabpanel" data-panel="{tab.tab_id}" data-label="{html.escape(tab.label, quote=True)}" '
            f'data-source="{html.escape(tab.source_name, quote=True)}"{hidden}>'
            f'<div class="panel-grid">{toc_block}<article class="prose">{tab.body_html}</article></div>'
            f"</section>"
        )

    prompt_html = ""
    if show_prompt:
        prompt_html = """
<footer class="composer" id="composer">
  <div class="composer-bar">
    <div class="composer-controls">
      <button type="button" class="btn-ghost" id="composer-toggle" aria-expanded="false">Prompt composer</button>
      <span class="status-dot" id="issue-count" hidden></span>
    </div>
    <div class="composer-controls">
      <label class="inline-ctrl"><span>Size</span><input type="range" id="font-size" min="13" max="18" value="15"></label>
      <button type="button" class="btn-ghost" data-density="compact">Compact</button>
      <button type="button" class="btn-ghost" data-density="default" aria-pressed="true">Default</button>
      <button type="button" class="btn-ghost" data-density="roomy">Roomy</button>
      <button type="button" class="btn-ghost" id="copy-prompt">Copy prompt</button>
    </div>
  </div>
  <div class="composer-drawer" id="composer-drawer">
    <div class="composer-inner">
      <div class="review-row">
        <span class="micro-label">Current tab feedback</span>
        <div class="review-actions">
          <button type="button" class="btn-ghost" data-verdict="Approve">Approve</button>
          <button type="button" class="btn-ghost" data-verdict="Revise">Revise</button>
          <button type="button" class="btn-ghost" data-verdict="Question">Question</button>
          <button type="button" class="btn-ghost" data-verdict="">Clear</button>
        </div>
      </div>
      <textarea id="feedback-note" rows="2" placeholder="Add a short note or adjustment for the current tab..."></textarea>
      <pre class="prompt-out" id="prompt-output"></pre>
    </div>
  </div>
</footer>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{safe_title}</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
  <style>
    :root {{
      --fg: #18181b;
      --fg-muted: rgba(24, 24, 27, 0.62);
      --line: rgba(24, 24, 27, 0.16);
      --line-strong: rgba(24, 24, 27, 0.42);
      --ease: cubic-bezier(0.22, 1, 0.36, 1);
      --font-size: 15px;
      --pad-y: 28px;
      --gap: 28px;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --fg: #f4f4f5;
        --fg-muted: rgba(244, 244, 245, 0.62);
        --line: rgba(244, 244, 245, 0.18);
        --line-strong: rgba(244, 244, 245, 0.48);
      }}
    }}
    * {{ box-sizing: border-box; }}
    html, body, header, nav, aside, main, section, article, footer,
    table, thead, tbody, tr, th, td, pre, code, blockquote,
    button, input, textarea, figure, .diagram-card, .code-wrap, .mermaid-error {{
      background: transparent;
      color: var(--fg);
    }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: var(--font-size);
      line-height: 1.65;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }}
    body[data-density="compact"] {{ --pad-y: 16px; --gap: 18px; line-height: 1.48; }}
    body[data-density="roomy"] {{ --pad-y: 40px; --gap: 40px; line-height: 1.8; }}
    .shell {{
      width: min(1160px, 100%);
      margin: 0 auto;
      padding: 20px 24px 0;
      flex: 1;
    }}
    .top-bar {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 16px;
      padding-bottom: 12px;
      border-bottom: 1px solid var(--line);
    }}
    .doc-title {{
      margin: 0;
      font-size: 1.15rem;
      font-weight: 600;
      letter-spacing: -0.01em;
    }}
    .micro-label {{
      font-size: 12px;
      color: var(--fg-muted);
      letter-spacing: 0.02em;
    }}
    .tablist-wrap {{
      border-bottom: 1px solid var(--line);
      overflow-x: auto;
    }}
    .tablist {{
      position: relative;
      display: flex;
      gap: 20px;
      padding: 4px 0;
    }}
    button[role="tab"] {{
      border: 0;
      padding: 10px 2px;
      font: inherit;
      font-size: 13px;
      color: var(--fg-muted);
      cursor: pointer;
      white-space: nowrap;
      transition: color 200ms var(--ease), transform 180ms var(--ease);
    }}
    button[role="tab"]:hover {{ color: var(--fg); }}
    button[role="tab"][aria-selected="true"] {{ color: var(--fg); font-weight: 600; }}
    .tab-ink {{
      position: absolute;
      bottom: -1px;
      left: 0;
      height: 1.5px;
      width: 0;
      background: var(--fg);
      transition: transform 280ms var(--ease), width 280ms var(--ease);
      pointer-events: none;
    }}
    main {{ padding: var(--pad-y) 0 48px; }}
    section[role="tabpanel"]:not([hidden]) {{
      animation: panelIn 320ms var(--ease) both;
    }}
    @keyframes panelIn {{
      from {{ opacity: 0; transform: translateY(8px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    .panel-grid {{
      display: grid;
      grid-template-columns: 200px minmax(0, 1fr);
      gap: var(--gap);
      align-items: start;
    }}
    .panel-grid:has(> :only-child) {{ grid-template-columns: minmax(0, 1fr); }}
    .toc-col {{
      position: sticky;
      top: 20px;
      border-right: 1px solid var(--line);
      padding-right: 14px;
    }}
    .toc-label {{
      font-size: 11px;
      color: var(--fg-muted);
      margin-bottom: 10px;
      word-break: break-all;
    }}
    nav.toc {{ display: flex; flex-direction: column; gap: 3px; }}
    nav.toc a {{
      text-decoration: none;
      color: var(--fg-muted);
      font-size: 12.5px;
      padding: 2px 0;
      transition: color 180ms var(--ease), transform 180ms var(--ease);
    }}
    nav.toc a:hover {{ color: var(--fg); transform: translateX(3px); }}
    nav.toc a.toc-l2 {{ padding-left: 10px; }}
    nav.toc a.toc-l3 {{ padding-left: 20px; font-size: 12px; }}
    .prose {{ min-width: 0; }}
    .prose > :first-child {{ margin-top: 0; }}
    h1, h2, h3, h4, h5, h6 {{
      line-height: 1.3;
      margin: 1.5em 0 0.55em;
      letter-spacing: -0.01em;
    }}
    h1, h2 {{ border-bottom: 1px solid var(--line); padding-bottom: 0.25em; }}
    p {{ margin: 0.7em 0; }}
    a {{ color: var(--fg); text-underline-offset: 3px; }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.88em;
      border: 1px solid var(--line);
      border-radius: 3px;
      padding: 0.08em 0.32em;
    }}
    .code-wrap {{
      border: 1px solid var(--line);
      border-radius: 6px;
      margin: 1.1em 0;
      overflow: hidden;
      transition: border-color 200ms var(--ease);
    }}
    .code-wrap:hover {{ border-color: var(--line-strong); }}
    .code-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 5px 12px;
      font-size: 11.5px;
      color: var(--fg-muted);
      border-bottom: 1px solid var(--line);
    }}
    pre {{
      margin: 0;
      padding: 12px 14px;
      overflow-x: auto;
      font-size: 0.86em;
    }}
    pre code {{ border: 0; padding: 0; }}
    .table-wrap {{ overflow-x: auto; margin: 1.1em 0; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92em; }}
    th, td {{ border-bottom: 1px solid var(--line); padding: 8px 10px; }}
    th {{ font-weight: 600; border-bottom: 1px solid var(--line-strong); }}
    tr {{ transition: opacity 160ms var(--ease); }}
    blockquote {{
      margin: 1em 0;
      padding: 0.1em 1em;
      border-left: 2px solid var(--line-strong);
      color: var(--fg-muted);
    }}
    .diagram-card {{
      margin: 1.2em 0;
      padding: 14px;
      border: 1px solid var(--line);
      border-radius: 6px;
      overflow-x: auto;
      transition: border-color 220ms var(--ease);
    }}
    .diagram-card:hover {{ border-color: var(--line-strong); }}
    .diagram-card .mermaid svg {{
      max-width: 100%;
      height: auto;
      animation: fadeIn 360ms var(--ease) both;
    }}
    @keyframes fadeIn {{
      from {{ opacity: 0; transform: scale(0.99); }}
      to {{ opacity: 1; transform: scale(1); }}
    }}
    .mermaid-error {{
      margin-top: 8px;
      padding: 10px 12px;
      border: 1px dashed var(--line-strong);
      border-radius: 4px;
      font-size: 12.5px;
      white-space: pre-wrap;
    }}
    .btn-ghost {{
      border: 1px solid var(--line);
      border-radius: 4px;
      padding: 3px 9px;
      font: inherit;
      font-size: 12px;
      color: var(--fg-muted);
      cursor: pointer;
      transition: color 180ms var(--ease), border-color 180ms var(--ease), transform 140ms var(--ease);
    }}
    .btn-ghost:hover {{ color: var(--fg); border-color: var(--line-strong); transform: translateY(-1px); }}
    .btn-ghost:active {{ transform: scale(0.96); }}
    .btn-ghost[aria-pressed="true"], .btn-ghost.is-active {{
      color: var(--fg);
      border-color: var(--fg);
    }}
    .task-item {{ list-style: none; margin-left: -1.2em; }}
    .math-block {{ overflow-x: auto; margin: 1em 0; }}
    hr {{ border: 0; border-top: 1px solid var(--line); margin: 2em 0; }}
    .composer {{
      position: sticky;
      bottom: 0;
      border-top: 1px solid var(--line);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
      padding: 10px 24px;
    }}
    .composer-bar {{
      width: min(1160px, 100%);
      margin: 0 auto;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .composer-controls {{ display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }}
    .inline-ctrl {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--fg-muted); }}
    .inline-ctrl input[type="range"] {{ width: 72px; accent-color: var(--fg); }}
    .status-dot {{ font-size: 12px; color: var(--fg-muted); }}
    .composer-drawer {{
      width: min(1160px, 100%);
      margin: 0 auto;
      display: grid;
      grid-template-rows: 0fr;
      opacity: 0;
      transition: grid-template-rows 300ms var(--ease), opacity 240ms var(--ease), margin-top 240ms var(--ease);
    }}
    .composer-drawer.open {{
      grid-template-rows: 1fr;
      opacity: 1;
      margin-top: 10px;
    }}
    .composer-inner {{ overflow: hidden; display: flex; flex-direction: column; gap: 8px; }}
    .review-row {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }}
    .review-actions {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    textarea {{
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 4px;
      padding: 8px 10px;
      font: inherit;
      font-size: 13px;
      resize: vertical;
      transition: border-color 180ms var(--ease);
    }}
    textarea:focus {{ outline: none; border-color: var(--fg); }}
    .prompt-out {{
      border: 1px solid var(--line);
      border-radius: 4px;
      padding: 8px 10px;
      max-height: 110px;
      font-size: 12px;
      color: var(--fg-muted);
      white-space: pre-wrap;
    }}
    @media (max-width: 820px) {{
      .panel-grid {{ grid-template-columns: 1fr; }}
      .toc-col {{ position: static; border-right: 0; border-bottom: 1px solid var(--line); padding: 0 0 12px; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{ animation: none !important; transition: none !important; scroll-behavior: auto !important; }}
    }}
  </style>
</head>
<body data-density="default">
  <div class="shell">
    <header class="top-bar">
      <h1 class="doc-title">{safe_title}</h1>
      <span class="micro-label">{len(tabs)} view(s)</span>
    </header>
    {tab_buttons_html}
    <main>
      {"".join(panels_html)}
    </main>
  </div>
  {prompt_html}
  <script>
    (function () {{
      var title = {repr(title)};
      var state = {{ activeTab: null, feedback: {{}}, errors: [] }};
      var tabBtns = Array.prototype.slice.call(document.querySelectorAll('button[role="tab"]'));
      var panels = Array.prototype.slice.call(document.querySelectorAll('section[role="tabpanel"]'));
      var ink = document.querySelector('.tab-ink');

      function updateInk(btn) {{
        if (!ink || !btn) return;
        ink.style.width = btn.offsetWidth + 'px';
        ink.style.transform = 'translateX(' + btn.offsetLeft + 'px)';
      }}

      function flashCopied(btn, label) {{
        var prev = btn.textContent;
        btn.textContent = label || 'Copied';
        setTimeout(function () {{ btn.textContent = prev; }}, 1200);
      }}

      async function renderMermaidIn(panel) {{
        if (!window.mermaid || !panel) return;
        var nodes = panel.querySelectorAll('.diagram-card .mermaid:not([data-rendered])');
        for (var i = 0; i < nodes.length; i++) {{
          var node = nodes[i];
          node.setAttribute('data-rendered', '1');
          var card = node.closest('.diagram-card');
          var line = card.getAttribute('data-source-line') || '?';
          var srcFile = card.getAttribute('data-source') || title;
          var src = node.textContent;
          var uid = 'm-' + Math.random().toString(36).slice(2, 9);
          try {{
            var out = await mermaid.render(uid, src);
            node.innerHTML = out.svg;
          }} catch (err) {{
            var msg = 'Mermaid error (' + srcFile + ':' + line + '): ' + (err && err.message ? err.message : String(err));
            state.errors.push(msg);
            var errBox = card.querySelector('.mermaid-error');
            errBox.hidden = false;
            errBox.textContent = msg + '\\n';
            var copyBtn = document.createElement('button');
            copyBtn.type = 'button';
            copyBtn.className = 'btn-ghost';
            copyBtn.textContent = 'Copy error';
            copyBtn.addEventListener('click', (function (text, b) {{
              return function () {{ navigator.clipboard.writeText(text).then(function () {{ flashCopied(b); }}); }};
            }})(msg, copyBtn));
            errBox.appendChild(copyBtn);
            updateIssueBadge();
            compilePrompt();
          }}
        }}
      }}

      function updateIssueBadge() {{
        var dot = document.getElementById('issue-count');
        if (!dot) return;
        if (state.errors.length) {{
          dot.hidden = false;
          dot.textContent = state.errors.length + ' diagram error(s)';
        }} else {{
          dot.hidden = true;
        }}
      }}

      function compilePrompt() {{
        var out = document.getElementById('prompt-output');
        if (!out) return;
        var lines = ['Review for ' + title + ':'];
        var entries = Object.keys(state.feedback);
        entries.forEach(function (tabId) {{
          var fb = state.feedback[tabId];
          if (!fb.verdict && !fb.note) return;
          var label = fb.label || tabId;
          var head = '- [' + label + ']';
          if (fb.verdict) head += ' ' + fb.verdict;
          if (fb.note) head += ': ' + fb.note;
          lines.push(head);
        }});
        if (state.errors.length) {{
          lines.push('', 'Diagram errors to fix:');
          state.errors.forEach(function (e) {{ lines.push('- ' + e); }});
        }}
        if (lines.length === 1) {{
          lines.push('- No changes noted yet. Pick a verdict or add a note above.');
        }}
        out.textContent = lines.join('\\n');
      }}

      function syncFeedbackInputs() {{
        var note = document.getElementById('feedback-note');
        var fb = state.feedback[state.activeTab] || {{ verdict: '', note: '' }};
        if (note) note.value = fb.note || '';
        document.querySelectorAll('[data-verdict]').forEach(function (b) {{
          b.classList.toggle('is-active', Boolean(fb.verdict) && b.getAttribute('data-verdict') === fb.verdict);
        }});
      }}

      function activateTab(tabId) {{
        state.activeTab = tabId;
        var activeBtn = null;
        tabBtns.forEach(function (b) {{
          var isSel = b.getAttribute('data-tab') === tabId;
          b.setAttribute('aria-selected', isSel ? 'true' : 'false');
          if (isSel) activeBtn = b;
        }});
        var activePanel = null;
        panels.forEach(function (p) {{
          var match = p.getAttribute('data-panel') === tabId;
          p.hidden = !match;
          if (match) activePanel = p;
        }});
        updateInk(activeBtn);
        syncFeedbackInputs();
        compilePrompt();
        renderMermaidIn(activePanel);
      }}

      tabBtns.forEach(function (b) {{
        b.addEventListener('click', function () {{
          activateTab(b.getAttribute('data-tab'));
          history.replaceState(null, '', '#' + b.getAttribute('data-tab'));
        }});
      }});
      window.addEventListener('resize', function () {{
        updateInk(document.querySelector('button[role="tab"][aria-selected="true"]'));
      }});

      document.querySelectorAll('[data-copy-code]').forEach(function (btn) {{
        btn.addEventListener('click', function () {{
          var code = btn.closest('.code-wrap').querySelector('code').textContent;
          navigator.clipboard.writeText(code).then(function () {{ flashCopied(btn); }});
        }});
      }});

      var toggle = document.getElementById('composer-toggle');
      var drawer = document.getElementById('composer-drawer');
      if (toggle && drawer) {{
        toggle.addEventListener('click', function () {{
          var open = drawer.classList.toggle('open');
          toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        }});
      }}

      var fontSize = document.getElementById('font-size');
      if (fontSize) {{
        fontSize.addEventListener('input', function () {{
          document.documentElement.style.setProperty('--font-size', fontSize.value + 'px');
        }});
      }}

      document.querySelectorAll('[data-density]').forEach(function (btn) {{
        btn.addEventListener('click', function () {{
          document.body.setAttribute('data-density', btn.getAttribute('data-density'));
          document.querySelectorAll('[data-density]').forEach(function (o) {{
            o.setAttribute('aria-pressed', o === btn ? 'true' : 'false');
          }});
        }});
      }});

      function ensureFb() {{
        if (!state.feedback[state.activeTab]) {{
          var p = document.querySelector('section[data-panel="' + state.activeTab + '"]');
          state.feedback[state.activeTab] = {{
            label: p ? (p.getAttribute('data-label') || state.activeTab) : state.activeTab,
            verdict: '',
            note: ''
          }};
        }}
        return state.feedback[state.activeTab];
      }}

      document.querySelectorAll('[data-verdict]').forEach(function (btn) {{
        btn.addEventListener('click', function () {{
          ensureFb().verdict = btn.getAttribute('data-verdict');
          syncFeedbackInputs();
          compilePrompt();
        }});
      }});

      var noteInput = document.getElementById('feedback-note');
      if (noteInput) {{
        noteInput.addEventListener('input', function () {{
          ensureFb().note = noteInput.value.trim();
          compilePrompt();
        }});
      }}

      var copyPrompt = document.getElementById('copy-prompt');
      if (copyPrompt) {{
        copyPrompt.addEventListener('click', function () {{
          compilePrompt();
          var text = document.getElementById('prompt-output').textContent;
          navigator.clipboard.writeText(text).then(function () {{ flashCopied(copyPrompt); }});
        }});
      }}

      var initial = panels[0] ? panels[0].getAttribute('data-panel') : null;
      var hashId = location.hash ? location.hash.slice(1) : '';
      if (hashId && document.querySelector('section[data-panel="' + hashId + '"]')) {{
        initial = hashId;
      }}
      if (initial) activateTab(initial);

      window.addEventListener('load', function () {{
        if (window.renderMathInElement) {{
          renderMathInElement(document.body, {{
            delimiters: [
              {{ left: '$$', right: '$$', display: true }},
              {{ left: '$', right: '$', display: false }}
            ],
            ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code']
          }});
        }}
        if (window.mermaid) {{
          mermaid.initialize({{ startOnLoad: false, theme: 'neutral' }});
          var current = document.querySelector('section[role="tabpanel"]:not([hidden])');
          renderMermaidIn(current);
        }}
      }});
    }})();
  </script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert Markdown or a phased plan directory to a minimal, no-background, animated HTML preview."
    )
    parser.add_argument("input", type=Path, help="Markdown file or phased plan directory")
    parser.add_argument("-o", "--output", type=Path, help="Output HTML path")
    parser.add_argument("--title", help="Custom document title")
    parser.add_argument("--mode", choices=("auto", "doc", "plan"), default="auto", help="Rendering mode")
    parser.add_argument("--check-only", action="store_true", help="Validate without writing HTML")
    parser.add_argument("--strict", action="store_true", help="Fail (exit 1) on warnings")
    parser.add_argument("--open", action="store_true", help="Open generated HTML in browser")
    parser.add_argument("--no-prompt", action="store_true", help="Omit bottom prompt composer bar")
    args = parser.parse_args()

    target = args.input.resolve()
    if not target.exists():
        print(f"ERROR: path not found: {target}", file=sys.stderr)
        return 1

    is_plan = args.mode == "plan" or (args.mode == "auto" and target.is_dir())
    tabs: list[TabDoc] = []
    all_diags: list[Diagnostic] = []
    totals = {"mermaid": 0, "tables": 0, "code_blocks": 0, "math_blocks": 0}

    if is_plan:
        plan_dir = target if target.is_dir() else target.parent
        sources = discover_plan_files(plan_dir)
        if not sources:
            print(f"ERROR: no markdown files found in {plan_dir}", file=sys.stderr)
            return 1
        for tab_id, label, path in sources:
            body, toc, stats, diags = parse_markdown(
                path.read_text(encoding="utf-8"), source_name=path.name, id_prefix=f"{tab_id}-"
            )
            tabs.append(TabDoc(tab_id=tab_id, label=label, source_name=path.name, body_html=body, toc=toc))
            all_diags.extend(diags)
            for k in totals:
                totals[k] += stats[k]
        title = args.title or plan_dir.name.replace("-", " ").title()
        default_out = plan_dir / "preview.html"
    else:
        if not target.is_file():
            print(f"ERROR: expected a file: {target}", file=sys.stderr)
            return 1
        body, toc, stats, diags = parse_markdown(target.read_text(encoding="utf-8"), source_name=target.name)
        tabs.append(TabDoc(tab_id="overview", label="Document", source_name=target.name, body_html=body, toc=toc))
        all_diags.extend(diags)
        for k in totals:
            totals[k] += stats[k]
        title = args.title or (toc[0][2] if toc else target.stem)
        default_out = target.with_name(f"{target.stem}-preview.html")

    full_html = build_html(title=title, tabs=tabs, show_prompt=not args.no_prompt, is_plan=is_plan)

    try:
        checker = HtmlBalanceChecker()
        checker.feed(full_html)
        checker.close()
        if checker.stack:
            raise AssertionError(f"Unclosed HTML tags: {checker.stack}")
    except AssertionError as exc:
        all_diags.append(Diagnostic("ERROR", 1, f"Generated HTML invalid: {exc}", "Fix malformed Markdown syntax"))

    errors = [d for d in all_diags if d.level == "ERROR"]
    warnings = [d for d in all_diags if d.level == "WARN"]
    for d in all_diags:
        print(d.format(), file=sys.stderr)

    if errors or (args.strict and warnings):
        print(f"FAIL: {len(errors)} error(s), {len(warnings)} warning(s) in {target.name}", file=sys.stderr)
        return 1

    if args.check_only:
        print(
            f"OK: {target.name} valid ({len(tabs)} tab(s), {totals['mermaid']} mermaid, "
            f"{totals['tables']} tables, {totals['code_blocks']} code, {len(warnings)} warning(s))"
        )
        return 0

    out_path = args.output.resolve() if args.output else default_out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(full_html, encoding="utf-8")
    print(
        f"OK: wrote {out_path} ({len(full_html)} bytes, {len(tabs)} tab(s), "
        f"{totals['mermaid']} mermaid, {totals['tables']} tables, {len(warnings)} warning(s))"
    )
    if args.open:
        webbrowser.open(out_path.as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
