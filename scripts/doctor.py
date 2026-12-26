#!/usr/bin/env python3
"""Read-only environment and wiring health check for RickRoll-Agent.

Never invokes pnpm, never reads .env contents, and never makes network calls
unless --check-live is explicitly passed.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
PROTOCOL_PATH = REPO / "global" / "shared-context.md"
MARK = "<!-- rickroll-agent -->"
AGENTMEMORY_HEALTH_URL = "http://localhost:3111/agentmemory/health"


def _check_symlink(path: Path, expected_target: Path | None, errors: list[str]) -> dict[str, Any]:
    if not path.is_symlink():
        if path.exists():
            errors.append(f"conflict (not a symlink): {path}")
            return {"path": str(path), "ok": False, "state": "conflict"}
        errors.append(f"missing symlink: {path}")
        return {"path": str(path), "ok": False, "state": "missing"}
    raw_target = os.readlink(path)
    if not path.exists():
        errors.append(f"broken symlink: {path} -> {raw_target}")
        return {"path": str(path), "ok": False, "state": "broken", "target": raw_target}
    resolved = path.resolve()
    if expected_target is not None and resolved != expected_target.resolve():
        errors.append(f"wrong symlink target: {path} -> {resolved} (expected {expected_target.resolve()})")
        return {"path": str(path), "ok": False, "state": "wrong_target", "target": str(resolved)}
    return {"path": str(path), "ok": True, "state": "ok", "target": str(resolved)}


def _extract_block(path: Path, expected_body: str, errors: list[str]) -> dict[str, Any]:
    if path.is_symlink():
        errors.append(f"unsafe symlink at protocol file (refusing to read): {path}")
        return {"path": str(path), "ok": False, "state": "unsafe_symlink"}
    if not path.is_file():
        errors.append(f"missing protocol file: {path}")
        return {"path": str(path), "ok": False, "state": "missing"}
    text = path.read_bytes().decode("utf-8", errors="replace")
    lines = text.splitlines()
    marker_idxs = [i for i, ln in enumerate(lines) if ln == MARK]
    if len(marker_idxs) != 2:
        errors.append(f"malformed marker block in {path}: found {len(marker_idxs)} standalone markers")
        return {"path": str(path), "ok": False, "state": "malformed", "markers": len(marker_idxs)}
    actual_body = "\n".join(lines[marker_idxs[0] + 1 : marker_idxs[1]]).strip()
    if actual_body != expected_body.strip():
        errors.append(f"stale protocol block in {path}")
        return {"path": str(path), "ok": False, "state": "stale"}
    return {"path": str(path), "ok": True, "state": "ok", "markers": 2}


def _probe_optional_binary(name: str) -> dict[str, Any]:
    found = shutil.which(name)
    return {"status": "installed" if found else "missing", "path": found}


def _probe_agentmemory(check_live: bool) -> dict[str, Any]:
    info = _probe_optional_binary("agentmemory")
    if not check_live:
        return info
    try:
        with urllib.request.urlopen(AGENTMEMORY_HEALTH_URL, timeout=1.5) as resp:
            info["live_status"] = "ok" if 200 <= resp.status < 300 else f"http_{resp.status}"
    except (urllib.error.URLError, OSError, ValueError):
        info["live_status"] = "offline"
    return info


def collect_report(home: Path, check_live: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    expected_agent_link = REPO / "skills" / "agent-link" / "scripts" / "agent-link"
    expected_skill_dir = REPO / "skills" / "agent-link"
    expected_protocol_text = PROTOCOL_PATH.read_text(encoding="utf-8")

    agent_link_bin = home / ".local" / "bin" / "agent-link"
    hub_skill = home / ".agents" / "skills" / "agent-link"
    rule_link = home / ".gemini" / "config" / "rules" / "shared-context.md"

    links = {
        "agent_link_bin": _check_symlink(agent_link_bin, expected_agent_link, errors),
        "hub_agent_link_skill": _check_symlink(hub_skill, expected_skill_dir, errors),
        "gemini_rule": _check_symlink(rule_link, PROTOCOL_PATH, errors),
    }

    if links["agent_link_bin"]["ok"] and not os.access(agent_link_bin, os.X_OK):
        errors.append(f"agent-link is not executable: {agent_link_bin}")
        links["agent_link_bin"]["ok"] = False

    which_agent_link = shutil.which("agent-link")
    if which_agent_link is None:
        warnings.append("agent-link not found on PATH")
    else:
        which_resolved = Path(which_agent_link).resolve()
        if which_resolved != expected_agent_link.resolve():
            errors.append(
                f"PATH shadows agent-link: {which_agent_link} -> {which_resolved} (expected {expected_agent_link.resolve()})"
            )

    for cli_dir in (
        home / ".gemini" / "config" / "skills",
        home / ".codex" / "skills",
        home / ".claude" / "skills",
    ):
        if cli_dir.is_dir():
            links[str(cli_dir / "agent-link")] = _check_symlink(
                cli_dir / "agent-link", expected_skill_dir, errors
            )

    rules_blocks = {
        "claude": _extract_block(home / ".claude" / "CLAUDE.md", f"@{PROTOCOL_PATH}", errors),
        "codex": _extract_block(home / ".codex" / "AGENTS.md", expected_protocol_text, errors),
    }

    tools = {
        "herdr": _probe_optional_binary("herdr"),
        "agy": _probe_optional_binary("agy"),
        "codex": _probe_optional_binary("codex"),
        "claude": _probe_optional_binary("claude"),
        "mise": _probe_optional_binary("mise"),
        "direnv": _probe_optional_binary("direnv"),
    }

    # Existence-only metadata for user-managed env files (never read contents).
    env_sharing = {
        "pnpm_on_path": shutil.which("pnpm") is not None,
        "pnpm_invoked": False,
        "mise_installed": tools["mise"]["status"] == "installed",
        "env_files_present": [
            name for name in (".env", ".env.local") if (home / name).exists()
        ],
    }

    optional_docmd = _probe_optional_binary("docmd")
    optional_agentmemory = _probe_agentmemory(check_live=check_live)

    if optional_docmd["status"] == "missing":
        warnings.append("optional tool docmd not installed")
    if optional_agentmemory["status"] == "missing":
        warnings.append("optional tool agentmemory not installed")

    return {
        "repo": str(REPO),
        "home": str(home),
        "core_ok": len(errors) == 0,
        "live_checked": check_live,
        "errors": errors,
        "warnings": warnings,
        "links": links,
        "rules_blocks": rules_blocks,
        "tools": tools,
        "env_sharing": env_sharing,
        "optional_docmd": optional_docmd,
        "optional_agentmemory": optional_agentmemory,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only health check for RickRoll-Agent.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")
    parser.add_argument(
        "--check-live",
        action="store_true",
        help="Allow non-fatal localhost health probe for optional agentmemory.",
    )
    args = parser.parse_args(argv)

    home = Path(os.environ.get("HOME", str(Path.home())))
    report = collect_report(home, check_live=args.check_live)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "OK" if report["core_ok"] else "FAILED"
        print(f"RickRoll-Agent doctor: {status}")
        for err in report["errors"]:
            print(f"  ERROR: {err}")
        for warn in report["warnings"]:
            print(f"  WARN: {warn}")
        print(f"  docmd: {report['optional_docmd']['status']}")
        print(f"  agentmemory: {report['optional_agentmemory']['status']}")

    return 0 if report["core_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
