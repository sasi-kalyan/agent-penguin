# Agent Penguin

<img src="src/api/static/logo.svg" alt="Agent Penguin logo" width="120">

Agent Penguin is an LLM-assisted assistant for administering remote RHEL servers. An LLM orchestrator proposes shell commands, guardrails check them, and the user approves or rejects each one before it runs over an SSH tunnel. Terminal output is streamed back to the orchestrator as context for the next step.

![Agent Penguin high-level architecture](assets/agent-penguin-architecture.png)

> **Beta (v1.0.0-beta), for testing only.** Tested on OverTheWire Bandit servers, not on real production systems. Development is in progress; do not point it at production servers.

## Documentation

The docs site lives in `docs/` (plain HTML, no build step): home, getting started, usage, architecture, security, releases and status. After you push, turn it on in GitHub under Settings, then Pages, then "Deploy from a branch", branch `main`, folder `/docs`. It will be served at https://sasi-kalyan.github.io/agent-penguin/.

## Install

- **Windows app:** download `AgentPenguin-windows.zip` from the Releases page, unzip it, and run `AgentPenguin.exe`. The browser opens at http://127.0.0.1:8000 and asks you to create the first account. The Windows app is not code-signed, so SmartScreen may warn.
- **Docker:** `docker compose up -d`, then `docker compose exec ollama ollama pull qwen2.5-coder`, then open http://localhost:8000.
- Investigations need [Ollama](https://ollama.com) with a model such as `qwen2.5-coder`. It is not bundled.
- **Building a release:** push a tag such as `v1.0.0-beta`. The workflow in `.github/workflows/release.yml` runs the tests, builds the Windows zip and the Docker image (published to ghcr.io), and attaches the zip to a GitHub Release. To build the Windows app locally, run `powershell -File build\build_exe.ps1`.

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
    │       ├── connector.html  # Tunnelizer page: connection form, investigation, audit, command form
    │       ├── login.html      # Sign-in page
    │       ├── blog.html       # Releases, features, and architecture
    │       ├── site.css        # Shared header/footer styles
    │       ├── site.js         # Shared header (navigation), footer, and sign-in handling
    │       └── logo.svg        # Logo: a police-style penguin (header, favicon, sign-in page)
    ├── guardrails/
    │   ├── validator.py        # Read-only command allowlist
    │   └── sanitizer.py        # Secret and sensitive-data redaction
    ├── orchestrator/
    │   ├── investigation.py    # LLM loop with approval, step cap, and sanitized feedback
    │   ├── llm.py              # Ollama client (qwen2.5-coder)
    │   └── execution.py        # Validate, run, sanitize, and store one command
    ├── storage/
    │   ├── __init__.py
    │   ├── db.py               # SQLite storage for command outputs
    │   └── audit.py            # Hash-chained, append-only audit log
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
  - `GET /`: redirects to `/connector` when signed in, otherwise to `/login`. `GET /login`, `GET /connector` (sign-in required), and `GET /blog` serve the pages.
  - `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `GET /auth/status`: sign-in endpoints. Every other endpoint except `/health` requires a signed-in user and returns 401 otherwise.
  - `GET /health`: health check.
  - `POST /sessions`: takes hostname, port, username, and password. It connects with paramiko (the terminal window opens only if `AGENT_PENGUIN_OPEN_TERMINAL=1`). It returns a `session_id`. Returns 502 if the connection fails.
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
- **Live output**: `SSHRunner.run(command, timeout, on_output)` reads stdout and stderr as they arrive, and `timeout` is the total time allowed for the command. While an approved command runs, `GET /investigations/{id}` returns `live_output` (command, stdout, stderr, truncated). The live text is sanitized before it leaves the server, and the raw buffer is kept in memory only (capped at 50,000 characters) and dropped when the command ends.
- **Audit log** (`src/storage/audit.py`): the `audit_log` table in the same SQLite file records who did what: session opened, investigation started, command proposed (actor `llm`), blocked (actor `validator`), approved or denied (actor `user`), started, finished or failed (actor `system`), and the final analysis. Entries hold only sanitized text, plus the raw-output hash and redaction counts. Each entry stores the hash of the previous one, and SQLite triggers refuse `UPDATE` and `DELETE`. If an approval cannot be recorded, the command does not run.
  - `GET /audit?investigation_id=&session_id=&limit=`: returns entries in order.
  - `GET /audit/verify`: recomputes the chain and returns `ok`, the entry count, the first invalid entry, and the head hash.
  - The chain detects edits or deletions in the middle of the log. Someone who can rewrite the whole database file can rebuild it, and removing the newest entries is only visible if you saved an earlier head hash elsewhere. Export the head hash to an external system on a schedule, and keep the server-side logs described below.
- **Sign-in** (`src/auth/users.py`, `src/api/security.py`): users are stored in the `users` table with scrypt-hashed passwords. A successful sign-in creates a server-side session (8 hours) whose random token is stored only as a hash, and the browser gets it in an `HttpOnly`, `SameSite=Strict` cookie. After 5 failed attempts for the same username and address, sign-in is blocked for 5 minutes. Changing a password signs that user out everywhere. Each user can see and use only their own sessions, investigations, and audit entries, and the audit log records the real username. Set `AGENT_PENGUIN_SECURE_COOKIES=1` when serving over HTTPS.
- **Navigation and footer** (`site.js`): the header links to Tunnelizer (`/connector`), GitHub, and Blog, and shows the signed-in user with a Sign out button. The footer reads "Idea and agent created by sasi-kalyan | Agent Version 1.0", with the version taken from `GET /health`. Change `VERSION` and `GITHUB_URL` in `src/api/main.py`, and the links in `site.js`, to update them.
- **Browser UI** (`src/api/static/connector.html`): a connection form (with password), an investigation form with the model selector, the model activity panel with a live output box, an audit trail panel with an integrity check, and a manual command form. Each command's `$ command`, stdout, stderr, and exit code are appended to a fixed-height box that scrolls.

## Trusting what runs on the server

The browser shows what the agent runs, but the server must also be able to refuse anything dangerous. Use these layers together:

1. **Make writes impossible.** Connect with a dedicated least-privilege SSH account: no `sudo`, no write access to anything important, and read access only to what troubleshooting needs. This is the strongest control, because the server enforces it even if the validator has a gap.
2. **Review in the browser.** Each command is shown in full before it runs, runs only after approval, and appears in the audit trail with who approved it.
3. **Keep a record the app cannot change.** Enable `auditd` or `sshd` command logging for the agent's account on the Linux host, and compare it with the audit trail. For example, on RHEL: create the account (`useradd --create-home --shell /bin/bash penguin-ro`), do not add it to the `wheel` group, and add an `auditd` rule for its commands such as `-a always,exit -F arch=b64 -S execve -F auid=<uid of penguin-ro> -k penguin`. Adjust the details to your security policy.

Removed: the console screen-buffer reader (`console_output.py` and `read_output`). It was limited to the window's scrollback, so long output was lost. The code is commented out in `ssh_client.py`.

Limitations:

- The password is typed once, in the browser form, and is held in memory only. The optional terminal window (`AGENT_PENGUIN_OPEN_TERMINAL=1`, Windows only) is off by default; if you turn it on, its own `ssh` login asks for the password again, and nothing typed there is captured.
- Commands that prompt for input (for example `sudo`) hang until the 60-second timeout.
- Sessions are kept in memory and are lost when the API restarts. Stored outputs stay in SQLite.
- Passwords are checked with scrypt, but there is no self-service sign-up, password reset, or company single sign-on yet. Accounts are created on the server with `python src/auth/manage_users.py add <username>`.
- The sign-in throttle is kept in memory and resets when the API restarts.
- The allowlist and sanitizer are a prototype. `cat` and `grep` can read any file the SSH user can, so use a least-privilege account. The sanitizer is regex-based and can miss secrets or over-redact long strings.
- Investigations are kept in memory and are lost when the API restarts. A 7B local model can take about 20–50 seconds per step, and its analysis can claim more than the evidence supports, so read the commands and outputs yourself.
- Run the tests with `python -m unittest discover -s tests` from the project root.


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

Create a user first (run from the project root; it asks for a password of at least 10 characters), then start the server:

```powershell
python src/auth/manage_users.py add <username>
cd src\api
fastapi dev main.py
```

Open http://127.0.0.1:8000 in a browser and sign in. Ollama must be running with the `qwen2.5-coder` model pulled.

1. Enter the hostname, port, username, and password on the **Tunnelizer** page, then click **Open SSH session**. The API connects with paramiko, and a Command Prompt window opens running `ssh` for you to watch.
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
- Persist investigations (the audit log is already persistent)
- Policy and knowledge-base files (`instructions.md`, `policies.md`, `knowledge-base.md`)
- Session persistence, authentication (so audit entries name the user), and a cross-platform terminal layer

---

Architecture design and concept by Sasi Kalyan Kanakam. Version 1.0, December 2026.