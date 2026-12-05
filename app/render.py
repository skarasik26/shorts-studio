"""Turning a project into a finished vertical video (1080x1920, 30 frames per second).

How a video is made:
1. **Timeline**: the recorded sections in order, each with its start and end in the video, its
   header ("#3" + title, or the section name), and every script word with the time you said it (M4).
2. **Frames**: for each moment, Python draws stacked layers, back to front:
       background → top bar → section header → cards → captions
   Each layer is one function below that draws itself for a given time, so one can be changed
   without touching the others. Every color comes from the theme (app/themes/*.json).
3. **Encoding**: the frames are sent straight to ffmpeg, which turns them into H.264 video and adds
   the full mix from M5 (your cleaned voice with ducked music) as AAC audio.

The video's settings (series label, header style, progress bar, theme) are stored in project.json
under "video". Their defaults come from the project's template.
Brand settings (caption size and position, M7) are the same for every project: see app/brand.py.
A theme may vary its background glows and their motion from video to video; each project gets its
own pick, which "Mix it up" can change (see `video_theme`).

Cards (M8a) come from each section's "visual" and the card files in app/cards/: the engine there says
when each element appears and where it sits; the cards layer below draws it with motion.py's entrance.
Up to two cards stack in a section (M8b). Cards on "Auto" get their layout and entrance from
app/variety.py's history of recent renders, and every render is added to that history.

Saved per project:  projects/<project>/export/<project>.mp4 and render.json (what it was made from)
"""

import json
import math
import random
import re
import subprocess
import tempfile
import threading
import traceback
import zlib
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import soundfile
from PIL import Image, ImageChops, ImageDraw

from app import brand, cards, channel, cleanup, motion, music, projects, timing, variety
from app.drawing import FONT_FILES, FONTS_DIR, faded, fit_text, font, mix, rgba, text_tile, wrap  # noqa: F401 (used by tests too)
from app.cleanup import find_ffmpeg

RENDER_VERSION = 1

# ---------- The frame ----------

W, H, FPS = 1080, 1920, 30

# Safe zone: everything stays inside this box (left, top, right, bottom), away from the right edge
# and the bottom, where TikTok and YouTube Shorts put their buttons, captions and channel name.
SAFE = (70, 100, 950, 1600)
# Where cards go: between the header and the captions, inside the safe zone. This is the area under a
# numbered header with a one-line title; it starts higher under a section name, and higher still in
# sections with no header (Hook, Outro), where the card leads. See `card_area`.
CARD_AREA = (70, 680, 950, 1390)
CARD_TOP_NO_HEADER = 290      # just under the progress bar
CARD_GAP_UNDER_HEADER = 80    # from the header's last baseline to the top of the cards
CARD_MARGIN = 34              # room at the sides of the area for a pop's small overshoot and the motion beats' push-in
CARD_MARGIN_Y = 20            # the same above and below (cards are wider than tall, so they grow less up and down)
CARD_STACK_GAP = 30           # between two stacked cards

THEMES_DIR = Path(__file__).parent / "themes"

PILL_CENTER_Y, PILL_HEIGHT, PILL_TEXT_SIZE, PILL_MAX_WIDTH = 160, 64, 32, 760
BAR_Y, BAR_HEIGHT, BAR_WIDTH, BAR_GAP = 222, 10, 664, 16
HEADER_X = SAFE[0] + 14
NUMBER_SIZE, NUMBER_BASELINE = 220, 470
TITLE_SIZE, TITLE_BASELINE = 116, 600                 # the title under "#3"
NAME_SIZE, NAME_BASELINE, NAME_BAR_Y = 108, 420, 300  # the section name in "named" style
HEADER_RISE = 30                                      # pixels a header slides up as it appears
# Captions: these are the defaults; the channel's brand settings can change size and height (M7).
CAPTION_SIZE, CAPTION_BASELINE = brand.CAPTION_SIZE_DEFAULT, brand.CAPTION_POSITION_DEFAULT
CAPTION_CLEARANCE = 32        # room between the cards and the top of the captions
CAPTION_CENTER_X = (SAFE[0] + SAFE[2]) // 2
CAPTION_MAX_WIDTH = SAFE[2] - SAFE[0] - 40

# Captions: how words are grouped (2-3 at a time).
MAX_GROUP_WORDS = 3
BREAK_AFTER = tuple(".,!?;:…")   # a group ends after a word ending in one of these
GAP_BREAK = 0.35                 # ...or before a pause longer than this (seconds)
CAPTION_HOLD = 0.6               # a group stays this long after its last word, unless the next one starts
TITLE_DELAY = 0.6                # if the title's words aren't said, the title appears this long after "#N"

# Sections with these names get no header (their card leads instead).
NO_HEADER_NAMES = {"hook", "intro", "outro"}
NUMBER_PREFIX = re.compile(r"^#\s*(\d{1,3})\b[\s.:)\-–—]*")   # "#3", "#3 Coding", "#3: Coding"


class RenderError(projects.ProjectError):
    """The video can't be made (nothing recorded, a bad theme, ffmpeg failed, ...)."""


# ---------- The video's settings (stored in project.json under "video") ----------

HEADER_STYLES = ("numbered", "named")
PROGRESS_STYLES = ("numbered", "plain", "none")
MAX_LABEL_LENGTH = 40


def default_video_settings(project: dict) -> dict:
    """Top-5 lists get "#N" headers and a segmented bar; every other template gets section names
    and a plain bar. The series label starts as the project's name."""
    listing = project.get("template") == "top5"
    return {
        "series_label": project["name"][:MAX_LABEL_LENGTH],
        "header_style": "numbered" if listing else "named",
        "progress_style": "numbered" if listing else "plain",
        "theme": "default",
    }


def get_video_settings(project_id: str) -> dict:
    project = projects.load_project(project_id)
    saved = project.get("video")
    saved = saved if isinstance(saved, dict) else {}
    settings = default_video_settings(project)
    if isinstance(saved.get("series_label"), str):
        settings["series_label"] = saved["series_label"]
    if saved.get("header_style") in HEADER_STYLES:
        settings["header_style"] = saved["header_style"]
    if saved.get("progress_style") in PROGRESS_STYLES:
        settings["progress_style"] = saved["progress_style"]
    if isinstance(saved.get("theme"), str) and theme_exists(saved["theme"]):  # a deleted theme falls back to Ember
        settings["theme"] = saved["theme"]
    return settings


def update_video_settings(project_id: str, **changes) -> dict:
    """Change some of the video's settings and keep the rest. Returns all of them."""
    settings = get_video_settings(project_id)
    for key, value in changes.items():
        if key == "series_label":
            value = " ".join(str(value).split())[:MAX_LABEL_LENGTH]  # an empty label hides the pill
        elif key == "header_style" and value not in HEADER_STYLES:
            raise RenderError(f"Unknown header style: {value!r}")
        elif key == "progress_style" and value not in PROGRESS_STYLES:
            raise RenderError(f"Unknown progress bar style: {value!r}")
        elif key == "theme":
            if not theme_exists(value):
                raise RenderError(f"There's no theme called {value!r}.")
            load_theme(value)  # refuses a broken theme file now, not halfway through a render
        elif key not in ("series_label", "header_style", "progress_style"):
            raise RenderError(f"Unknown video setting: {key}")
        settings[key] = value
    project = projects.load_project(project_id)
    project["video"] = {k: settings[k] for k in ("series_label", "header_style", "progress_style", "theme")}
    projects.write_json(projects.project_folder(project_id) / "project.json", project)
    return settings


# ---------- Themes ----------
# A theme is one JSON file: its colors, where its background glows sit, how they drift ("motion"),
# and whether those two may change from video to video ("vary"). Ready-made themes are in
# app/themes/; your own (M7, from the "My brand" palette editor) are in projects/_themes/.

THEME_COLORS = ("background", "glow_1", "glow_2", "glow_3", "text", "muted", "accent",
                "card_surface", "card_border", "success", "outline")
GLOW_COLORS = ("glow_1", "glow_2", "glow_3")

# How the background glows drift: how far they wander (as a share of the frame's width and height)
# and how many seconds one slow loop takes, across and up-down. "drift" is the M6 look.
MOTION_STYLES = {
    "calm": {"x": 0.03, "y": 0.02, "periods": (31.0, 43.0)},
    "drift": {"x": 0.05, "y": 0.03, "periods": (23.0, 31.0)},
    "lively": {"x": 0.08, "y": 0.05, "periods": (13.0, 17.0)},
}

# Places the three glows can sit (x, y, size; x and y from 0 to 1 across and down the frame).
# A theme that varies its glows gets one of these per video (or its own arrangement), with its glow
# colors shuffled around them, so the same palette doesn't give every video the same background.
GLOW_LAYOUTS = {
    "corners": [(0.86, 0.22, 0.22), (0.10, 0.58, 0.22), (0.50, 0.96, 0.26)],
    "diagonal": [(0.12, 0.14, 0.24), (0.88, 0.52, 0.22), (0.20, 0.92, 0.24)],
    "crown": [(0.18, 0.10, 0.22), (0.86, 0.16, 0.20), (0.70, 0.88, 0.26)],
    "low": [(0.50, 0.30, 0.18), (0.08, 0.86, 0.26), (0.92, 0.80, 0.24)],
    "sides": [(0.04, 0.30, 0.24), (0.96, 0.60, 0.24), (0.06, 0.94, 0.22)],
}
# Your own palettes start with the glows where Ember has them.
DEFAULT_GLOWS = [{"color": c, "x": x, "y": y, "size": s, "strength": st}
                 for c, (x, y, s), st in zip(GLOW_COLORS, GLOW_LAYOUTS["corners"], (0.24, 0.22, 0.22))]


def hex_color(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise RenderError(f"Not a color: {value!r} (use #RRGGBB)")
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def parse_theme(data: dict) -> dict:
    """Check a theme and turn its "#RRGGBB" colors into (red, green, blue) numbers."""
    colors = data.get("colors", {})
    missing = [name for name in THEME_COLORS if name not in colors]
    if missing:
        raise RenderError(f"The theme is missing these colors: {', '.join(missing)}")
    parsed = {name: hex_color(colors[name]) for name in THEME_COLORS}
    glows = []
    for glow in data.get("glows", []):
        if glow.get("color") not in parsed:
            raise RenderError(f"A glow uses an unknown theme color: {glow.get('color')!r}")
        glows.append({"color": parsed[glow["color"]], "x": float(glow["x"]), "y": float(glow["y"]),
                      "size": float(glow["size"]), "strength": float(glow["strength"])})
    motion_name = data.get("motion", "drift")
    if motion_name not in MOTION_STYLES:
        raise RenderError(f"Unknown motion {motion_name!r} (use {', '.join(MOTION_STYLES)})")
    vary = data.get("vary") if isinstance(data.get("vary"), dict) else {}
    return {"name": data.get("name", "Theme"), "colors": parsed, "glows": glows,
            "motion": motion_name, "drift": MOTION_STYLES[motion_name],
            "vary": {"glows": vary.get("glows") is True, "motion": vary.get("motion") is True}}


def theme_path(name: str) -> Path:
    """Where a theme's file is: yours ("my-...") in projects/_themes/, the ready-made ones in app/themes/."""
    if not projects.SAFE_ID.match(name or ""):
        raise RenderError(f"Not a valid theme name: {name!r}")
    folder = brand.custom_themes_dir() if brand.is_custom(name) else THEMES_DIR
    return folder / f"{name}.json"


def read_theme_file(name: str) -> dict:
    try:
        return json.loads(theme_path(name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise RenderError(f"Couldn't read the theme {name!r}: {err}")


def load_theme(name: str = "default") -> dict:
    return parse_theme(read_theme_file(name))


def theme_exists(name: str) -> bool:
    try:
        return theme_path(name).exists()
    except RenderError:
        return False


def describe_theme(theme_id: str, data: dict) -> dict:
    """A theme as the Render page shows it (colors stay "#RRGGBB")."""
    parsed = parse_theme(data)  # refuses a broken theme
    return {"id": theme_id, "name": parsed["name"], "description": data.get("description", ""),
            "custom": brand.is_custom(theme_id), "colors": {k: data["colors"][k].upper() for k in THEME_COLORS},
            "motion": parsed["motion"], "vary": parsed["vary"]}


def list_themes() -> list[dict]:
    """Every theme you can pick: the ready-made ones (Ember first), then yours. Broken files are skipped."""
    ready = sorted(THEMES_DIR.glob("*.json"), key=lambda p: (p.stem != "default", p.stem))
    yours = sorted(brand.custom_themes_dir().glob(f"{brand.CUSTOM_PREFIX}*.json"))
    found = []
    for path in ready + yours:
        try:
            found.append(describe_theme(path.stem, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError, projects.ProjectError, KeyError, TypeError, ValueError):
            continue
    return found


def theme_data(name: str, colors: dict, motion_name: str = "drift", vary_glows: bool = True,
               vary_motion: bool = True) -> dict:
    """The file contents of one of your own themes (checked: every color must be there and valid)."""
    data = {
        "name": projects.clean_name(name, "My brand"),
        "description": "Your own palette.",
        "colors": {key: str(colors[key]).upper() for key in THEME_COLORS if key in colors},
        "glows": DEFAULT_GLOWS,
        "motion": motion_name,
        "vary": {"glows": bool(vary_glows), "motion": bool(vary_motion)},
    }
    parse_theme(data)
    return data


def save_custom_theme(name: str, colors: dict, motion_name: str = "drift", vary_glows: bool = True,
                      vary_motion: bool = True, theme_id: str | None = None) -> dict:
    """Save one of your own themes to projects/_themes/. With `theme_id`, it replaces that theme;
    without, it's a new theme named after `name`. Returns the theme as list_themes shows it."""
    data = theme_data(name, colors, motion_name, vary_glows, vary_motion)
    if theme_id is None:
        slug = re.sub(r"[^a-z0-9]+", "-", data["name"].lower()).strip("-")[:40].strip("-") or "brand"
        theme_id, n = f"{brand.CUSTOM_PREFIX}{slug}", 2
        while theme_exists(theme_id):
            theme_id, n = f"{brand.CUSTOM_PREFIX}{slug}-{n}", n + 1
    elif not brand.is_custom(theme_id) or not theme_exists(theme_id):
        raise RenderError("Only your own themes can be changed.")
    projects.write_json(theme_path(theme_id), data)
    return describe_theme(theme_id, data)


def delete_custom_theme(theme_id: str) -> None:
    """Delete one of your own themes. Projects that used it go back to Ember."""
    if not brand.is_custom(theme_id) or not theme_exists(theme_id):
        raise RenderError("Only your own themes can be deleted.")
    theme_path(theme_id).unlink()


# ---------- A theme's variation for one video ----------

def background_turn(project: dict) -> int:
    """Bumped by "Mix it up", to move the background glows of a theme that varies them."""
    turn = (project.get("variety") or {}).get("background", 0)
    return turn if isinstance(turn, int) and turn >= 0 else 0


def varied_theme(theme: dict, seed: int) -> dict:
    """The theme as one particular video uses it. If the theme varies its glows, they get one of the
    arrangements (or the theme's own), with its glow colors shuffled around them; if it varies its
    motion, the glows drift in one of the motion styles. The same seed always gives the same pick."""
    pick = random.Random(seed)
    theme = {**theme, "variation": {"glows": "own", "motion": theme["motion"]}}
    if theme["vary"]["glows"] and theme["glows"]:
        layout = pick.choice(["own", *GLOW_LAYOUTS])
        shift = pick.randrange(len(theme["glows"]))
        own = theme["glows"]
        spots = [(g["x"], g["y"], g["size"]) for g in own] if layout == "own" else GLOW_LAYOUTS[layout]
        theme["glows"] = [{"x": x, "y": y, "size": size, "color": own[(i + shift) % len(own)]["color"],
                           "strength": own[(i + shift) % len(own)]["strength"]}
                          for i, (x, y, size) in enumerate(spots)]
        theme["variation"]["glows"] = layout
    if theme["vary"]["motion"]:
        name = pick.choice(list(MOTION_STYLES))
        theme["drift"], theme["variation"]["motion"] = MOTION_STYLES[name], name
    return theme


def video_seed(project_id: str) -> int:
    return zlib.crc32(f"{project_id}/{background_turn(projects.load_project(project_id))}".encode())


def video_theme(project_id: str, theme: str | dict) -> dict:
    """The theme for this project's video: a theme name (or an unsaved theme's file contents, for the
    palette editor's preview), with this project's variation applied."""
    parsed = load_theme(theme) if isinstance(theme, str) else parse_theme(theme)
    return varied_theme(parsed, video_seed(project_id))


def put(canvas: Image.Image, tile: Image.Image, x: float, y: float, alpha: float = 1.0) -> None:
    """Blend a tile onto the canvas with its top-left corner at (x, y)."""
    if alpha <= 0:
        return
    tile = faded(tile, alpha)
    x, y = round(x), round(y)
    # alpha_composite can't place a tile partly off the canvas, so crop it to the visible part.
    left, top = max(0, -x), max(0, -y)
    right, bottom = min(tile.width, canvas.width - x), min(tile.height, canvas.height - y)
    if right <= left or bottom <= top:
        return
    if (left, top, right, bottom) != (0, 0, tile.width, tile.height):
        tile = tile.crop((left, top, right, bottom))
    canvas.alpha_composite(tile, (x + left, y + top))


# ---------- The timeline ----------

# The 3-second rule: viewers scroll away from a still picture, so something on screen must change at
# least every MAX_STILL seconds. Captions don't count (they always move). See `beat_problems`.
MAX_STILL = 3.0
# The opening frame (2026-12-04, after the first video lost most viewers at 0:01 on an empty dark frame):
# the video's first section is fully drawn from frame 0: the whole hook headline, already in, and the
# other cards' parts (the visual of the problem). Nothing builds in or moves for HOOK_HOLD seconds; only
# parts tied to words said after that still pop in as they're said. Something new must then come in by
# HOOK_CHANGE_BY seconds. See `compose_opening` and `opening_problems`.
HOOK_HOLD = 2.0
HOOK_CHANGE_BY = 3.0
HEADLINE_TEXT = re.compile(r"^(text(-\d+)?|highlight)$")   # a headline card's text parts (not its chips)
# Motion beats fill the gaps between card parts, but a moving picture with nothing new gets dull too:
# a new card part (or header, or section) must still come at least every MAX_MOTION_ONLY seconds.
MAX_MOTION_ONLY = 6.0

def section_header(name: str, style: str, next_number: int) -> dict:
    """What a section shows at the top. {"kind": "none" | "numbered" | "named", "number", "title"}.

    Numbered: a section called "#3 Coding" shows "#3" and "Coding"; one called "Coding" gets the
    next number in order; one called just "#3" shows "#3" with no title.
    Sections called Hook, Intro, or Outro show no header in either style.
    """
    if name.strip().lower() in NO_HEADER_NAMES:
        return {"kind": "none", "number": None, "title": ""}
    if style == "named":
        return {"kind": "named", "number": None, "title": name.strip()}
    match = NUMBER_PREFIX.match(name.strip())
    if match:
        return {"kind": "numbered", "number": int(match.group(1)), "title": name.strip()[match.end():].strip()}
    return {"kind": "numbered", "number": next_number, "title": name.strip()}


def title_time(section: dict) -> float:
    """When the title under "#N" appears: just before you say its first words, if you do."""
    fallback = section["start"] + motion.BEAT + TITLE_DELAY
    wanted = [w for w in (timing.normalize(x) for x in section["header"]["title"].split()) if w][:2]
    said = [timing.normalize(w["word"]) for w in section["words"]]
    if not wanted:
        return fallback
    for i in range(len(said) - len(wanted) + 1):
        if said[i:i + len(wanted)] == wanted:
            return max(section["start"] + motion.BEAT, section["words"][i]["start"] - 0.1)
    return fallback


def caption_groups(sections: list[dict], size: int = CAPTION_SIZE) -> list[dict]:
    """Split the spoken words into captions of 2-3 words: [{"words": [...], "start", "end"}, ...].
    A caption never crosses a section or script line, and breaks after punctuation and at pauses.
    `size` is the brand's caption size: bigger captions fit fewer words on a line."""
    groups = []
    for section in sections:
        current = []
        for word in section["words"]:
            if current:
                last = current[-1]
                wider = font("caption", size).getlength(
                    " ".join(w["word"] for w in current + [word])) > CAPTION_MAX_WIDTH * 0.9
                if (len(current) >= MAX_GROUP_WORDS or last["line"] != word["line"] or wider
                        or last["word"].endswith(BREAK_AFTER) or word["start"] - last["end"] > GAP_BREAK):
                    groups.append({"words": current, "section_end": section["end"]})
                    current = []
            current.append(word)
        if current:
            groups.append({"words": current, "section_end": section["end"]})
    for i, group in enumerate(groups):
        group["start"] = group["words"][0]["start"]
        end = min(group["words"][-1]["end"] + CAPTION_HOLD, group.pop("section_end"))
        if i + 1 < len(groups):
            end = min(end, groups[i + 1]["words"][0]["start"])
        group["end"] = max(end, group["words"][-1]["end"])
    return groups


def timed_cards(section: dict) -> list[dict]:
    """The section's cards, each with its entrance style and when each of its elements appears.
    ("index" is the card's place in the section's list, counting cards that can't be drawn yet.)"""
    found = cards.section_cards(section)
    if not found:
        return []
    if section.get("opening"):
        base = section["start"]
    elif section["header"]["kind"] == "none":
        base = section["start"] + motion.BEAT
    else:
        base = section["title_at"] + cards.FALLBACK_DELAY
    # Without a spoken "#N" title, your first line starts right as the section does, a moment before a
    # card may appear: it still counts as that card's first line (M10).
    times = cards.element_times(found, section["words"], section.get("lines", []), base, section["end"],
                                early_lines_at_base=section["header"]["kind"] != "numbered")
    timed = [{"card": card, "style": cards.used_entrance(card), "times": when, "index": card["index"]}
             for card, when in zip(found, times)]
    if section.get("opening"):
        compose_opening(section, found, timed)
    return timed


def compose_opening(section: dict, found: list[dict], timed: list[dict]) -> None:
    """Make the video's first frame fully drawn. Every card part is on screen from the very first frame
    ("from_start": no entrance), except parts tied to a word you say after HOOK_HOLD seconds, which still
    pop in as you say it. A headline's text is always whole from the start, even words you say later."""
    hold = section["start"] + HOOK_HOLD
    anchored = cards.anchor_times(found, section["words"], section.get("lines", []), section["start"])
    for i, item in enumerate(timed):
        headline = item["card"]["type"] == "headline"
        item["from_start"] = []
        for key, t in item["times"].items():
            said_later = (i, key) in anchored and t >= hold
            if not said_later or (headline and HEADLINE_TEXT.match(key)):
                item["from_start"].append(key)
                item["times"][key] = section["start"]


def section_changes(section: dict) -> list[dict]:
    """What appears on screen in this section and when, besides captions and motion beats:
    [{"t", "what": "section" | "header" | "title" | "card"}]."""
    changes = [{"t": section["start"], "what": "section"}]
    if section["header"]["kind"] != "none":
        changes.append({"t": section["start"] + motion.BEAT, "what": "header"})
    if section["header"]["kind"] == "numbered" and section["header"]["title"]:
        changes.append({"t": section["title_at"], "what": "title"})
    for timed in section.get("cards", []):
        for t in timed["times"].values():
            if section["start"] <= t < section["end"]:
                changes.append({"t": t, "what": "card"})
    return sorted(changes, key=lambda c: c["t"])


def motion_beats(section: dict) -> list[float]:
    """When the section's cards push in or shift (motion.card_pose): in every stretch longer than
    MAX_STILL seconds with nothing new, once the first card part is on screen, spaced at most
    motion.BEAT_EVERY seconds apart. So a section can keep moving without a new card part every 3 s."""
    shown = [c["t"] for c in section_changes(section) if c["what"] == "card"]
    if not shown:
        return []
    times = sorted({c["t"] for c in section_changes(section) if c["t"] >= shown[0]} | {section["end"]})
    beats = []
    for a, b in zip(times, times[1:]):
        if b - a > MAX_STILL:
            n = math.ceil((b - a) / motion.BEAT_EVERY) - 1
            beats += [a + (b - a) * k / (n + 1) for k in range(1, n + 1)]
    if section.get("opening"):  # the opening frame holds still: no push-in before HOOK_HOLD
        beats = sorted({max(b, section["start"] + HOOK_HOLD) for b in beats})
    return beats


def make_timeline(sections: list[dict], settings: dict, missing: list[dict] | None = None,
                  brand_settings: dict | None = None) -> dict:
    """Add headers, title times, and caption groups to a list of sections.

    `sections` is [{"id", "name", "start", "end", "words": [{"word", "start", "end", "line"}]}],
    with every time in seconds from the start of the video. A section may also have "lines" (its
    script) and "visual" (its cards); without them it has no cards.
    `brand_settings` is the channel's caption size and position (app/brand.py); the defaults if left out.
    """
    brand_settings = {**brand.DEFAULTS, **(brand_settings or {})}
    sections = [dict(s) for s in sections]
    numbered = 0
    for n, section in enumerate(sections):
        section["header"] = section_header(section["name"], settings["header_style"], numbered + 1)
        # The video's first frame is drawn whole from the start (compose_opening) when the video opens on
        # a hook: a first section with no header (Hook, Intro), where the cards lead.
        section["opening"] = n == 0 and section["header"]["kind"] == "none"
        if section["header"]["kind"] == "numbered":
            numbered += 1
        if section["opening"]:
            section["title_at"] = section["start"]
        else:
            section["title_at"] = (title_time(section) if section["header"]["kind"] == "numbered"
                                   else section["start"] + motion.BEAT)
        section["cards"] = timed_cards(section)
        section["beats"] = motion_beats(section)
    return {
        "duration": sections[-1]["end"] if sections else 0.0,
        "sections": sections,
        "captions": caption_groups(sections, brand_settings["caption_size"]),
        "settings": settings,
        "brand": brand_settings,
        "missing": missing or [],
    }


def build_timeline(project_id: str) -> dict:
    """The project's timeline from its recordings. Cleans and times any section that needs it first
    (timing a section takes a few seconds). Sections that aren't recorded yet are left out."""
    project = projects.load_project(project_id)
    by_id = {s["id"]: s for s in variety.resolved_sections(project)}  # with Auto's picks
    recorded, missing = music.voice_sections(project_id)
    sections, offset = [], 0.0
    for item in recorded:
        section = by_id[item["id"]]
        length = cleanup.ensure_cleaned(project_id, item["id"])["cleaned_ms"] / 1000
        words = []
        if any(line.strip() for line in section["lines"]):
            for w in timing.ensure_timed(project_id, item["id"])["words"]:
                words.append({"word": w["word"], "line": w["line"],
                              "start": offset + w["start"], "end": offset + w["end"]})
        sections.append({"id": section["id"], "name": section["name"], "lines": section["lines"],
                         "visual": section.get("visual"), "start": offset, "end": offset + length, "words": words})
        offset += length
    return make_timeline(sections, get_video_settings(project_id), missing, brand.get_brand())


# Before a section is recorded (or timed), the section preview guesses when each word is said:
# at the teleprompter's speed, with a short pause between lines.
ESTIMATE_PAD, ESTIMATE_LINE_PAUSE, ESTIMATE_MIN = 0.5, 0.3, 2.5


def estimated_words(lines: list[str], start: float, wpm: int) -> tuple[list[dict], float]:
    """Made-up word times for a script that isn't timed yet. Returns (words, length)."""
    step, t, words = 60 / wpm, start + ESTIMATE_PAD, []
    for i, line in enumerate(l for l in lines if l.strip()):
        for word in line.split():
            words.append({"word": word, "line": i, "start": round(t, 3), "end": round(t + step * 0.85, 3)})
            t += step
        t += ESTIMATE_LINE_PAUSE
    return words, max(ESTIMATE_MIN, t + ESTIMATE_PAD - start)


def preview_timeline(project_id: str) -> dict:
    """A timeline of every section, for previewing one while you build its cards. Sections already
    recorded and timed use your voice's timing; the rest use estimated timing (marked "estimated").
    Nothing is cleaned or timed here, so it's quick."""
    project = projects.load_project(project_id)
    wpm = projects.get_settings()["teleprompter_wpm"]
    sections, offset = [], 0.0
    for section in variety.resolved_sections(project):  # with Auto's picks
        timed = timing.timing_info(project_id, section["id"])
        cleaned = cleanup.cleaned_info(project_id, section["id"])
        lines = [l for l in section["lines"] if l.strip()]
        if timed and cleaned:
            length = cleaned["cleaned_ms"] / 1000
            words = [{"word": w["word"], "line": w["line"], "start": offset + w["start"], "end": offset + w["end"]}
                     for w in timed["words"]]
        else:
            words, length = estimated_words(lines, offset, wpm)
        sections.append({"id": section["id"], "name": section["name"], "lines": lines,
                         "visual": section.get("visual"), "start": offset, "end": offset + length,
                         "words": words, "estimated": not (timed and cleaned)})
        offset += length
    return make_timeline(sections, get_video_settings(project_id), brand_settings=brand.get_brand())


def find_timeline_section(timeline: dict, section_id: str) -> dict:
    for section in timeline["sections"]:
        if section["id"] == section_id:
            return section
    raise RenderError("No such section in this project.")


def section_preview_info(project_id: str, section_id: str) -> dict:
    """How long the section is in its preview, and whether that's measured or estimated."""
    section = find_timeline_section(preview_timeline(project_id), section_id)
    # One entry per card in the section's list (None for a card with nothing to draw yet).
    count = max([c["index"] + 1 for c in section["cards"]], default=0)
    times = [None] * count
    for c in section["cards"]:
        times[c["index"]] = {"times": {k: round(v - section["start"], 3) for k, v in c["times"].items()}}
    return {"length": round(section["end"] - section["start"], 3), "estimated": section["estimated"], "cards": times}


def section_preview_frame(project_id: str, section_id: str, t: float) -> Image.Image:
    """The frame `t` seconds into one section, as it will look in the video."""
    timeline = preview_timeline(project_id)
    section = find_timeline_section(timeline, section_id)
    scene = Scene(timeline, video_theme(project_id, timeline["settings"]["theme"]))
    return scene.frame(section["start"] + motion.clamp(t, 0, max(0.0, section["end"] - section["start"] - 1 / FPS)))


# YouTube only treats a vertical video as a Short if it's 3 minutes or less; TikTok and Shorts both
# favor short videos anyway. The Render page warns past the limit and gives a heads-up close to it.
MAX_SHORT_LENGTH = 180.0
CLOSE_TO_LIMIT = 165.0


def length_check(duration: float) -> dict:
    """{"level": "ok" | "short" | "close" | "too_long", "text": what the Render page says (empty when ok)}.
    "short" (M10): under the channel's min_render_seconds (61 s in channel.json), because TikTok
    Creator Rewards only pays for videos over 1 minute. Like the others, it never blocks a render."""
    shown = f"{int(duration // 60)}:{int(duration % 60):02d}"
    if duration < channel.min_render_seconds():
        return {"level": "short", "text": f"⚠ This video is {shown} long. Under 1:00, so it won't qualify "
                "for Creator Rewards: add a line or two."}
    if duration > MAX_SHORT_LENGTH:
        return {"level": "too_long", "text": f"⚠ This video is {shown} long. YouTube Shorts and TikTok "
                "short videos need to be 3:00 or less: trim the script or drop a section."}
    if duration > CLOSE_TO_LIMIT:
        return {"level": "close", "text": f"This video is {shown} long, close to the 3:00 limit for "
                "YouTube Shorts and TikTok short videos."}
    return {"level": "ok", "text": ""}


# ---------- The 3-second rule ----------
# (MAX_STILL and HOOK_CHANGE_BY are set at the top of the timeline code.) A "change" is a section
# starting, a header or title appearing, a card part coming in, or a motion beat.


def visual_changes(timeline: dict) -> list[dict]:
    """Every moment something visibly changes on screen (besides captions), in time order:
    [{"t": seconds, "section": name, "what": "section" | "header" | "title" | "card" | "motion"}].
    "motion" is a motion beat: the cards pushing in or shifting (see motion_beats)."""
    changes = []
    for section in timeline["sections"]:
        changes += [{**c, "section": section["name"]} for c in section_changes(section)]
        changes += [{"t": t, "section": section["name"], "what": "motion"} for t in section.get("beats", [])]
    return sorted(changes, key=lambda c: c["t"])


def card_part_count(timeline: dict) -> int:
    """How many card parts come in over the whole video (motion beats aside)."""
    return sum(1 for c in visual_changes(timeline) if c["what"] == "card")


def still_stretches(timeline: dict, limit: float = MAX_STILL, motion_counts: bool = True) -> list[dict]:
    """The stretches longer than `limit` seconds where nothing new appears (captions aside):
    [{"start", "end", "seconds", "section"}], with the section the stretch starts in.
    With motion_counts=False, motion beats don't count as something new."""
    changes = [c for c in visual_changes(timeline) if motion_counts or c["what"] != "motion"]
    stills = []
    ends = [c["t"] for c in changes[1:]] + [timeline["duration"]]
    for change, end in zip(changes, ends):
        if end - change["t"] > limit + 1e-6:
            stills.append({"start": round(change["t"], 2), "end": round(end, 2),
                           "seconds": round(end - change["t"], 2), "section": change["section"]})
    return stills


def hook_changes_in_time(timeline: dict, by: float = HOOK_CHANGE_BY) -> bool:
    """Whether something new comes in (a card part, a push-in, the next section) by `by` seconds into the
    video, after the opening frame has held still for HOOK_HOLD seconds."""
    if not timeline["sections"]:
        return True
    start = timeline["sections"][0]["start"]
    later = [c["t"] for c in visual_changes(timeline) if c["t"] > start + 1e-6]
    if not later:
        return timeline["duration"] <= start + by
    return min(later) <= start + by


def opening_problems(timeline: dict) -> list[str]:
    """The opening-frame rule, in plain words: the video's very first frame must already show the hook's
    whole headline and at least one other card (a visual of the problem). Empty when it does."""
    if not timeline["sections"]:
        return []
    first = timeline["sections"][0]
    if not first.get("opening"):
        return [f"The video opens on {first['name']!r}, not a hook: start it with a section called Hook, so its "
                "first frame shows the hook headline and the problem."]
    shown = [c for c in first.get("cards", []) if c.get("from_start")]
    problems = []
    if not any(c["card"]["type"] == "headline" for c in shown):
        problems.append("The hook's first frame has no headline: give the Hook a headline card, "
                        "so the hook phrase is on screen from frame 0.")
    if not any(c["card"]["type"] != "headline" for c in shown):
        problems.append("The hook's first frame is only text: add a second card to the Hook that shows "
                        "the problem (e.g. a chat with the bad prompt and its bad answer) or a surprising claim.")
    return problems


def beat_problems(timeline: dict) -> list[str]:
    """The 3-second rule, in plain words: an empty list when the video keeps moving."""
    problems = opening_problems(timeline)
    if not hook_changes_in_time(timeline):
        problems.append(f"The hook doesn't change within its first {HOOK_CHANGE_BY:g} seconds: after its "
                        f"{HOOK_HOLD:g}-second opening hold, add a card part said by then (e.g. a chip).")
    for still in still_stretches(timeline):
        problems.append(f"Nothing new appears for {still['seconds']:.1f} s in {still['section']!r} "
                        f"({still['start']:.1f}-{still['end']:.1f} s into the video): add a card part on a line "
                        f"or word said there (at most {MAX_STILL:g} s apart).")
    for still in still_stretches(timeline, MAX_MOTION_ONLY, motion_counts=False):
        problems.append(f"No new card part for {still['seconds']:.1f} s in {still['section']!r} "
                        f"({still['start']:.1f}-{still['end']:.1f} s; only the cards' slow push-ins move): add a card "
                        f"part there (at most {MAX_MOTION_ONLY:g} s apart), or a second card.")
    return problems


def timeline_summary(timeline: dict) -> dict:
    """The parts of the timeline the Render page shows (no word lists)."""
    return {
        "duration": round(timeline["duration"], 3),
        "sections": [{"id": s["id"], "name": s["name"], "start": round(s["start"], 3),
                      "end": round(s["end"], 3), "header": s["header"]} for s in timeline["sections"]],
        "missing": timeline["missing"],
        "settings": timeline["settings"],
        "length": length_check(timeline["duration"]),
        "beats": beat_problems(timeline),
    }


# ---------- The layers ----------
# Each layer is a function (scene, canvas, t) that draws onto the canvas for time t (in seconds).

def section_at(timeline: dict, t: float) -> dict | None:
    for section in timeline["sections"]:
        if section["start"] <= t < section["end"]:
            return section
    sections = timeline["sections"]
    return sections[-1] if sections and t >= sections[-1]["end"] else None


_noise = None


def grain() -> Image.Image:
    """A fixed, very faint speckle (0-2 levels) that stops the dark gradients from showing bands."""
    global _noise
    if _noise is None:
        values = np.random.default_rng(7).integers(0, 3, size=(H, W), dtype=np.uint8)
        gray = Image.fromarray(values, "L")
        _noise = Image.merge("RGB", (gray, gray, gray))
    return _noise


BG_SCALE = 8  # the glows are smooth, so they're worked out at 1/8 size and enlarged


def draw_background(scene, canvas: Image.Image, t: float) -> None:
    """The theme's background color with soft glows of the theme's glow colors drifting slowly."""
    w, h = W // BG_SCALE, H // BG_SCALE
    xs = (np.arange(w) + 0.5) / w                     # 0..1 across
    ys = (np.arange(h) + 0.5) / w                     # measured in widths, so glows stay round
    image = np.empty((h, w, 3), np.float32)
    image[:] = scene.colors["background"]
    drift = scene.theme.get("drift", MOTION_STYLES["drift"])  # the theme's motion style
    across, down = drift["periods"]
    for i, glow in enumerate(scene.theme["glows"]):
        # Each glow wanders a little in a slow loop (two different periods, so they never sync up).
        cx = glow["x"] + drift["x"] * math.sin(2 * math.pi * t / across + i * 2.1)
        cy = (glow["y"] + drift["y"] * math.sin(2 * math.pi * t / down + i * 1.3)) * H / W
        d2 = (xs[None, :] - cx) ** 2 + (ys[:, None] - cy) ** 2
        weight = glow["strength"] * np.exp(-d2 / (2 * glow["size"] ** 2))
        image += (np.array(glow["color"], np.float32) - image) * weight[..., None]
    small = Image.fromarray(np.clip(np.round(image), 0, 255).astype(np.uint8), "RGB")
    big = small.resize((W, H), Image.Resampling.BICUBIC)
    big = ImageChops.add(big, grain(), scale=1.0, offset=-1)
    canvas.paste(big.convert("RGBA"))


def draw_top_bar(scene, canvas: Image.Image, t: float) -> None:
    """The series label in a pill, and the progress bar under it."""
    colors, settings = scene.colors, scene.timeline["settings"]
    label = settings["series_label"].strip().upper()
    if label:
        f_size = PILL_TEXT_SIZE
        while font("label", f_size).getlength(label) > PILL_MAX_WIDTH - 68 and f_size > 16:
            f_size -= 1
        text, (dx, dy) = text_tile(label, "label", f_size, rgba(colors["text"]))
        width = round(font("label", f_size).getlength(label)) + 68
        pill = Image.new("RGBA", (width, PILL_HEIGHT), (0, 0, 0, 0))
        ImageDraw.Draw(pill).rounded_rectangle((0, 0, width - 1, PILL_HEIGHT - 1), radius=PILL_HEIGHT // 2,
                                               fill=rgba(colors["card_surface"], 0.9),
                                               outline=rgba(colors["card_border"]), width=2)
        cap = font("label", f_size).getbbox("H", anchor="ls")[1]  # cap height (negative: above the baseline)
        baseline = PILL_HEIGHT / 2 - cap / 2
        pill.alpha_composite(text, (max(0, 34 + dx), max(0, round(baseline + dy))))
        put(canvas, pill, W / 2 - width / 2, PILL_CENTER_Y - PILL_HEIGHT / 2)

    style = settings["progress_style"]
    left = W / 2 - BAR_WIDTH / 2
    if style == "plain":
        fill = motion.clamp(t / scene.timeline["duration"]) if scene.timeline["duration"] else 0
        draw_bar(canvas, scene, left, BAR_WIDTH, fill, 1.0)
    elif style == "numbered" and scene.segments:
        count = len(scene.segments)
        width = (BAR_WIDTH - BAR_GAP * (count - 1)) / count
        shown = motion.appear(t, scene.segments[0]["start"])  # the bar arrives with the first numbered section
        for i, section in enumerate(scene.segments):
            draw_bar(canvas, scene, left + i * (width + BAR_GAP), width, motion.appear(t, section["start"], 0.4), shown)


def draw_bar(canvas: Image.Image, scene, x: float, width: float, fill: float, alpha: float) -> None:
    if alpha <= 0:
        return
    tile = Image.new("RGBA", (round(width), BAR_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    draw.rounded_rectangle((0, 0, tile.width - 1, BAR_HEIGHT - 1), radius=BAR_HEIGHT // 2,
                           fill=rgba(scene.colors["muted"], 0.35))
    if fill > 0:
        filled = max(BAR_HEIGHT, round(tile.width * fill))
        draw.rounded_rectangle((0, 0, filled - 1, BAR_HEIGHT - 1), radius=BAR_HEIGHT // 2,
                               fill=rgba(scene.colors["accent"]))
    put(canvas, tile, x, BAR_Y, alpha)


def draw_header(scene, canvas: Image.Image, t: float) -> None:
    """The section header: "#N" + title (numbered style), or the section name (named style).
    It slides up and fades in just after the section starts, and fades away as the section ends."""
    section = section_at(scene.timeline, t)
    if section is None or section["header"]["kind"] == "none":
        return
    header, colors = section["header"], scene.colors
    leaving = motion.disappear(t, section["end"])
    max_width = SAFE[2] - HEADER_X

    opening = section.get("opening")  # the first frame is drawn whole: no slide-in
    if header["kind"] == "numbered":
        p = 1.0 if opening else motion.appear(t, section["start"] + motion.BEAT)
        tile, (dx, dy) = text_tile(f"#{header['number']}", "number", NUMBER_SIZE, rgba(colors["accent"]))
        put(canvas, tile, HEADER_X + dx, NUMBER_BASELINE + dy + HEADER_RISE * (1 - p), p * leaving)
        title_p, baseline, (lines, size) = (1.0 if opening else motion.appear(t, section["title_at"]), TITLE_BASELINE,
                                            scene.fitted(header["title"], TITLE_SIZE, max_width))
    else:
        title_p = 1.0 if opening else motion.appear(t, section["start"] + motion.BEAT)
        bar = Image.new("RGBA", (80, 12), (0, 0, 0, 0))
        ImageDraw.Draw(bar).rounded_rectangle((0, 0, 79, 11), radius=6, fill=rgba(colors["accent"]))
        put(canvas, bar, HEADER_X + 4, NAME_BAR_Y + HEADER_RISE * (1 - title_p), title_p * leaving)
        baseline, (lines, size) = NAME_BASELINE, scene.fitted(header["title"], NAME_SIZE, max_width)

    for i, line in enumerate(lines):
        tile, (dx, dy) = text_tile(line, "title", size, rgba(colors["text"]))
        y = baseline + i * round(size * 1.12) + dy + HEADER_RISE * (1 - title_p)
        put(canvas, tile, HEADER_X + dx, y, title_p * leaving)


def card_area(scene, section: dict) -> tuple[int, int, int, int]:
    """Where this section's cards may draw: under its header (whatever height that header is) and
    above the captions (wherever the brand settings put them). With no header, the area starts just
    under the progress bar."""
    header, max_width = section["header"], SAFE[2] - HEADER_X
    left, _, right, _ = CARD_AREA
    bottom = scene.card_bottom
    if header["kind"] == "none":
        return left, CARD_TOP_NO_HEADER, right, bottom
    if header["kind"] == "numbered":
        if not header["title"]:
            return left, NUMBER_BASELINE + CARD_GAP_UNDER_HEADER - 30, right, bottom
        lines, size = scene.fitted(header["title"], TITLE_SIZE, max_width)
        last = TITLE_BASELINE + (len(lines) - 1) * round(size * 1.12)
    else:
        lines, size = scene.fitted(header["title"], NAME_SIZE, max_width)
        last = NAME_BASELINE + (len(lines) - 1) * round(size * 1.12)
    return left, min(bottom - 200, last + CARD_GAP_UNDER_HEADER), right, bottom


def revealed(image: Image.Image, share: float, soft: bool) -> Image.Image:
    """Only the left `share` of the image: a hard edge (type-on) or a feathered one (wipe)."""
    if not soft:
        return image.crop((0, 0, max(1, round(image.width * share)), image.height))
    edge = motion.WIPE_EDGE * image.width
    x = np.arange(image.width, dtype=np.float32)
    ramp = np.clip((share * image.width - x) / max(1.0, edge), 0, 1)
    mask = Image.fromarray(np.round(ramp * 255).astype(np.uint8)[None, :].repeat(image.height, 0), "L")
    image = image.copy()
    image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    return image


# ---------- Cards: where they sit, moment by moment ----------
# What's on screen decides the layout (review of 2026-12-05):
# - A card's box (a list panel, a code window) hugs the parts shown so far and grows as parts come in,
#   so a box never shows up empty.
# - Whatever is showing is centered in the card area: up and down, and side to side for cards whose
#   parts have no fixed side (a chat keeps "me" on the right; a headline keeps its lines still).
# - A card on screen by itself is drawn at its "alone" size: as big as fits the whole area. When the
#   second card comes in, the first shrinks into its place in the stack (a short cross-fade).
# Every change glides over LAYOUT_MOVE seconds instead of jumping.

LAYOUT_MOVE = 0.45            # seconds the cards take to glide to a new layout
KEEP_SIDES = {"chat", "headline"}   # card types whose parts aren't re-centered side to side


@dataclass
class CardBox:
    """A card's background box (frame piece) with parts drawn inside it, so it can be drawn shorter:
    rows between the lowest part shown and the lowest part of all are cut out of its middle."""
    inside: list[int]    # the pieces inside it (indexes into the version's pieces)
    pad: float           # the box's padding under its lowest part
    full_cut: float      # where that padding starts (from the box's top)
    min_cut: float       # the box can't be cut above this row: something is drawn on it there


@dataclass
class CardVersion:
    """A card drawn at one size: its pieces, and its boxes that can grow."""
    pieces: list
    boxes: dict          # piece index -> CardBox
    center_x: float      # the middle of all its pieces, side to side


def card_boxes(pieces: list) -> dict:
    """{frame piece index: CardBox} for the background boxes that have other parts inside them.
    (A frame with nothing inside, like the arrow over a list or a whole "before" picture, is left alone.)"""
    boxes = {}
    for i, f in enumerate(pieces):
        if not f.frame:
            continue
        right, bottom = f.x + f.image.width, f.y + f.image.height
        inside = [j for j, p in enumerate(pieces) if j != i and not p.frame and p.x >= f.x - 1 and p.y >= f.y - 1
                  and p.x + p.image.width <= right + 1 and p.y + p.image.height <= bottom + 1]
        if not inside:
            continue
        full_cut = max(0, min(f.image.height, round(max(pieces[j].y + pieces[j].image.height for j in inside) - f.y)))
        rows = np.asarray(f.image)
        if full_cut < 1:
            continue
        plain = rows[full_cut - 1]
        drawn = [y for y in range(full_cut) if not np.array_equal(rows[y], plain)]
        boxes[i] = CardBox(inside, f.image.height - full_cut, full_cut, (drawn[-1] + 1) if drawn else 0)
    return boxes


def card_version(pieces: list) -> CardVersion:
    left, _, right, _ = cards.pieces_box(pieces)
    return CardVersion(pieces, card_boxes(pieces), (left + right) / 2)


def box_height(box: CardBox, pieces: list, frame, shown: set) -> float:
    """How tall a box is drawn when the parts `shown` are on screen (0: none of its parts are, so it isn't drawn)."""
    bottoms = [pieces[j].y + pieces[j].image.height - frame.y for j in box.inside if pieces[j].key in shown]
    if not bottoms:
        return 0.0
    return min(box.full_cut, max(box.min_cut, max(bottoms))) + box.pad


def cut_box(image: Image.Image, box: CardBox, height: float) -> Image.Image:
    """The box drawn `height` pixels tall: its top, then its bottom padding, with the middle cut out."""
    height = round(height)
    if height >= image.height:
        return image
    top = max(1, min(round(box.full_cut), height - round(box.pad)))
    out = Image.new("RGBA", (image.width, top + image.height - round(box.full_cut)), (0, 0, 0, 0))
    out.paste(image.crop((0, 0, image.width, top)), (0, 0))
    out.paste(image.crop((0, round(box.full_cut), image.width, image.height)), (0, top))
    return out


def shown_box(version: CardVersion, shown: set, heights: dict) -> tuple | None:
    """The box around the parts `shown`, with each box at its height in `heights` (None if nothing shows)."""
    edges = []
    for i, p in enumerate(version.pieces):
        if p.key not in shown:
            continue
        h = heights.get(i, p.image.height) if i in version.boxes else p.image.height
        if h <= 0:
            continue
        edges.append((p.x, p.y, p.x + p.image.width, p.y + h))
    if not edges:
        return None
    return (min(e[0] for e in edges), min(e[1] for e in edges), max(e[2] for e in edges), max(e[3] for e in edges))


def layout_targets(section_cards: list[dict], room: float, width: float, shown: list[set]) -> list[dict | None]:
    """Where each card should be when the parts `shown` (one set per card) are on screen:
    [{"mode": "alone" | "shared", "offset": {mode: (x, y)}, "heights": {mode: {box: height}}}, or None]."""
    visible = [i for i, s in enumerate(shown) if s]
    mode = "alone" if len(visible) == 1 else "shared"
    targets, boxes = [None] * len(section_cards), {}
    for i in visible:
        item = section_cards[i]
        heights = {m: {b: box_height(box, item[m].pieces, item[m].pieces[b], shown[i])
                       for b, box in item[m].boxes.items()} for m in ("alone", "shared")}
        box = shown_box(item[mode], shown[i], heights[mode])
        if box is None:
            continue
        boxes[i] = box
        targets[i] = {"mode": mode, "heights": heights}
    placed = [i for i in visible if i in boxes]
    total = sum(boxes[i][3] - boxes[i][1] for i in placed) + CARD_STACK_GAP * max(0, len(placed) - 1)
    y = CARD_MARGIN_Y + max(0.0, (room - total) / 2)
    for i in placed:
        item, (left, top, right, bottom) = section_cards[i], boxes[i]
        dx = 0.0 if item["keep_sides"] else (width - (right - left)) / 2 - left
        here = (CARD_MARGIN + dx, y - top)
        other = "shared" if mode == "alone" else "alone"
        # The other size of the card sits where this one does (lined up at the top middle), for the cross-fade.
        there = (here[0] + item[mode].center_x - item[other].center_x, here[1])
        targets[i]["offset"] = {mode: here, other: there}
        y += bottom - top + CARD_STACK_GAP
    return targets


def card_state(layout: dict, i: int, t: float) -> dict | None:
    """Card i's layout at time t, gliding from each layout to the next: {"alone": weight of the alone
    size (0-1), "offset": {mode: (x, y)}, "heights": {mode: {box: height}}}, or None before it shows."""
    state = None
    for start, targets in layout["events"]:
        if start > t:
            break
        target = targets[i]
        if target is None:
            continue
        weight = 1.0 if target["mode"] == "alone" else 0.0
        if state is None:  # it just came on screen: it starts where it belongs
            state = {"alone": weight, "offset": dict(target["offset"]),
                     "heights": {m: dict(h) for m, h in target["heights"].items()}}
            continue
        p = motion.ease_out(motion.progress(t, start, LAYOUT_MOVE))
        state["alone"] += (weight - state["alone"]) * p
        for m, (x, y) in target["offset"].items():
            ox, oy = state["offset"][m]
            state["offset"][m] = (ox + (x - ox) * p, oy + (y - oy) * p)
        for m, heights in target["heights"].items():
            now = state["heights"][m]
            for b, h in heights.items():
                old = now.get(b, 0.0)
                now[b] = h if old <= 0 or h <= 0 else old + (h - old) * p   # a box that just appeared: no growing from 0
    return state


def draw_version(layer: Image.Image, timed: dict, version: CardVersion, t: float, offset: tuple, heights: dict,
                 weight: float) -> None:
    """Draw one size of a card onto the layer, each element in its entrance style."""
    already_in = timed.get("from_start", ())   # the opening frame: these parts are there from frame 0
    for i, p in enumerate(version.pieces):
        style = motion.frame_style(timed["style"]) if p.frame else timed["style"]
        look = (motion.entrance_look(style, t, timed["times"][p.key]) if p.key not in already_in
                else motion.entrance_look(style, 1.0, 0.0))   # long finished: fully in
        if look["alpha"] <= 0:
            continue
        image, x, y = p.image, offset[0] + p.x, offset[1] + p.y + look["rise"]
        if i in version.boxes:
            if heights.get(i, 0) <= 0:   # none of its parts are showing yet: no empty box
                continue
            image = cut_box(image, version.boxes[i], heights[i])
        if p.animate is not None and p.key not in already_in:  # a number counting up, a bar filling, ...
            image = p.image_at(motion.fill(t, timed["times"][p.key]))
        if look["reveal"] < 1:
            image = revealed(image, look["reveal"], look["soft"])
        if look["scale"] != 1:
            w, h = max(1, round(image.width * look["scale"])), max(1, round(image.height * look["scale"]))
            x, y = x + (image.width - w) / 2, y + (image.height - h) / 2
            image = image.resize((w, h), Image.Resampling.BICUBIC)
        put(layer, image, x, y, look["alpha"] * weight)


def draw_cards(scene, canvas: Image.Image, t: float) -> None:
    """The section's illustration cards. Each element enters at its own time (from your voice) in the
    card's entrance style; the layout follows what's on screen (see above); and everything dims away
    with the header as the section ends. Cards are drawn onto a layer the size of the card area, so
    nothing can spill outside it."""
    section = section_at(scene.timeline, t)
    if section is None or not section.get("cards"):
        return
    leaving = motion.disappear(t, section["end"], motion.CARD_EXIT)
    if leaving <= 0:
        return
    layout = scene.card_layout(section)
    area, layer = layout["area"], None
    for i, item in enumerate(layout["cards"]):
        state = card_state(layout, i, t)
        if state is None:
            continue
        if layer is None:
            layer = Image.new("RGBA", (area[2] - area[0], area[3] - area[1]), (0, 0, 0, 0))
        same = item["alone"] is item["shared"]
        weights = {"shared": 1.0} if same else {"alone": state["alone"], "shared": 1 - state["alone"]}
        for mode, weight in weights.items():
            if weight < 0.005:
                continue
            version, offset = item[mode], state["offset"][mode]
            # The size it's drawn at while cross-fading: the alone size shrinks toward the shared size.
            ratio = item["ratio"]   # shared size / alone size
            zoom = 1.0 if same else (1 + (ratio - 1) * (1 - state["alone"]) if mode == "alone"
                                     else 1 / ratio + (1 - 1 / ratio) * (1 - state["alone"]))
            if abs(zoom - 1) < 1e-3:
                draw_version(layer, item["timed"], version, t, offset, state["heights"][mode], weight)
                continue
            own = Image.new("RGBA", layer.size, (0, 0, 0, 0))
            draw_version(own, item["timed"], version, t, offset, state["heights"][mode], weight)
            fx, fy = offset[0] + version.center_x, offset[1]   # it grows or shrinks around its top middle
            w, h = max(1, round(own.width * zoom)), max(1, round(own.height * zoom))
            put(layer, own.resize((w, h), Image.Resampling.BICUBIC), fx - fx * zoom, fy - fy * zoom)
    if layer is not None:
        # Motion beats: the whole group pushes in (grows around its middle) or shifts up a little.
        scale, up = motion.card_pose(t, section.get("beats", []))
        if scale != 1 or up:
            # Move it on a layer the size of the area, so the move can't carry anything outside it.
            w, h = round(layer.width * scale), round(layer.height * scale)
            moved = Image.new("RGBA", layer.size, (0, 0, 0, 0))
            put(moved, layer.resize((w, h), Image.Resampling.BICUBIC) if scale != 1 else layer,
                (layer.width - w) / 2, (layer.height - h) / 2 - up)
            layer = moved
        put(canvas, layer, area[0], area[1], leaving)


def draw_captions(scene, canvas: Image.Image, t: float) -> None:
    """2-3 words at a time in the lower third. The word being said is in the accent color with a small pop."""
    group = scene.caption_at(t)
    if group is None:
        return
    colors, words = scene.colors, group["words"]
    current = max([i for i, w in enumerate(words) if w["start"] <= t] or [0])
    text = " ".join(w["word"] for w in words)
    size = scene.caption_size
    while font("caption", size).getlength(text) > CAPTION_MAX_WIDTH / (1 + motion.POP_SIZE) and size > 30:
        size -= 2
    f = font("caption", size)
    stroke = max(2, round(size * 0.09))
    space = f.getlength(" ")
    widths = [f.getlength(w["word"]) for w in words]
    x = CAPTION_CENTER_X - (sum(widths) + space * (len(words) - 1)) / 2
    alpha = motion.appear(t, group["start"] - 0.05, 0.08)
    for i, (word, width) in enumerate(zip(words, widths)):
        scale = motion.pop(t, word["start"]) if i == current else 1.0
        word_size = round(size * scale)
        color = colors["accent"] if i == current else colors["text"]
        tile, (dx, dy) = text_tile(word["word"], "caption", word_size, rgba(color),
                                   stroke=round(stroke * scale), stroke_fill=rgba(colors["outline"]))
        # Popped words grow around their own center, so the other words don't shift.
        left = x + width / 2 - f.getlength(word["word"]) * scale / 2
        put(canvas, tile, left + dx, scene.caption_baseline + dy, alpha)
        x += width + space


LAYERS = [
    ("background", draw_background),
    ("top_bar", draw_top_bar),
    ("header", draw_header),
    ("cards", draw_cards),
    ("captions", draw_captions),
]


class Scene:
    """Everything needed to draw any frame of one video: its timeline and theme."""

    def __init__(self, timeline: dict, theme: dict):
        self.timeline = timeline
        self.theme = theme
        self.colors = theme["colors"]
        self.segments = [s for s in timeline["sections"] if s["header"]["kind"] == "numbered"]
        look = {**brand.DEFAULTS, **(timeline.get("brand") or {})}  # the channel's caption size and position
        self.caption_size, self.caption_baseline = look["caption_size"], look["caption_position"]
        # Cards stop this far above the captions' baseline (at the default size and position: y 1390).
        self.card_bottom = self.caption_baseline - self.caption_size - CAPTION_CLEARANCE
        self._fitted = {}
        self._layouts = {}
        for section in timeline["sections"]:
            self.fit_auto_layouts(section)

    def card_rooms(self, section: dict):
        """How much room each of the section's cards gets: (area, width, room, [(timed card, pieces,
        height, the most height it was allowed)]), where `room` is the area's usable height. Two cards that
        don't both fit at full size share the room in proportion to their full heights, unless that leaves
        one too short for readable text: then it gets the height it needs and the other the rest.
        app/autoproduce.py checks that cards fit with this too."""
        area = card_area(self, section)
        width = area[2] - area[0] - 2 * CARD_MARGIN
        room = area[3] - area[1] - 2 * CARD_MARGIN_Y
        drawn = [(timed, *cards.prepare(timed["card"], width, room, self.colors), room) for timed in section["cards"]]
        drawn = [item for item in drawn if item[1]]
        gaps = CARD_STACK_GAP * max(0, len(drawn) - 1)
        total = sum(height for _, _, height, _ in drawn)
        if len(drawn) > 1 and total + gaps > room:
            shares = [int((room - gaps) * height / total) for _, _, height, _ in drawn]
            # A card whose share is too short for readable text gets the height it needs; the other gets the rest.
            needs = [cards.least_height(timed["card"], width, self.colors) for timed, *_ in drawn]
            for i, other in ((0, 1), (1, 0)):
                if shares[i] < needs[i] <= room - gaps - needs[other]:
                    shares[i], shares[other] = needs[i], room - gaps - needs[i]
                    break
            drawn = [(timed, *cards.prepare(timed["card"], width, share, self.colors), share)
                     for (timed, _, _, _), share in zip(drawn, shares)]
        return area, width, room, drawn

    def too_small(self, section: dict) -> list[dict]:
        """The section's cards that only fit their space with text too small to read (see cards.fits)."""
        _, width, _, drawn = self.card_rooms(section)
        return [timed for timed, _, _, allowed in drawn if not cards.fits(timed["card"], width, allowed, self.colors)]

    def fit_auto_layouts(self, section: dict) -> None:
        """If a card only fits its space with text too small to read (or cut short), try the other layouts
        of the section's cards on "Auto" (one card at a time, those suiting their content, in order) and
        keep the first that makes every card readable; the section's cards are then re-timed.
        Cards with a layout you picked are left as they are (autoproduce refuses plans like that)."""
        if not section.get("cards") or not self.too_small(section):
            return
        visual = section["visual"]
        for timed in section["cards"]:
            if timed["card"]["layout"] != "auto":
                continue
            for layout in cards.fitting_layouts(timed["card"]):
                if layout == cards.used_layout(timed["card"]):
                    continue
                raw = [dict(c) if isinstance(c, dict) else c for c in visual["cards"]]
                raw[timed["index"]] = {**raw[timed["index"]], "auto_layout": layout}
                trial = {**section, "visual": {**visual, "cards": raw}}
                trial["cards"] = timed_cards(trial)
                if not self.too_small(trial):
                    section["visual"], section["cards"] = trial["visual"], trial["cards"]
                    section["beats"] = motion_beats(section)
                    return

    def card_layout(self, section: dict) -> dict:
        """The section's cards at both sizes and the layout they take as each part comes in, worked out
        once per section: {"area", "room", "width", "cards": [{"timed", "alone", "shared", "ratio",
        "keep_sides"}], "events": [(time, targets from layout_targets), ...]}."""
        if section["id"] not in self._layouts:
            area, width, room, drawn = self.card_rooms(section)
            items = []
            for timed, pieces, height, allowed in drawn:
                shared = card_version(pieces)
                if allowed < room:   # squeezed to share the area: it also has a bigger size for when it's alone
                    alone_pieces, alone_height = cards.prepare(timed["card"], width, room, self.colors)
                    alone, ratio = card_version(alone_pieces), height / max(1, alone_height)
                else:
                    alone, ratio = shared, 1.0
                items.append({"timed": timed, "alone": alone, "shared": shared, "ratio": ratio,
                              "keep_sides": timed["card"]["type"] in KEEP_SIDES})
            times = sorted({t for item in items for t in item["timed"]["times"].values()})
            events = [(e, layout_targets(items, room, width,
                                         [{k for k, at in item["timed"]["times"].items() if at <= e + 1e-9}
                                          for item in items]))
                      for e in times]
            self._layouts[section["id"]] = {"area": area, "room": room, "width": width, "cards": items,
                                            "events": events}
        return self._layouts[section["id"]]

    def placed_cards(self, section: dict):
        """Where the section's cards end up once every part is on screen: (area, [(timed card, pieces,
        top inside the area), ...]). Each piece's x is where it's drawn, less CARD_MARGIN."""
        layout = self.card_layout(section)
        placed = []
        final = layout["events"][-1][1] if layout["events"] else []
        for item, target in zip(layout["cards"], final):
            if target is None:
                continue
            x, y = target["offset"]["shared"]
            pieces = [replace(p, x=p.x + x - CARD_MARGIN) for p in item["shared"].pieces]
            placed.append((item["timed"], pieces, y))
        return layout["area"], placed

    def fitted(self, text: str, size: int, max_width: float) -> tuple[list[str], int]:
        key = (text, size, max_width)
        if key not in self._fitted:  # worked out once per title, not on every frame
            self._fitted[key] = fit_text(text, "title", size, max_width, 2) if text else ([], size)
        return self._fitted[key]

    def caption_at(self, t: float) -> dict | None:
        for group in self.timeline["captions"]:
            if group["start"] - 0.05 <= t < group["end"]:
                return group
        return None

    def frame(self, t: float, skip: tuple[str, ...] = ()) -> Image.Image:
        """The picture at time t (seconds). `skip` leaves out layers by name (tests use it)."""
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for name, draw in LAYERS:
            if name not in skip:
                draw(self, canvas, t)
        return canvas if "background" in skip else canvas.convert("RGB")


# ---------- Preview and render ----------

def preview_frame(project_id: str, t: float, theme: dict | None = None) -> Image.Image:
    """The video's frame at t seconds. `theme` (a theme file's contents) previews a palette that isn't
    saved yet, as the palette editor does; otherwise the project's own theme is used."""
    timeline = build_timeline(project_id)
    if not timeline["sections"]:
        raise RenderError("Record at least one section first.")
    scene = Scene(timeline, video_theme(project_id, theme or timeline["settings"]["theme"]))
    return scene.frame(motion.clamp(t, 0, max(0.0, timeline["duration"] - 1 / FPS)))


def export_folder(project_id: str) -> Path:
    return projects.project_folder(project_id) / "export"


def export_path(project_id: str) -> Path:
    return export_folder(project_id) / f"{project_id}.mp4"


def show_in_finder(project_id: str) -> None:
    """Open a Finder window with the finished video selected, ready to drag into TikTok or YouTube."""
    path = export_path(project_id)
    if not path.exists():
        raise RenderError("This video hasn't been rendered yet.")
    subprocess.run(["open", "-R", str(path)], check=False)


def encode_command(audio: Path, duration: float, out: Path) -> list[str]:
    """ffmpeg reads raw frames from Python (stdin), adds the mix, and writes an H.264 + AAC MP4."""
    return [
        find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
        "-i", str(audio),
        "-map", "0:v", "-map", "1:a",
        # bt709: the color standard phones and QuickTime expect for HD video, so colors don't shift
        "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
        "-t", f"{duration:.3f}", "-movflags", "+faststart", str(out),
    ]


def render_video(project_id: str, on_progress=lambda stage, done, total: None) -> dict:
    """Make the MP4. Calls on_progress(stage, done, total) as it goes. Returns what was made."""
    on_progress("preparing", 0, 0)
    timeline = build_timeline(project_id)
    if not timeline["sections"]:
        raise RenderError("Record at least one section first.")
    theme = video_theme(project_id, timeline["settings"]["theme"])
    scene = Scene(timeline, theme)
    music.ensure_mix(project_id)
    audio = music.mix_audio_path(project_id)
    info = soundfile.info(str(audio))
    duration = info.frames / info.samplerate
    frames = max(1, math.ceil(duration * FPS - 1e-6))

    folder = export_folder(project_id)
    folder.mkdir(exist_ok=True)
    temp_out = folder / f".rendering-{project_id}.mp4"
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(encode_command(audio, duration, temp_out), stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, stderr=log)
        try:
            for i in range(frames):
                process.stdin.write(scene.frame(i / FPS).tobytes())
                on_progress("frames", i + 1, frames)
            process.stdin.close()
            process.wait()
        except BrokenPipeError:
            process.wait()
        except BaseException:
            process.kill()
            process.wait()
            temp_out.unlink(missing_ok=True)
            raise
        if process.returncode != 0:
            log.seek(0)
            temp_out.unlink(missing_ok=True)
            raise RenderError("ffmpeg couldn't make the video: " + log.read().decode(errors="replace")[-600:])
    on_progress("finishing", frames, frames)
    temp_out.replace(export_path(project_id))
    project = projects.load_project(project_id)
    look = variety.look_of(timeline["sections"], project.get("template") or "blank", timeline["settings"]["theme"])
    variety.record_render(project, look)  # so the next video on Auto picks other layouts
    result = {
        "version": RENDER_VERSION,
        "file": str(export_path(project_id)),
        "duration": round(duration, 3),
        "frames": frames,
        "sections": [s["name"] for s in timeline["sections"]],
        "missing": [s["name"] for s in timeline["missing"]],
        "settings": timeline["settings"],
        "brand": timeline["brand"],
        "background": theme["variation"],
        "look": look,
        "length": length_check(duration),
        "beats": beat_problems(timeline),
        "rendered": projects.now(),
    }
    projects.write_json(folder / "render.json", result)
    return result


def last_render(project_id: str) -> dict | None:
    try:
        info = json.loads((export_folder(project_id) / "render.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return info if Path(info.get("file", "")).exists() else None


# ---------- Rendering in the background, with progress ----------
# A render takes a while, so it runs in its own thread and the Render page asks how it's going.

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def render_status(project_id: str) -> dict:
    with _jobs_lock:
        job = dict(_jobs.get(project_id) or {})
    if not job:
        job = {"state": "idle", "stage": None, "done": 0, "total": 0, "message": ""}
    job["last"] = last_render(project_id)
    return job


def start_render(project_id: str) -> dict:
    """Start rendering in the background. Only one video renders at a time."""
    projects.load_project(project_id)  # a clear error now if the project doesn't exist
    with _jobs_lock:
        if any(job["state"] == "working" for job in _jobs.values()):
            raise RenderError("A video is already rendering. Wait for it to finish.")
        _jobs[project_id] = {"state": "working", "stage": "preparing", "done": 0, "total": 0, "message": ""}

    def progress(stage, done, total):
        with _jobs_lock:
            _jobs[project_id].update(stage=stage, done=done, total=total)

    def work():
        try:
            render_video(project_id, progress)
            state, message = "done", ""
        except projects.ProjectError as err:
            state, message = "error", str(err)
        except Exception as err:  # anything unexpected: report it instead of failing silently
            traceback.print_exc()
            state, message = "error", f"Something went wrong while rendering: {err}"
        with _jobs_lock:
            _jobs[project_id].update(state=state, message=message)

    threading.Thread(target=work, daemon=True, name=f"render-{project_id}").start()
    return render_status(project_id)
