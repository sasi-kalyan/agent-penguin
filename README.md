# Agent Penguin

Agent Penguin is an LLM-assisted assistant for administering remote RHEL servers. An LLM orchestrator proposes shell commands, guardrails check them, and the user approves or rejects each one before it runs over an SSH tunnel. Terminal output is streamed back to the orchestrator as context for the next step.

![Agent Penguin high-level architecture](assets/agent-penguin-architecture.png)

## Architecture

| Component | Role | Status |
| --- | --- | --- |
| **User** | Starts a server connection through the tunnel and reviews or approves/rejects proposed commands. | Implemented in the browser UI (approve or reject each proposed command) |
| **Tunnel** | Establishes the SSH connection to the remote RHEL server, forwards approved commands, and returns each command's stdout, stderr, and exit code. | Partially implemented (see [src/tunnel](src/tunnel); outputs are stored in SQLite) |
| **LLM Orchestrator** | Coordinates the user, tunnel, guardrails, and LLM. It sends sanitized context to the LLM and returns commands that need more server context. | Prototype (`src/orchestrator`; capped loop with user approval) |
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
├── data/                       # Created at runtime; holds agent_penguin.db (git-ignored)
├── README.md
└── src/
    ├── requirements.txt        # Python dependencies (paramiko, fastapi[standard])
    ├── api/
    │   ├── __init__.py         # Makes api a package so `fastapi dev` can import tunnel
    │   ├── main.py             # FastAPI app: session, command, and history endpoints
    │   └── static/
    │       └── index.html      # Browser UI: connection form, command form, output box
    ├── guardrails/
    │   ├── validator.py        # Read-only command allowlist
    │   └── sanitizer.py        # Secret and sensitive-data redaction
    ├── orchestrator/
    │   ├── investigation.py    # LLM loop with approval, step cap, and sanitized feedback
    │   ├── llm.py              # Ollama client (qwen2.5-coder)
    │   └── execution.py        # Validate, run, sanitize, and store one command
    ├── storage/
    │   ├── __init__.py
    │   └── db.py               # SQLite storage for command outputs
    └── tunnel/
        ├── ssh_client.py       # Opens an SSH window and sends typed commands (CLI launcher)
        ├── ssh_runner.py       # paramiko runner: runs a command and captures stdout, stderr, exit code
        ├── console_input.py    # Types commands into an existing console window (Windows)
        └── console_output.py   # Screen-buffer reader; not used (see Current functionality)
```

## Current functionality

- **Command runner** (`src/tunnel/ssh_runner.py`): `SSHRunner` opens a paramiko connection and runs each command with `exec_command`. It returns stdout, stderr, the exit status, and start and finish times. Commands run one at a time per session.
- **Command validator** (`src/guardrails/validator.py`): a deterministic read-only allowlist. It rejects shell operators, `sudo`, writes, follow flags, and credential files. Rejected commands return 403 with the reason and never reach SSH.
- **Sanitizer** (`src/guardrails/sanitizer.py`): redacts private keys, cloud keys, bearer tokens, `password=`-style values, emails, IPv4 addresses, and long opaque tokens before anything is stored.
- **Output storage** (`src/storage/db.py`): only sanitized output is saved, to the `command_outputs` table in `data/agent_penguin.db` (SQLite). Raw output stays in memory and is dropped. The table keeps a SHA-256 and byte count of the raw output, plus the redaction counts per rule. An older database with raw columns is renamed to `command_outputs_raw_legacy` on first use. The future LLM stage can read rows with `list_command_outputs(session_id)`.
- **Terminal window** (`src/tunnel/ssh_client.py`): `open_ssh_window()` opens a Command Prompt window running `ssh user@host -p port` so the user can watch the session. The window is not read back. `send_command()` types into it and is used by the CLI launcher.
- **Console input** (`src/tunnel/console_input.py`): attaches to the SSH console by process ID and writes keystrokes into its input queue. It runs as a separate helper process.
- **API** (`src/api/main.py`), served with FastAPI:
  - `GET /`: the browser UI.
  - `GET /health`: health check.
  - `POST /sessions`: takes hostname, port, username, and password. It connects with paramiko and opens the terminal window. It returns a `session_id`. Returns 502 if the connection fails.
  - `POST /sessions/{session_id}/commands`: validates the command (403 if rejected), runs it, saves the sanitized output, and returns the record (`id`, `sanitized_stdout`, `sanitized_stderr`, `exit_status`, `redactions`, and more).
  - `GET /sessions/{session_id}/commands`: lists the saved records for a session.
  - `GET /commands/{record_id}`: returns one saved record.
  - `POST /sessions/{session_id}/investigations`: starts an investigation from a problem description. The LLM replies with a proposed command or a final analysis.
  - `GET /investigations/{id}`: returns the status, pending command, events, and analysis.
  - `POST /investigations/{id}/approve`: runs the pending command stored on the server (the browser cannot supply its own command), then sends the sanitized output to the LLM. Returns 409 if nothing is pending.
  - `POST /investigations/{id}/reject`: declines the pending command and asks the LLM for another step.
- **Investigation loop** (`src/orchestrator/investigation.py`): the engineer's text is sanitized, then sent to the local model. Each proposed command goes through the validator. Blocked commands are returned to the LLM and never shown for approval. Allowed commands wait for the user. After a run, only the sanitized output goes back to the LLM. The loop is capped at 6 LLM calls and then asks for a final answer. Output is wrapped in `<command_output>` tags, and the prompt tells the model to treat it as data. The validator is the real defense against prompt injection.
  - `GET /models`: lists the models installed in Ollama and the default. `POST .../investigations` accepts an optional `model` (400 if not installed).
- **Model activity panel**: the browser shows the active model, a model selector, and a timeline of each step (model, duration, stated rationale, proposed command, policy rejections, outputs). Investigations run in a background thread and the browser polls `GET /investigations/{id}` every second. The rationale shown is the model's own stated explanation, not verified reasoning, and small models can overstate their evidence.
- **LLM client** (`src/orchestrator/llm.py`): calls Ollama at `http://localhost:11434` with model `qwen2.5-coder`. Override with the `OLLAMA_URL` and `OLLAMA_MODEL` environment variables.
- **Browser UI** (`src/api/static/index.html`): a connection form (with password) and a command form. Each command's `$ command`, stdout, stderr, and exit code are appended to a fixed-height box that scrolls.

Removed: the console screen-buffer reader (`console_output.py` and `read_output`). It was limited to the window's scrollback, so long output was lost. The code is commented out in `ssh_client.py`.

Limitations:

- The password is typed in the browser form and again in the terminal window, because the terminal's `ssh` asks for it separately. The browser password is held in memory only.
- Typing in the terminal window is not captured. Only commands sent through the API or browser are saved.
- Commands that prompt for input (for example `sudo`) hang until the 60-second timeout.
- Sessions are kept in memory and are lost when the API restarts. Stored outputs stay in SQLite.
- The API has no authentication.
- The allowlist and sanitizer are a prototype. `cat` and `grep` can read any file the SSH user can, so use a least-privilege account. The sanitizer is regex-based and can miss secrets or over-redact long strings.
- Investigations are kept in memory and are lost when the API restarts. A 7B local model can take about 20–50 seconds per step, and its analysis can claim more than the evidence supports, so read the commands and outputs yourself.
- There is no authentication or audit log yet.
- Run the guardrail tests with `python -m unittest tests.test_guardrails` from the project root.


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

Open http://127.0.0.1:8000 in a browser. Ollama must be running with the `qwen2.5-coder` model pulled.

1. Enter the hostname, port, username, and password, then click **Open SSH session**. The API connects with paramiko, and a Command Prompt window opens running `ssh` for you to watch.
2. Type a command in the **Command** box and click **Send command**. The command runs on the server, and its output appears in the box.
3. Each command is saved to `data/agent_penguin.db`. To check it, run `GET /sessions/{session_id}/commands` or open the `/docs` page.
4. To investigate an issue instead, describe it in **Investigate an issue** and click **Start investigation**. Review each proposed command in the approval panel and click **Approve and run** or **Reject**. The analysis (root cause, evidence, recommendation) appears when the assistant finishes.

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

- Orchestrator that connects the user, tunnel, guardrails, and LLM
- LLM stage that reads saved command outputs from `command_outputs`
- Persist investigations and add an audit log of proposals, approvals, and rejections
- Audit logger for commands and approvals
- Policy and knowledge-base files (`instructions.md`, `policies.md`, `knowledge-base.md`)
- Session persistence, authentication, and a cross-platform terminal layer

---

Architecture design and concept by Sasi Kalyan Kanakam. Version 1.0, December 2026.