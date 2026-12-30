#!/usr/bin/env python3
"""Automated tests for agent-link and memory_store (isolated DB + fake Herdr)."""
from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "agent-link" / "scripts"
AGENT_LINK = SCRIPTS_DIR / "agent-link"
sys.path.insert(0, str(SCRIPTS_DIR))

import memory_store as ms  # noqa: E402


FAKE_HERDR_SCRIPT = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    from pathlib import Path

    state_file = Path(os.environ["FAKE_HERDR_STATE"])
    state = json.loads(state_file.read_text()) if state_file.exists() else {
        "agents": [], "next_pane": 10, "closed": [], "prompts": [], "auto_reply": None
    }
    args = sys.argv[1:]

    def save():
        state_file.write_text(json.dumps(state))

    def out(result):
        print(json.dumps({"result": result}))

    if args[:2] == ["agent", "list"]:
        out({"agents": state["agents"]})
    elif args[:2] == ["agent", "get"]:
        target = args[2]
        hit = next((a for a in state["agents"] if a.get("name") == target or a["pane_id"] == target), {})
        out({"agent": hit})
    elif args[:2] == ["agent", "wait"]:
        out({"ok": True})
    elif args[:2] == ["agent", "read"]:
        print(state.get("screen", "ready"))
    elif args[:2] == ["pane", "layout"]:
        out({"layout": {"panes": state.get("layout", [])}})
    elif args[:2] == ["pane", "split"]:
        state["split"] = args
        pid = f"w9:p{state['next_pane']}"
        state["next_pane"] += 1
        cwd = os.getcwd()
        if "--cwd" in args:
            cwd = args[args.index("--cwd") + 1]
        state["_last_split_cwd"] = cwd
        save()
        out({"pane": {"pane_id": pid, "workspace_id": "w9"}})
    elif args[:2] == ["agent", "start"]:
        state["launch"] = args
        name = args[2]
        kind = args[args.index("--kind") + 1]
        pane = args[args.index("--pane") + 1]
        cwd = state.get("_last_split_cwd", os.getcwd())
        state["agents"].append({
            "pane_id": pane, "name": name, "agent": kind,
            "agent_status": "idle", "cwd": cwd, "workspace_id": "w9", "tab_id": "t1"
        })
        save()
        out({"ok": True})
    elif args[:2] == ["agent", "prompt"]:
        target, notice = args[2], args[3]
        state["prompts"].append({"target": target, "notice": notice})
        auto_reply = state.get("auto_reply")
        if auto_reply:
            # Parse reply path from notice
            if "reply to " in notice:
                rpath = notice.rsplit("reply to ", 1)[1].rstrip(".")
                Path(rpath).write_text(auto_reply, encoding="utf-8")
        save()
        out({"ok": True})
    elif args[:2] == ["pane", "close"]:
        pid = args[2]
        state["closed"].append(pid)
        state["agents"] = [a for a in state["agents"] if a["pane_id"] != pid]
        save()
        out({"ok": True})
    else:
        print(json.dumps({"error": f"unhandled args: {args}"}))
        sys.exit(1)
""")


class MemoryStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "data" / "memory.db"
        self.repo_a = str(self.root / "repo-a")
        self.repo_b = str(self.root / "repo-b")
        (self.root / "repo-a").mkdir()
        (self.root / "repo-b").mkdir()
        self.store = ms.MemoryStore(self.db)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_private_permissions_and_migration(self) -> None:
        dir_mode = stat.S_IMODE(self.db.parent.stat().st_mode)
        db_mode = stat.S_IMODE(self.db.stat().st_mode)
        self.assertEqual(dir_mode, 0o700)
        self.assertEqual(db_mode, 0o600)
        st = self.store.status()
        self.assertEqual(st["schema_version"], 2)

    def test_repo_scoping_and_restart_persistence(self) -> None:
        self.store.add_memory(
            repo_root=self.repo_a,
            task_id="shared-task",
            mem_type="verified_fix",
            summary="Fixed camera preview stride bug in repo A",
            evidence=["app/src/main/camera-preview.ts:42"],
            author="codex",
            revision="abc1234",
        )
        self.store.add_memory(
            repo_root=self.repo_b,
            task_id="shared-task",
            mem_type="verified_fix",
            summary="Fixed unrelated billing timeout in repo B",
            evidence=["src/billing.ts:12"],
            author="claude",
            revision="def5678",
        )
        reopened = ms.MemoryStore(self.db)
        hits_a = reopened.search_memories(repo_root=self.repo_a, query="camera preview billing")
        self.assertEqual(len(hits_a), 1)
        self.assertIn("repo A", hits_a[0]["summary"])
        hits_b = reopened.search_memories(repo_root=self.repo_b, query="camera preview billing")
        self.assertEqual(len(hits_b), 1)
        self.assertIn("repo B", hits_b[0]["summary"])

    def test_concurrent_writes(self) -> None:
        def writer(i: int) -> dict:
            s = ms.MemoryStore(self.db)
            return s.add_memory(
                repo_root=self.repo_a,
                task_id="concurrency",
                mem_type="progress",
                summary=f"Concurrent worker finding number {i}",
                author=f"worker-{i}",
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(writer, range(16)))
        self.assertEqual(len(results), 16)
        st = self.store.status(self.repo_a)
        self.assertEqual(st["memories"].get("active"), 16)
        self.assertEqual(st["fts_indexed"], 16)

    def test_secret_and_diff_rejection(self) -> None:
        bad_summaries = [
            "token sk-1234567890abcdefghijklmnop",
            "ghp_123456789012345678901234567890",
            "-----BEGIN RSA PRIVATE KEY-----\nabc",
            "API_KEY=supersecretvalue123",
            "diff --git a/x b/x\n+++ b/x\n@@ -1,1 +1,1 @@",
            "x" * (ms.MAX_SUMMARY_CHARS + 50),
        ]
        for bad in bad_summaries:
            with self.assertRaises(ms.ValidationError, msg=bad[:30]):
                self.store.add_memory(
                    repo_root=self.repo_a,
                    task_id="sec",
                    mem_type="progress",
                    summary=bad,
                )
        # verified_fix requires evidence
        with self.assertRaises(ms.ValidationError):
            self.store.add_memory(
                repo_root=self.repo_a,
                task_id="sec",
                mem_type="verified_fix",
                summary="Fixed bug without evidence",
                evidence=[],
            )

    def test_dedup_supersede_forget_and_rebuild(self) -> None:
        first = self.store.add_memory(
            repo_root=self.repo_a,
            task_id="dec",
            mem_type="decision",
            summary="Use polling interval of 500ms for camera status",
            author="coordinator",
        )
        dup = self.store.add_memory(
            repo_root=self.repo_a,
            task_id="dec",
            mem_type="decision",
            summary="  use polling interval of 500ms for camera status. ",
            author="codex",
        )
        self.assertTrue(dup["deduplicated"])
        self.assertEqual(dup["id"], first["id"])

        second = self.store.add_memory(
            repo_root=self.repo_a,
            task_id="dec",
            mem_type="decision",
            summary="Use polling interval of 250ms for camera status",
            supersedes_id=first["id"],
            author="coordinator",
        )
        hits = self.store.search_memories(repo_root=self.repo_a, query="polling interval camera status")
        self.assertEqual([h["id"] for h in hits], [second["id"]])

        # Forget removes from FTS5 too
        self.assertTrue(self.store.forget(second["id"], repo_root=self.repo_a))
        self.assertEqual(self.store.search_memories(repo_root=self.repo_a, query="polling interval"), [])

        # Rebuild repopulates active records only
        self.store.add_memory(
            repo_root=self.repo_a,
            task_id="dec",
            mem_type="proposal",
            summary="Proposed switching to WebSocket events",
        )
        self.store.add_memory(
            repo_root=self.repo_a,
            task_id="dec",
            mem_type="architecture",
            summary="SQLite WAL store lives outside repo",
        )
        rebuilt = self.store.rebuild_index()
        self.assertEqual(rebuilt, 1)
        self.assertEqual(len(self.store.search_memories(repo_root=self.repo_a, query="WebSocket")), 0)
        self.assertEqual(len(self.store.search_memories(repo_root=self.repo_a, query="SQLite WAL")), 1)

    def test_capture_reply_idempotent_and_proposals_separate(self) -> None:
        reply = textwrap.dedent("""\
            APPROVE

            ### Progress
            - Implemented stride alignment helper in camera_shim.c:88

            ### Decisions proposed
            - Consider caching the last valid YUV frame

            ### Evidence
            - magisk/direct-vcam/native/camera_shim.c:88

            ### Tests
            - Ran unittest suite: 5/5 passed

            ### Unresolved issues
            - Check cold start timing on Exynos 8895
        """)
        r1 = self.store.capture_reply(
            repo_root=self.repo_a,
            task_id="vcam",
            source_msg_id="vcam/msg-001",
            reply_text=reply,
            author="reviewer",
            revision="abc123",
        )
        self.assertFalse(r1["already_processed"])
        self.assertGreaterEqual(r1["captured"], 3)

        r2 = self.store.capture_reply(
            repo_root=self.repo_a,
            task_id="vcam",
            source_msg_id="vcam/msg-001",
            reply_text=reply,
            author="reviewer",
            revision="abc123",
        )
        self.assertTrue(r2["already_processed"])

        # Proposals are not returned in active search
        self.assertEqual(
            self.store.search_memories(repo_root=self.repo_a, query="caching last valid YUV"),
            [],
        )
        # Progress and open question ARE searchable
        self.assertTrue(
            self.store.search_memories(repo_root=self.repo_a, query="stride alignment camera_shim")
        )

    def test_fts5_recall_and_latency_smoke(self) -> None:
        docs = [
            ("verified_fix", "Fixed RTSP camera reconnect deadlock in stream_mgr.py", ["backend/stream_mgr.py:92"]),
            ("decision", "Use npm and npx only because pnpm crashes WSL", ["AGENTS.md:5"]),
            ("architecture", "Electron preload bridges IPC to React renderer", ["app/src/preload/index.ts:1"]),
            ("verified_fix", "Resolved LuCI router reset timeout during DHCP wait", ["scripts/reset-luci-router.py:44"]),
            ("key_file", "Camera shim library builds under magisk/direct-vcam", ["magisk/direct-vcam/native/camera_shim.c"]),
        ]
        for t, s, ev in docs:
            self.store.add_memory(repo_root=self.repo_a, task_id="kb", mem_type=t, summary=s, evidence=ev)
        queries = [
            ("reconnect deadlock stream_mgr", "RTSP"),
            ("package manager pnpm npm", "npm and npx"),
            ("preload IPC React", "Electron"),
            ("DHCP wait router reset", "LuCI"),
            ("camera_shim.c magisk", "Camera shim"),
        ]
        t0 = time.perf_counter()
        hits = 0
        for q, expected in queries:
            res = self.store.search_memories(repo_root=self.repo_a, query=q, limit=5)
            if any(expected in r["summary"] for r in res):
                hits += 1
        elapsed_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(hits, len(queries))
        self.assertLess(elapsed_ms, 500)


class AgentLinkCLITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.channel = self.root / "channel"
        self.data = self.root / "data"
        self.repo = self.root / "repo"
        self.other_repo = self.root / "other"
        self.repo.mkdir()
        self.other_repo.mkdir()
        self.fake_herdr = self.root / "fake-herdr"
        self.fake_herdr.write_text(FAKE_HERDR_SCRIPT, encoding="utf-8")
        self.fake_herdr.chmod(0o755)
        self.herdr_state = self.root / "herdr-state.json"
        self.herdr_state.write_text(json.dumps({
            "agents": [
                {"pane_id": "w9:p1", "name": "coord", "agent": "agy", "agent_status": "idle",
                 "cwd": str(self.repo), "workspace_id": "w9", "tab_id": "t1"},
                {"pane_id": "w9:p2", "name": "preexisting", "agent": "claude", "agent_status": "idle",
                 "cwd": str(self.repo), "workspace_id": "w9", "tab_id": "t1"},
            ],
            "next_pane": 10, "closed": [], "prompts": [], "auto_reply": None,
        }))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _env(self, herdr_on: bool = True, db_override: str | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env["AGENT_LINK_DIR"] = str(self.channel)
        env["AGENT_LINK_DATA_DIR"] = str(self.data)
        if db_override:
            env["AGENT_LINK_MEMORY_DB"] = db_override
        env["HERDR_BIN_PATH"] = str(self.fake_herdr)
        env["FAKE_HERDR_STATE"] = str(self.herdr_state)
        if herdr_on:
            env["HERDR_ENV"] = "1"
            env["HERDR_PANE_ID"] = "w9:p1"
            env["HERDR_WORKSPACE_ID"] = "w9"
            env["HERDR_TAB_ID"] = "t1"
        else:
            env["HERDR_ENV"] = "0"
        return env

    def _run(self, *args: str, cwd: Path | None = None, herdr_on: bool = True,
             db_override: str | None = None, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(AGENT_LINK), *args],
            cwd=str(cwd or self.repo),
            env=self._env(herdr_on=herdr_on, db_override=db_override),
            capture_output=True,
            text=True,
            check=check,
        )

    def test_herdr_unavailable_pauses_dispatch(self) -> None:
        res = self._run("spawn", "--kind", "agy", "--role", "coder", "--task", "t1", herdr_on=False, check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Herdr is unavailable", res.stderr)

    def state(self, **updates):
        data = json.loads(self.herdr_state.read_text())
        if updates:
            data.update(updates)
            self.herdr_state.write_text(json.dumps(data))
        return data

    def prepare_task(self):
        self._run("thread", "new", "demo", "-m", "Test handoff")
        (self.repo / "file.py").touch()
        self.state(auto_reply="APPROVE\n### Progress\n- Reviewed handoff\n### Decisions proposed\nNone\n"
                   "### Evidence\n- file.py:1\n### Tests\nPassed\n### Unresolved issues\nNone\n")

    def test_selective_cleanup(self):
        self.prepare_task()
        for role in ("planner", "reviewer", "plan-reviewer", "scout", "coder", "executor"):
            with self.subTest(role=role):
                worker = json.loads(self._run("spawn", "--task", "demo", "--role", role, "--name", role).stdout)
                send = ("send", role, "--thread", "demo", "-m", "Check")
                if role == "scout":
                    msg = json.loads(self._run(*send).stdout)
                    self._run("wait", msg["id"], role, "--timeout", "3")
                else:
                    self._run(*send, "--wait", "--timeout", "3")
                self.assertEqual(worker["pane_id"] in self.state()["closed"], role in ("scout", "coder", "executor"))
        self._run("spawn", "--task", "demo", "--role", "coder", "--name", "preexisting",
                  "--kind", "claude", "--override-kind")
        self._run("send", "preexisting", "--thread", "demo", "-m", "Check", "--wait")
        self.assertNotIn("w9:p2", self.state()["closed"])

    def test_incomplete_and_blocked_handoffs(self):
        self.prepare_task()
        self._run("spawn", "--task", "demo", "--role", "coder", "--name", "impl")
        valid = self.state()["auto_reply"]
        send = ("send", "impl", "--thread", "demo", "-m", "Check", "--wait", "--timeout", "0")
        for result in (None, "partial", valid.replace("file.py", "missing.py")):
            self.state(auto_reply=result)
            self.assertNotEqual(self._run(*send, check=False).returncode, 0)
        self.state(auto_reply=valid + "- Waiting on user\n")
        self._run(*send)
        self.state(screen="Do you trust the files in this folder?")
        self.assertEqual(self._run(*send, check=False).returncode, 3)
        agents = self.state()["agents"]
        agents[-1]["agent_status"] = "blocked"
        self.state(screen="", agents=agents)
        self._run("thread", "close", "demo")
        self.assertFalse(self.state()["closed"])

    def test_bad_verdict_and_bounded_retry(self):
        self.prepare_task()
        self._run("spawn", "--task", "demo", "--role", "reviewer", "--name", "rev")
        self.state(auto_reply=self.state()["auto_reply"].replace("APPROVE", "OK"))
        result = self._run("send", "rev", "--thread", "demo", "-m", "Review", "--wait",
                           "--timeout", "10", check=False)
        self.assertEqual(result.returncode, 5)
        self.assertIn("APPROVE", result.stderr)
        self.assertEqual(len(self.state()["prompts"]), 2)
        self.assertFalse(self.state()["closed"])

    def test_auto_split_uses_owned_geometry(self):
        def rect(pid, w, h):
            return {"pane_id": pid, "rect": {"width": w, "height": h}}
        self.state(layout=[rect("w9:p1", 50, 15)])
        self.assertNotEqual(self._run("spawn", "--task", "demo", "--role", "planner", check=False).returncode, 0)
        self.state(layout=[rect("w9:p1", 140, 44)])
        self._run("spawn", "--task", "demo", "--role", "planner")
        self.assertIn("right", self.state()["split"])
        self.state(layout=[rect("w9:p1", 70, 22), rect("w9:p10", 70, 44), rect("w9:p2", 200, 80)])
        self._run("spawn", "--task", "demo", "--role", "reviewer")
        split = self.state()["split"]
        self.assertIn("down", split)
        self.assertIn("w9:p10", split)

    def test_role_defaults(self) -> None:
        for role, kind in (("scout", "agy"), ("planner", "agy"), ("coder", "agy"),
                           ("plan-reviewer", "codex"), ("reviewer", "codex"), ("tester", "codex")):
            with self.subTest(role=role):
                args = ("spawn", "--role", role, "--task", "routing")
                first = json.loads(self._run(*args).stdout)
                self.assertEqual(first["kind"], kind)
                second = json.loads(self._run(*args, "--kind", kind).stdout)
                self.assertTrue(second["reused"])
                self.assertEqual(first["pane_id"], second["pane_id"])

    def test_override_and_live_identity(self) -> None:
        self._run("thread", "new", "routing", "-m", "Check routing")
        args = ("spawn", "--role", "scout", "--task", "routing", "--name", "scouting")
        for extra in (("--kind", "codex"), ("--override-kind",)):
            self.assertNotEqual(self._run(*args, *extra, check=False).returncode, 0)
        self.assertEqual(json.loads(self.herdr_state.read_text())["next_pane"], 10)
        override = (*args, "--kind", "codex", "--override-kind")
        self._run(*override)
        send = ("send", "scouting", "--thread", "routing", "-m", "Inspect paths")
        self._run(*send)
        state = json.loads(self.herdr_state.read_text())
        state["agents"][-1]["agent"] = "claude"
        self.herdr_state.write_text(json.dumps(state))
        for command in (override, send):
            self.assertNotEqual(self._run(*command, check=False).returncode, 0)
        self.assertEqual(len(json.loads(self.herdr_state.read_text())["prompts"]), 1)

    def test_custom_role_requires_kind(self) -> None:
        args = ("spawn", "--role", "custom", "--task", "routing")
        self.assertNotEqual(self._run(*args, check=False).returncode, 0)
        self.assertEqual(json.loads(self._run(*args, "--kind", "claude").stdout)["kind"], "claude")
        self.assertEqual(json.loads(self._run("spawn", "--kind", "agy").stdout)["kind"], "agy")

    # Parallel assignment coverage
    def test_native_close_and_worker_permissions(self):
        self._run("thread", "new", "native", "-m", "Review", herdr_on=False)
        self._run("thread", "close", "native", herdr_on=False)
        for role, flags in (("coder-ui", ["--sandbox", "--mode", "auto"]),
                            ("reviewer", ["--sandbox", "workspace-write", "--ask-for-approval", "never"])):
            self._run("spawn", "-t", "demo", "-r", role)
            self.assertEqual(self.state()["launch"][-len(flags):], flags)
        self.assertNotEqual(self._run("thread", "close", "demo", herdr_on=False, check=False).returncode, 0)

    def test_inline_review_and_fallback(self):
        self.prepare_task()
        self._run("spawn", "-t", "demo", "-r", "reviewer", "-n", "rev")
        send = ("send", "rev", "-t", "demo")
        self._run(*send, "-w", "-m", "Check file.py")
        prompt = self.state()["prompts"][-1]["notice"]
        for part in ("Check file.py", "Run focused tests", "concrete fix", "Test handoff", "APPROVE"):
            self.assertIn(part, prompt)
        self.assertNotIn("request.md", prompt)
        for flags in (("-m", "x"*3100), ("--file-only", "-m", "small")):
            self._run(*send, *flags)
            self.assertIn("request.md", self.state()["prompts"][-1]["notice"])
        self.state(auto_reply=None)
        self._run(*send, "--no-reply", "-m", "Cancel")
        self.assertIn("No reply file needed", self.state()["prompts"][-1]["notice"])

    def test_parallel_roadmap(self):
        self.prepare_task()
        items = []
        panes = set()
        for role in ("coder-ui", "coder-api"):
            worker = json.loads(self._run("spawn", "--task", "demo", "--role", role, "--name", role).stdout)
            self.assertEqual(worker["kind"], "agy")
            panes.add(worker["pane_id"])
            items.append(dict(role=role, files=[role+".py"], after=[],
                              goal=f"Implement {role} flow", contracts="POST /ok -> 200",
                              rules="Keep API", steps="Update handler",
                              acceptance="Returns OK", tests="unittest"))
        self.assertEqual(len(panes), 2)
        plan = self.repo / "plan.json"
        plan.write_text(json.dumps(items))
        self._run("roadmap", str(plan), herdr_on=False)
        send = ("send", "coder-ui", "--thread", "demo", "--roadmap", str(plan))
        result = json.loads(self._run(*send).stdout)
        request = Path(result["request"]).read_text()
        self.assertIn("coder-ui.py", request)
        self.assertNotIn("coder-api.py", request)
        self.assertIn("Goal: Implement coder-ui flow", request)
        self.assertIn("Contracts: POST /ok -> 200", request)
        self.assertLess(request.index("Steps:"), request.index("Constraints (rules):"))
        self._run("wait", result["id"], "coder-ui")
        self.assertIn(result["pane_id"], self.state()["closed"])
        items[1]["files"] = ["./coder-ui.py"]
        plan.write_text(json.dumps(items))
        before = self.state()["prompts"]
        bad = self._run("send", "coder-api", "--thread", "demo", "--roadmap", str(plan), check=False)
        self.assertIn("conflicts", bad.stderr)
        self.assertEqual(before, self.state()["prompts"])
        items[1]["after"] = ["coder-ui"]
        plan.write_text(json.dumps(items))
        self._run("roadmap", str(plan))
        for field, value in (("after", ["coder-api"]), ("files", ["../outside"]),
                             ("rules", ""), ("files", ["src/*"]), ("role", "coder-ui")):
            plan.write_text(json.dumps([items[0], dict(items[1], **{field: value})]))
            self.assertNotEqual(self._run("roadmap", str(plan), check=False).returncode, 0)

    def test_spawn_reuse_collision_and_thread_close(self) -> None:
        # Spawn first time
        r1 = json.loads(self._run("spawn", "--kind", "codex", "--role", "reviewer", "--task", "t1", "--name", "rev").stdout)
        self.assertFalse(r1["reused"])
        # Request same worker twice -> reused: true, same pane_id
        r2 = json.loads(self._run("spawn", "--kind", "codex", "--role", "reviewer", "--task", "t1", "--name", "rev").stdout)
        self.assertTrue(r2["reused"])
        self.assertEqual(r2["pane_id"], r1["pane_id"])

        # Name collision with different task
        bad = self._run("spawn", "--kind", "codex", "--role", "reviewer", "--task", "other-task", "--name", "rev", check=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("collision", bad.stderr)

        # Record pre-existing pane as reused without ownership -> must NOT be closed
        self._run("spawn", "--kind", "claude", "--override-kind", "--role", "coder", "--task", "t1", "--name", "preexisting")

        closed = json.loads(self._run("thread", "close", "t1").stdout)
        self.assertIn(r1["pane_id"], closed["closed_panes"])
        self.assertNotIn("w9:p2", closed["closed_panes"])

    def test_thread_resume_refresh_and_context_injection(self) -> None:
        # Seed prior memories
        self._run(
            "memory", "add", "--type", "verified_fix", "--task", "old-cam",
            "--summary", "Fixed camera preview frame drop on reconnect",
            "--evidence", "app/src/main/camera-preview.ts:55",
            "--author", "codex",
        )
        self._run(
            "memory", "add", "--type", "decision", "--task", "other",
            "--summary", "Use dark theme accent color blue",
            "--author", "claude",
        )
        self._run(
            "memory", "add", "--type", "verified_fix", "--task", "other-repo",
            "--summary", "Camera fix from another repository",
            "--evidence", "other/cam.ts:1",
            "--author", "codex",
            cwd=self.other_repo,
        )

        self._run("thread", "new", "cam-opt", "-m", "Optimize camera preview reconnect")
        ctx = self.channel / "threads" / "cam-opt" / "context.md"
        self.assertTrue(ctx.exists())

        # Local unsaved finding preserved by refresh
        ctx.write_text(ctx.read_text() + "\n- Keep fallback timer at 2s\n", encoding="utf-8")
        # Actually put it in Decisions section
        text = ctx.read_text().replace("## Decisions (accepted)\n\n-", "## Decisions (accepted)\n\n- Keep fallback timer at 2s")
        ctx.write_text(text, encoding="utf-8")
        self._run("thread", "refresh", "cam-opt")
        self.assertIn("Keep fallback timer at 2s", ctx.read_text())

        # Wipe /tmp thread dir and resume from SQLite
        shutil.rmtree(self.channel / "threads" / "cam-opt")
        self.assertFalse(ctx.exists())
        self._run("thread", "resume", "cam-opt")
        self.assertIn("Optimize camera preview reconnect", ctx.read_text())
        self.assertIn("Keep fallback timer at 2s", ctx.read_text())

        # Send threaded request with auto-reply and verify retrieved context + capture
        state = json.loads(self.herdr_state.read_text())
        state["auto_reply"] = (
            "APPROVE\n\n### Progress\n- Verified camera preview reconnect path\n\n"
            "### Evidence\n- app/src/main/camera-preview.ts:55\n"
        )
        self.herdr_state.write_text(json.dumps(state))

        self._run("send", "preexisting", "--thread", "cam-opt", "--wait", "-m", "Check camera preview reconnect")
        state_after = json.loads(self.herdr_state.read_text())
        notice = state_after["prompts"][-1]["notice"]
        req_path = Path(notice.rsplit("reply to ", 1)[1].rstrip(".")).with_name("request.md")
        req_text = req_path.read_text(encoding="utf-8")
        self.assertIn("Fixed camera preview frame drop on reconnect", req_text)
        self.assertIn("app/src/main/camera-preview.ts:55", req_text)
        self.assertNotIn("Camera fix from another repository", req_text)
        self.assertNotIn("dark theme accent color", req_text)

        # Verify reply progress was captured automatically
        search_res = json.loads(self._run("memory", "search", "Verified camera preview reconnect").stdout)
        self.assertTrue(any("Verified camera preview reconnect path" in h["summary"] for h in search_res))

    def test_degraded_mode_on_invalid_db(self) -> None:
        self._run("thread", "new", "deg", "-m", "Check degraded operation")
        # Pass a directory path as DB file so SQLite cannot open it
        bad_db = str(self.root / "is-a-dir")
        Path(bad_db).mkdir()
        res = self._run("send", "preexisting", "--thread", "deg", "-m", "hello", db_override=bad_db)
        self.assertIn("degraded mode", res.stderr.lower())
        data = json.loads(res.stdout)
        req_text = Path(data["request"]).read_text(encoding="utf-8")
        self.assertIn("degraded mode", req_text.lower())


if __name__ == "__main__":
    unittest.main()
