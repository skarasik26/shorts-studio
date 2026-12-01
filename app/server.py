"""The local web server behind the app window.

The window shows web pages (in app/web/), and those pages ask this server to do the real work:
save scripts, record audio, render videos. It only listens on 127.0.0.1, which means
"this Mac only", so nothing is reachable from the internet or your network.
"""

import socket
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import projects

APP_NAME = "Shorts Studio"
WEB_DIR = Path(__file__).parent / "web"

app = FastAPI(title=APP_NAME)


@app.get("/api/health")
def health():
    """A simple 'are you alive?' check, used by the tests."""
    return {"status": "ok", "app": APP_NAME}


# ---------- Projects (M1) ----------
# These shapes describe what the page is allowed to send. FastAPI checks every request
# against them and refuses anything that doesn't fit.

class SectionIn(BaseModel):
    id: str | None = None
    name: str = ""
    lines: list[str] = []
    visual: dict | None = None


class ProjectEdit(BaseModel):
    name: str
    sections: list[SectionIn]


class NewProject(BaseModel):
    name: str = ""
    template: str = "blank"


class LastOpened(BaseModel):
    project_id: str | None


def user_error(err: projects.ProjectError) -> HTTPException:
    return HTTPException(status_code=404 if isinstance(err, projects.ProjectNotFound) else 400, detail=str(err))


@app.get("/api/templates")
def get_templates():
    return projects.load_templates()


@app.get("/api/projects")
def get_projects():
    return {"projects": projects.list_projects(), "last_opened": projects.get_last_opened()}


@app.post("/api/projects")
def create_project(body: NewProject):
    try:
        project = projects.create_project(body.name, body.template)
    except projects.ProjectError as err:
        raise user_error(err)
    projects.set_last_opened(project["id"])
    return project


@app.get("/api/projects/{project_id}")
def open_project(project_id: str):
    try:
        project = projects.load_project(project_id)
    except projects.ProjectError as err:
        raise user_error(err)
    projects.set_last_opened(project_id)
    return project


@app.put("/api/projects/{project_id}")
def save_project(project_id: str, body: ProjectEdit):
    try:
        return projects.save_project(project_id, body.name, [s.model_dump() for s in body.sections])
    except projects.ProjectError as err:
        raise user_error(err)


@app.put("/api/last-opened")
def set_last_opened(body: LastOpened):
    projects.set_last_opened(body.project_id)
    return {"ok": True}


# Serve the web pages. This line must come after the /api routes above.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def find_free_port() -> int:
    """Ask the Mac for an unused port, so we never clash with other programs."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BackgroundServer:
    """Runs the server in a background thread so the app window can run in the foreground."""

    def __init__(self, port: int | None = None):
        self.port = port or find_free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def start(self, timeout: float = 10.0) -> None:
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("The Shorts Studio server did not start.")
            time.sleep(0.05)

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)
