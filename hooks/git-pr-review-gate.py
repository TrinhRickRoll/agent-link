#!/usr/bin/env python3
"""Shared hook for Claude Code, Codex, and AGY (Antigravity).

1. Prompt-level routing (`UserPromptSubmit` on Claude/Codex, `PreInvocation`
   with `invocationNum == 0` on AGY):
   - Commit/push requests -> instruct coordinator to spawn `git-manager` in a
     separate context (with tester gate + diff analysis).
   - Code review requests -> instruct coordinator to dispatch `reviewer`.
   - Create PR requests -> instruct coordinator to verify reviewer APPROVE +
     tester pass, then spawn `git-manager` for the PR.
2. Tool-level safety gate (`PreToolUse` on all 3 CLIs):
   - Intercepts `git commit`, `git push`, and `gh pr create` with `ask`.

Fails open on unrelated commands, prompts, or malformed input.
"""
from __future__ import annotations

import json
import re
import sys

GIT_COMMIT_RE = re.compile(r"(?:^|[;&|]\s*|\n\s*)git\s+(?:-C\s+\S+\s+)?commit\b")
GIT_PUSH_RE = re.compile(r"(?:^|[;&|]\s*|\n\s*)git\s+(?:-C\s+\S+\s+)?push\b")
GH_PR_CREATE_RE = re.compile(r"(?:^|[;&|]\s*|\n\s*)gh\s+pr\s+create\b")

COMMIT_INTENT_RE = re.compile(r"\b(commit|push)\b", re.IGNORECASE)
REVIEW_INTENT_RE = re.compile(r"\b(code\s+review|review\s+(the\s+)?(code|diff|changes|pr))\b", re.IGNORECASE)
PR_INTENT_RE = re.compile(r"\b(create\s+(a\s+)?pr|open\s+(a\s+)?pr|pull\s+request)\b", re.IGNORECASE)


def extract_command(payload: dict) -> str:
    """Support AGY (`toolCall.args.CommandLine`) and Claude/Codex (`tool_input.command`)."""
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        args = tool_call.get("args")
        if isinstance(args, dict) and isinstance(args.get("CommandLine"), str):
            return args["CommandLine"]
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            if isinstance(tool_input.get(key), str):
                return tool_input[key]
    return ""


def is_agy_payload(payload: dict) -> bool:
    return "toolCall" in payload or "hookEventName" in payload or "invocationNum" in payload


def prompt_directive(text: str) -> str | None:
    """Return a routing instruction to spawn the right agent for the prompt."""
    parts: list[str] = []
    if PR_INTENT_RE.search(text):
        parts.append(
            "PR workflow requested: confirm reviewer APPROVE and tester pass on the current diff, "
            "then spawn the dedicated `git-manager` subagent (separate context) to run `gh pr create` "
            "with a clean diff summary. Do not open the PR inline before those checks pass."
        )
    elif COMMIT_INTENT_RE.search(text):
        parts.append(
            "Git workflow requested: spawn a new `git-manager` subagent (separate context) instead of "
            "committing/pushing inline. Give it the repo path and tester verification evidence. "
            "`git-manager` must inspect `git status`/`git diff`, exclude secrets and unrelated edits, "
            "stop with BLOCKED if tester verification is missing/failing, and report commit hashes."
        )
    if REVIEW_INTENT_RE.search(text):
        parts.append(
            "Code review requested: dispatch a dedicated `reviewer` (Codex via `agent-link` when in Herdr, "
            "or native reviewer subagent) to inspect the diff against the plan/requirements, flag scope drift "
            "and edge cases, and return APPROVE or CHANGES with path:line evidence."
        )
    return "\n".join(parts) if parts else None


def check_command(cmd: str, last_user_input: str) -> tuple[str, str] | None:
    """Return (decision, reason) if the command needs gating, else None."""
    if GH_PR_CREATE_RE.search(cmd):
        if last_user_input and not PR_INTENT_RE.search(last_user_input):
            return (
                "ask",
                "PR gate: confirm explicit PR request in this turn, tester pass, and reviewer APPROVE before running `gh pr create`.",
            )
        return (
            "ask",
            "Create PR checklist: (1) reviewer APPROVE on current diff, (2) tester passed, (3) clean diff/no secrets, (4) accurate PR title/body.",
        )

    if GIT_PUSH_RE.search(cmd):
        if last_user_input and not re.search(r"\bpush\b", last_user_input, re.IGNORECASE):
            return (
                "ask",
                "Git manager gate: current prompt did not explicitly ask to push. Spawn `git-manager` only after explicit push confirmation + reviewer APPROVE + tester pass.",
            )
        return (
            "ask",
            "Push checklist: (1) code review APPROVE, (2) tester pass for pushed commits, (3) no force-push unless requested.",
        )

    if GIT_COMMIT_RE.search(cmd):
        if last_user_input and not re.search(r"\b(commit|stage)\b", last_user_input, re.IGNORECASE):
            return (
                "ask",
                "Git manager gate: current prompt did not explicitly ask to commit. Spawn `git-manager` only when explicitly requested, with tester pass verified.",
            )
        return (
            "ask",
            "Git manager checklist: (1) tester passed for staged files, (2) git status/diff checked (no secrets/unrelated edits), (3) focused conventional commit without AI refs.",
        )

    return None


def main() -> None:
    raw = sys.stdin.read().strip()
    if not raw:
        return
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return

    event = payload.get("hookEventName") or payload.get("hook_event_name") or ""
    last_user_input = payload.get("lastUserInput") or payload.get("prompt") or ""
    if not isinstance(last_user_input, str):
        last_user_input = ""

    # Prompt-level routing: spawn git-manager / reviewer on user intent.
    if event in ("PreInvocation", "UserPromptSubmit") or ("invocationNum" in payload):
        if event == "PreInvocation" and payload.get("invocationNum", 0) != 0:
            return
        directive = prompt_directive(last_user_input)
        if not directive:
            return
        if is_agy_payload(payload):
            print(json.dumps({
                "injectSteps": [{"systemMessage": {"systemMessage": directive}}]
            }))
        else:
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": directive,
                }
            }))
        return

    # Tool-level safety gate.
    cmd = extract_command(payload)
    if not cmd:
        return
    result = check_command(cmd, last_user_input)
    if not result:
        return
    decision, reason = result
    if is_agy_payload(payload):
        print(json.dumps({"decision": decision, "reason": reason}))
    else:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": event or "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Fail open so unrelated tool calls or prompts are never broken.
        pass
