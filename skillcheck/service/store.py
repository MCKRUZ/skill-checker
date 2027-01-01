"""The engine's own state: imported skills, their versions, checks, pipeline runs and installs (stdlib sqlite3)."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    origin_type TEXT NOT NULL, origin_ref TEXT NOT NULL, origin_json TEXT NOT NULL DEFAULT '{}',
    stage TEXT NOT NULL DEFAULT 'imported', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
    number INTEGER NOT NULL, path TEXT NOT NULL, parent_id TEXT, created_by TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', digest TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (skill_id, number)
);
CREATE TABLE IF NOT EXISTS checks (
    id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
    status TEXT NOT NULL, verdict TEXT NOT NULL DEFAULT '', scores_json TEXT NOT NULL DEFAULT '{}',
    reasons_json TEXT NOT NULL DEFAULT '[]', report_dir TEXT NOT NULL, options_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL, finished_at TEXT
);
CREATE TABLE IF NOT EXISTS pipelines (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
    status TEXT NOT NULL, policy_json TEXT NOT NULL, steps_json TEXT NOT NULL DEFAULT '[]',
    started_at TEXT NOT NULL, finished_at TEXT
);
CREATE TABLE IF NOT EXISTS installs (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
    version_id TEXT NOT NULL, target_path TEXT NOT NULL, backup_path TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL, digest TEXT NOT NULL, installed_at TEXT NOT NULL, removed_at TEXT,
    replaces_id TEXT
);
CREATE TABLE IF NOT EXISTS makes (
    id TEXT PRIMARY KEY, skill_id TEXT REFERENCES skills(id) ON DELETE CASCADE, maker TEXT NOT NULL,
    mode TEXT NOT NULL, from_version_id TEXT, to_version_id TEXT, status TEXT NOT NULL, job_id TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', cost_usd REAL, log_path TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL, finished_at TEXT
);
CREATE TABLE IF NOT EXISTS skill_tasks (
    id TEXT PRIMARY KEY REFERENCES skills(id) ON DELETE CASCADE, tasks_json TEXT NOT NULL, written_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trials (
    id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES versions(id) ON DELETE CASCADE, status TEXT NOT NULL,
    result_json TEXT, error TEXT NOT NULL DEFAULT '', cost_usd REAL, started_at TEXT NOT NULL, finished_at TEXT
);
CREATE TABLE IF NOT EXISTS answers (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES trials(id) ON DELETE CASCADE, task_id TEXT NOT NULL,
    half TEXT NOT NULL, text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finding_marks (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE, tool TEXT NOT NULL,
    severity TEXT NOT NULL, rule TEXT NOT NULL, title TEXT NOT NULL, file TEXT NOT NULL, line INTEGER,
    content TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finding_looks (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE, tool TEXT NOT NULL,
    severity TEXT NOT NULL, rule TEXT NOT NULL, title TEXT NOT NULL, file TEXT NOT NULL, line INTEGER,
    content TEXT NOT NULL, answer TEXT NOT NULL, why TEXT NOT NULL, quote TEXT NOT NULL, quote_line INTEGER,
    overruled INTEGER NOT NULL DEFAULT 0, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage_events (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL,
    cwd TEXT NOT NULL DEFAULT '', session TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS reorg_changes (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE, action TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT '', project TEXT NOT NULL DEFAULT '', steps_json TEXT NOT NULL,
    texts_json TEXT NOT NULL DEFAULT '[]', before_json TEXT NOT NULL, after_json TEXT NOT NULL, at TEXT NOT NULL,
    undone_at TEXT
);
CREATE TABLE IF NOT EXISTS switch_changes (
    id TEXT PRIMARY KEY, section TEXT NOT NULL, name TEXT NOT NULL, file TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '', before_json TEXT NOT NULL, after_json TEXT NOT NULL, source TEXT NOT NULL,
    texts_json TEXT NOT NULL DEFAULT '[]', at TEXT NOT NULL, undone_at TEXT
);
CREATE TABLE IF NOT EXISTS file_changes (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, action TEXT NOT NULL, name TEXT NOT NULL, file TEXT NOT NULL,
    moved_to TEXT NOT NULL DEFAULT '', before_sha TEXT NOT NULL, after_sha TEXT NOT NULL,
    backup TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, undone_at TEXT
);
CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, scope TEXT NOT NULL, items_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, applied_at TEXT, last_batch TEXT
);
CREATE TABLE IF NOT EXISTS hooks_aside (
    id TEXT PRIMARY KEY, file TEXT NOT NULL, project TEXT NOT NULL DEFAULT '', event TEXT NOT NULL,
    matcher TEXT NOT NULL DEFAULT '', hook_text TEXT NOT NULL, change_id TEXT NOT NULL, at TEXT NOT NULL,
    restored_at TEXT, restore_change_id TEXT
);
CREATE TABLE IF NOT EXISTS server_tests (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS servers_left (
    id TEXT PRIMARY KEY, version TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pack_changes (
    id TEXT PRIMARY KEY, repo TEXT NOT NULL, names_json TEXT NOT NULL, agents_json TEXT NOT NULL, claude_json TEXT,
    backup TEXT NOT NULL, at TEXT NOT NULL, put_back_at TEXT
);
CREATE TABLE IF NOT EXISTS skill_sources (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '', by_hand INTEGER NOT NULL DEFAULT 0, checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS package_info (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_files (
    path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL, read_to INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS token_replies (
    key TEXT PRIMARY KEY, session TEXT NOT NULL, at TEXT NOT NULL, model TEXT NOT NULL,
    input INTEGER NOT NULL, output INTEGER NOT NULL, cache_read INTEGER NOT NULL, cache_5m INTEGER NOT NULL, cache_1h INTEGER NOT NULL, speed TEXT NOT NULL, geo TEXT NOT NULL,
    agent INTEGER NOT NULL, long INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS token_replies_at ON token_replies(at);
CREATE INDEX IF NOT EXISTS token_replies_session ON token_replies(session);
CREATE TABLE IF NOT EXISTS token_sessions (
    session TEXT PRIMARY KEY, custom TEXT NOT NULL DEFAULT '', ai TEXT NOT NULL DEFAULT '',
    project TEXT NOT NULL DEFAULT '', first_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS token_files (
    path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL, read_to INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS log_facts (
    key TEXT PRIMARY KEY, session TEXT NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
    a INTEGER NOT NULL, b INTEGER NOT NULL, c INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS log_facts_kind_at ON log_facts(kind, at);
CREATE TABLE IF NOT EXISTS fact_files (
    path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL, read_to INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS session_grades (
    session TEXT PRIMARY KEY, outcome TEXT NOT NULL, friction TEXT NOT NULL, cost REAL NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hook_explain_failures (
    key TEXT PRIMARY KEY, cost_usd REAL NOT NULL, at TEXT NOT NULL, tries INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS hook_reviews (
    hook_id TEXT PRIMARY KEY, version TEXT NOT NULL, script_hash TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hook_fix_answers (
    key TEXT PRIMARY KEY, reply TEXT, refused TEXT NOT NULL, cost_usd REAL, at TEXT NOT NULL, model TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hook_explanations (
    key TEXT PRIMARY KEY, text TEXT NOT NULL, cost_usd REAL, at TEXT NOT NULL, model TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS instruction_reviews (
    id TEXT PRIMARY KEY, scope TEXT NOT NULL, status TEXT NOT NULL, model TEXT NOT NULL, check_model TEXT NOT NULL,
    at TEXT NOT NULL, cost_usd REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', result_json TEXT,
    applied_json TEXT
);
CREATE TABLE IF NOT EXISTS review_decisions (
    id TEXT PRIMARY KEY, review_id TEXT NOT NULL, item TEXT NOT NULL, choice TEXT NOT NULL, note TEXT NOT NULL,
    piece_hash TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_research (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, model TEXT NOT NULL, text TEXT NOT NULL, cost_usd REAL NOT NULL
);
"""

JSON_COLUMNS = {"origin_json", "scores_json", "reasons_json", "options_json", "policy_json", "steps_json",
                "texts_json", "before_json", "after_json", "keys_json", "result_json", "items_json",
                "names_json", "agents_json", "claude_json", "tasks_json", "applied_json", "settled_json"}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    out: dict[str, Any] = {}
    for key in row.keys():
        val = row[key]
        if key in JSON_COLUMNS:
            out[key.removesuffix("_json")] = json.loads(val) if val else None
        else:
            out[key] = val
    return out


class Store:
    """One connection writes, one caller at a time. Reads borrow a connection of their own, so they wait neither for
    each other nor for a write (the database keeps a write-ahead log: a reader sees what was last committed)."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._lock = threading.RLock()
        self._mine = threading.local()              # .transaction: this thread is inside transaction()
        self._readers_lock = threading.Lock()
        self._idle: list[sqlite3.Connection] = []   # read connections nobody is using
        self._closed = False
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(SCHEMA)
        # Columns added after a table was first created.
        for table, column, decl in (("installs", "replaces_id", "TEXT"),
                                    # a tool-server switch: the list it changed, and the one switch it belongs to
                                    ("switch_changes", "keys_json", "TEXT"), ("switch_changes", "batch", "TEXT"),
                                    # which removed pack skills Claude Code loaded, so put back restores just those
                                    ("pack_changes", "claude_json", "TEXT"),
                                    # which tool scored a test run: waza, or Claude Code's own plugin eval
                                    ("trials", "tool", "TEXT NOT NULL DEFAULT 'waza'"),
                                    # Claude's one-line verdict on a hook: keep, review, not_needed or ''
                                    ("hook_explanations", "verdict", "TEXT NOT NULL DEFAULT ''"),
                                    # the text an explanation answers, whatever model gave it ('' before models)
                                    ("hook_explanations", "text_key", "TEXT NOT NULL DEFAULT ''"),
                                    # 1 when whoever made the version saw results of some of the test tasks
                                    ("versions", "practised", "INTEGER NOT NULL DEFAULT 0"),
                                    # you kept your own version instead, so this one no longer counts as the newest
                                    ("versions", "turned_down_at", "TEXT"),
                                    # when the skill's own folder was found to hold this version
                                    ("versions", "in_use_at", "TEXT"),
                                    # the "nothing worth changing" mark; see settled.py
                                    ("versions", "settled_json", "TEXT")):
            cols = {r[1] for r in self._db.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    def close(self) -> None:
        with self._readers_lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for reader in idle:
            reader.close()
        with self._lock:
            self._db.close()

    @contextmanager
    def _reader(self) -> Iterator[sqlite3.Connection]:
        """A connection to read from: inside transaction() the writing one, which alone sees the changes so far."""
        if getattr(self._mine, "transaction", False):
            yield self._db
            return
        with self._readers_lock:
            if self._closed:
                raise sqlite3.ProgrammingError("The database is closed")
            reader = self._idle.pop() if self._idle else None
        reader = reader or self._open_reader()
        try:
            yield reader
        finally:
            with self._readers_lock:
                keep = not self._closed
                if keep:
                    self._idle.append(reader)
            if not keep:
                reader.close()

    def _open_reader(self) -> sqlite3.Connection:
        reader = sqlite3.connect(str(self._path), check_same_thread=False, isolation_level=None)
        reader.row_factory = sqlite3.Row
        reader.execute("PRAGMA query_only=ON")
        return reader

    # ------------------------------------------------------------------ generic helpers
    def one(self, sql: str, *args: Any) -> dict | None:
        with self._reader() as db:
            row = db.execute(sql, args).fetchone()
        return _row(row)

    def all(self, sql: str, *args: Any) -> list[dict]:
        with self._reader() as db:
            rows = db.execute(sql, args).fetchall()
        return [_row(r) for r in rows]  # type: ignore[misc]

    def insert(self, table: str, values: dict) -> dict:
        cols = {k + "_json" if k + "_json" in JSON_COLUMNS else k: v for k, v in values.items()}
        cols = {k: json.dumps(v) if k in JSON_COLUMNS else v for k, v in cols.items()}
        names = ", ".join(cols)
        marks = ", ".join("?" for _ in cols)
        with self._lock:
            self._db.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(cols.values()))
        return self.one(f"SELECT * FROM {table} WHERE id = ?", values["id"])  # type: ignore[return-value]

    def update(self, table: str, row_id: str, values: dict) -> dict | None:
        cols = {k + "_json" if k + "_json" in JSON_COLUMNS else k: v for k, v in values.items()}
        cols = {k: json.dumps(v) if k in JSON_COLUMNS else v for k, v in cols.items()}
        sets = ", ".join(f"{k} = ?" for k in cols)
        with self._lock:
            self._db.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*cols.values(), row_id))
        return self.one(f"SELECT * FROM {table} WHERE id = ?", row_id)

    def delete(self, table: str, row_id: str) -> None:
        with self._lock:
            self._db.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Several statements that land together or not at all."""
        with self._lock:
            self._db.execute("BEGIN")
            self._mine.transaction = True
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            finally:
                self._mine.transaction = False
            self._db.execute("COMMIT")

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value_json FROM settings WHERE key = ?", key)
        return json.loads(row["value_json"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._db.execute("INSERT INTO settings (key, value_json) VALUES (?, ?) "
                             "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json", (key, json.dumps(value)))
