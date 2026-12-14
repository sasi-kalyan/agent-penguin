import os
import sys
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from api.security import (COOKIE_NAME, check_throttle, clear_failures, client_key, optional_user,
                          record_failure, require_user, set_login_cookie)
from auth import users
from orchestrator.execution import CommandRejected, run_and_store
from orchestrator.investigation import (MAX_PROBLEM_CHARS, Investigation, InvalidState, approve,
                                        investigations, reject, start_investigation)
from orchestrator.llm import LLMError, default_model, list_models
from storage import audit
from storage.db import get_command_output, list_command_outputs
from tunnel.ssh_client import DEFAULT_HOST, DEFAULT_PORT, DEFAULT_USER, open_ssh_window
from tunnel.ssh_runner import SSHRunner

VERSION = "1.0.0-beta"
GITHUB_URL = "https://github.com/sasi-kalyan/agent-penguin"

# The extra Windows terminal window is only a viewer; commands always run through SSHRunner.
OPEN_TERMINAL = os.environ.get("AGENT_PENGUIN_OPEN_TERMINAL") == "1" and sys.platform == "win32"
# First-run setup is limited to the local machine unless the operator opts in (e.g. inside Docker).
ALLOW_REMOTE_SETUP = os.environ.get("AGENT_PENGUIN_ALLOW_REMOTE_SETUP") == "1"

app = FastAPI(title="Agent Penguin API", version=VERSION)

# In-memory store: session_id -> SSH connection used to run commands, and who opened it
sessions: dict[str, SSHRunner] = {}
session_owners: dict[str, str] = {}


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


STATIC_DIR = Path(__file__).with_name("static")
# A PyInstaller bundle unpacks data files under sys._MEIPASS instead of the source tree.
_BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
ASSETS_DIR = _BUNDLE_ROOT / "assets"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
if ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")

# Everything that touches servers, investigations, or the audit log requires a signed-in user.
api = APIRouter(dependencies=[Depends(require_user)])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@app.get("/", include_in_schema=False)
def index(request: Request) -> RedirectResponse:
    return RedirectResponse("/connector" if optional_user(request) else "/login", status_code=303)


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    if optional_user(request):
        return RedirectResponse("/connector", status_code=303)
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/connector", include_in_schema=False)
def connector_page(request: Request):
    if not optional_user(request):
        return RedirectResponse("/login", status_code=303)
    return FileResponse(STATIC_DIR / "connector.html")


@app.get("/blog", include_in_schema=False)
def blog_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "blog.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": VERSION, "github": GITHUB_URL}


@app.get("/auth/status")
def auth_status() -> dict[str, bool]:
    return {"has_users": users.has_users()}


@app.post("/auth/setup", status_code=201)
def setup_first_user(body: LoginRequest, request: Request, response: Response) -> dict[str, str]:
    """Create the first account. Refused once any user exists."""
    host = request.client.host if request.client else ""
    if not ALLOW_REMOTE_SETUP and host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status_code=403, detail="First-run setup is only allowed from this machine")
    if users.has_users():
        raise HTTPException(status_code=409, detail="Setup is already complete")
    try:
        users.create_user(body.username, body.password)
    except users.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    audit.log_event("user_created", body.username, detail={"via": "first_run_setup"})
    set_login_cookie(response, users.create_login_session(body.username))
    return {"username": body.username}


@app.post("/auth/login")
def login(body: LoginRequest, request: Request, response: Response) -> dict[str, str]:
    key = client_key(request, body.username)
    check_throttle(key)
    username = users.authenticate(body.username, body.password)
    if username is None:
        record_failure(key)
        audit.log_event("login_failed", body.username[:64] if users.USERNAME_RE.match(body.username) else "unknown")
        raise HTTPException(status_code=401, detail="Invalid username or password")
    clear_failures(key)
    set_login_cookie(response, users.create_login_session(username))
    audit.log_event("login_succeeded", username)
    return {"username": username}


@app.post("/auth/logout")
def logout(request: Request, response: Response) -> dict[str, str]:
    username = optional_user(request)
    users.delete_login_session(request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")
    if username:
        audit.log_event("logout", username)
    return {"status": "signed out"}


@app.get("/auth/me")
def me(user: str = Depends(require_user)) -> dict[str, str]:
    return {"username": user}


def _owned_runner(session_id: str, user: str) -> SSHRunner:
    runner = sessions.get(session_id)
    if runner is None or session_owners.get(session_id) != user:
        raise HTTPException(status_code=404, detail="Session not found")
    return runner


@api.post("/sessions", status_code=201, response_model=SessionCreated)
def create_session(body: SessionCreate, user: str = Depends(require_user)) -> SessionCreated:
    try:
        runner = SSHRunner(body.hostname, body.port, body.username, body.password)
    except Exception as exc:
        audit.log_event("session_failed", user, detail={"host": body.hostname, "port": body.port,
                                                        "username": body.username, "error": str(exc)})
        raise HTTPException(status_code=502, detail=f"SSH connection failed: {exc}")
    if OPEN_TERMINAL:
        open_ssh_window(body.username, body.hostname, body.port)
    session_id = uuid.uuid4().hex
    sessions[session_id] = runner
    session_owners[session_id] = user
    audit.log_event("session_opened", user, session_id,
                    detail={"host": body.hostname, "port": body.port, "username": body.username})
    return SessionCreated(session_id=session_id, username=body.username, hostname=body.hostname, port=body.port)


@api.post("/sessions/{session_id}/commands", status_code=201, response_model=CommandOutput)
def run_session_command(session_id: str, body: CommandRequest, user: str = Depends(require_user)) -> CommandOutput:
    runner = _owned_runner(session_id, user)
    audit.log_event("manual_command_requested", user, session_id, command=body.command)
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


def _get_investigation(investigation_id: str, user: str) -> Investigation:
    inv = investigations.get(investigation_id)
    if inv is None or inv.owner != user:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return inv


@api.get("/models")
def get_models() -> dict[str, Any]:
    try:
        models = list_models()
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"models": models, "default": default_model(models)}


@api.post("/sessions/{session_id}/investigations", status_code=201)
def create_investigation(session_id: str, body: InvestigationRequest,
                         user: str = Depends(require_user)) -> dict[str, Any]:
    _owned_runner(session_id, user)
    try:
        models = list_models()
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    model = body.model or default_model(models)
    if model not in models:
        raise HTTPException(status_code=400, detail=f"Model '{model}' is not installed in Ollama")
    return start_investigation(session_id, body.problem, model, owner=user).to_dict()


@api.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str, user: str = Depends(require_user)) -> dict[str, Any]:
    return _get_investigation(investigation_id, user).to_dict()


@api.post("/investigations/{investigation_id}/approve")
def approve_investigation_command(investigation_id: str, user: str = Depends(require_user)) -> dict[str, Any]:
    inv = _get_investigation(investigation_id, user)
    runner = _owned_runner(inv.session_id, user)
    try:
        approve(inv, runner)
    except InvalidState as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return inv.to_dict()


@api.post("/investigations/{investigation_id}/reject")
def reject_investigation_command(investigation_id: str, user: str = Depends(require_user)) -> dict[str, Any]:
    inv = _get_investigation(investigation_id, user)
    try:
        reject(inv)
    except InvalidState as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return inv.to_dict()


@api.get("/audit")
def get_audit(investigation_id: str | None = None, session_id: str | None = None,
              limit: int = Query(default=200, ge=1, le=1000),
              user: str = Depends(require_user)) -> dict[str, Any]:
    # Entries are only returned for investigations or sessions the caller owns.
    if not investigation_id and not session_id:
        raise HTTPException(status_code=400, detail="Provide investigation_id or session_id")
    if investigation_id:
        _get_investigation(investigation_id, user)
    if session_id:
        _owned_runner(session_id, user)
    return {"events": audit.list_events(investigation_id, session_id, limit)}


@api.get("/audit/verify")
def verify_audit() -> dict[str, Any]:
    return audit.verify_chain()


@api.get("/sessions/{session_id}/commands", response_model=list[CommandOutput])
def get_session_commands(session_id: str, user: str = Depends(require_user)) -> list[CommandOutput]:
    _owned_runner(session_id, user)
    return [CommandOutput(**row) for row in list_command_outputs(session_id)]


@api.get("/commands/{record_id}", response_model=CommandOutput)
def get_command(record_id: int, user: str = Depends(require_user)) -> CommandOutput:
    row = get_command_output(record_id)
    if row is None or session_owners.get(row["session_id"]) != user:
        raise HTTPException(status_code=404, detail="Command output not found")
    return CommandOutput(**row)


app.include_router(api)
