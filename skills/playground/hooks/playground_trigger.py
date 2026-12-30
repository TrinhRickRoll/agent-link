#!/usr/bin/env python3
"""PreInvocation hook: remind the agent to use the unified `playground` skill on preview/chart requests."""

from __future__ import annotations

import json
import re
import sys

TRIGGER_RE = re.compile(
    r"\b(playground|md\s*(to|->|→)\s*html|markdown\s*(to|->|→)\s*html|"
    r"preview\s+(markdown|md|chart|diagram|plan|html)|plan[- ]preview|"
    r"visualize\s+phases?|fix\s+diagram|html\s+preview|mermaid\s+error)\b",
    re.IGNORECASE,
)

NEGATION_RE = re.compile(
    r"\b(do\s+not|don't|dont|skip|no|without)\s+"
    r"(use\s+|run\s+)?(the\s+)?(plan|md|markdown|html)?\s*"
    r"(/?playground|preview|html\s+preview)\b",
    re.IGNORECASE,
)

MESSAGE = (
    "Trigger: use the `playground` skill (`~/.agents/skills/playground/SKILL.md`). "
    "For `.md` files or phased plan dirs run: "
    "`python3 ~/.agents/skills/playground/scripts/render_preview.py <file.md | plans/slug/>` "
    "and fix any reported ERROR lines until exit 0. Keep styling minimal, animated, and transparent "
    "(no background color), with the copy-back prompt composer."
)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print("{}")
        return 0

    if payload.get("invocationNum", 0) != 0:
        print("{}")
        return 0

    text = str(payload.get("lastUserInput") or "").replace("\u2019", "'")
    if TRIGGER_RE.search(text) and not NEGATION_RE.search(text):
        print(
            json.dumps(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": MESSAGE,
                            }
                        }
                    ]
                }
            )
        )
    else:
        print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
