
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

"""
hostname = input("enter hostname [bandit.labs.overthewire.org]: ").strip() or "bandit.labs.overthewire.org"
username = input("enter username: ").strip()
port = input("enter port [2220]: ").strip() or "2220"
"""

#ssh_command = f"ssh {username}@{hostname} -p {port}"

ssh_command = "ssh bandit0@bandit.labs.overthewire.org -p 2220"

# CREATE_NEW_CONSOLE opens a separate cmd window; /k keeps it open after ssh exits
proc = subprocess.Popen(["cmd.exe", "/k", ssh_command], creationflags=subprocess.CREATE_NEW_CONSOLE)
helper = Path(__file__).with_name("console_input.py")

print("Type a command to run in the SSH window, or 'quit' to exit this script.")
while True:
    command = input("command> ").strip()
    if command.lower() == "quit":
        break
    if not command:
        continue
    subprocess.run(
        [sys.executable, str(helper), str(proc.pid), command],
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
    )