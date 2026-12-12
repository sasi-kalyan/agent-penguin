import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from guardrails.sanitizer import sanitize  # noqa: E402
from guardrails.validator import validate_command  # noqa: E402


class ValidatorTests(unittest.TestCase):
    def test_allows_read_only_commands(self):
        self.assertTrue(validate_command("ls -la /var/log").allowed)
        self.assertTrue(validate_command("journalctl -u sshd --no-pager").allowed)
        self.assertTrue(validate_command("systemctl status sshd").allowed)

    def test_rejects_chaining_and_substitution(self):
        self.assertFalse(validate_command("ls; rm -rf /").allowed)
        self.assertFalse(validate_command("ls $(whoami)").allowed)
        self.assertFalse(validate_command("cat a > b").allowed)

    def test_rejects_writes_and_privilege(self):
        self.assertFalse(validate_command("sudo cat /var/log/messages").allowed)
        self.assertFalse(validate_command("systemctl restart sshd").allowed)
        self.assertFalse(validate_command("date -s 2020-01-01").allowed)
        self.assertFalse(validate_command("journalctl --vacuum-time=1d").allowed)
        self.assertFalse(validate_command("tail -f /var/log/messages").allowed)

    def test_rejects_credential_files(self):
        self.assertFalse(validate_command("cat /etc/shadow").allowed)


class SanitizerTests(unittest.TestCase):
    def test_redacts_credentials_but_keeps_key_name(self):
        result = sanitize("db_password=hunter2\nuser=alice")
        self.assertEqual(result.text, "db_password=<REDACTED:CREDENTIAL>\nuser=alice")
        self.assertEqual(result.redactions, {"CREDENTIAL": 1})

    def test_redacts_ip_and_private_key(self):
        result = sanitize("host 10.0.1.53\n-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----")
        self.assertNotIn("10.0.1.53", result.text)
        self.assertNotIn("abc", result.text)
        self.assertEqual(result.redactions["IPV4"], 1)
        self.assertEqual(result.redactions["PRIVATE_KEY"], 1)

    def test_hash_is_of_raw_output(self):
        raw = "plain text"
        result = sanitize(raw)
        self.assertEqual(result.raw_bytes, len(raw.encode()))
        self.assertEqual(len(result.raw_sha256), 64)


if __name__ == "__main__":
    unittest.main()
