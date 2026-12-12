"""Minimal Ollama chat client (standard library only)."""
import json
import os
import urllib.error
import urllib.request

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder")


class LLMError(Exception):
    pass


def list_models(timeout: int = 10) -> list[str]:
    """Names of the chat models installed in Ollama (embedding models are skipped)."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=timeout) as response:
            data = json.load(response)
        return [m["name"] for m in data.get("models", []) if "embed" not in m["name"]]
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as exc:
        raise LLMError(f"Ollama is not reachable at {OLLAMA_URL}: {exc}") from exc


def default_model(models: list[str]) -> str | None:
    for name in models:
        if name == OLLAMA_MODEL or name.startswith(OLLAMA_MODEL + ":"):
            return name
    return models[0] if models else None


def chat(messages: list[dict], model: str | None = None, timeout: int = 180) -> str:
    """Send the conversation to Ollama and return the reply text. The reply is constrained to JSON."""
    model = model or OLLAMA_MODEL
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
    }
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
        return data["message"]["content"]
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as exc:
        raise LLMError(f"LLM unavailable ({OLLAMA_URL}, model {model}): {exc}") from exc
