import json
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import storage.db as db  # noqa: E402
from orchestrator import investigation as inv_mod  # noqa: E402
from orchestrator.llm import LLMError  # noqa: E402
from storage import audit  # noqa: E402
from tunnel.ssh_runner import SSHRunner  # noqa: E402


def run_command(command: str) -> str:
    return json.dumps({"action": "run_command", "command": command, "reason": "check"})


FINAL = json.dumps({"action": "final", "root_cause": "disk full", "evidence": "df shows 100%",
                    "recommendation": "free space"})


class FakeRunner:
    def __init__(self, live=lambda: None):
        self.commands = []
        self.live = live
        self.live_during_run = None

    def run(self, command, timeout=60, on_output=None):
        self.commands.append(command)
        stdout = "db_password=hunter2 on 10.0.1.53\n"
        if on_output:
            on_output("stdout", stdout)
            self.live_during_run = self.live()
        return {"command": command, "stdout": stdout, "stderr": "",
                "exit_status": 0, "started_at": "s", "finished_at": "f"}


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(tmp.name) / "test.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        # Run the background work inline so tests are deterministic.
        patcher = patch.object(inv_mod, "_run_async", side_effect=lambda target, *args: target(*args))
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, replies):
        patcher = patch.object(inv_mod, "chat", side_effect=replies)
        self.chat = patcher.start()
        self.addCleanup(patcher.stop)
        return inv_mod.start_investigation("s1", "service is down, token=abc123", "model-a")

    def test_selected_model_is_used_and_reasoning_is_recorded(self):
        thought = "The disk may be full, so check df first."
        reply = json.dumps({"thought": thought, "action": "run_command", "command": "df -h", "reason": "usage"})
        inv = self.start([reply])
        self.assertEqual(inv.model, "model-a")
        self.assertEqual(self.chat.call_args.args[1], "model-a")
        event = inv.events[0]
        self.assertEqual((event["kind"], event["action"], event["thought"], event["command"]),
                         ("reasoning", "run_command", thought, "df -h"))

    def test_unexpected_error_marks_investigation_failed(self):
        inv = self.start([RuntimeError("boom")])
        self.assertEqual(inv.status, "failed")
        self.assertIn("boom", inv.error)

    def test_approved_command_runs_and_only_sanitized_output_reaches_llm(self):
        inv = self.start([run_command("df -h"), FINAL])
        self.assertEqual(inv.status, "awaiting_approval")
        self.assertEqual(inv.pending_command, "df -h")

        runner = FakeRunner()
        inv_mod.approve(inv, runner)

        self.assertEqual(runner.commands, ["df -h"])
        self.assertEqual(inv.status, "completed")
        self.assertEqual(inv.analysis["root_cause"], "disk full")
        sent = json.dumps(inv.messages)
        self.assertNotIn("hunter2", sent)
        self.assertNotIn("10.0.1.53", sent)
        self.assertNotIn("abc123", sent)

    def test_blocked_command_is_never_offered_for_approval(self):
        inv = self.start([run_command("rm -rf /"), run_command("df -h")])
        self.assertEqual(inv.pending_command, "df -h")
        self.assertEqual(inv.events[1]["kind"], "policy_rejected")

    def test_rejecting_a_command_lets_the_llm_continue(self):
        inv = self.start([run_command("df -h"), FINAL])
        inv_mod.reject(inv)
        self.assertEqual(inv.status, "completed")
        self.assertEqual(inv.events[1]["kind"], "denied")

    def test_double_approve_is_refused(self):
        inv = self.start([run_command("df -h"), FINAL])
        inv_mod.approve(inv, FakeRunner())
        with self.assertRaises(inv_mod.InvalidState):
            inv_mod.approve(inv, FakeRunner())

    def test_step_cap_forces_a_final_answer_or_fails(self):
        inv = self.start([run_command("rm -rf /")] * (inv_mod.MAX_STEPS + 1))
        self.assertEqual(inv.status, "failed")
        self.assertEqual(self.chat.call_count, inv_mod.MAX_STEPS + 1)

    def test_llm_outage_marks_investigation_failed(self):
        inv = self.start(LLMError("down"))
        self.assertEqual(inv.status, "failed")
        self.assertIn("down", inv.error)

    def test_live_output_is_sanitized_and_cleared_when_the_command_ends(self):
        inv = self.start([run_command("df -h"), FINAL])
        runner = FakeRunner(live=inv.live_output)
        inv_mod.approve(inv, runner)
        self.assertEqual(runner.live_during_run["command"], "df -h")
        self.assertNotIn("hunter2", json.dumps(runner.live_during_run))
        self.assertIsNone(inv.live_output())

    def test_every_decision_is_audited_in_order_and_chain_verifies(self):
        inv = self.start([run_command("rm -rf /"), run_command("df -h"), FINAL])
        inv_mod.approve(inv, FakeRunner())
        events = audit.list_events(investigation_id=inv.id)
        self.assertEqual([(e["event"], e["actor"]) for e in events], [
            ("investigation_started", "user"),
            ("command_blocked", "validator"),
            ("command_proposed", "llm"),
            ("command_approved", "user"),
            ("command_started", "system"),
            ("command_finished", "system"),
            ("analysis_completed", "llm"),
        ])
        self.assertNotIn("abc123", json.dumps(events))
        self.assertNotIn("hunter2", json.dumps(events))
        self.assertTrue(audit.verify_chain()["ok"])

    def test_denied_command_is_audited(self):
        inv = self.start([run_command("df -h"), FINAL])
        inv_mod.reject(inv)
        events = [e["event"] for e in audit.list_events(investigation_id=inv.id)]
        self.assertIn("command_denied", events)
        self.assertNotIn("command_started", events)


class AuditLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(tmp.name) / "test.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_editing_or_deleting_entries_is_refused_and_a_forged_row_is_detected(self):
        for index in range(3):
            audit.log_event("event", "user", command=f"cmd {index}")
        with db._connect() as conn:
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("UPDATE audit_log SET command = 'x' WHERE id = 2")
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM audit_log WHERE id = 2")

        # Bypass the triggers the way an attacker with file access could.
        with db._connect() as conn:
            conn.execute("DROP TRIGGER audit_log_no_update")
            conn.execute("UPDATE audit_log SET command = 'forged' WHERE id = 2")
        result = audit.verify_chain()
        self.assertFalse(result["ok"])
        self.assertEqual(result["first_invalid_id"], 2)


class StreamingRunnerTests(unittest.TestCase):
    def make_runner(self, chunks):
        channel = FakeChannel(chunks)
        runner = SSHRunner.__new__(SSHRunner)
        runner._lock = threading.Lock()
        runner._client = types.SimpleNamespace(
            exec_command=lambda command: (None, types.SimpleNamespace(channel=channel), None))
        return runner, channel

    def test_output_is_streamed_in_chunks_and_multibyte_characters_survive(self):
        euro = "\u20ac".encode()
        runner, _ = self.make_runner([("stdout", b"one\n"), ("stdout", euro[:1]), ("stdout", euro[1:]), ("stderr", b"warn\n")])
        seen = []
        result = runner.run("echo", on_output=lambda stream, text: seen.append((stream, text)))
        self.assertEqual(result["stdout"], "one\n\u20ac")
        self.assertEqual(result["stderr"], "warn\n")
        self.assertEqual(result["exit_status"], 0)
        self.assertEqual(seen[0], ("stdout", "one\n"))

    def test_command_that_never_finishes_times_out(self):
        runner, channel = self.make_runner([])
        channel.finish = False
        with self.assertRaises(TimeoutError):
            runner.run("sleep 100", timeout=0.2)
        self.assertTrue(channel.closed)


class FakeChannel:
    """Delivers one chunk per receive call, like a slow remote command."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.finish = True
        self.closed = False

    def _ready(self, stream):
        return bool(self.chunks) and self.chunks[0][0] == stream

    def recv_ready(self):
        return self._ready("stdout")

    def recv_stderr_ready(self):
        return self._ready("stderr")

    def recv(self, size):
        return self.chunks.pop(0)[1]

    recv_stderr = recv

    def exit_status_ready(self):
        return self.finish and not self.chunks

    @property
    def eof_received(self):
        return self.finish and not self.chunks

    def recv_exit_status(self):
        return 0

    def close(self):
        self.closed = True


if __name__ == "__main__":
    unittest.main()
