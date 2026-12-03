"""Keeping videos from looking alike (M8b).

Every render saves a short description of how the video looks to `projects/_history.json`:
its **fingerprint** (format + theme + card types in order) and the layouts and entrance styles its
cards used. That history is used three ways:

1. **Auto picks**: a card left on "Auto" gets the layout (and entrance style) used least in recent
   videos (cards.apply_auto), so two renders of the same project on Auto look different.
2. **Repeat warning**: before you render, the Render page checks this video against the last 10
   renders of *other* projects (re-rendering the same project makes the same video, so that isn't a
   repeat). Same fingerprint → a warning. Most of the cards in the same order → a softer
   "very similar" note. Warnings never stop a render.
3. **Mix it up**: re-picks the Auto layouts and animation. It notes the current picks in the history
   (so "least used" moves away from them) and, if that's not enough, turns the tie-breaker until
   something changes. If the theme varies its background (M7), it moves the glows too, and it
   suggests the theme you've used least lately.

An entry in the history:
    {"kind": "render" or "mix", "project": "my-video", "name": "My video", "time": "...",
     "format": "top5", "theme": "default", "cards": ["headline", "code", ...],
     "layouts": [["headline", "spotlight"], ...], "entrances": [["headline", "pop"], ...]}
"""

import json

from app import cards, music, projects

HISTORY_FILE = "_history.json"
KEEP = 60             # entries kept in the history file (older ones are dropped)
REPEAT_WINDOW = 10    # a video is compared with this many recent renders
USAGE_WINDOW = 12     # Auto looks at this many recent entries (renders and mixes) to see what's been used
SIMILAR_SHARE = 0.6   # "very similar": this share of the cards come in the same order...
SIMILAR_MIN_CARDS = 3  # ...in a video with at least this many cards
MIX_TRIES = 6


# ---------- The history file ----------

def history_path():
    return projects.projects_dir() / HISTORY_FILE


def read_history() -> list[dict]:
    try:
        data = json.loads(history_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def add_entry(entry: dict) -> None:
    entries = (read_history() + [entry])[-KEEP:]
    projects.write_json(history_path(), {"version": 1, "entries": entries})


def usage(entries: list[dict] | None = None) -> dict:
    """How often each layout and entrance style showed up recently, for cards.apply_auto:
    {"layouts": {"type/layout": (times, when last)}, "entrances": {...}}. "When" is the entry's place
    in the history, so a bigger number means more recent."""
    entries = read_history() if entries is None else entries
    counts = {"layouts": {}, "entrances": {}}
    start = max(0, len(entries) - USAGE_WINDOW)
    for when, entry in enumerate(entries[start:], start=start):
        for kind in ("layouts", "entrances"):
            for pair in entry.get(kind, []):
                if isinstance(pair, list) and len(pair) == 2:
                    key = f"{pair[0]}/{pair[1]}"
                    counts[kind][key] = (counts[kind].get(key, (0, -1))[0] + 1, when)
    return counts


# ---------- A project's look ----------

def mix_turn(project: dict) -> int:
    turn = (project.get("variety") or {}).get("turn", 0)
    return turn if isinstance(turn, int) and turn >= 0 else 0


def resolved_sections(project: dict) -> list[dict]:
    """The project's sections with every Auto card's layout and entrance picked (see cards.apply_auto).
    Rendering, previews and the editor all use this, so they agree on what Auto picked."""
    return cards.apply_auto(project["sections"], usage(), mix_turn(project))


def look_of(sections: list[dict], format_: str, theme: str) -> dict:
    """The fingerprint and card picks of a video made of these sections (in order)."""
    found = [card for section in sections for card in cards.section_cards(section)]
    return {
        "format": format_,
        "theme": theme,
        "cards": [card["type"] for card in found],
        "layouts": [[card["type"], cards.used_layout(card)] for card in found],
        "entrances": [[card["type"], cards.used_entrance(card)] for card in found],
    }


def project_look(project_id: str, recorded_only: bool = True) -> dict:
    """How the project's video will look if rendered now (only recorded sections go in the video)."""
    from app import render  # imported here: render uses this file too

    project = projects.load_project(project_id)
    sections = resolved_sections(project)
    if recorded_only:
        recorded = {item["id"] for item in music.voice_sections(project_id)[0]}
        sections = [s for s in sections if s["id"] in recorded]
    return look_of(sections, project.get("template") or "blank", render.get_video_settings(project_id)["theme"])


def fingerprint(look: dict) -> tuple:
    return look.get("format"), look.get("theme"), tuple(look.get("cards", []))


def record_render(project: dict, look: dict) -> None:
    add_entry({"kind": "render", "project": project["id"], "name": project["name"], "time": projects.now(), **look})


# ---------- Comparing with recent renders ----------

def common_order(a: list, b: list) -> int:
    """How many items a and b have in the same order (longest common subsequence)."""
    row = [0] * (len(b) + 1)
    for x in a:
        previous = 0
        for j, y in enumerate(b, start=1):
            previous, row[j] = row[j], previous + 1 if x == y else max(row[j], row[j - 1])
    return row[-1]


def compare(look: dict, project_id: str, entries: list[dict] | None = None) -> dict:
    """Check a look against the last REPEAT_WINDOW renders (this project's own renders are skipped).
    Returns {"match": the most recent render with the same fingerprint, or None,
             "similar": the most recent render with mostly the same card order, or None,
             "compared": how many renders of other projects were looked at}."""
    entries = read_history() if entries is None else entries
    renders = [e for e in entries if e.get("kind") == "render"][-REPEAT_WINDOW:]
    others = [e for e in renders if e.get("project") != project_id]
    match = similar = None
    for entry in reversed(others):  # most recent first
        info = {"project": entry.get("project"), "name": entry.get("name") or entry.get("project"),
                "time": entry.get("time")}
        if match is None and fingerprint(entry) == fingerprint(look):
            match = {**info, "same_layouts": entry.get("layouts") == look["layouts"]
                     and entry.get("entrances") == look["entrances"]}
        mine, theirs = look["cards"], list(entry.get("cards", []))
        longest = max(len(mine), len(theirs))
        if similar is None and len(mine) >= SIMILAR_MIN_CARDS and longest:
            share = common_order(mine, theirs) / longest
            if share >= SIMILAR_SHARE and fingerprint(entry) != fingerprint(look):
                similar = {**info, "share": round(share, 2)}
    return {"match": match, "similar": similar, "compared": len(others)}


def check(project_id: str) -> dict:
    """For the Render page: this video's look and how it compares with recent renders."""
    look = project_look(project_id)
    auto = sum(1 for card in auto_cards(project_id))
    return {"look": look, **compare(look, project_id), "auto_cards": auto, "window": REPEAT_WINDOW,
            "background_varies": theme_varies(project_id)}


# ---------- Mix it up ----------

def auto_cards(project_id: str) -> list[dict]:
    """Every drawable card in the project left on Auto layout or Auto entrance, with Auto's picks."""
    sections = resolved_sections(projects.load_project(project_id))
    return [card for s in sections for card in cards.section_cards(s)
            if card["layout"] == "auto" or card["entrance"] == "auto"]


def auto_picks(project_id: str) -> list[tuple]:
    return [(c["type"], cards.used_layout(c), cards.used_entrance(c)) for c in auto_cards(project_id)]


def other_theme(current: str, entries: list[dict] | None = None) -> str | None:
    """The name of the theme (other than `current`) used least in the last REPEAT_WINDOW renders;
    ties go to the one listed first (Ember, the other ready-made themes, then yours)."""
    from app import render

    entries = read_history() if entries is None else entries
    recent = [e.get("theme") for e in entries if e.get("kind") == "render"][-REPEAT_WINDOW:]
    others = [t for t in render.list_themes() if t["id"] != current]
    if not others:
        return None
    return min(others, key=lambda t: recent.count(t["id"]))["name"]  # min keeps the first of a tie


def theme_varies(project_id: str) -> bool:
    """Whether this project's theme moves its glows or changes their motion from video to video."""
    from app import render

    vary = render.load_theme(render.get_video_settings(project_id)["theme"])["vary"]
    return vary["glows"] or vary["motion"]


def mix_it_up(project_id: str) -> dict:
    """Re-pick the layouts and entrance styles of every card on Auto, and (if the theme varies them)
    move the background glows. Returns what changed:
    {"changed": bool, "before": [...], "after": [...], "auto_cards": n, "background": bool,
     "theme": another theme's name or None}."""
    from app import render

    project = projects.load_project(project_id)
    before = auto_picks(project_id)
    background = theme_varies(project_id)
    if background:  # a new background pick for this project (see render.video_theme)
        project["variety"] = {**(project.get("variety") or {}), "background": render.background_turn(project) + 1}
        projects.write_json(projects.project_folder(project_id) / "project.json", project)
    result = {"changed": False, "before": before, "after": before, "auto_cards": len(before),
              "background": background, "theme": other_theme(render.get_video_settings(project_id)["theme"])}
    if not before:
        return result
    # Count the current picks as just used, so "least used" now points elsewhere.
    sections = resolved_sections(project)
    found = [c for s in sections for c in cards.section_cards(s)]
    add_entry({"kind": "mix", "project": project_id, "name": project["name"], "time": projects.now(),
               "layouts": [[c["type"], cards.used_layout(c)] for c in found if c["layout"] == "auto"],
               "entrances": [[c["type"], cards.used_entrance(c)] for c in found if c["entrance"] == "auto"]})
    after = auto_picks(project_id)
    tries = 0
    while after == before and tries < MIX_TRIES:  # still the same (e.g. a tie): turn the tie-breaker
        project = projects.load_project(project_id)
        project["variety"] = {**(project.get("variety") or {}), "turn": mix_turn(project) + 1}
        projects.write_json(projects.project_folder(project_id) / "project.json", project)
        after = auto_picks(project_id)
        tries += 1
    return {**result, "changed": after != before, "after": after}
