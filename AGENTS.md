# Project Rules

## Public GitHub Repository Rule

- While this repository is public, **only the repository owner** may edit or push directly to it.
- Non-owners / visitors are **pull-only** on the upstream repository: **fork first** to make changes and submit a pull request instead of pushing or editing upstream directly.

## Project Map

- `skills/agent-link/scripts/agent-link` is the Python CLI for Herdr workers, threads and memory.
- `skills/agent-link/scripts/memory_store.py` owns SQLite migrations and persistent state.
- `global/shared-context.md` defines cross-CLI instructions. Keep `skills/agent-link/SKILL.md` in sync.
- `install.sh` installs links and the inline Codex protocol (offline, preflights conflicts). No build step.
- `scripts/doctor.py` performs read-only health checks without invoking `pnpm` or reading `.env`.
- `python3 -m unittest discover -s tests -v` runs storage and simulated Herdr checks.
- `git diff --check` checks whitespace. No dedicated lint command.
