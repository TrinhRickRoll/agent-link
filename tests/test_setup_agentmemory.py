#!/usr/bin/env python3
"""Fixture and offline integration tests for opt-in scripts/setup-agentmemory.sh."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SETUP_AM = REPO / "scripts" / "setup-agentmemory.sh"
SETUP_DOCMD = REPO / "scripts" / "setup-docmd.sh"
AGENT_LINK = REPO / "skills" / "agent-link" / "scripts" / "agent-link"
sys.path.insert(0, str(REPO / "tests"))

from test_agent_link import FAKE_HERDR_SCRIPT  # noqa: E402


class TestSetupAgentmemory(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rickroll-am-test-"))
        self.config = self.tmp / "client-config.json"
        self.data_dir = self.tmp / "agent-link-data"
        self.data_dir.mkdir()
        self.cache_dir = self.tmp / "am-cache"
        self.cache_dir.mkdir()
        self.docs_dir = self.tmp / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / "index.md").write_text("# Docs\n")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SETUP_AM), *args],
            input=input_text,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_enable_dry_run_idempotent_and_disable(self) -> None:
        initial = {"mcpServers": {"keep": {"command": "node"}}}
        original = json.dumps(initial, indent=2) + "\n"
        self.config.write_text(original)

        r_dry = self._run(
            "--enable",
            "--dry-run",
            "--client", "claude",
            "--config", str(self.config),
        )
        self.assertEqual(r_dry.returncode, 0, msg=r_dry.stderr)
        self.assertIn("agentmemory", r_dry.stdout)
        self.assertEqual(self.config.read_text(), original)

        r1 = self._run("--enable", "--client", "claude", "--config", str(self.config))
        self.assertEqual(r1.returncode, 0, msg=r1.stderr)
        after_1 = self.config.read_text()
        data = json.loads(after_1)
        self.assertIn("keep", data["mcpServers"])
        self.assertIn("agentmemory", data["mcpServers"])
        # Hooks stay disabled until a real client adapter verifies pre-capture exclusion.
        self.assertFalse(data["agentmemoryHooks"]["enabled"])
        self.assertIn("not verified", data["agentmemoryHooks"]["reason"])
        self.assertIn(".env*", data["agentmemoryHooks"]["exclude"])

        r2 = self._run("--enable", "--client", "claude", "--config", str(self.config))
        self.assertEqual(r2.returncode, 0, msg=r2.stderr)
        self.assertEqual(self.config.read_text(), after_1)

        r_dis = self._run("--disable", "--client", "claude", "--config", str(self.config))
        self.assertEqual(r_dis.returncode, 0, msg=r_dis.stderr)
        dis_data = json.loads(self.config.read_text())
        self.assertIn("keep", dis_data["mcpServers"])
        self.assertNotIn("agentmemory", dis_data["mcpServers"])
        self.assertNotIn("agentmemoryHooks", dis_data)

    def test_unverified_client_keeps_hooks_disabled(self) -> None:
        self.config.write_text("{}\n")
        res = self._run("--enable", "--client", "unverified-cli", "--config", str(self.config))
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        data = json.loads(self.config.read_text())
        self.assertFalse(data["agentmemoryHooks"]["enabled"])
        self.assertIn("reason", data["agentmemoryHooks"])

    def test_malformed_and_conflicting_config_rejected(self) -> None:
        bad = "{broken\n"
        self.config.write_text(bad)
        r_bad = self._run("--enable", "--client", "claude", "--config", str(self.config))
        self.assertNotEqual(r_bad.returncode, 0)
        self.assertEqual(self.config.read_text(), bad)

        conflict = json.dumps({"mcpServers": {"agentmemory": {"command": "other"}}}, indent=2) + "\n"
        self.config.write_text(conflict)
        r_conf = self._run("--enable", "--client", "claude", "--config", str(self.config))
        self.assertNotEqual(r_conf.returncode, 0)
        self.assertEqual(self.config.read_text(), conflict)

        # Foreign disable refused without mutation.
        r_dis_foreign = self._run("--disable", "--client", "claude", "--config", str(self.config))
        self.assertNotEqual(r_dis_foreign.returncode, 0)
        self.assertEqual(self.config.read_text(), conflict)

        # Pre-existing MCP-only entry without hooks ownership record must block --disable.
        mcp_only = json.dumps({"mcpServers": {"agentmemory": {"command": "agentmemory", "args": ["mcp"]}}}, indent=2) + "\n"
        self.config.write_text(mcp_only)
        r_unowned = self._run("--disable", "--client", "claude", "--config", str(self.config))
        self.assertNotEqual(r_unowned.returncode, 0)
        self.assertEqual(self.config.read_text(), mcp_only)

        # Conflicting hooks and wrong-client rollback refused without mutation.
        self.config.unlink()
        self.assertEqual(self._run("--enable", "--client", "claude", "--config", str(self.config)).returncode, 0)
        owned_bytes = self.config.read_text()
        r_wrong_client = self._run("--disable", "--client", "codex", "--config", str(self.config))
        self.assertNotEqual(r_wrong_client.returncode, 0)
        self.assertEqual(self.config.read_text(), owned_bytes)

        bad_hooks = json.loads(owned_bytes)
        bad_hooks["agentmemoryHooks"]["custom"] = True
        bad_hooks_text = json.dumps(bad_hooks, indent=2) + "\n"
        self.config.write_text(bad_hooks_text)
        r_hooks_conf = self._run("--enable", "--client", "claude", "--config", str(self.config))
        self.assertNotEqual(r_hooks_conf.returncode, 0)
        self.assertEqual(self.config.read_text(), bad_hooks_text)

    def test_precapture_filter_blocks_secret_canaries_and_allows_benign(self) -> None:
        real_env = self.tmp / "real-secret.env"
        real_env.write_text("API_KEY=CANARY_ENV_SECRET_42\n")
        env_link = self.tmp / "harmless-name.txt"
        env_link.symlink_to(real_env)

        canaries = [
            {"path": str(self.tmp / ".env"), "content": "read dotenv"},
            {"path": str(self.tmp / ".envrc"), "content": "direnv file"},
            {"path": str(env_link), "content": "symlink target is .env"},
            {"path": str(self.tmp / "notes.md"), "content": "sk-proj-CANARY_TOKEN_9876543210"},
            {"path": str(self.tmp / "notes.md"), "content": "Authorization: Bearer abc123"},
            {"path": str(self.tmp / "notes.md"), "content": {"password": "hidden"}},
            {"path": str(self.tmp / "notes.md"), "content": [{"role": "user", "text": "hi"}]},
            {"tool_input": {"file_path": str(self.tmp / ".env.local")}, "tool_response": "SECRET_VAL=123"},
            {"path": "/tmp/agent-link/threads/t1/context.md", "content": "thread state"},
            {"path": str(self.tmp / "transcript.jsonl"), "content": "raw transcript"},
            {"path": str(self.tmp / "src" / "a.ts"), "content": "ok", "extra_unknown": "drop"},
        ]
        for event in canaries:
            with self.subTest(event=event.get("path", str(event))):
                res = self._run("--filter-event", input_text=json.dumps(event))
                self.assertEqual(res.returncode, 0, msg=res.stderr)
                payload = json.loads(res.stdout)
                self.assertTrue(payload["dropped"])
                self.assertNotIn("CANARY_ENV_SECRET_42", res.stdout + res.stderr)
                self.assertNotIn("CANARY_TOKEN_9876543210", res.stdout + res.stderr)

        benign = {"path": str(self.tmp / "src" / "auth.ts"), "content": "Inspected refresh mutex helper"}
        res_ok = self._run("--filter-event", input_text=json.dumps(benign))
        self.assertEqual(res_ok.returncode, 0, msg=res_ok.stderr)
        payload_ok = json.loads(res_ok.stdout)
        self.assertFalse(payload_ok["dropped"])
        self.assertEqual(payload_ok["event"]["content"], benign["content"])

    def test_simulated_herdr_core_survives_all_addon_states_and_removal(self) -> None:
        fake_bin = self.tmp / "fake-bin"
        fake_bin.mkdir()
        fake_herdr = fake_bin / "herdr"
        fake_herdr.write_text(FAKE_HERDR_SCRIPT)
        fake_herdr.chmod(0o755)
        state_file = self.tmp / "herdr-state.json"
        env = {
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "HERDR_ENV": "1",
            "HERDR_BIN_PATH": str(fake_herdr),
            "FAKE_HERDR_STATE": str(state_file),
            "AGENT_LINK_DATA_DIR": str(self.data_dir),
            "AGENT_LINK_DIR": str(self.tmp / "channels"),
        }

        def al(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["python3", str(AGENT_LINK), *args],
                env=env,
                cwd=str(self.tmp),
                capture_output=True,
                text=True,
                check=False,
            )

        # Seed thread and accepted decision in isolated DB.
        self.assertEqual(al("thread", "new", "upgrade-sim", "-m", "goal").returncode, 0)
        self.assertEqual(
            al(
                "memory", "add",
                "--type", "decision",
                "--task", "upgrade-sim",
                "--summary", "Keep agent-link authoritative for decisions",
                "--author", "tester",
            ).returncode,
            0,
        )

        # Check all 4 addon states: neither, docmd-only, agentmemory-only, both, then removed.
        states = [
            ("neither", False, False),
            ("docmd-only", True, False),
            ("agentmemory-only", False, True),
            ("both", True, True),
            ("after-removal", False, False),
        ]
        for label, use_docmd, use_am in states:
            with self.subTest(state=label):
                cmd_docmd = ["--enable", "--docs-dir", str(self.docs_dir)] if use_docmd else ["--disable"]
                subprocess.run(["bash", str(SETUP_DOCMD), "--config", str(self.config), *cmd_docmd], check=True)
                cmd_am = ["--enable", "--client", "claude"] if use_am else ["--disable", "--client", "claude"]
                subprocess.run(["bash", str(SETUP_AM), "--config", str(self.config), *cmd_am], check=True)

                r_resume = al("thread", "resume", "upgrade-sim")
                self.assertEqual(r_resume.returncode, 0, msg=r_resume.stderr)
                r_search = al("memory", "search", "authoritative", "--limit", "5")
                self.assertEqual(r_search.returncode, 0, msg=r_search.stderr)
                self.assertIn("Keep agent-link authoritative", r_search.stdout)

        # Verify simulated Herdr spawn, send, and wait work cleanly after addon removal,
        # and verify timeout exit code 4 leaves accepted decisions intact.
        state_file.write_text(json.dumps({
            "agents": [{
                "pane_id": "w1:p1",
                "name": "coord",
                "agent": "agy",
                "cwd": str(self.tmp),
                "state": "idle",
                "workspace_id": "w1",
            }],
            "next_pane": 2,
            "closed": [],
            "prompts": [],
            "auto_reply": None,
        }))
        r_peers = al("peers")
        self.assertEqual(r_peers.returncode, 0, msg=r_peers.stderr)
        r_spawn = al("spawn", "--role", "reviewer", "--task", "upgrade-sim", "--name", "rev")
        self.assertEqual(r_spawn.returncode, 0, msg=r_spawn.stderr)
        r_send = al("send", "rev", "--thread", "upgrade-sim", "-m", "check")
        self.assertEqual(r_send.returncode, 0, msg=r_send.stderr)
        sent = json.loads(r_send.stdout)
        r_wait = al("wait", sent["id"], "rev", "--timeout", "1")
        self.assertEqual(r_wait.returncode, 4, msg=r_wait.stdout + r_wait.stderr)
        r_after = al("memory", "search", "authoritative", "--limit", "5")
        self.assertEqual(r_after.returncode, 0, msg=r_after.stderr)
        self.assertIn("Keep agent-link authoritative", r_after.stdout)


if __name__ == "__main__":
    unittest.main()
