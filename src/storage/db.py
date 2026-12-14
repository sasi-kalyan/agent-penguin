"""SQLite storage for sanitized command outputs. Raw output is never written here."""
import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path


def default_data_dir() -> Path:
    """AGENT_PENGUIN_DATA_DIR wins; a packaged app uses a per-user folder; a source checkout uses ./data."""
    override = os.environ.get("AGENT_PENGUIN_DATA_DIR")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        base = os.environ.get("APPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(base) / "AgentPenguin"
    return Path(__file__).resolve().parents[2] / "data"


DB_PATH = default_data_dir() / "agent_penguin.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS command_outputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    command TEXT NOT NULL,
    sanitized_stdout TEXT NOT NULL,
    sanitized_stderr TEXT NOT NULL,
    exit_status INTEGER,
    raw_sha256 TEXT NOT NULL,
    raw_bytes INTEGER NOT NULL,
    redactions TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_command_outputs_session ON command_outputs (session_id, id);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    event TEXT NOT NULL,
    actor TEXT NOT NULL,
    session_id TEXT,
    investigation_id TEXT,
    command TEXT,
    detail TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_log_investigation ON audit_log (investigation_id, id);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""


def _migrate_legacy(conn: sqlite3.Connection) -> None:
    # The first version stored raw stdout/stderr. Keep those rows aside instead of deleting them.
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(command_outputs)")]
    if "stdout" in columns:
        conn.execute("ALTER TABLE command_outputs RENAME TO command_outputs_raw_legacy")
        conn.execute("DROP INDEX IF EXISTS idx_command_outputs_session")


@contextmanager
def _connect():
    # A new connection per call keeps this safe with FastAPI's threadpool.
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        _migrate_legacy(conn)
        conn.executescript(SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def _to_dict(row: sqlite3.Row) -> dict:
    record = dict(row)
    record["redactions"] = json.loads(record["redactions"])
    return record


def save_command_output(session_id: str, command: str, sanitized_stdout: str, sanitized_stderr: str,
                        exit_status: int | None, raw_sha256: str, raw_bytes: int,
                        redactions: dict[str, int], started_at: str, finished_at: str) -> int:
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO command_outputs (session_id, command, sanitized_stdout, sanitized_stderr, exit_status, "
            "raw_sha256, raw_bytes, redactions, started_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, command, sanitized_stdout, sanitized_stderr, exit_status,
             raw_sha256, raw_bytes, json.dumps(redactions), started_at, finished_at),
        )
        return cursor.lastrowid


def get_command_output(record_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM command_outputs WHERE id = ?", (record_id,)).fetchone()
        return _to_dict(row) if row else None


def list_command_outputs(session_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM command_outputs WHERE session_id = ? ORDER BY id", (session_id,)
        ).fetchall()
        return [_to_dict(row) for row in rows]
