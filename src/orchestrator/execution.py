"""Validate, run, sanitize, and store one command. Shared by manual and LLM-proposed commands."""
import hashlib

from guardrails.sanitizer import sanitize
from guardrails.validator import validate_command
from storage import audit
from storage.db import save_command_output


class CommandRejected(Exception):
    pass


def run_and_store(runner, session_id: str, command: str, investigation_id: str | None = None,
                  on_output=None) -> dict:
    verdict = validate_command(command)
    if not verdict.allowed:
        audit.log_event("command_blocked", "validator", session_id, investigation_id, command,
                        {"reason": verdict.reason})
        raise CommandRejected(verdict.reason)
    audit.log_event("command_started", "system", session_id, investigation_id, command)
    try:
        result = runner.run(command, on_output=on_output)
    except Exception as exc:
        audit.log_event("command_failed", "system", session_id, investigation_id, command, {"error": str(exc)})
        raise

    # Raw output stays in memory only; just the sanitized text and a hash of the raw bytes are stored.
    out = sanitize(result["stdout"])
    err = sanitize(result["stderr"])
    redactions = dict(out.redactions)
    for rule, count in err.redactions.items():
        redactions[rule] = redactions.get(rule, 0) + count
    record = {
        "session_id": session_id,
        "command": result["command"],
        "sanitized_stdout": out.text,
        "sanitized_stderr": err.text,
        "exit_status": result["exit_status"],
        "raw_sha256": hashlib.sha256((out.raw_sha256 + err.raw_sha256).encode()).hexdigest(),
        "raw_bytes": out.raw_bytes + err.raw_bytes,
        "redactions": redactions,
        "started_at": result["started_at"],
        "finished_at": result["finished_at"],
    }
    record["id"] = save_command_output(**record)
    audit.log_event("command_finished", "system", session_id, investigation_id, command, {
        "record_id": record["id"], "exit_status": record["exit_status"], "raw_sha256": record["raw_sha256"],
        "raw_bytes": record["raw_bytes"], "redactions": record["redactions"],
    })
    return record
