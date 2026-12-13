"""Deterministic read-only command validator. Rejects anything outside the allowlist."""
import re
import shlex
from dataclasses import dataclass

# Characters that enable chaining, substitution, redirection, or backgrounding.
FORBIDDEN_CHARS = re.compile(r"[;&|`$()<>\\\n\r]")

# Credential files, even for read-only access.
SENSITIVE_PATH = re.compile(r"(/etc/shadow|/etc/gshadow|\.ssh/|id_rsa|id_ed25519|\.pem$|\.key$)")

# Allowed commands and the flags each one may not use.
ALLOWED_COMMANDS: dict[str, frozenset[str]] = {
    "ls": frozenset(), "cat": frozenset(), "head": frozenset(),
    "tail": frozenset({"-f", "-F", "--follow"}),
    "grep": frozenset(), "wc": frozenset(), "stat": frozenset(), "file": frozenset(),
    "du": frozenset(), "df": frozenset(), "free": frozenset(), "ps": frozenset(),
    "uptime": frozenset(), "pwd": frozenset(), "whoami": frozenset(), "id": frozenset(),
    "uname": frozenset(), "hostname": frozenset(), "date": frozenset(),
    "journalctl": frozenset({"--vacuum-size", "--vacuum-time", "--vacuum-files",
                             "--rotate", "--flush", "--sync", "--update-catalog", "-f", "--follow"}),
    "systemctl": frozenset(),
}

SYSTEMCTL_READ_ONLY = frozenset({"status", "is-active", "is-enabled", "is-failed", "list-units", "show"})

# These commands can change state through their arguments (for example, date -s), so they take none.
NO_ARGS_COMMANDS = frozenset({"hostname", "date", "whoami", "id", "uname", "pwd", "uptime"})


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str


def validate_command(command: str) -> Verdict:
    if not command.strip():
        return Verdict(False, "Empty command")
    if FORBIDDEN_CHARS.search(command):
        return Verdict(False, "Shell operators, substitutions, and redirection are not allowed")
    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        return Verdict(False, f"Could not parse command: {exc}")
    if not tokens:
        return Verdict(False, "Empty command")

    name, args = tokens[0], tokens[1:]
    if name not in ALLOWED_COMMANDS:
        return Verdict(False, f"'{name}' is not on the allowlist")
    if name in NO_ARGS_COMMANDS and args:
        return Verdict(False, f"'{name}' does not accept arguments here")
    if name == "systemctl" and (not args or args[0] not in SYSTEMCTL_READ_ONLY):
        return Verdict(False, "systemctl is limited to read-only subcommands such as status and is-active")

    denied = ALLOWED_COMMANDS[name]
    for arg in args:
        if arg.split("=", 1)[0] in denied:
            return Verdict(False, f"'{arg}' is not allowed for '{name}'")
        if SENSITIVE_PATH.search(arg):
            return Verdict(False, "Access to credential files is not allowed")
    return Verdict(True, "Allowed")
