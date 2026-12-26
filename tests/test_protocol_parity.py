#!/usr/bin/env python3
"""Parity tests ensuring global/shared-context.md and skills/agent-link/SKILL.md
do not drift across authority, layout, env/store, routing/lookup, and reviewer rules.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SHARED_CONTEXT = REPO / "global" / "shared-context.md"
SKILL_MD = REPO / "skills" / "agent-link" / "SKILL.md"

REQUIRED_SECTIONS = (
    "authority",
    "layout",
    "env-store",
    "routing-lookup",
    "reviewer-verify",
)


def extract_section(text: str, name: str) -> str:
    start = f"<!-- sync:start:{name} -->"
    end = f"<!-- sync:end:{name} -->"
    pat = re.compile(re.escape(start) + r"\n(.*?)\n" + re.escape(end), re.S)
    match = pat.search(text)
    if not match:
        raise AssertionError(f"missing sync section {name!r}")
    return match.group(1).strip()


def compare_protocols(shared_text: str, skill_text: str) -> list[str]:
    mismatches: list[str] = []
    for name in REQUIRED_SECTIONS:
        try:
            a = extract_section(shared_text, name)
        except AssertionError as exc:
            mismatches.append(f"shared-context.md: {exc}")
            continue
        try:
            b = extract_section(skill_text, name)
        except AssertionError as exc:
            mismatches.append(f"SKILL.md: {exc}")
            continue
        if a != b:
            mismatches.append(f"section {name!r} drifted between shared-context.md and SKILL.md")
    return mismatches


class TestProtocolParity(unittest.TestCase):
    def test_live_files_match_all_required_sections(self) -> None:
        mismatches = compare_protocols(
            SHARED_CONTEXT.read_text(encoding="utf-8"),
            SKILL_MD.read_text(encoding="utf-8"),
        )
        self.assertEqual(mismatches, [], msg="\n".join(mismatches))

    def test_independent_mutation_of_each_section_is_detected(self) -> None:
        shared = SHARED_CONTEXT.read_text(encoding="utf-8")
        skill = SKILL_MD.read_text(encoding="utf-8")
        for name in REQUIRED_SECTIONS:
            with self.subTest(section=name):
                body = extract_section(skill, name)
                mutated = skill.replace(body, body + "\nDRIFT_SENTINEL", 1)
                mismatches = compare_protocols(shared, mutated)
                self.assertEqual(len(mismatches), 1, msg=f"expected drift on {name}: {mismatches}")
                self.assertIn(name, mismatches[0])


if __name__ == "__main__":
    unittest.main()
