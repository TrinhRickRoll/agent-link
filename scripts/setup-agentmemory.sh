#!/usr/bin/env bash
# Opt-in helper for loosely coupled rohitg00/agentmemory MCP + pre-capture hook config.
# Never invoked by default install.sh; never merges into agent-link's memory.db.
# Automatic hooks stay DISABLED for all clients until a verified client adapter
# runs from any working directory and demonstrably blocks capture on filter failure.
set -euo pipefail

# Use -c instead of a heredoc so --filter-event keeps stdin intact for piped event JSON.
PY_SCRIPT='
import argparse
import json
import re
import sys
from pathlib import Path

MANAGED_KEY = "agentmemory"
HOOKS_KEY = "agentmemoryHooks"
# Keep empty until a real client adapter verifies pre-capture exclusion from any CWD.
VERIFIED_CLIENTS: set[str] = set()
APPROVED_FIELDS = ("path", "content")
DEFAULT_EXCLUDES = [
    ".env*",
    "*.env",
    "*.pem",
    "*.key",
    "*credentials*",
    "transcript*.jsonl",
    "/tmp/agent-link/**",
]
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{12,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bbearer\s+\S+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(api_key|secret_key|password|access_token)\s*[:=]\s*\S+"),
)


def _is_sensitive_path(raw_path: str) -> str | None:
    if not raw_path:
        return None
    candidates = [Path(raw_path)]
    try:
        candidates.append(Path(raw_path).resolve(strict=False))
    except (OSError, RuntimeError):
        return "path_resolution_error"
    for p in candidates:
        s = str(p).replace("\\", "/")
        name = p.name.lower()
        if "/tmp/agent-link/" in s or s == "/tmp/agent-link":
            return "agent_link_channel_path"
        if name.startswith(".env") or name.endswith(".env"):
            return "env_file_or_target"
        if name.endswith((".pem", ".key")) or "credentials" in name:
            return "credential_file"
        if name.startswith("transcript") and name.endswith(".jsonl"):
            return "raw_transcript"
    return None


def _is_sensitive_content(content: str) -> str | None:
    for pat in SECRET_PATTERNS:
        if pat.search(content):
            return "secret_pattern"
    return None


def _scan_value(val: object) -> str | None:
    if isinstance(val, str):
        # Check both path heuristics and secret patterns on string leaves.
        if "/" in val or "\\" in val or val.startswith(".env"):
            pr = _is_sensitive_path(val)
            if pr:
                return pr
        return _is_sensitive_content(val)
    if isinstance(val, dict):
        for k, v in val.items():
            if isinstance(k, str) and k.lower() in ("file_path", "path", "target", "filename") and isinstance(v, str):
                pr = _is_sensitive_path(v)
                if pr:
                    return pr
            reason = _scan_value(v)
            if reason:
                return reason
    if isinstance(val, list):
        for item in val:
            reason = _scan_value(item)
            if reason:
                return reason
    return None


def filter_event(raw_json: str) -> dict:
    try:
        event = json.loads(raw_json)
    except json.JSONDecodeError:
        return {"dropped": True, "reason": "malformed_event"}
    if not isinstance(event, dict):
        return {"dropped": True, "reason": "invalid_event_shape"}
    reason = _scan_value(event)
    if reason:
        return {"dropped": True, "reason": reason}
    # Forward only approved observation fields with strict string values.
    unknown = set(event.keys()) - set(APPROVED_FIELDS)
    if unknown:
        return {"dropped": True, "reason": "unknown_event_shape"}
    sanitized: dict[str, str] = {}
    for k in APPROVED_FIELDS:
        if k in event:
            if not isinstance(event[k], str):
                return {"dropped": True, "reason": "non_string_field"}
            sanitized[k] = event[k]
    return {"dropped": False, "event": sanitized}


def build_mcp_entry() -> dict:
    return {"command": "agentmemory", "args": ["mcp"]}


def build_hooks_entry(client: str) -> dict:
    if client in VERIFIED_CLIENTS:
        return {
            "enabled": True,
            "client": client,
            "exclude": DEFAULT_EXCLUDES,
        }
    return {
        "enabled": False,
        "client": client,
        "exclude": DEFAULT_EXCLUDES,
        "reason": f"pre-capture exclusion not verified for client '\''{client}'\''",
    }


def _is_managed_hooks(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    client = entry.get("client")
    if not isinstance(client, str):
        return False
    return entry == build_hooks_entry(client)


def load_config(path: Path) -> dict:
    if path.suffix.lower() not in (".json", ""):
        print(f"error: unsupported config format {path.suffix!r} (JSON only)", file=sys.stderr)
        sys.exit(1)
    if not path.exists():
        return {"mcpServers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"error: malformed JSON in {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(data, dict):
        print(f"error: expected JSON object in {path}", file=sys.stderr)
        sys.exit(1)
    servers = data.get("mcpServers")
    if servers is None:
        data["mcpServers"] = {}
    elif not isinstance(servers, dict):
        print(f"error: expected '\''mcpServers'\'' object in {path}", file=sys.stderr)
        sys.exit(1)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Opt-in agentmemory config and filter helper.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--enable", action="store_true", help="Register managed agentmemory config.")
    mode.add_argument("--disable", action="store_true", help="Remove managed agentmemory config.")
    mode.add_argument("--filter-event", action="store_true", help="Filter a hook event JSON from stdin.")
    parser.add_argument("--client", help="Target CLI name (e.g. claude, codex, agy).")
    parser.add_argument("--config", help="Path to JSON config file.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing.")
    args = parser.parse_args()

    if args.filter_event:
        print(json.dumps(filter_event(sys.stdin.read())))
        return 0

    if not args.config or not args.client:
        print("error: --config and --client are required for --enable/--disable", file=sys.stderr)
        return 1

    config_path = Path(args.config)
    data = load_config(config_path)
    servers = data["mcpServers"]

    if args.enable:
        desired_mcp = build_mcp_entry()
        desired_hooks = build_hooks_entry(args.client)
        existing_mcp = servers.get(MANAGED_KEY)
        existing_hooks = data.get(HOOKS_KEY)
        if existing_mcp is not None and existing_mcp != desired_mcp:
            print(
                f"error: conflicting '\''{MANAGED_KEY}'\'' entry in {config_path}; refusing to overwrite",
                file=sys.stderr,
            )
            return 1
        if existing_hooks is not None and existing_hooks != desired_hooks:
            print(
                f"error: conflicting '\''{HOOKS_KEY}'\'' entry in {config_path}; refusing to overwrite",
                file=sys.stderr,
            )
            return 1
        if existing_mcp == desired_mcp and existing_hooks == desired_hooks:
            print(f"unchanged: {MANAGED_KEY} already configured in {config_path}")
            return 0
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "action": "enable",
                        "config": str(config_path),
                        "entry": {MANAGED_KEY: desired_mcp},
                        HOOKS_KEY: desired_hooks,
                    },
                    indent=2,
                )
            )
            return 0
        servers[MANAGED_KEY] = desired_mcp
        data[HOOKS_KEY] = desired_hooks
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"enabled: {MANAGED_KEY} in {config_path} (hooks={desired_hooks['\''enabled'\'']})")
        return 0

    # --disable: require exact client ownership evidence for both MCP and hooks.
    has_mcp = MANAGED_KEY in servers
    has_hooks = HOOKS_KEY in data
    if not has_mcp and not has_hooks:
        print(f"unchanged: {MANAGED_KEY} not present in {config_path}")
        return 0
    if not has_hooks:
        print(
            f"error: refusing to remove unowned '\''{MANAGED_KEY}'\'' entry in {config_path} (missing {HOOKS_KEY})",
            file=sys.stderr,
        )
        return 1
    if has_mcp and servers[MANAGED_KEY] != build_mcp_entry():
        print(
            f"error: refusing to remove foreign/modified '\''{MANAGED_KEY}'\'' entry in {config_path}",
            file=sys.stderr,
        )
        return 1
    if not _is_managed_hooks(data[HOOKS_KEY]):
        print(
            f"error: refusing to remove foreign/modified '\''{HOOKS_KEY}'\'' entry in {config_path}",
            file=sys.stderr,
        )
        return 1
    if data[HOOKS_KEY].get("client") != args.client:
        print(
            f"error: refusing to remove '\''{HOOKS_KEY}'\'' owned by client {data[HOOKS_KEY].get('\''client'\'')!r}",
            file=sys.stderr,
        )
        return 1
    if args.dry_run:
        print(
            json.dumps(
                {"action": "disable", "config": str(config_path), "remove": [MANAGED_KEY, HOOKS_KEY]},
                indent=2,
            )
        )
        return 0
    servers.pop(MANAGED_KEY, None)
    data.pop(HOOKS_KEY, None)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"disabled: {MANAGED_KEY} in {config_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'

exec python3 -c "$PY_SCRIPT" "$@"
