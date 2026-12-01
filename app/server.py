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
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

APP_NAME = "Shorts Studio"
WEB_DIR = Path(__file__).parent / "web"

app = FastAPI(title=APP_NAME)


@app.get("/api/health")
def health():
    """A simple 'are you alive?' check, used by the tests."""
    return {"status": "ok", "app": APP_NAME}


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
