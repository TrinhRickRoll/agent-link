"""Validate ordered assignments before a coordinator dispatches parallel work."""
import json
import re
from pathlib import Path


def base_role(role):
    return "coder" if re.fullmatch(r"coder-[a-z0-9][a-z0-9_-]*", role or "") else role


def load(path, root):
    root = Path(root).resolve()
    plan = json.loads(Path(path).read_text())
    if not isinstance(plan, list) or not plan:
        raise ValueError("expected a nonempty array of assignments")
    tasks, ancestors, owners = {}, {}, {}
    for i, item in enumerate(plan, 1):
        if not isinstance(item, dict):
            raise ValueError(f"assignment {i} must be an object")
        role = item.get("role")
        if not isinstance(role, str) or base_role(role) != "coder" or role in tasks:
            raise ValueError(f"invalid or duplicate coder role at assignment {i}")
        for key in ("rules", "steps", "acceptance", "tests"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"{role} requires {key}")
        deps = item.get("after")
        if not isinstance(deps, list) or any(not isinstance(d, str) or d not in tasks for d in deps):
            raise ValueError(f"{role} must list dependencies in after using earlier roles")
        ancestors[role] = set(deps)
        for dep in deps:
            ancestors[role].update(ancestors[dep])
        files = item.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError(f"{role} requires explicit files")
        for name in files:
            if (not isinstance(name, str) or not name.strip() or name.endswith("/")
                    or Path(name).is_absolute() or ".." in Path(name).parts
                    or any(c in name for c in "*?[]\\\x00")):
                raise ValueError(f"{role} needs literal repo-relative files")
            target = (root / name).resolve()
            if not target.is_relative_to(root) or target.is_dir():
                raise ValueError(f"{role} invalid file {name}")
            for existing, owner in owners.items():
                if owner not in ancestors[role] and (existing.is_relative_to(target)
                                                     or target.is_relative_to(existing)):
                    raise ValueError(f"{role} conflicts with {owner} on {name}. Assign one owner or order via after.")
            owners[target] = role
        tasks[role] = item
    return tasks
