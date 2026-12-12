import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import storage.db as db  # noqa: E402
from orchestrator import investigation as inv_mod  # noqa: E402
from orchestrator.llm import LLMError  # noqa: E402


def run_command(command: str) -> str:
    return json.dumps({"action": "run_command", "command": command, "reason": "check"})


FINAL = json.dumps({"action": "final", "root_cause": "disk full", "evidence": "df shows 100%",
                    "recommendation": "free space"})


class FakeRunner:
    def __init__(self):
        self.commands = []

    def run(self, command, timeout=60):
        self.commands.append(command)
        return {"command": command, "stdout": "db_password=hunter2 on 10.0.1.53\n", "stderr": "",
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


if __name__ == "__main__":
    unittest.main()
