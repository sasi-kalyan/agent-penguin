"""Append-only, hash-chained audit log.

Each entry stores the hash of the previous entry, so editing or removing a row in the middle of the
log breaks the chain. Anyone who can rewrite the whole database can rebuild the chain, so export the
head hash from `verify_chain` to an external system to detect removal of the newest entries.
Only sanitized text belongs in `command` and `detail`.
"""
import hashlib
import json
from datetime import datetime, timezone

from storage.db import _connect

GENESIS_HASH = "0" * 64


def _digest(prev_hash: str, ts: str, event: str, actor: str, session_id: str | None,
            investigation_id: str | None, command: str | None, detail: str) -> str:
    payload = json.dumps([prev_hash, ts, event, actor, session_id, investigation_id, command, detail],
                         separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def log_event(event: str, actor: str, session_id: str | None = None, investigation_id: str | None = None,
              command: str | None = None, detail: dict | None = None) -> int:
    ts = datetime.now(timezone.utc).isoformat()
    detail_json = json.dumps(detail or {}, sort_keys=True, separators=(",", ":"), default=str)
    with _connect() as conn:
        # BEGIN IMMEDIATE makes read-previous-hash and insert atomic, even across processes.
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = row["entry_hash"] if row else GENESIS_HASH
        entry_hash = _digest(prev_hash, ts, event, actor, session_id, investigation_id, command, detail_json)
        cursor = conn.execute(
            "INSERT INTO audit_log (ts, event, actor, session_id, investigation_id, command, detail, "
            "prev_hash, entry_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ts, event, actor, session_id, investigation_id, command, detail_json, prev_hash, entry_hash),
        )
        return cursor.lastrowid


def list_events(investigation_id: str | None = None, session_id: str | None = None, limit: int = 200) -> list[dict]:
    clauses, params = [], []
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if session_id:
        clauses.append("session_id = ?")
        params.append(session_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM (SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ?) ORDER BY id",
            (*params, limit),
        ).fetchall()
    events = []
    for row in rows:
        entry = dict(row)
        entry["detail"] = json.loads(entry["detail"])
        events.append(entry)
    return events


def verify_chain() -> dict:
    prev_hash = GENESIS_HASH
    count = 0
    with _connect() as conn:
        for row in conn.execute("SELECT * FROM audit_log ORDER BY id"):
            expected = _digest(prev_hash, row["ts"], row["event"], row["actor"], row["session_id"],
                               row["investigation_id"], row["command"], row["detail"])
            if row["prev_hash"] != prev_hash or row["entry_hash"] != expected:
                return {"ok": False, "entries": count, "first_invalid_id": row["id"], "head_hash": None}
            prev_hash = row["entry_hash"]
            count += 1
    return {"ok": True, "entries": count, "first_invalid_id": None, "head_hash": prev_hash}
