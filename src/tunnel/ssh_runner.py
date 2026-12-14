"""Run commands over a paramiko SSH connection and capture their output."""
import codecs
import threading
import time
from datetime import datetime, timezone

import paramiko


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SSHRunner:
    CONNECT_TIMEOUT = 30

    def __init__(self, hostname: str, port: int, username: str, password: str):
        self._client = paramiko.SSHClient()
        self._client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            # The TCP connect, the SSH banner and the login each get their own allowance; slow links need it.
            self._client.connect(hostname, port=port, username=username, password=password,
                                 timeout=self.CONNECT_TIMEOUT, banner_timeout=self.CONNECT_TIMEOUT,
                                 auth_timeout=self.CONNECT_TIMEOUT, look_for_keys=False, allow_agent=False)
        except TimeoutError as exc:
            self._client.close()
            raise ConnectionError(f"No response from {hostname}:{port} within {self.CONNECT_TIMEOUT} seconds. "
                                  "Check the host, the port and your network, then try again.") from exc
        except paramiko.AuthenticationException as exc:
            self._client.close()
            raise ConnectionError(f"Login rejected for {username}@{hostname}:{port}. Check the username and password.") from exc
        except Exception:
            self._client.close()
            raise
        self._lock = threading.Lock()

    def run(self, command: str, timeout: int = 60, on_output=None) -> dict:
        """Run a command. `on_output(stream, text)` is called as output arrives ("stdout" or "stderr").

        `timeout` is the total time allowed for the command, not the time between chunks.
        """
        # One command at a time per connection keeps outputs from mixing.
        with self._lock:
            started_at = _now()
            _, stdout, _ = self._client.exec_command(command)
            channel = stdout.channel
            decoders = {name: codecs.getincrementaldecoder("utf-8")(errors="replace") for name in ("stdout", "stderr")}
            collected = {"stdout": [], "stderr": []}
            deadline = time.monotonic() + timeout

            def drain() -> bool:
                got = False
                for name, ready, receive in (("stdout", channel.recv_ready, channel.recv),
                                             ("stderr", channel.recv_stderr_ready, channel.recv_stderr)):
                    while ready():
                        text = decoders[name].decode(receive(4096))
                        got = True
                        if text:
                            collected[name].append(text)
                            if on_output:
                                on_output(name, text)
                return got

            while True:
                got = drain()
                if channel.exit_status_ready() and (channel.eof_received or channel.closed) and not drain():
                    break
                if time.monotonic() > deadline:
                    channel.close()
                    raise TimeoutError(f"Command timed out after {timeout} seconds")
                if not got:
                    time.sleep(0.05)
            exit_status = channel.recv_exit_status()
            finished_at = _now()
        return {"command": command, "stdout": "".join(collected["stdout"]), "stderr": "".join(collected["stderr"]),
                "exit_status": exit_status, "started_at": started_at, "finished_at": finished_at}

    def close(self) -> None:
        self._client.close()
