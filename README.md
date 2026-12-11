# Agent Penguin

Agent Penguin is an LLM-assisted assistant for administering remote RHEL servers. An LLM orchestrator proposes shell commands, guardrails check them, and the user approves or rejects each one before it runs over an SSH tunnel. Terminal output is streamed back to the orchestrator as context for the next step.

![Agent Penguin high-level architecture](assets/agent-penguin-architecture.png)

## Architecture

| Component | Role | Status |
| --- | --- | --- |
| **User** | Starts a server connection through the tunnel and reviews or approves/rejects proposed commands. | Partially implemented (browser UI and CLI; no approval step yet) |
| **Tunnel** | Establishes the SSH connection to the remote RHEL server, forwards approved commands, and streams terminal output back. | Partially implemented (see [src/tunnel](src/tunnel); output is read from the console screen buffer) |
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
├── assets/image.png            # Architecture diagram
├── docs/                       # Architecture drafts (Excalidraw and PNG)
├── README.md
└── src/
    ├── requirements.txt        # Python dependencies (paramiko, fastapi[standard])
    ├── api/
    │   ├── __init__.py         # Makes api a package so `fastapi dev` can import tunnel
    │   ├── main.py             # FastAPI app: session, command, and output endpoints
    │   └── static/
    │       └── index.html      # Browser UI: connection form, command form, output box
    └── tunnel/
        ├── ssh_client.py       # Opens an SSH window, sends commands, reads output
        ├── console_input.py    # Types commands into an existing console window (Windows)
        └── console_output.py   # Reads the text shown in a console window (Windows)
```

## Current functionality

- **Tunnel launcher** (`src/tunnel/ssh_client.py`): opens a new Command Prompt window running `ssh` to the target host. It exposes `open_ssh_window()`, `send_command()`, and `read_output()`. Running the file directly starts a command loop in the terminal.
- **Console input** (`src/tunnel/console_input.py`): attaches to the SSH console by process ID and writes keystrokes, including Enter, into its input queue. It runs as a separate helper process so the caller keeps its own console.
- **Console output** (`src/tunnel/console_output.py`): attaches to the same console and prints its screen buffer as UTF-8. It also runs as a helper process.
- **API** (`src/api/main.py`), served with FastAPI:
  - `GET /`: the browser UI.
  - `GET /health`: health check.
  - `POST /sessions`: opens an SSH window and returns a `session_id`.
  - `POST /sessions/{session_id}/commands`: sends a command to that window.
  - `GET /sessions/{session_id}/output`: returns the text currently shown in the window (404 for unknown sessions).
- **Browser UI** (`src/api/static/index.html`): a connection form and a command form. After a session opens, the page polls the output endpoint once a second and shows the text in a fixed-height box that scrolls.

Limitations:

- Sessions are stored in memory and are lost when the API restarts.
- The API has no authentication.
- Output is the console's scrollback buffer, so older text scrolls out.
- Per-command output capture, the allow-list check, secret scrubbing, and LLM integration are not implemented yet.

## Requirements

- Windows 10 or 11, with the OpenSSH client (`ssh.exe`) available on `PATH`
- Python 3
- Dependencies from `src/requirements.txt`:

```powershell
pip install -r src/requirements.txt
```

## Usage

### Browser UI (FastAPI)

```powershell
cd src\api
fastapi dev main.py
```

Open http://127.0.0.1:8000 in a browser.

1. Enter the hostname, port, and username, then click **Open SSH session**. A Command Prompt window opens and runs `ssh`.
2. Enter the password in that window when prompted.
3. Once the shell prompt appears, type a command in the **Command** box and click **Send command**. The command runs in the SSH window.
4. The output box shows the SSH window's text and updates every second.

### Command-line launcher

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
- The default host, username, and port are set in `ssh_client.py` for the OverTheWire Bandit lab. Move them to configuration before using this with real servers.
- The FastAPI app needs `src/api/__init__.py`. Without it, `fastapi dev` cannot import the `tunnel` package.
- Console injection and output reading only work on Windows.

## Roadmap

- Per-command output capture: delimit each command with a marker and store its output as a record, with a JSON Lines log per session
- Orchestrator that connects the user, tunnel, guardrails, and LLM
- Allow-list validator for proposed commands
- Data sanitizer and secret scrubber for LLM context
- Audit logger for commands and approvals
- Policy and knowledge-base files (`instructions.md`, `policies.md`, `knowledge-base.md`)
- Session persistence, authentication, and a cross-platform terminal layer

---

Architecture design and concept by Sasi Kalyan Kanakam. Version 1.0, December 2026.