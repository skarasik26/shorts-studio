"""M1 tests: projects save and load correctly, reordering keeps section ids, every template loads.

Every test uses a fresh temporary projects folder, so your real projects are never touched.
"""

import json
import urllib.error
import urllib.request

import pytest

from app import projects
from app.server import BackgroundServer


@pytest.fixture(autouse=True)
def temp_projects_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def server():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def call(server, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(server.url + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


# ---------- Templates ----------

EXPECTED_TEMPLATES = {
    "top5": ["Hook", "#1", "#2", "#3", "#4", "#5", "Outro"],
    "explainer": ["Hook", "Problem", "How it works", "Example", "Takeaway"],
    "story": ["Hook", "Setup", "Turning point", "Lesson", "Outro"],
    "blank": ["Section 1"],
}


@pytest.mark.parametrize("template_id", EXPECTED_TEMPLATES)
def test_every_template_creates_a_project_that_loads(template_id):
    created = projects.create_project(f"Test {template_id}", template_id)
    loaded = projects.load_project(created["id"])
    assert loaded == created
    assert [s["name"] for s in loaded["sections"]] == EXPECTED_TEMPLATES[template_id]
    for section in loaded["sections"]:
        assert projects.SAFE_ID.match(section["id"])
        assert section["lines"] == []
        assert "visual" in section  # reserved slot for M8


def test_section_ids_are_unique():
    p = projects.create_project("Ids", "top5")
    ids = [s["id"] for s in p["sections"]]
    assert len(set(ids)) == len(ids)


def test_unknown_template_is_refused():
    with pytest.raises(projects.ProjectError):
        projects.create_project("Nope", "does-not-exist")


# ---------- Save / load round trip ----------

def test_save_and_load_round_trip():
    p = projects.create_project("Sleep tips", "top5")
    sections = p["sections"]
    sections[0]["lines"] = ["You're sleeping wrong.", "Here are five fixes."]
    sections[1]["name"] = "#1 Sleep earlier"
    sections.append({"id": None, "name": "Bonus", "lines": ["One more thing."], "visual": None})

    saved = projects.save_project(p["id"], "Better sleep", sections)
    loaded = projects.load_project(p["id"])

    assert loaded == saved
    assert loaded["name"] == "Better sleep"
    assert loaded["sections"][0]["lines"] == ["You're sleeping wrong.", "Here are five fixes."]
    assert loaded["sections"][1]["name"] == "#1 Sleep earlier"
    assert loaded["sections"][-1]["name"] == "Bonus"
    assert projects.SAFE_ID.match(loaded["sections"][-1]["id"])  # new section got an id
    assert loaded["created"] == p["created"]
    assert loaded["template"] == "top5"


def test_blank_lines_and_extra_spaces_are_tidied():
    p = projects.create_project("Tidy", "blank")
    s = p["sections"]
    s[0]["lines"] = ["  first  ", "", "   ", "second"]
    s[0]["name"] = "  My   section "
    saved = projects.save_project(p["id"], "  Tidy   name ", s)
    assert saved["sections"][0]["lines"] == ["first", "second"]
    assert saved["sections"][0]["name"] == "My section"
    assert saved["name"] == "Tidy name"


def test_reordering_keeps_section_ids():
    p = projects.create_project("Reorder", "explainer")
    by_name = {s["name"]: s["id"] for s in p["sections"]}
    for s in p["sections"]:
        s["lines"] = [f"Line for {s['name']}"]

    reordered = list(reversed(p["sections"]))
    projects.save_project(p["id"], p["name"], reordered)
    loaded = projects.load_project(p["id"])

    assert [s["name"] for s in loaded["sections"]] == list(reversed(EXPECTED_TEMPLATES["explainer"]))
    for s in loaded["sections"]:
        assert s["id"] == by_name[s["name"]]  # same id as before the move
        assert s["lines"] == [f"Line for {s['name']}"]  # lines moved with their section


def test_renaming_keeps_folder_and_ids():
    p = projects.create_project("Old name", "story")
    ids = [s["id"] for s in p["sections"]]
    projects.save_project(p["id"], "New name", p["sections"])
    loaded = projects.load_project(p["id"])
    assert loaded["id"] == p["id"] == "old-name"
    assert loaded["name"] == "New name"
    assert [s["id"] for s in loaded["sections"]] == ids


def test_repeated_section_ids_are_refused():
    p = projects.create_project("Dupes", "story")
    s = p["sections"]
    s[1]["id"] = s[0]["id"]
    with pytest.raises(projects.ProjectError):
        projects.save_project(p["id"], p["name"], s)


def test_same_name_gets_its_own_folder():
    a = projects.create_project("Same", "blank")
    b = projects.create_project("Same", "blank")
    assert a["id"] != b["id"]
    assert {p["id"] for p in projects.list_projects()} == {a["id"], b["id"]}


def test_unsafe_project_ids_are_refused():
    for bad in ["../etc", "..", "a/b", "", "UPPER"]:
        with pytest.raises(projects.ProjectError):
            projects.load_project(bad)


def test_last_opened_is_remembered():
    p = projects.create_project("Remember me", "blank")
    assert projects.get_last_opened() is None
    projects.set_last_opened(p["id"])
    assert projects.get_last_opened() == p["id"]
    projects.set_last_opened(None)
    assert projects.get_last_opened() is None


# ---------- Settings: the teleprompter speed ----------

def test_settings_defaults():
    assert projects.get_settings() == {"teleprompter_wpm": 150, "mic": None}


def test_teleprompter_speed_is_remembered_in_the_state_file(temp_projects_dir):
    projects.set_teleprompter_wpm(175)
    # The value lives in a file, so it survives quitting and relaunching the app.
    saved = json.loads((temp_projects_dir / projects.STATE_FILE_NAME).read_text())
    assert saved["teleprompter_wpm"] == 175
    assert projects.get_settings()["teleprompter_wpm"] == 175


def test_teleprompter_speed_is_kept_in_a_sensible_range(temp_projects_dir):
    low, high = projects.TELEPROMPTER_WPM_RANGE
    assert projects.set_teleprompter_wpm(5)["teleprompter_wpm"] == low
    assert projects.set_teleprompter_wpm(10_000)["teleprompter_wpm"] == high
    # A hand-edited or damaged value falls back to the default instead of breaking the app.
    (temp_projects_dir / projects.STATE_FILE_NAME).write_text('{"teleprompter_wpm": "fast"}')
    assert projects.get_settings()["teleprompter_wpm"] == 150
    (temp_projects_dir / projects.STATE_FILE_NAME).write_text("not json")
    assert projects.get_settings()["teleprompter_wpm"] == 150


def test_speed_and_last_opened_dont_overwrite_each_other():
    p = projects.create_project("Both", "blank")
    projects.set_teleprompter_wpm(130)
    projects.set_last_opened(p["id"])
    projects.set_teleprompter_wpm(140)
    assert projects.get_last_opened() == p["id"]
    assert projects.get_settings()["teleprompter_wpm"] == 140


def test_api_settings(server):
    assert call(server, "GET", "/api/settings")[1]["teleprompter_wpm"] == 150
    assert call(server, "PUT", "/api/settings", {"teleprompter_wpm": 180})[1]["teleprompter_wpm"] == 180
    assert call(server, "GET", "/api/settings")[1]["teleprompter_wpm"] == 180
    assert call(server, "PUT", "/api/settings", {"teleprompter_wpm": "fast"})[0] == 422  # refused


# ---------- The same things through the app's server ----------

def test_api_full_flow(server):
    status, templates = call(server, "GET", "/api/templates")
    assert status == 200
    assert [t["id"] for t in templates] == list(EXPECTED_TEMPLATES)

    status, created = call(server, "POST", "/api/projects", {"name": "API test", "template": "story"})
    assert status == 200
    pid = created["id"]

    status, listing = call(server, "GET", "/api/projects")
    assert listing["last_opened"] == pid
    assert [p["id"] for p in listing["projects"]] == [pid]

    sections = created["sections"]
    sections[0], sections[1] = sections[1], sections[0]  # reorder two
    sections.append({"name": "Extra", "lines": ["new line"]})  # add one (no id yet)
    status, saved = call(server, "PUT", f"/api/projects/{pid}", {"name": "API test 2", "sections": sections})
    assert status == 200

    # A fresh server (like quitting and relaunching) sees everything as it was left.
    server.stop()
    relaunched = BackgroundServer()
    relaunched.start()
    try:
        status, listing = call(relaunched, "GET", "/api/projects")
        assert listing["last_opened"] == pid
        status, loaded = call(relaunched, "GET", f"/api/projects/{pid}")
        assert loaded == saved
        assert [s["name"] for s in loaded["sections"]] == ["Setup", "Hook", "Turning point", "Lesson", "Outro", "Extra"]
        assert loaded["sections"][0]["id"] == created["sections"][0]["id"]
    finally:
        relaunched.stop()


def test_api_errors(server):
    assert call(server, "GET", "/api/projects/missing")[0] == 404
    assert call(server, "GET", "/api/projects/..%2Fetc")[0] in (400, 404)
    assert call(server, "POST", "/api/projects", {"name": "x", "template": "nope"})[0] == 400
