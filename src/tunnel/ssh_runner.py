"""Run commands over a paramiko SSH connection and capture their output."""
import threading
from datetime import datetime, timezone

import paramiko


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SSHRunner:
    def __init__(self, hostname: str, port: int, username: str, password: str):
        self._client = paramiko.SSHClient()
        self._client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self._client.connect(hostname, port=port, username=username, password=password,
                             timeout=15, look_for_keys=False, allow_agent=False)
        self._lock = threading.Lock()

    def run(self, command: str, timeout: int = 60) -> dict:
        # One command at a time per connection keeps outputs from mixing.
        with self._lock:
            started_at = _now()
            _, stdout, stderr = self._client.exec_command(command, timeout=timeout)
            out = stdout.read().decode("utf-8", errors="replace")
            err = stderr.read().decode("utf-8", errors="replace")
            exit_status = stdout.channel.recv_exit_status()
            finished_at = _now()
        return {"command": command, "stdout": out, "stderr": err,
                "exit_status": exit_status, "started_at": started_at, "finished_at": finished_at}

    def close(self) -> None:
        self._client.close()
