import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from orchestrator.execution import CommandRejected, run_and_store
from orchestrator.investigation import (MAX_PROBLEM_CHARS, Investigation, InvalidState, approve,
                                        investigations, reject, start_investigation)
from orchestrator.llm import LLMError, default_model, list_models
from storage.db import get_command_output, list_command_outputs
from tunnel.ssh_client import DEFAULT_HOST, DEFAULT_PORT, DEFAULT_USER, open_ssh_window
from tunnel.ssh_runner import SSHRunner

app = FastAPI(title="Agent Penguin API", version="1.0.0")

# In-memory store: session_id -> SSH connection used to run commands
sessions: dict[str, SSHRunner] = {}


class SessionCreate(BaseModel):
    username: str = Field(default=DEFAULT_USER, pattern=r"^[A-Za-z0-9_.-]+$", max_length=64)
    hostname: str = Field(default=DEFAULT_HOST, pattern=r"^[A-Za-z0-9.-]+$", max_length=253)
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)
    password: str = Field(min_length=1, max_length=256)


class SessionCreated(BaseModel):
    session_id: str
    username: str
    hostname: str
    port: int


class CommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=500, pattern=r"^[^\r\n]+$")


class CommandOutput(BaseModel):
    id: int
    session_id: str
    command: str
    sanitized_stdout: str
    sanitized_stderr: str
    exit_status: int | None
    raw_sha256: str
    raw_bytes: int
    redactions: dict[str, int]
    started_at: str
    finished_at: str


INDEX_HTML = Path(__file__).with_name("static") / "index.html"

@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(INDEX_HTML)

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/sessions", status_code=201, response_model=SessionCreated)
def create_session(body: SessionCreate) -> SessionCreated:
    try:
        runner = SSHRunner(body.hostname, body.port, body.username, body.password)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"SSH connection failed: {exc}")
    open_ssh_window(body.username, body.hostname, body.port)
    session_id = uuid.uuid4().hex
    sessions[session_id] = runner
    return SessionCreated(session_id=session_id, username=body.username, hostname=body.hostname, port=body.port)


@app.post("/sessions/{session_id}/commands", status_code=201, response_model=CommandOutput)
def run_session_command(session_id: str, body: CommandRequest) -> CommandOutput:
    runner = sessions.get(session_id)
    if runner is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        record = run_and_store(runner, session_id, body.command)
    except CommandRejected as exc:
        raise HTTPException(status_code=403, detail=f"Command rejected: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Command failed: {exc}")
    return CommandOutput(**record)


class InvestigationRequest(BaseModel):
    problem: str = Field(min_length=1, max_length=MAX_PROBLEM_CHARS)
    model: str | None = Field(default=None, max_length=200)


def _get_investigation(investigation_id: str) -> Investigation:
    inv = investigations.get(investigation_id)
    if inv is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return inv


@app.get("/models")
def get_models() -> dict[str, Any]:
    try:
        models = list_models()
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"models": models, "default": default_model(models)}


@app.post("/sessions/{session_id}/investigations", status_code=201)
def create_investigation(session_id: str, body: InvestigationRequest) -> dict[str, Any]:
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        models = list_models()
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    model = body.model or default_model(models)
    if model not in models:
        raise HTTPException(status_code=400, detail=f"Model '{model}' is not installed in Ollama")
    return start_investigation(session_id, body.problem, model).to_dict()


@app.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str) -> dict[str, Any]:
    return _get_investigation(investigation_id).to_dict()


@app.post("/investigations/{investigation_id}/approve")
def approve_investigation_command(investigation_id: str) -> dict[str, Any]:
    inv = _get_investigation(investigation_id)
    runner = sessions.get(inv.session_id)
    if runner is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        approve(inv, runner)
    except InvalidState as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return inv.to_dict()


@app.post("/investigations/{investigation_id}/reject")
def reject_investigation_command(investigation_id: str) -> dict[str, Any]:
    inv = _get_investigation(investigation_id)
    try:
        reject(inv)
    except InvalidState as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return inv.to_dict()


@app.get("/sessions/{session_id}/commands", response_model=list[CommandOutput])
def get_session_commands(session_id: str) -> list[CommandOutput]:
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    return [CommandOutput(**row) for row in list_command_outputs(session_id)]


@app.get("/commands/{record_id}", response_model=CommandOutput)
def get_command(record_id: int) -> CommandOutput:
    row = get_command_output(record_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Command output not found")
    return CommandOutput(**row)
