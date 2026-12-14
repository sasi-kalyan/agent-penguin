import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

import api.main as main  # noqa: E402
import api.security as security  # noqa: E402
import storage.db as db  # noqa: E402
from auth import users  # noqa: E402
from storage import audit  # noqa: E402

PASSWORD = "correct horse battery"


class FakeRunner:
    def run(self, command, timeout=60, on_output=None):
        return {"command": command, "stdout": "ok\n", "stderr": "", "exit_status": 0,
                "started_at": "s", "finished_at": "f"}


class AuthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(tmp.name) / "test.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        security._failures.clear()
        users.create_user("alice", PASSWORD)
        users.create_user("bob", PASSWORD)
        main.sessions.clear()
        main.session_owners.clear()

    def client(self):
        return TestClient(main.app, follow_redirects=False)

    def login(self, name="alice", password=PASSWORD):
        client = self.client()
        return client, client.post("/auth/login", json={"username": name, "password": password})

    def test_passwords_are_hashed_and_verified(self):
        with db._connect() as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE username = 'alice'").fetchone()[0]
        self.assertNotIn(PASSWORD, stored)
        self.assertTrue(users.verify_password(PASSWORD, stored))
        self.assertFalse(users.verify_password("wrong password!", stored))

    def test_short_password_and_duplicate_user_are_refused(self):
        with self.assertRaises(users.UserError):
            users.create_user("carol", "short")
        with self.assertRaises(users.UserError):
            users.create_user("ALICE", PASSWORD)

    def test_protected_routes_need_a_login_and_pages_redirect(self):
        anonymous = self.client()
        for method, path in (("get", "/models"), ("get", "/audit/verify"), ("get", "/auth/me"),
                             ("post", "/sessions/x/commands"), ("get", "/investigations/x")):
            self.assertEqual(getattr(anonymous, method)(path).status_code, 401, path)
        self.assertEqual(anonymous.get("/connector").headers["location"], "/login")
        self.assertEqual(anonymous.get("/").headers["location"], "/login")
        self.assertEqual(anonymous.get("/blog").status_code, 200)
        self.assertEqual(anonymous.get("/login").status_code, 200)
        self.assertEqual(anonymous.get("/health").json()["version"], main.VERSION)

    def test_login_sets_httponly_cookie_and_grants_access(self):
        client, res = self.login()
        self.assertEqual(res.status_code, 200)
        self.assertIn("httponly", res.headers["set-cookie"].lower())
        self.assertIn("samesite=strict", res.headers["set-cookie"].lower())
        self.assertEqual(client.get("/auth/me").json(), {"username": "alice"})
        self.assertEqual(client.get("/connector").status_code, 200)

    def test_wrong_password_and_unknown_user_get_the_same_answer(self):
        _, wrong = self.login("alice", "not the password")
        _, unknown = self.login("nobody", PASSWORD)
        self.assertEqual((wrong.status_code, wrong.json()), (unknown.status_code, unknown.json()))
        self.assertEqual(wrong.status_code, 401)

    def test_repeated_failures_are_throttled(self):
        for _ in range(security.MAX_FAILURES):
            self.assertEqual(self.login("alice", "bad password!")[1].status_code, 401)
        self.assertEqual(self.login("alice", PASSWORD)[1].status_code, 429)

    def test_logout_invalidates_the_session(self):
        client, _ = self.login()
        self.assertEqual(client.post("/auth/logout").status_code, 200)
        self.assertEqual(client.get("/auth/me").status_code, 401)

    def test_changing_a_password_signs_the_user_out(self):
        client, _ = self.login()
        users.set_password("alice", "another long password")
        self.assertEqual(client.get("/auth/me").status_code, 401)

    def test_users_cannot_see_or_use_each_others_sessions_and_audit_names_the_user(self):
        main.sessions["s1"] = FakeRunner()
        main.session_owners["s1"] = "alice"
        alice, _ = self.login("alice")
        bob, _ = self.login("bob")

        self.assertEqual(alice.post("/sessions/s1/commands", json={"command": "uptime"}).status_code, 201)
        self.assertEqual(bob.post("/sessions/s1/commands", json={"command": "uptime"}).status_code, 404)
        self.assertEqual(bob.get("/sessions/s1/commands").status_code, 404)
        self.assertEqual(bob.get("/audit", params={"session_id": "s1"}).status_code, 404)
        self.assertEqual(alice.get("/audit").status_code, 400)

        actors = [(e["event"], e["actor"]) for e in audit.list_events(session_id="s1")]
        self.assertIn(("manual_command_requested", "alice"), actors)
        self.assertTrue(audit.verify_chain()["ok"])

    def test_investigations_are_private_to_their_owner(self):
        main.sessions["s1"] = FakeRunner()
        main.session_owners["s1"] = "alice"
        inv = main.Investigation(id="i1", session_id="s1", messages=[], owner="alice", status="completed")
        main.investigations["i1"] = inv
        self.addCleanup(main.investigations.pop, "i1", None)
        alice, _ = self.login("alice")
        bob, _ = self.login("bob")
        self.assertEqual(alice.get("/investigations/i1").status_code, 200)
        self.assertEqual(bob.get("/investigations/i1").status_code, 404)
        self.assertEqual(bob.post("/investigations/i1/approve").status_code, 404)


class FirstRunSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(tmp.name) / "test.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_first_user_is_created_and_signed_in_then_setup_closes(self):
        client = TestClient(main.app, follow_redirects=False)
        self.assertFalse(client.get("/auth/status").json()["has_users"])
        res = client.post("/auth/setup", json={"username": "owner", "password": PASSWORD})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(client.get("/auth/me").json(), {"username": "owner"})
        again = client.post("/auth/setup", json={"username": "other", "password": PASSWORD})
        self.assertEqual(again.status_code, 409)

    def test_setup_rejects_weak_passwords(self):
        client = TestClient(main.app, follow_redirects=False)
        res = client.post("/auth/setup", json={"username": "owner", "password": "short"})
        self.assertEqual(res.status_code, 422)
        self.assertFalse(users.has_users())

    def test_setup_is_refused_from_other_machines_unless_allowed(self):
        remote = TestClient(main.app, follow_redirects=False, client=("10.0.0.5", 5000))
        body = {"username": "owner", "password": PASSWORD}
        self.assertEqual(remote.post("/auth/setup", json=body).status_code, 403)
        with patch.object(main, "ALLOW_REMOTE_SETUP", True):
            self.assertEqual(remote.post("/auth/setup", json=body).status_code, 201)


if __name__ == "__main__":
    unittest.main()
