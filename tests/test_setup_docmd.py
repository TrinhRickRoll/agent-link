#!/usr/bin/env python3
"""Fixture tests for opt-in scripts/setup-docmd.sh."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SETUP_DOCMD = REPO / "scripts" / "setup-docmd.sh"
INSTALL_SH = REPO / "install.sh"


class TestSetupDocmd(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rickroll-docmd-test-"))
        self.docs_dir = self.tmp / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / "index.md").write_text("# Sample Docs\n\nKnown phrase: ALPHA_DOCMD_CHECK\n")
        self.out_dir = self.tmp / "out"
        self.config = self.tmp / "mcp.json"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SETUP_DOCMD), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_enable_idempotent_preserves_unrelated_keys_and_disable(self) -> None:
        initial = {
            "mcpServers": {
                "existing-server": {"command": "node", "args": ["server.js"]}
            }
        }
        self.config.write_text(json.dumps(initial, indent=2) + "\n")

        r1 = self._run(
            "--enable",
            "--config", str(self.config),
            "--docs-dir", str(self.docs_dir),
            "--out-dir", str(self.out_dir),
        )
        self.assertEqual(r1.returncode, 0, msg=r1.stderr)
        after_1 = self.config.read_text()
        data_1 = json.loads(after_1)
        self.assertIn("existing-server", data_1["mcpServers"])
        self.assertIn("docmd", data_1["mcpServers"])
        self.assertEqual(data_1["mcpServers"]["docmd"]["command"], "docmd")

        r2 = self._run(
            "--enable",
            "--config", str(self.config),
            "--docs-dir", str(self.docs_dir),
            "--out-dir", str(self.out_dir),
        )
        self.assertEqual(r2.returncode, 0, msg=r2.stderr)
        self.assertEqual(self.config.read_text(), after_1)

        r_dis = self._run("--disable", "--config", str(self.config))
        self.assertEqual(r_dis.returncode, 0, msg=r_dis.stderr)
        data_dis = json.loads(self.config.read_text())
        self.assertIn("existing-server", data_dis["mcpServers"])
        self.assertNotIn("docmd", data_dis["mcpServers"])

    def test_dry_run_does_not_mutate_config(self) -> None:
        original = json.dumps({"mcpServers": {"other": {"command": "echo"}}}, indent=2) + "\n"
        self.config.write_text(original)
        res = self._run(
            "--enable",
            "--dry-run",
            "--config", str(self.config),
            "--docs-dir", str(self.docs_dir),
            "--out-dir", str(self.out_dir),
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("docmd", res.stdout)
        self.assertEqual(self.config.read_text(), original)

    def test_malformed_json_rejected_without_mutation(self) -> None:
        bad = "{not valid json\n"
        self.config.write_text(bad)
        res = self._run(
            "--enable",
            "--config", str(self.config),
            "--docs-dir", str(self.docs_dir),
            "--out-dir", str(self.out_dir),
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual(self.config.read_text(), bad)

    def test_conflicting_docmd_entry_rejected_without_mutation(self) -> None:
        conflict = {
            "mcpServers": {
                "docmd": {"command": "custom-docmd", "args": ["--other"]}
            }
        }
        original = json.dumps(conflict, indent=2) + "\n"
        self.config.write_text(original)
        res = self._run(
            "--enable",
            "--config", str(self.config),
            "--docs-dir", str(self.docs_dir),
            "--out-dir", str(self.out_dir),
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual(self.config.read_text(), original)

    def test_default_install_does_not_touch_docmd(self) -> None:
        install_text = INSTALL_SH.read_text(encoding="utf-8")
        self.assertNotIn("setup-docmd", install_text)
        self.assertNotIn("docmd", install_text)

    def test_relative_docs_dir_resolved_and_foreign_disable_refused(self) -> None:
        r_rel = subprocess.run(
            ["bash", str(SETUP_DOCMD), "--enable", "--config", str(self.config), "--docs-dir", "docs"],
            cwd=str(self.tmp),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_rel.returncode, 0, msg=r_rel.stderr)
        data = json.loads(self.config.read_text())
        self.assertEqual(data["mcpServers"]["docmd"]["args"][2], str(self.docs_dir.resolve()))

        foreign = json.dumps({"mcpServers": {"docmd": {"command": "custom", "args": []}}}, indent=2) + "\n"
        self.config.write_text(foreign)
        r_dis = self._run("--disable", "--config", str(self.config))
        self.assertNotEqual(r_dis.returncode, 0)
        self.assertEqual(self.config.read_text(), foreign)

        # Extra env key on an otherwise matching docmd entry must also block --disable.
        extra_env = json.dumps(
            {"mcpServers": {"docmd": {"command": "docmd", "args": ["mcp", "--docs", str(self.docs_dir.resolve())], "env": {"FOO": "1"}}}},
            indent=2,
        ) + "\n"
        self.config.write_text(extra_env)
        r_dis_env = self._run("--disable", "--config", str(self.config))
        self.assertNotEqual(r_dis_env.returncode, 0)
        self.assertEqual(self.config.read_text(), extra_env)


if __name__ == "__main__":
    unittest.main()
