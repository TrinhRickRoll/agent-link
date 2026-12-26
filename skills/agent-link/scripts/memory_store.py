#!/usr/bin/env python3
"""Persistent, project-scoped SQLite + FTS5 memory store for agent-link.

Stores structured task state, reusable project knowledge, tracked Herdr workers,
and pending capture retries in a user-private directory outside repos and /tmp.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = 2

ALLOWED_TYPES = frozenset({
    "architecture",
    "decision",
    "plan",
    "verified_fix",
    "review_finding",
    "progress",
    "proposal",
    "open_question",
    "key_file",
})

ALLOWED_STATUSES = frozenset({"active", "proposed", "superseded", "deleted"})

DEFAULT_SEARCH_LIMIT = 5
DEFAULT_MAX_CHARS = 4000
MAX_SUMMARY_CHARS = 1500
MAX_EVIDENCE_ITEMS = 20

TYPE_RANK_BONUS = {
    "decision": -2.0,
    "verified_fix": -1.8,
    "architecture": -1.0,
    "plan": -0.6,
    "key_file": -0.5,
    "review_finding": -0.3,
    "progress": 0.0,
    "open_question": 0.0,
    "proposal": 0.5,
}

SECRET_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("OpenAI/API secret key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GitHub PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Bearer token", re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._\-]{12,}", re.I)),
    ("secret assignment", re.compile(
        r"\b(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|CLIENT_SECRET)"
        r"\s*[:=]\s*['\"]?([^\s'\"]{8,})['\"]?",
        re.I,
    )),
    ("URL credentials", re.compile(r"://[^/\s:@]+:[^/\s@]{4,}@")),
]

DIFF_PATTERNS = [
    re.compile(r"^diff --git ", re.M),
    re.compile(r"^\+\+\+ b/", re.M),
    re.compile(r"^@@ -\d+,\d+ \+\d+,\d+ @@", re.M),
]

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "does",
    "for", "from", "get", "has", "have", "how", "if", "in", "into", "is", "it",
    "its", "me", "my", "no", "not", "of", "on", "or", "our", "out", "should",
    "so", "some", "that", "the", "their", "then", "there", "these", "this",
    "to", "up", "use", "was", "we", "were", "what", "when", "where", "which",
    "who", "will", "with", "would", "you", "your",
})

PATH_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+(?::\d+(?:-\d+)?)?")


class MemoryError(Exception):
    """Base error for memory store operations."""


class ValidationError(MemoryError):
    """Raised when input fails field or privacy validation."""


class NotFoundError(MemoryError):
    """Raised when a requested record does not exist."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def default_db_path() -> Path:
    explicit = os.environ.get("AGENT_LINK_MEMORY_DB")
    if explicit:
        return Path(explicit).expanduser()
    data_dir = os.environ.get("AGENT_LINK_DATA_DIR")
    if data_dir:
        return Path(data_dir).expanduser() / "memory.db"
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / "agent-link" / "memory.db"


def ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def ensure_private_file(path: Path) -> None:
    if path.exists():
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def git_info(cwd: str | Path | None = None) -> tuple[str, str, str]:
    """Return (canonical_repo_root, branch, revision). Falls back to resolved cwd."""
    start = Path(cwd or os.getcwd()).resolve()
    def _git(*args: str) -> str:
        try:
            proc = subprocess.run(
                ["git", "-C", str(start), *args],
                capture_output=True,
                text=True,
                timeout=3,
            )
            return proc.stdout.strip() if proc.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    top = _git("rev-parse", "--show-toplevel")
    root = str(Path(top).resolve()) if top else str(start)
    branch = _git("rev-parse", "--abbrev-ref", "HEAD") or ""
    revision = _git("rev-parse", "--short=12", "HEAD") or ""
    return root, branch, revision


def canonical_repo_root(cwd: str | Path | None = None) -> str:
    return git_info(cwd)[0]


def normalize_text(text: str) -> str:
    cleaned = text.strip().lower()
    cleaned = re.sub(r"^[-*•]\s+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip(" .,;:")


def compute_content_hash(repo_root: str, mem_type: str, summary: str) -> str:
    payload = f"{repo_root}\n{mem_type}\n{normalize_text(summary)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def check_for_secrets_or_dumps(text: str, field_name: str = "summary") -> None:
    if not text:
        return
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            raise ValidationError(f"rejected {field_name}: looks like it contains a {label}")
    diff_hits = sum(1 for pat in DIFF_PATTERNS if pat.search(text))
    if diff_hits >= 2 or (diff_hits >= 1 and len(text) > 300):
        raise ValidationError(f"rejected {field_name}: raw diffs are not allowed in memory")


def validate_summary(summary: str) -> str:
    s = summary.strip()
    if not s:
        raise ValidationError("summary must not be empty")
    if len(s) > MAX_SUMMARY_CHARS:
        raise ValidationError(
            f"summary exceeds {MAX_SUMMARY_CHARS} chars ({len(s)}); store concise findings, not dumps"
        )
    check_for_secrets_or_dumps(s, "summary")
    return s


def validate_evidence(evidence: list[str] | None, mem_type: str) -> list[str]:
    cleaned: list[str] = []
    for item in evidence or []:
        s = item.strip()
        if not s:
            continue
        if len(s) > 300:
            raise ValidationError("evidence item exceeds 300 chars")
        check_for_secrets_or_dumps(s, "evidence")
        if s not in cleaned:
            cleaned.append(s)
    if len(cleaned) > MAX_EVIDENCE_ITEMS:
        cleaned = cleaned[:MAX_EVIDENCE_ITEMS]
    if mem_type == "verified_fix" and not cleaned:
        raise ValidationError("verified_fix requires at least one evidence path")
    return cleaned


def extract_paths(text: str) -> list[str]:
    seen: list[str] = []
    for m in PATH_RE.finditer(text):
        p = m.group(0)
        if p.startswith(("http://", "https://", "tmp/")):
            continue
        if p not in seen:
            seen.append(p)
    return seen


def build_fts_query(text: str, extra_paths: list[str] | None = None, max_terms: int = 16) -> str:
    raw = text + " " + " ".join(extra_paths or [])
    tokens = re.findall(r"[A-Za-z0-9_]+", raw.lower())
    chosen: list[str] = []
    for tok in tokens:
        if len(tok) < 2 or tok in STOPWORDS:
            continue
        if tok.isdigit():
            continue
        if tok not in chosen:
            chosen.append(tok)
        if len(chosen) >= max_terms:
            break
    if not chosen:
        return ""
    return " OR ".join(f'"{t}"' for t in chosen)


def _extract_section(markdown: str, headings: tuple[str, ...]) -> list[str]:
    """Extract bullet or non-empty lines under matching markdown headings."""
    lines = markdown.splitlines()
    collecting = False
    collected: list[str] = []
    for line in lines:
        m = re.match(r"^\s*#{1,4}\s+(.+?)\s*$", line)
        if m:
            title = m.group(1).strip().lower().rstrip(":")
            collecting = any(title == h or title.startswith(h) for h in headings)
            continue
        if collecting:
            stripped = line.strip()
            if not stripped or stripped in ("-", "—", "none", "n/a", "None", "N/A"):
                continue
            item = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", stripped).strip()
            if item and item.lower() not in ("none", "n/a", "(none)"):
                collected.append(item)
    return collected


def extract_structured_findings(reply_text: str, evidence_hint: list[str] | None = None) -> list[dict[str, Any]]:
    """Extract eligible durable findings from a structured worker reply.

    Proposals stay `proposal`/`proposed`; progress and unresolved issues become
    `progress`/`open_question` (`active`). Raw screen text without structured
    sections yields no findings.
    """
    if not reply_text or not reply_text.strip():
        return []
    evidence_lines = _extract_section(reply_text, ("evidence",))
    shared_evidence: list[str] = []
    for line in evidence_lines:
        paths = extract_paths(line)
        for p in paths or [line[:200]]:
            if p not in shared_evidence:
                shared_evidence.append(p)
    for p in evidence_hint or []:
        if p not in shared_evidence:
            shared_evidence.append(p)

    findings: list[dict[str, Any]] = []
    for item in _extract_section(reply_text, ("progress",)):
        findings.append({
            "type": "progress",
            "status": "active",
            "summary": item[:MAX_SUMMARY_CHARS],
            "evidence": extract_paths(item) or shared_evidence[:3],
        })
    for item in _extract_section(reply_text, ("decisions proposed", "proposed decisions", "proposals")):
        findings.append({
            "type": "proposal",
            "status": "proposed",
            "summary": item[:MAX_SUMMARY_CHARS],
            "evidence": extract_paths(item) or shared_evidence[:3],
        })
    for item in _extract_section(reply_text, ("tests", "verification")):
        findings.append({
            "type": "progress",
            "status": "active",
            "summary": f"Test/verify: {item}"[:MAX_SUMMARY_CHARS],
            "evidence": extract_paths(item) or shared_evidence[:3],
        })
    for item in _extract_section(reply_text, ("unresolved issues", "open questions", "blockers")):
        findings.append({
            "type": "open_question",
            "status": "active",
            "summary": item[:MAX_SUMMARY_CHARS],
            "evidence": extract_paths(item),
        })
    return findings


class MemoryStore:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path).expanduser() if db_path else default_db_path()
        ensure_private_dir(self.db_path.parent)
        self._init_schema()
        ensure_private_file(self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _run_tx(self, fn: Callable[[sqlite3.Connection], Any], retries: int = 5) -> Any:
        delay = 0.05
        for attempt in range(retries):
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                result = fn(conn)
                conn.execute("COMMIT")
                return result
            except sqlite3.OperationalError as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                msg = str(exc).lower()
                if ("locked" in msg or "busy" in msg) and attempt < retries - 1:
                    time.sleep(delay)
                    delay = min(delay * 2, 1.0)
                    continue
                raise MemoryError(f"database error: {exc}") from exc
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        finally:
            conn.close()

        def migrate(conn: sqlite3.Connection) -> None:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
            """)
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            current = int(row["v"]) if row and row["v"] is not None else 0
            if current < 1:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS tasks (
                        repo_root TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        goal TEXT NOT NULL,
                        branch TEXT NOT NULL DEFAULT '',
                        revision TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'active',
                        decisions_json TEXT NOT NULL DEFAULT '[]',
                        key_files_json TEXT NOT NULL DEFAULT '[]',
                        open_questions_json TEXT NOT NULL DEFAULT '[]',
                        progress_json TEXT NOT NULL DEFAULT '[]',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (repo_root, task_id)
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS memories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        repo_root TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        branch TEXT NOT NULL DEFAULT '',
                        revision TEXT NOT NULL DEFAULT '',
                        type TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        normalized_summary TEXT NOT NULL,
                        content_hash TEXT NOT NULL,
                        evidence_json TEXT NOT NULL DEFAULT '[]',
                        author TEXT NOT NULL DEFAULT 'unknown',
                        source_msg_id TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'active',
                        supersedes_id INTEGER,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_memories_scope
                    ON memories(repo_root, status, type)
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_memories_hash
                    ON memories(repo_root, content_hash)
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_memories_task
                    ON memories(repo_root, task_id)
                """)
                conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                        memory_id UNINDEXED,
                        repo_root UNINDEXED,
                        summary,
                        evidence,
                        type,
                        task_id,
                        author,
                        tokenize='porter unicode61'
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS workers (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        repo_root TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        role TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        name TEXT NOT NULL,
                        pane_id TEXT NOT NULL,
                        workspace_id TEXT NOT NULL DEFAULT '',
                        cwd TEXT NOT NULL,
                        created_by_task INTEGER NOT NULL DEFAULT 1,
                        status TEXT NOT NULL DEFAULT 'active',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE (repo_root, task_id, role, kind)
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS processed_messages (
                        repo_root TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        source_msg_id TEXT NOT NULL,
                        reply_hash TEXT NOT NULL,
                        captured_count INTEGER NOT NULL DEFAULT 0,
                        processed_at TEXT NOT NULL,
                        PRIMARY KEY (repo_root, task_id, source_msg_id)
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS pending_captures (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        repo_root TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        source_msg_id TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        error TEXT NOT NULL DEFAULT '',
                        attempts INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)
                conn.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (1, utc_now()),
                )

            if current < 2:
                conn.execute("ALTER TABLE workers ADD COLUMN kind_override INTEGER NOT NULL DEFAULT 0")
                conn.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (2, utc_now()),
                )

        self._run_tx(migrate)

    # ------------------------------------------------------------------ tasks

    def upsert_task(
        self,
        repo_root: str,
        task_id: str,
        goal: str,
        branch: str = "",
        revision: str = "",
        status: str = "active",
    ) -> dict[str, Any]:
        goal_clean = goal.strip()
        if goal_clean:
            check_for_secrets_or_dumps(goal_clean, "goal")
        now = utc_now()

        def op(conn: sqlite3.Connection) -> dict[str, Any]:
            row = conn.execute(
                "SELECT * FROM tasks WHERE repo_root = ? AND task_id = ?",
                (repo_root, task_id),
            ).fetchone()
            if row:
                new_goal = goal_clean or row["goal"]
                conn.execute(
                    """UPDATE tasks SET goal = ?, branch = ?, revision = ?, status = ?, updated_at = ?
                       WHERE repo_root = ? AND task_id = ?""",
                    (new_goal, branch or row["branch"], revision or row["revision"],
                     status or row["status"], now, repo_root, task_id),
                )
            else:
                conn.execute(
                    """INSERT INTO tasks(repo_root, task_id, goal, branch, revision, status, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (repo_root, task_id, goal_clean or "(fill in)", branch, revision, status, now, now),
                )
            return dict(conn.execute(
                "SELECT * FROM tasks WHERE repo_root = ? AND task_id = ?",
                (repo_root, task_id),
            ).fetchone())

        return self._run_tx(op)

    def get_task(self, repo_root: str, task_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM tasks WHERE repo_root = ? AND task_id = ?",
                (repo_root, task_id),
            ).fetchone()
            if not row:
                return None
            return self._row_to_task(row)
        finally:
            conn.close()

    def _row_to_task(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "repo_root": row["repo_root"],
            "task_id": row["task_id"],
            "goal": row["goal"],
            "branch": row["branch"],
            "revision": row["revision"],
            "status": row["status"],
            "decisions": json.loads(row["decisions_json"] or "[]"),
            "key_files": json.loads(row["key_files_json"] or "[]"),
            "open_questions": json.loads(row["open_questions_json"] or "[]"),
            "progress": json.loads(row["progress_json"] or "[]"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def update_task_fields(
        self,
        repo_root: str,
        task_id: str,
        *,
        goal: str | None = None,
        decisions: list[str] | None = None,
        key_files: list[str] | None = None,
        open_questions: list[str] | None = None,
        progress: list[str] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> dict[str, Any]:
            row = conn.execute(
                "SELECT * FROM tasks WHERE repo_root = ? AND task_id = ?",
                (repo_root, task_id),
            ).fetchone()
            if not row:
                raise NotFoundError(f"task not found: {task_id}")
            task = self._row_to_task(row)
            if goal is not None:
                check_for_secrets_or_dumps(goal, "goal")
                task["goal"] = goal.strip()
            for field_name, val in (
                ("decisions", decisions),
                ("key_files", key_files),
                ("open_questions", open_questions),
                ("progress", progress),
            ):
                if val is not None:
                    cleaned = []
                    for item in val:
                        s = item.strip()
                        if not s or s == "-":
                            continue
                        check_for_secrets_or_dumps(s, field_name)
                        if s not in cleaned:
                            cleaned.append(s)
                    task[field_name] = cleaned
            if status is not None:
                task["status"] = status
            conn.execute(
                """UPDATE tasks
                   SET goal = ?, decisions_json = ?, key_files_json = ?,
                       open_questions_json = ?, progress_json = ?, status = ?, updated_at = ?
                   WHERE repo_root = ? AND task_id = ?""",
                (
                    task["goal"],
                    json.dumps(task["decisions"]),
                    json.dumps(task["key_files"]),
                    json.dumps(task["open_questions"]),
                    json.dumps(task["progress"]),
                    task["status"],
                    now,
                    repo_root,
                    task_id,
                ),
            )
            return task

        return self._run_tx(op)

    def get_task_memories(self, repo_root: str, task_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT * FROM memories
                   WHERE repo_root = ? AND task_id = ? AND status IN ('active', 'proposed')
                   ORDER BY id ASC""",
                (repo_root, task_id),
            ).fetchall()
            return [self._row_to_memory(r) for r in rows]
        finally:
            conn.close()

    # --------------------------------------------------------------- memories

    def _row_to_memory(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "repo_root": row["repo_root"],
            "task_id": row["task_id"],
            "branch": row["branch"],
            "revision": row["revision"],
            "type": row["type"],
            "summary": row["summary"],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "author": row["author"],
            "source_msg_id": row["source_msg_id"],
            "status": row["status"],
            "supersedes_id": row["supersedes_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _index_memory(self, conn: sqlite3.Connection, rec: dict[str, Any]) -> None:
        conn.execute("DELETE FROM memories_fts WHERE memory_id = ?", (rec["id"],))
        if rec["status"] != "active":
            return
        conn.execute(
            """INSERT INTO memories_fts(memory_id, repo_root, summary, evidence, type, task_id, author)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                rec["id"],
                rec["repo_root"],
                rec["summary"],
                " ".join(rec["evidence"]),
                rec["type"],
                rec["task_id"],
                rec["author"],
            ),
        )

    def add_memory(
        self,
        *,
        repo_root: str,
        task_id: str,
        mem_type: str,
        summary: str,
        evidence: list[str] | None = None,
        author: str = "coordinator",
        source_msg_id: str = "",
        branch: str = "",
        revision: str = "",
        status: str | None = None,
        supersedes_id: int | None = None,
    ) -> dict[str, Any]:
        if mem_type not in ALLOWED_TYPES:
            raise ValidationError(
                f"invalid type '{mem_type}'; allowed: {', '.join(sorted(ALLOWED_TYPES))}"
            )
        final_status = status or ("proposed" if mem_type == "proposal" else "active")
        if final_status not in ALLOWED_STATUSES:
            raise ValidationError(f"invalid status '{final_status}'")
        summary_clean = validate_summary(summary)
        evidence_clean = validate_evidence(evidence, mem_type)
        norm = normalize_text(summary_clean)
        content_hash = compute_content_hash(repo_root, mem_type, summary_clean)
        now = utc_now()

        def op(conn: sqlite3.Connection) -> dict[str, Any]:
            if supersedes_id is not None:
                old = conn.execute(
                    "SELECT * FROM memories WHERE id = ? AND repo_root = ?",
                    (supersedes_id, repo_root),
                ).fetchone()
                if not old:
                    raise NotFoundError(f"supersedes target {supersedes_id} not found in repo")
                conn.execute(
                    "UPDATE memories SET status = 'superseded', updated_at = ? WHERE id = ?",
                    (now, supersedes_id),
                )
                conn.execute("DELETE FROM memories_fts WHERE memory_id = ?", (supersedes_id,))
            else:
                dup = conn.execute(
                    """SELECT * FROM memories
                       WHERE repo_root = ? AND content_hash = ? AND status IN ('active', 'proposed')
                       ORDER BY id DESC LIMIT 1""",
                    (repo_root, content_hash),
                ).fetchone()
                if dup:
                    rec = self._row_to_memory(dup)
                    rec["deduplicated"] = True
                    return rec

            cur = conn.execute(
                """INSERT INTO memories(
                       repo_root, task_id, branch, revision, type, summary,
                       normalized_summary, content_hash, evidence_json, author,
                       source_msg_id, status, supersedes_id, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    repo_root,
                    task_id,
                    branch,
                    revision,
                    mem_type,
                    summary_clean,
                    norm,
                    content_hash,
                    json.dumps(evidence_clean),
                    author,
                    source_msg_id,
                    final_status,
                    supersedes_id,
                    now,
                    now,
                ),
            )
            rec_row = conn.execute("SELECT * FROM memories WHERE id = ?", (cur.lastrowid,)).fetchone()
            rec = self._row_to_memory(rec_row)
            self._index_memory(conn, rec)
            rec["deduplicated"] = False
            return rec

        return self._run_tx(op)

    def search_memories(
        self,
        *,
        repo_root: str,
        query: str,
        extra_paths: list[str] | None = None,
        task_id: str | None = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> list[dict[str, Any]]:
        fts_query = build_fts_query(query, extra_paths)
        if not fts_query:
            return []
        conn = self._connect()
        try:
            params: list[Any] = [fts_query, repo_root]
            task_clause = ""
            if task_id:
                task_clause = "AND m.task_id = ?"
                params.append(task_id)
            params.append(max(limit * 4, 20))
            rows = conn.execute(
                f"""SELECT m.*, bm25(memories_fts, 0.0, 0.0, 1.0, 0.8, 0.4, 0.3, 0.1) AS score
                    FROM memories_fts
                    JOIN memories m ON m.id = memories_fts.memory_id
                    WHERE memories_fts MATCH ?
                      AND m.repo_root = ?
                      AND m.status = 'active'
                      {task_clause}
                    LIMIT ?""",
                params,
            ).fetchall()
        except sqlite3.OperationalError as exc:
            raise MemoryError(f"search failed: {exc}") from exc
        finally:
            conn.close()

        scored = []
        for r in rows:
            rec = self._row_to_memory(r)
            bonus = TYPE_RANK_BONUS.get(rec["type"], 0.0)
            rec["score"] = round(float(r["score"]) + bonus, 4)
            scored.append(rec)
        scored.sort(key=lambda item: (item["score"], -item["id"]))

        selected: list[dict[str, Any]] = []
        total_chars = 0
        for rec in scored:
            if len(selected) >= limit:
                break
            entry_len = len(rec["summary"]) + sum(len(e) for e in rec["evidence"]) + 120
            if selected and total_chars + entry_len > max_chars:
                continue
            if not selected and entry_len > max_chars:
                rec["summary"] = rec["summary"][:max(100, max_chars - 160)] + "..."
                entry_len = max_chars
            selected.append(rec)
            total_chars += entry_len
        return selected

    def forget(self, memory_id: int, repo_root: str | None = None) -> bool:
        def op(conn: sqlite3.Connection) -> bool:
            if repo_root:
                row = conn.execute(
                    "SELECT id FROM memories WHERE id = ? AND repo_root = ?",
                    (memory_id, repo_root),
                ).fetchone()
            else:
                row = conn.execute("SELECT id FROM memories WHERE id = ?", (memory_id,)).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM memories_fts WHERE memory_id = ?", (memory_id,))
            conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return True

        return self._run_tx(op)

    def rebuild_index(self) -> int:
        def op(conn: sqlite3.Connection) -> int:
            conn.execute("DELETE FROM memories_fts")
            rows = conn.execute("SELECT * FROM memories WHERE status = 'active'").fetchall()
            for r in rows:
                self._index_memory(conn, self._row_to_memory(r))
            return len(rows)

        return self._run_tx(op)

    def status(self, repo_root: str | None = None) -> dict[str, Any]:
        conn = self._connect()
        try:
            schema_v = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()["v"]
            where = "WHERE repo_root = ?" if repo_root else ""
            params = (repo_root,) if repo_root else ()
            counts = {}
            for r in conn.execute(
                f"SELECT status, COUNT(*) AS c FROM memories {where} GROUP BY status", params
            ).fetchall():
                counts[r["status"]] = r["c"]
            tasks_count = conn.execute(f"SELECT COUNT(*) AS c FROM tasks {where}", params).fetchone()["c"]
            fts_count = conn.execute(
                f"SELECT COUNT(*) AS c FROM memories_fts {where}", params
            ).fetchone()["c"]
            pending_count = conn.execute(
                f"SELECT COUNT(*) AS c FROM pending_captures {where}", params
            ).fetchone()["c"]
            workers_count = conn.execute(
                f"SELECT COUNT(*) AS c FROM workers {where}", params
            ).fetchone()["c"]
            return {
                "db_path": str(self.db_path),
                "schema_version": schema_v,
                "repo_root": repo_root or "all",
                "tasks": tasks_count,
                "memories": counts,
                "fts_indexed": fts_count,
                "pending_captures": pending_count,
                "tracked_workers": workers_count,
            }
        finally:
            conn.close()

    # --------------------------------------------------------------- workers

    def record_worker(
        self,
        *,
        repo_root: str,
        task_id: str,
        role: str,
        kind: str,
        name: str,
        pane_id: str,
        cwd: str,
        workspace_id: str = "",
        created_by_task: bool = True,
        kind_override: bool = False,
        status: str = "active",
    ) -> dict[str, Any]:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                """INSERT INTO workers(
                       repo_root, task_id, role, kind, name, pane_id,
                       workspace_id, cwd, created_by_task, status, created_at, updated_at, kind_override
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(repo_root, task_id, role, kind) DO UPDATE SET
                       name = excluded.name,
                       pane_id = excluded.pane_id,
                       workspace_id = excluded.workspace_id,
                       cwd = excluded.cwd,
                       created_by_task = excluded.created_by_task,
                       kind_override = excluded.kind_override,
                       status = excluded.status,
                       updated_at = excluded.updated_at""",
                (repo_root, task_id, role, kind, name, pane_id, workspace_id, cwd,
                 1 if created_by_task else 0, status, now, now, int(kind_override)),
            )
            return dict(conn.execute(
                """SELECT * FROM workers
                   WHERE repo_root = ? AND task_id = ? AND role = ? AND kind = ?""",
                (repo_root, task_id, role, kind),
            ).fetchone())

        return self._run_tx(op)

    def list_workers(self, repo_root: str, task_id: str | None = None, active_only: bool = True) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            clauses = ["repo_root = ?"]
            params: list[Any] = [repo_root]
            if task_id:
                clauses.append("task_id = ?")
                params.append(task_id)
            if active_only:
                clauses.append("status = 'active'")
            rows = conn.execute(
                f"SELECT * FROM workers WHERE {' AND '.join(clauses)} ORDER BY id ASC",
                params,
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def mark_worker_closed(self, pane_id: str) -> None:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE workers SET status = 'closed', updated_at = ? WHERE pane_id = ?",
                (now, pane_id),
            )

        self._run_tx(op)

    # ------------------------------------------------------- capture & retry

    def is_message_processed(self, repo_root: str, task_id: str, source_msg_id: str) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                """SELECT 1 FROM processed_messages
                   WHERE repo_root = ? AND task_id = ? AND source_msg_id = ?""",
                (repo_root, task_id, source_msg_id),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def capture_reply(
        self,
        *,
        repo_root: str,
        task_id: str,
        source_msg_id: str,
        reply_text: str,
        author: str,
        branch: str = "",
        revision: str = "",
        evidence_hint: list[str] | None = None,
    ) -> dict[str, Any]:
        """Validate and persist eligible findings once per message.

        Skips duplicate message IDs and returns a summary of captured/skipped items.
        """
        reply_hash = hashlib.sha256(reply_text.encode("utf-8")).hexdigest()
        if self.is_message_processed(repo_root, task_id, source_msg_id):
            return {"already_processed": True, "captured": 0, "skipped": 0, "rejected": 0}

        findings = extract_structured_findings(reply_text, evidence_hint=evidence_hint)
        captured = 0
        skipped = 0
        rejected = 0
        errors: list[str] = []

        for f in findings:
            try:
                res = self.add_memory(
                    repo_root=repo_root,
                    task_id=task_id,
                    mem_type=f["type"],
                    summary=f["summary"],
                    evidence=f["evidence"],
                    author=author,
                    source_msg_id=source_msg_id,
                    branch=branch,
                    revision=revision,
                    status=f["status"],
                )
                if res.get("deduplicated"):
                    skipped += 1
                else:
                    captured += 1
            except ValidationError as exc:
                rejected += 1
                errors.append(str(exc))

        now = utc_now()

        def mark_done(conn: sqlite3.Connection) -> None:
            conn.execute(
                """INSERT OR IGNORE INTO processed_messages(
                       repo_root, task_id, source_msg_id, reply_hash, captured_count, processed_at
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (repo_root, task_id, source_msg_id, reply_hash, captured, now),
            )

        self._run_tx(mark_done)
        return {
            "already_processed": False,
            "captured": captured,
            "skipped": skipped,
            "rejected": rejected,
            "errors": errors,
        }

    def enqueue_pending_capture(
        self,
        *,
        repo_root: str,
        task_id: str,
        source_msg_id: str,
        payload: dict[str, Any],
        error: str = "",
    ) -> None:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """INSERT INTO pending_captures(
                       repo_root, task_id, source_msg_id, payload_json, error, attempts, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
                (repo_root, task_id, source_msg_id, json.dumps(payload), error, now, now),
            )

        self._run_tx(op)

    def pending_capture_count(self, repo_root: str, task_id: str | None = None) -> int:
        conn = self._connect()
        try:
            if task_id:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM pending_captures WHERE repo_root = ? AND task_id = ?",
                    (repo_root, task_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM pending_captures WHERE repo_root = ?",
                    (repo_root,),
                ).fetchone()
            return int(row["c"])
        finally:
            conn.close()

    def flush_pending_captures(self, repo_root: str, task_id: str | None = None) -> dict[str, Any]:
        conn = self._connect()
        try:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM pending_captures WHERE repo_root = ? AND task_id = ? ORDER BY id ASC",
                    (repo_root, task_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pending_captures WHERE repo_root = ? ORDER BY id ASC",
                    (repo_root,),
                ).fetchall()
        finally:
            conn.close()

        flushed = 0
        failed = 0
        for r in rows:
            payload = json.loads(r["payload_json"])
            try:
                self.capture_reply(
                    repo_root=r["repo_root"],
                    task_id=r["task_id"],
                    source_msg_id=r["source_msg_id"],
                    reply_text=payload.get("reply_text", ""),
                    author=payload.get("author", "unknown"),
                    branch=payload.get("branch", ""),
                    revision=payload.get("revision", ""),
                    evidence_hint=payload.get("evidence_hint"),
                )
                self._run_tx(lambda c, rid=r["id"]: c.execute("DELETE FROM pending_captures WHERE id = ?", (rid,)))
                flushed += 1
            except MemoryError as exc:
                failed += 1
                self._run_tx(
                    lambda c, rid=r["id"], err=str(exc): c.execute(
                        "UPDATE pending_captures SET attempts = attempts + 1, error = ?, updated_at = ? WHERE id = ?",
                        (err, utc_now(), rid),
                    )
                )
        return {"flushed": flushed, "failed": failed}


def format_memories_for_prompt(memories: list[dict[str, Any]]) -> str:
    if not memories:
        return ""
    lines = [
        "### Relevant project memories (reference only; verify against current checkout)",
        "",
    ]
    for m in memories:
        rev = m.get("revision") or "unknown"
        date = (m.get("created_at") or "")[:10]
        src = m.get("source_msg_id") or f"memory#{m['id']}"
        ev = ", ".join(m.get("evidence") or [])
        ev_part = f" | evidence: {ev}" if ev else ""
        lines.append(
            f"- [{m['type']}] {m['summary']} "
            f"(source: {src}, author: {m.get('author', '?')}, rev: {rev}, date: {date}{ev_part})"
        )
    return "\n".join(lines) + "\n"
