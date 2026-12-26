#!/usr/bin/env python3
"""TDD tests for install.sh safety and read-only scripts/doctor.py."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO / "install.sh"
DOCTOR_PY = REPO / "scripts" / "doctor.py"
PROTOCOL = (REPO / "global" / "shared-context.md").read_text()
MARKER = "<!-- rickroll-agent -->"


def _make_env(home: Path, extra_path: Path | None = None) -> dict[str, str]:
    path_parts = [str(home / ".local" / "bin")]
    if extra_path is not None:
        path_parts.append(str(extra_path))
    path_parts.append("/usr/bin:/bin:/usr/local/bin:/home/linuxbrew/.linuxbrew/bin")
    return {
        "HOME": str(home),
        "PATH": ":".join(path_parts),
        "LANG": "C.UTF-8",
    }


def _run_install(home: Path, extra_path: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(INSTALL_SH)],
        env=_make_env(home, extra_path),
        capture_output=True,
        text=True,
        check=False,
    )


def _run_doctor(
    home: Path, *args: str, extra_path: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(DOCTOR_PY), *args],
        env=_make_env(home, extra_path),
        capture_output=True,
        text=True,
        check=False,
    )


class TestInstallAndDoctor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rickroll-install-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_home_install_succeeds(self) -> None:
        res = _run_install(self.home)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertTrue((self.home / ".local" / "bin" / "agent-link").is_symlink())
        self.assertTrue((self.home / ".agents" / "skills" / "agent-link").is_symlink())
        self.assertTrue((self.home / ".gemini" / "config" / "rules" / "shared-context.md").is_symlink())
        self.assertTrue((self.home / ".claude" / "CLAUDE.md").is_file())
        self.assertTrue((self.home / ".codex" / "AGENTS.md").is_file())

    def test_preconfigured_home_idempotent_and_preserves_unrelated_text(self) -> None:
        claude_md = self.home / ".claude" / "CLAUDE.md"
        codex_md = self.home / ".codex" / "AGENTS.md"
        claude_md.parent.mkdir(parents=True)
        codex_md.parent.mkdir(parents=True)
        for d in (".gemini/config/skills", ".codex/skills", ".claude/skills"):
            (self.home / d).mkdir(parents=True)

        claude_prefix = "# My Claude Rules\nKeep this untouched.\n"
        codex_prefix = "# My Codex Rules\nAlso keep this.\n"
        claude_md.write_text(claude_prefix)
        codex_md.write_text(codex_prefix)

        r1 = _run_install(self.home)
        self.assertEqual(r1.returncode, 0, msg=r1.stderr)
        claude_after_1 = claude_md.read_text()
        codex_after_1 = codex_md.read_text()

        r2 = _run_install(self.home)
        self.assertEqual(r2.returncode, 0, msg=r2.stderr)
        self.assertEqual(claude_md.read_text(), claude_after_1)
        self.assertEqual(codex_md.read_text(), codex_after_1)

        self.assertTrue(claude_after_1.startswith(claude_prefix))
        self.assertTrue(codex_after_1.startswith(codex_prefix))
        self.assertEqual(claude_after_1.count(MARKER), 2)
        self.assertEqual(codex_after_1.count(MARKER), 2)
        self.assertIn(f"@{REPO / 'global' / 'shared-context.md'}", claude_after_1)
        self.assertIn(PROTOCOL.strip(), codex_after_1)
        self.assertTrue((self.home / ".codex" / "skills" / "agent-link").is_symlink())
        self.assertTrue((self.home / ".claude" / "skills" / "agent-link").is_symlink())
        self.assertTrue((self.home / ".gemini" / "config" / "skills" / "agent-link").is_symlink())

    def test_conflicting_regular_file_aborts_before_mutation(self) -> None:
        conflict = self.home / ".local" / "bin" / "agent-link"
        conflict.parent.mkdir(parents=True)
        conflict.write_text("#!/bin/sh\necho keep-me\n")
        claude_md = self.home / ".claude" / "CLAUDE.md"

        res = _run_install(self.home)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("conflict", (res.stderr + res.stdout).lower())
        self.assertFalse(conflict.is_symlink())
        self.assertIn("keep-me", conflict.read_text())
        self.assertFalse(claude_md.exists())
        self.assertFalse((self.home / ".agents" / "skills" / "agent-link").exists())

    def test_malformed_marker_rejected_without_mutation(self) -> None:
        for count in (1, 3):
            with self.subTest(marker_count=count):
                sub_home = self.tmp / f"marker-{count}"
                claude_md = sub_home / ".claude" / "CLAUDE.md"
                claude_md.parent.mkdir(parents=True)
                original = "\n".join([MARKER if i % 2 == 0 else "content" for i in range(count * 2 - 1)]) + "\n"
                original_lines = original.replace(MARKER, "X")
                body = (MARKER + "\n" + "stale\n") * count + "tail\n"
                self.assertEqual(body.count(MARKER), count)
                claude_md.write_text(body)
                _ = original_lines

                res = _run_install(sub_home)
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(claude_md.read_text(), body)
                self.assertFalse((sub_home / ".local" / "bin" / "agent-link").exists())

    def test_doctor_reports_core_ok_and_missing_optional_tools(self) -> None:
        res_install = _run_install(self.home)
        self.assertEqual(res_install.returncode, 0, msg=res_install.stderr)

        empty_bin = self.tmp / "empty-bin"
        empty_bin.mkdir()
        res = _run_doctor(self.home, "--json", extra_path=empty_bin)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["core_ok"])
        self.assertEqual(data["optional_docmd"]["status"], "missing")
        self.assertEqual(data["optional_agentmemory"]["status"], "missing")
        self.assertFalse(data["live_checked"])

    def test_doctor_detects_missing_agent_link_and_broken_symlink(self) -> None:
        res_install = _run_install(self.home)
        self.assertEqual(res_install.returncode, 0, msg=res_install.stderr)

        rule_link = self.home / ".gemini" / "config" / "rules" / "shared-context.md"
        rule_link.unlink()
        rule_link.symlink_to(self.tmp / "does-not-exist.md")

        res = _run_doctor(self.home, "--json")
        self.assertNotEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertFalse(data["core_ok"])
        self.assertTrue(any("broken" in e.lower() for e in data["errors"]))

    def test_doctor_never_invokes_pnpm_and_never_reads_env_canary(self) -> None:
        res_install = _run_install(self.home)
        self.assertEqual(res_install.returncode, 0, msg=res_install.stderr)

        sentinel_dir = self.tmp / "sentinel-bin"
        sentinel_dir.mkdir()
        flag_file = self.tmp / "pnpm-was-called"
        sentinel_pnpm = sentinel_dir / "pnpm"
        sentinel_pnpm.write_text(
            textwrap.dedent(
                f"""\
                #!/bin/sh
                echo called > "{flag_file}"
                exit 99
                """
            )
        )
        sentinel_pnpm.chmod(sentinel_pnpm.stat().st_mode | stat.S_IEXEC)

        env_canary = self.home / ".env.local"
        env_canary.write_text("SECRET_CANARY=SUPER_SECRET_VALUE_999\n")

        res = _run_doctor(self.home, "--json", extra_path=sentinel_dir)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertFalse(flag_file.exists(), "doctor.py must never invoke pnpm")
        self.assertNotIn("SUPER_SECRET_VALUE_999", res.stdout + res.stderr)

    def test_inline_marker_and_crlf_preserved(self) -> None:
        claude_md = self.home / ".claude" / "CLAUDE.md"
        claude_md.parent.mkdir(parents=True)
        inline_text = f"before {MARKER} middle {MARKER} after\n"
        claude_md.write_text(inline_text)
        r_inline = _run_install(self.home)
        self.assertEqual(r_inline.returncode, 0, msg=r_inline.stderr)
        after_inline = claude_md.read_text()
        self.assertIn(inline_text.strip(), after_inline)

        # CRLF preservation outside the block across two runs.
        codex_md = self.home / ".codex" / "AGENTS.md"
        codex_md.parent.mkdir(parents=True, exist_ok=True)
        crlf_prefix = "# User CRLF\r\nLine two\r\n\r\n"
        codex_md.write_bytes(crlf_prefix.encode("utf-8"))
        r1 = _run_install(self.home)
        self.assertEqual(r1.returncode, 0, msg=r1.stderr)
        b1 = codex_md.read_bytes()
        r2 = _run_install(self.home)
        self.assertEqual(r2.returncode, 0, msg=r2.stderr)
        self.assertEqual(codex_md.read_bytes(), b1)
        self.assertTrue(b1.startswith(crlf_prefix.encode("utf-8")))

    def test_invalid_parent_and_directory_rule_target_preflight(self) -> None:
        bad_parent_home = self.tmp / "bad-parent"
        (bad_parent_home / ".local").mkdir(parents=True)
        (bad_parent_home / ".local" / "bin").write_text("not a dir\n")
        res1 = _run_install(bad_parent_home)
        self.assertNotEqual(res1.returncode, 0)
        self.assertFalse((bad_parent_home / ".agents" / "skills" / "agent-link").exists())

        bad_rule_home = self.tmp / "bad-rule"
        (bad_rule_home / ".codex" / "AGENTS.md").mkdir(parents=True)
        res2 = _run_install(bad_rule_home)
        self.assertNotEqual(res2.returncode, 0)
        self.assertFalse((bad_rule_home / ".local" / "bin" / "agent-link").exists())

        dangling_parent_home = self.tmp / "dangling-parent"
        (dangling_parent_home / ".local").mkdir(parents=True)
        (dangling_parent_home / ".local" / "bin").symlink_to(self.tmp / "missing-dir")
        res3 = _run_install(dangling_parent_home)
        self.assertNotEqual(res3.returncode, 0)
        self.assertFalse((dangling_parent_home / ".agents" / "skills" / "agent-link").exists())

    def test_doctor_detects_shadowed_agent_link_on_path(self) -> None:
        self.assertEqual(_run_install(self.home).returncode, 0)
        shadow_dir = self.tmp / "shadow-bin"
        shadow_dir.mkdir()
        shadow_bin = shadow_dir / "agent-link"
        shadow_bin.symlink_to("/bin/false")
        env = _make_env(self.home)
        env["PATH"] = f"{shadow_dir}:{env['PATH']}"
        res = subprocess.run(["python3", str(DOCTOR_PY), "--json"], env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertTrue(any("shadows" in e.lower() for e in json.loads(res.stdout)["errors"]))

    def test_doctor_detects_wrong_target_stale_block_and_unsafe_rule_symlink(self) -> None:
        self.assertEqual(_run_install(self.home).returncode, 0)

        # Wrong symlink target (/bin/false instead of repo script).
        agent_link_bin = self.home / ".local" / "bin" / "agent-link"
        agent_link_bin.unlink()
        agent_link_bin.symlink_to("/bin/false")
        r_wrong = _run_doctor(self.home, "--json")
        self.assertNotEqual(r_wrong.returncode, 0)
        self.assertTrue(any("wrong symlink target" in e.lower() for e in json.loads(r_wrong.stdout)["errors"]))

        # Restore link, inject stale Codex block.
        agent_link_bin.unlink()
        agent_link_bin.symlink_to(REPO / "skills" / "agent-link" / "scripts" / "agent-link")
        codex_md = self.home / ".codex" / "AGENTS.md"
        codex_md.write_text(f"{MARKER}\nstale body\n{MARKER}\n")
        r_stale = _run_doctor(self.home, "--json")
        self.assertNotEqual(r_stale.returncode, 0)
        self.assertTrue(any("stale" in e.lower() for e in json.loads(r_stale.stdout)["errors"]))

        # Replace Claude rule file with symlink to .env.local canary and verify doctor never reads it.
        env_canary = self.home / ".env.local"
        env_canary.write_text("CANARY_RULE_SYMLINK_SECRET=99999\n")
        claude_md = self.home / ".claude" / "CLAUDE.md"
        claude_md.unlink()
        claude_md.symlink_to(env_canary)
        r_sym = _run_doctor(self.home, "--json")
        self.assertNotEqual(r_sym.returncode, 0)
        self.assertNotIn("99999", r_sym.stdout + r_sym.stderr)
        self.assertTrue(any("unsafe symlink" in e.lower() for e in json.loads(r_sym.stdout)["errors"]))


if __name__ == "__main__":
    unittest.main()
