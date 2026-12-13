
"""
import paramiko

ssh_client = paramiko.SSHClient()
ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

hostname = input("enter hostname [bandit.labs.overthewire.org]: ").strip() or "bandit.labs.overthewire.org"
username = input("enter username: ")
password = input("enter password: ")

ssh_client.connect(
    'bandit.labs.overthewire.org',
    port=2220,
    username='bandit0',
    password='bandit0',
    timeout=15,
    banner_timeout=30,
    auth_timeout=30,
    look_for_keys=False,
    allow_agent=False,
)
print("SSH connection established successfully.")

stdin, stdout, stderr = ssh_client.exec_command('hostname')
print(stdout.read().decode())
print(stderr.read().decode())
"""

import subprocess
import sys
from pathlib import Path

HELPER = Path(__file__).with_name("console_input.py")
# OUTPUT_HELPER = Path(__file__).with_name("console_output.py")  # screen-buffer capture (disabled)
DEFAULT_HOST = "bandit.labs.overthewire.org"
DEFAULT_USER = "bandit0"
DEFAULT_PORT = 2220


def open_ssh_window(username: str = DEFAULT_USER, hostname: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> int:
    """Open a new Command Prompt window running ssh and return the cmd.exe PID."""
    ssh_command = f"ssh {username}@{hostname} -p {port}"
    # CREATE_NEW_CONSOLE opens a separate cmd window; /k keeps it open after ssh exits
    proc = subprocess.Popen(["cmd.exe", "/k", ssh_command], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return proc.pid


def send_command(pid: int, command: str) -> None:
    """Type a command into the SSH window owned by process `pid`."""
    subprocess.run(
        [sys.executable, str(HELPER), str(pid), command],
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
    )


# def read_output(pid: int) -> str:
#     """Return the text shown in the SSH window owned by process `pid`."""
#     result = subprocess.run(
#         [sys.executable, str(OUTPUT_HELPER), str(pid)],
#         creationflags=subprocess.CREATE_NO_WINDOW,
#         capture_output=True,
#         check=True,
#     )
#     return result.stdout.decode("utf-8", errors="replace")


def main() -> None:
    pid = open_ssh_window()
    print("Type a command to run in the SSH window, or 'quit' to exit this script.")
    while True:
        command = input("command> ").strip()
        if command.lower() == "quit":
            break
        if command:
            send_command(pid, command)


if __name__ == "__main__":
    main()
