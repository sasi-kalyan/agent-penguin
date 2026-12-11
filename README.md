# Agent Penguin

Agent Penguin is an LLM-assisted assistant for administering remote RHEL servers. An LLM orchestrator proposes shell commands, guardrails check them, and the user approves or rejects each one before it runs over an SSH tunnel. Terminal output is streamed back to the orchestrator as context for the next step.

![Agent Penguin high-level architecture](assets/agent-penguin-architecture.png)

## Architecture

| Component | Role | Status |
| --- | --- | --- |
| **User** | Starts a server connection through the tunnel and reviews or approves/rejects proposed commands. | Partially implemented (manual CLI) |
| **Tunnel** | Establishes the SSH connection to the remote RHEL server, forwards approved commands, and streams terminal output back. | Implemented (see [src/tunnel](src/tunnel)) |
| **LLM Orchestrator** | Coordinates the user, tunnel, guardrails, and LLM. It sends sanitized context to the LLM and returns commands that need more server context. | Planned |
| **Guardrails** | Applies policies from `instructions.md`, `policies.md`, and `knowledge-base.md`. Includes an allow-list validator, a data sanitizer and secret scrubber, and an audit logger. | Planned |
| **Large Language Model (LLM)** | Receives sanitized context and proposes the next command. | Planned |
| **Remote RHEL Server** | The target host that runs the approved commands. | External |

### Flow

1. The user starts a connection through the tunnel.
2. The orchestrator establishes the server connection.
3. The orchestrator sends sanitized terminal context to the LLM.
4. The LLM proposes commands. Guardrails validate them against the policies and allow list.
5. The user approves or rejects each command.
6. Approved commands are forwarded through the tunnel. Output is streamed back to the orchestrator.
7. Commands that need more server context are returned to the LLM, and the loop repeats.

## Project structure

```
agent-penguin/
├── assets/image.png          # Architecture diagram
├── docs/                     # Architecture drafts (Excalidraw and PNG)
└── src/
    ├── requirements.txt      # Python dependencies (paramiko)
    └── tunnel/
        ├── ssh_client.py     # Opens an SSH window and reads commands from the user
        └── console_input.py  # Types commands into an existing console window (Windows)
```

## Current functionality

- **Tunnel launcher** (`src/tunnel/ssh_client.py`): opens a new Command Prompt window running `ssh` to the target host. The script then reads commands from the user and sends each one to that window.
- **Console input** (`src/tunnel/console_input.py`): attaches to the SSH console by process ID and writes keystrokes, including Enter, into its input queue. It runs as a separate helper process so the launcher keeps its own console.

## Requirements

- Windows 10 or 11, with the OpenSSH client (`ssh.exe`) available on `PATH`
- Python 3
- Dependencies from `src/requirements.txt`:

```powershell
pip install -r src/requirements.txt
```

## Usage

```powershell
python src/tunnel/ssh_client.py
```

1. A Command Prompt window opens and connects to the configured host.
2. Enter the password in that window when prompted.
3. Wait for the shell prompt, then type commands at the `command>` prompt in the launcher. Each command runs in the SSH window.
4. Type `quit` to exit the launcher. The SSH window stays open.

Notes:

- Wait for the shell prompt before sending commands. Input sent earlier can reach the password prompt or be lost.
- Avoid typing in the SSH window while sending commands, because the two inputs mix.
- The host, username, and password are currently hardcoded in `ssh_client.py` for the OverTheWire Bandit lab. Move them to configuration before using this with real servers.
- Console injection only works on Windows.

## Roadmap

- Orchestrator that connects the user, tunnel, guardrails, and LLM
- Allow-list validator for proposed commands
- Data sanitizer and secret scrubber for LLM context
- Audit logger for commands and approvals
- Policy and knowledge-base files (`instructions.md`, `policies.md`, `knowledge-base.md`)

---

Architecture design and concept by Sasi Kalyan Kanakam. Version 1.0, December 2026.