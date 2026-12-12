"""Redacts secrets and sensitive identifiers from command output before storage or LLM use."""
import hashlib
import re
from dataclasses import dataclass

# (rule name, pattern, replacement). Order matters: specific rules run before the generic LONG_TOKEN rule.
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("PRIVATE_KEY",
     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
     "<REDACTED:PRIVATE_KEY>"),
    ("AWS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "<REDACTED:AWS_KEY>"),
    ("BEARER", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "<REDACTED:BEARER>"),
    ("CREDENTIAL",
     re.compile(r"(?i)\b(\w*(?:password|passwd|pwd|secret|token|api[_-]?key))(\s*[:=]\s*)\S+"),
     r"\1\2<REDACTED:CREDENTIAL>"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "<REDACTED:EMAIL>"),
    ("IPV4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<REDACTED:IPV4>"),
    # Long opaque strings (hashes, tokens, base64). Over-redacts on purpose.
    ("LONG_TOKEN", re.compile(r"\b[A-Za-z0-9+/_-]{32,}\b"), "<REDACTED:LONG_TOKEN>"),
]


@dataclass(frozen=True)
class SanitizedOutput:
    text: str
    redactions: dict[str, int]
    raw_sha256: str
    raw_bytes: int


def sanitize(raw: str) -> SanitizedOutput:
    raw_bytes = raw.encode("utf-8")
    text = raw
    redactions: dict[str, int] = {}
    for name, pattern, replacement in _RULES:
        text, count = pattern.subn(replacement, text)
        if count:
            redactions[name] = count
    return SanitizedOutput(
        text=text,
        redactions=redactions,
        raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        raw_bytes=len(raw_bytes),
    )
