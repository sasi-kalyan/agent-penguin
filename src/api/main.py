import uuid

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from pathlib import Path

from tunnel.ssh_client import DEFAULT_HOST, DEFAULT_PORT, DEFAULT_USER, open_ssh_window, read_output, send_command

app = FastAPI(title="Agent Penguin API", version="1.0.0")

# In-memory store: session_id -> cmd.exe PID of the SSH window
sessions: dict[str, int] = {}


class SessionCreate(BaseModel):
    username: str = Field(default=DEFAULT_USER, pattern=r"^[A-Za-z0-9_.-]+$", max_length=64)
    hostname: str = Field(default=DEFAULT_HOST, pattern=r"^[A-Za-z0-9.-]+$", max_length=253)
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)


class SessionCreated(BaseModel):
    session_id: str
    username: str
    hostname: str
    port: int


class CommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=500, pattern=r"^[^\r\n]+$")


INDEX_HTML = Path(__file__).with_name("static") / "index.html"

@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(INDEX_HTML)

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/sessions", status_code=201, response_model=SessionCreated)
def create_session(body: SessionCreate) -> SessionCreated:
    pid = open_ssh_window(body.username, body.hostname, body.port)
    session_id = uuid.uuid4().hex
    sessions[session_id] = pid
    return SessionCreated(session_id=session_id, username=body.username, hostname=body.hostname, port=body.port)


@app.post("/sessions/{session_id}/commands", status_code=202)
def send_session_command(session_id: str, body: CommandRequest) -> dict[str, str]:
    pid = sessions.get(session_id)
    if pid is None:
        raise HTTPException(status_code=404, detail="Session not found")
    send_command(pid, body.command)
    return {"status": "sent"}


@app.get("/sessions/{session_id}/output")
def get_session_output(session_id: str) -> dict[str, str]:
    pid = sessions.get(session_id)
    if pid is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"output": read_output(pid)}
