"""M0 smoke tests: the server starts, answers, serves the main page, and stops cleanly."""

import json
import urllib.request

import pytest

from app.server import BackgroundServer


@pytest.fixture
def server():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def get(url: str):
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, resp.read().decode()


def test_health_check_answers(server):
    status, body = get(server.url + "/api/health")
    assert status == 200
    assert json.loads(body) == {"status": "ok", "app": "Shorts Studio"}


def test_main_page_is_served(server):
    status, body = get(server.url + "/")
    assert status == 200
    assert "<title>Shorts Studio</title>" in body


def test_server_only_listens_on_this_mac(server):
    assert server.url.startswith("http://127.0.0.1:")


def test_server_stops_cleanly():
    s = BackgroundServer()
    s.start()
    s.stop()
    with pytest.raises(OSError):
        get(s.url + "/api/health")
