"""Saving and loading projects.

Each project is a folder inside `projects/`, holding a `project.json` file:

    projects/
      my-first-video/
        project.json      the name, the template it started from, and the sections
        audio/, takes/    recordings (M2)
        cleaned/          cleaned-up recordings (M3); later words/, export/

A section looks like {"id": "s-1a2b3c4d", "name": "Hook", "lines": ["...", "..."], "visual": null}.
The `id` never changes, even when the section is renamed or moved, so recordings filed under it
(from M2 on) always stay with the right section. `visual` holds the section's illustration cards
(M8a): {"cards": [...]}; see app/cards/__init__.py.

The folder name is chosen once, when the project is created. Renaming a project only changes
the "name" shown in the app, so files inside never move.
"""

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_FILE = Path(__file__).parent / "templates.json"
STATE_FILE_NAME = "_app_state.json"  # remembers the last open project and your settings

# Folder names and section ids may only use these characters. This stops a bad request
# from reaching files outside the projects folder (e.g. a name like "../../secret").
SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_NAME_LENGTH = 80


class ProjectError(Exception):
    """Something the user asked for can't be done (e.g. a bad name or section id)."""


class ProjectNotFound(ProjectError):
    """The project folder or its project.json doesn't exist."""


def projects_dir() -> Path:
    """Where projects are stored. Tests point this somewhere temporary with an environment variable."""
    folder = Path(os.environ.get("SHORTS_STUDIO_PROJECTS_DIR", REPO_DIR / "projects"))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_section_id() -> str:
    return "s-" + secrets.token_hex(4)


def clean_name(name: str, fallback: str) -> str:
    name = " ".join(str(name).split())[:MAX_NAME_LENGTH]  # collapse spaces, trim length
    return name or fallback


# ---------- Templates ----------

def load_templates() -> list[dict]:
    return json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))


def get_template(template_id: str) -> dict:
    for template in load_templates():
        if template["id"] == template_id:
            return template
    raise ProjectError(f"Unknown template: {template_id}")


# ---------- Reading and writing files ----------

def project_folder(project_id: str) -> Path:
    if not SAFE_ID.match(project_id or ""):
        raise ProjectError(f"Not a valid project id: {project_id!r}")
    return projects_dir() / project_id


def write_json(path: Path, data: dict) -> None:
    """Write to a temporary file first, then swap it in. If the Mac crashes mid-save,
    the old file is still intact instead of half-written."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def make_folder_id(name: str) -> str:
    """Turn a project name into a folder name: "My Top 5 Tips!" → "my-top-5-tips"."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50].strip("-") or "project"
    candidate, n = base, 2
    while (projects_dir() / candidate).exists():
        candidate, n = f"{base}-{n}", n + 1
    return candidate


# ---------- Projects ----------

def create_project(name: str, template_id: str) -> dict:
    template = get_template(template_id)
    name = clean_name(name, "Untitled")
    project_id = make_folder_id(name)
    project = {
        "version": 1,
        "id": project_id,
        "name": name,
        "template": template_id,
        "created": now(),
        "updated": now(),
        "sections": [
            {"id": new_section_id(), "name": section_name, "lines": [], "visual": None}
            for section_name in template["sections"]
        ],
    }
    folder = project_folder(project_id)
    folder.mkdir()
    write_json(folder / "project.json", project)
    return project


def load_project(project_id: str) -> dict:
    path = project_folder(project_id) / "project.json"
    if not path.exists():
        raise ProjectNotFound(f"No project called {project_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def clean_sections(sections: list[dict]) -> list[dict]:
    """Tidy sections before saving: give new sections an id, drop blank lines, keep ids unique."""
    from app import cards  # imported here: the card engine loads the drawing code, which needs this file first

    cleaned, seen_ids = [], set()
    for position, section in enumerate(sections, start=1):
        section_id = section.get("id") or new_section_id()
        if not SAFE_ID.match(section_id) or section_id in seen_ids:
            raise ProjectError(f"Bad or repeated section id: {section_id!r}")
        seen_ids.add(section_id)
        lines = [line.strip() for line in section.get("lines", []) if line.strip()]
        cleaned.append({
            "id": section_id,
            "name": clean_name(section.get("name", ""), f"Section {position}"),
            "lines": lines,
            "visual": cards.clean_visual(section.get("visual"), lines),  # its cards (M8a), tidied
        })
    return cleaned


def save_project(project_id: str, name: str, sections: list[dict]) -> dict:
    """Save edits from the editor. Only the name and sections can change; the rest is kept."""
    project = load_project(project_id)
    project["name"] = clean_name(name, project["name"])
    project["sections"] = clean_sections(sections)
    project["updated"] = now()
    write_json(project_folder(project_id) / "project.json", project)
    return project


def list_projects() -> list[dict]:
    """A short summary of every project, most recently edited first."""
    summaries = []
    for path in projects_dir().glob("*/project.json"):
        try:
            p = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue  # skip a damaged file instead of breaking the whole list
        summaries.append({
            "id": p["id"],
            "name": p["name"],
            "template": p.get("template"),
            "sections": len(p.get("sections", [])),
            "updated": p.get("updated", ""),
        })
    return sorted(summaries, key=lambda s: s["updated"], reverse=True)


# ---------- App state: the last open project and your settings ----------
# Both live in one small file, projects/_app_state.json, so they survive quitting the app.

TELEPROMPTER_WPM_DEFAULT = 150   # words per minute: a relaxed, clear speaking pace
TELEPROMPTER_WPM_RANGE = (60, 300)


def read_state() -> dict:
    try:
        state = json.loads((projects_dir() / STATE_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return state if isinstance(state, dict) else {}


def update_state(**changes) -> None:
    """Change some values in the state file and keep the others."""
    write_json(projects_dir() / STATE_FILE_NAME, {**read_state(), **changes})


def get_last_opened() -> str | None:
    project_id = read_state().get("last_opened")
    if isinstance(project_id, str) and SAFE_ID.match(project_id) and (projects_dir() / project_id / "project.json").exists():
        return project_id
    return None


def set_last_opened(project_id: str | None) -> None:
    update_state(last_opened=project_id)


def get_settings() -> dict:
    wpm = read_state().get("teleprompter_wpm")
    low, high = TELEPROMPTER_WPM_RANGE
    if not isinstance(wpm, int) or not low <= wpm <= high:
        wpm = TELEPROMPTER_WPM_DEFAULT
    mic = state_mic if isinstance(state_mic := read_state().get("mic"), str) else None
    return {"teleprompter_wpm": wpm, "mic": mic}  # mic None means "the Mac's default"


def set_teleprompter_wpm(wpm: int) -> dict:
    """Save the teleprompter speed, kept within a sensible range. Returns all settings."""
    low, high = TELEPROMPTER_WPM_RANGE
    update_state(teleprompter_wpm=max(low, min(high, round(wpm))))
    return get_settings()


def set_mic(name: str | None) -> None:
    """Remember the microphone you picked, so the teleprompter opens it again next time."""
    update_state(mic=name)


# ---------- Per-project settings (stored inside that project's project.json) ----------

PROJECT_SETTINGS_DEFAULTS = {
    "shorten_pauses": True,  # cleanup cuts pauses over ~0.7 s down to ~0.3 s (M3)
}


def get_project_settings(project_id: str) -> dict:
    saved = load_project(project_id).get("settings")
    saved = saved if isinstance(saved, dict) else {}
    settings = dict(PROJECT_SETTINGS_DEFAULTS)
    for key, default in PROJECT_SETTINGS_DEFAULTS.items():
        if isinstance(saved.get(key), type(default)):  # ignore a missing or wrong-type value
            settings[key] = saved[key]
    return settings


def update_project_settings(project_id: str, **changes) -> dict:
    """Change some of a project's settings and keep the rest. Returns all of them."""
    for key in changes:
        if key not in PROJECT_SETTINGS_DEFAULTS:
            raise ProjectError(f"Unknown project setting: {key}")
    project = load_project(project_id)
    project["settings"] = {**get_project_settings(project_id), **changes}
    write_json(project_folder(project_id) / "project.json", project)
    return project["settings"]


# ---------- Auto-made projects (M10) ----------
# A project made by app/autoproduce.py has an "auto" block: its topic, the facts with their sources,
# the outro style, and a "make it yours" tip {"section": id, "line": n, "text": "..."} that the
# teleprompter shows above that line. save_project keeps the block, because it only changes the
# name and sections.

def set_tip_hidden(project_id: str, hidden: bool) -> dict:
    """Hide (or show again) the project's "make it yours" tip. Returns the tip."""
    project = load_project(project_id)
    tip = (project.get("auto") or {}).get("tip")
    if not isinstance(tip, dict):
        raise ProjectError("This project has no tip.")
    tip["hidden"] = bool(hidden)
    write_json(project_folder(project_id) / "project.json", project)
    return tip
