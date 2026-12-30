#!/usr/bin/env python3
"""Validate a generated minimal playground/preview HTML file."""

import sys
from html.parser import HTMLParser
from pathlib import Path

VOID_TAGS = {
    "meta", "link", "br", "hr", "img", "input", "source",
    "area", "base", "col", "embed", "param", "track", "wbr",
}


class Validator(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.tabs: list[str] = []
        self.panels: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag not in VOID_TAGS:
            self.stack.append(tag)
        if tag == "button" and attr_map.get("role") == "tab":
            self.tabs.append(attr_map.get("data-tab") or "")
        if tag == "section" and attr_map.get("role") == "tabpanel":
            self.panels.append(attr_map.get("data-panel") or "")
        if tag == "script" and "src" in attr_map and attr_map["src"]:
            self.scripts.append(attr_map["src"])

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if not self.stack:
            raise AssertionError(f"Unexpected closing tag </{tag}>")
        top = self.stack.pop()
        if top != tag:
            raise AssertionError(f"Mismatched closing tag </{tag}>, expected </{top}>")


def validate(target: Path) -> None:
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {target}")
    text = target.read_text(encoding="utf-8")
    v = Validator()
    v.feed(text)
    v.close()

    if v.stack:
        raise AssertionError(f"Unclosed HTML tags: {v.stack}")
    if not v.panels:
        raise AssertionError("No tabpanel sections found")
    if v.tabs and v.tabs != v.panels:
        raise AssertionError(f"Tab buttons {v.tabs} do not match panels {v.panels}")
    if "background: transparent" not in text:
        raise AssertionError("Missing transparent no-background-color styling")
    if "prefers-reduced-motion" not in text:
        raise AssertionError("Missing reduced-motion accessibility rule")
    if "renderMermaidIn" in text and "startOnLoad: false" not in text:
        raise AssertionError("Mermaid must set startOnLoad: false for hidden tabs")

    print(f"OK: {target.name} valid ({len(v.panels)} panel(s), transparent theme, balanced HTML).")


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: validate_preview.py <path/to/preview.html>", file=sys.stderr)
        return 2
    try:
        validate(Path(sys.argv[1]))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
