#!/usr/bin/env bash
# Opt-in helper to register or remove a managed stdio `docmd mcp` entry in a JSON MCP config.
# Never invoked by default install.sh; never downloads packages or edits source docs.
# Resolves --docs-dir / --out-dir to absolute paths and refuses foreign/modified entries.
set -euo pipefail

python3 - "$@" <<'PY'
import argparse
import json
import sys
from pathlib import Path

MANAGED_KEY = "docmd"


def is_managed_entry(entry: object) -> bool:
    if not isinstance(entry, dict) or set(entry.keys()) != {"command", "args"}:
        return False
    if entry.get("command") != "docmd":
        return False
    args = entry.get("args")
    if not isinstance(args, list):
        return False
    if len(args) == 3:
        return args[0] == "mcp" and args[1] == "--docs" and isinstance(args[2], str) and Path(args[2]).is_absolute()
    if len(args) == 5:
        return (
            args[0] == "mcp"
            and args[1] == "--docs"
            and isinstance(args[2], str)
            and Path(args[2]).is_absolute()
            and args[3] == "--out"
            and isinstance(args[4], str)
            and Path(args[4]).is_absolute()
        )
    return False


def build_entry(docs_dir: str, out_dir: str | None) -> dict:
    resolved_docs = str(Path(docs_dir).resolve())
    args = ["mcp", "--docs", resolved_docs]
    if out_dir:
        args.extend(["--out", str(Path(out_dir).resolve())])
    return {"command": "docmd", "args": args}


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
        print(f"error: expected 'mcpServers' object in {path}", file=sys.stderr)
        sys.exit(1)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Opt-in docmd MCP config helper.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--enable", action="store_true", help="Add or verify managed docmd MCP entry.")
    mode.add_argument("--disable", action="store_true", help="Remove managed docmd MCP entry.")
    parser.add_argument("--config", required=True, help="Path to JSON MCP config file.")
    parser.add_argument("--docs-dir", help="Path to existing Markdown docs directory.")
    parser.add_argument("--out-dir", help="Optional build/index output directory.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing.")
    args = parser.parse_args()

    config_path = Path(args.config)
    data = load_config(config_path)
    servers = data["mcpServers"]

    if args.enable:
        if not args.docs_dir:
            print("error: --docs-dir is required with --enable", file=sys.stderr)
            return 1
        desired = build_entry(args.docs_dir, args.out_dir)
        existing = servers.get(MANAGED_KEY)
        if existing is not None and existing != desired:
            print(
                f"error: conflicting '{MANAGED_KEY}' entry in {config_path}; refusing to overwrite",
                file=sys.stderr,
            )
            return 1
        if existing == desired:
            print(f"unchanged: {MANAGED_KEY} already configured in {config_path}")
            return 0
        if args.dry_run:
            print(json.dumps({"action": "enable", "config": str(config_path), "entry": {MANAGED_KEY: desired}}, indent=2))
            return 0
        servers[MANAGED_KEY] = desired
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"enabled: {MANAGED_KEY} in {config_path}")
        return 0

    # --disable: refuse to remove foreign/modified entries.
    if MANAGED_KEY not in servers:
        print(f"unchanged: {MANAGED_KEY} not present in {config_path}")
        return 0
    existing = servers[MANAGED_KEY]
    if not is_managed_entry(existing):
        print(
            f"error: refusing to remove foreign/modified '{MANAGED_KEY}' entry in {config_path}",
            file=sys.stderr,
        )
        return 1
    if args.dry_run:
        print(json.dumps({"action": "disable", "config": str(config_path), "remove": MANAGED_KEY}, indent=2))
        return 0
    del servers[MANAGED_KEY]
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"disabled: {MANAGED_KEY} in {config_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
PY
