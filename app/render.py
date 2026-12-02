"""Turning a project into a finished vertical video (1080x1920, 30 frames per second).

How a video is made:
1. **Timeline**: the recorded sections in order, each with its start and end in the video, its
   header ("#3" + title, or the section name), and every script word with the time you said it (M4).
2. **Frames**: for each moment, Python draws stacked layers, back to front:
       background → top bar → section header → (cards, from M8a) → captions
   Each layer is one function below that draws itself for a given time, so one can be changed
   without touching the others. Every color comes from the theme (app/themes/*.json).
3. **Encoding**: the frames are sent straight to ffmpeg, which turns them into H.264 video and adds
   the full mix from M5 (your cleaned voice with ducked music) as AAC audio.

The video's settings (series label, header style, progress bar) are stored in project.json under
"video". Their defaults come from the project's template.

Saved per project:  projects/<project>/export/<project>.mp4 and render.json (what it was made from)
"""

import json
import math
import re
import subprocess
import tempfile
import threading
import traceback
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile
from PIL import Image, ImageChops, ImageDraw, ImageFont

from app import cleanup, motion, music, projects, timing
from app.cleanup import find_ffmpeg

RENDER_VERSION = 1

# ---------- The frame ----------

W, H, FPS = 1080, 1920, 30

# Safe zone: everything stays inside this box (left, top, right, bottom), away from the right edge
# and the bottom, where TikTok and YouTube Shorts put their buttons, captions and channel name.
SAFE = (70, 100, 950, 1600)
# Where cards will go (M8a): between the header and the captions, inside the safe zone.
CARD_AREA = (70, 700, 950, 1390)

FONTS_DIR = projects.REPO_DIR / "assets" / "fonts"
THEMES_DIR = Path(__file__).parent / "themes"

# Brand constants: the same in every video (fonts, sizes, positions). Colors come from the theme.
FONT_FILES = {
    "number": ("Poppins-ExtraBold.ttf", None),   # the big "#3"
    "title": ("Poppins-Bold.ttf", None),         # section titles and names
    "caption": ("Poppins-Bold.ttf", None),       # word-by-word captions
    "label": ("Inter-Variable.ttf", "Medium"),   # the series label in the top pill
    "card": ("Inter-Variable.ttf", "Regular"),   # card text (M8a)
    "code": ("JetBrainsMono-Variable.ttf", "Regular"),  # code on cards (M8a)
}

PILL_CENTER_Y, PILL_HEIGHT, PILL_TEXT_SIZE, PILL_MAX_WIDTH = 160, 64, 32, 760
BAR_Y, BAR_HEIGHT, BAR_WIDTH, BAR_GAP = 222, 10, 664, 16
HEADER_X = SAFE[0] + 14
NUMBER_SIZE, NUMBER_BASELINE = 220, 470
TITLE_SIZE, TITLE_BASELINE = 116, 600                 # the title under "#3"
NAME_SIZE, NAME_BASELINE, NAME_BAR_Y = 108, 420, 300  # the section name in "named" style
HEADER_RISE = 30                                      # pixels a header slides up as it appears
CAPTION_SIZE, CAPTION_BASELINE = 78, 1500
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
        elif key not in ("series_label", "header_style", "progress_style"):
            raise RenderError(f"Unknown video setting: {key}")
        settings[key] = value
    project = projects.load_project(project_id)
    project["video"] = {k: settings[k] for k in ("series_label", "header_style", "progress_style")}
    projects.write_json(projects.project_folder(project_id) / "project.json", project)
    return settings


# ---------- Themes ----------

THEME_COLORS = ("background", "glow_1", "glow_2", "glow_3", "text", "muted", "accent",
                "card_surface", "card_border", "success", "outline")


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
    return {"name": data.get("name", "Theme"), "colors": parsed, "glows": glows}


def load_theme(name: str = "default") -> dict:
    if not projects.SAFE_ID.match(name or ""):
        raise RenderError(f"Not a valid theme name: {name!r}")
    try:
        data = json.loads((THEMES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise RenderError(f"Couldn't read the theme {name!r}: {err}")
    return parse_theme(data)


# ---------- Fonts and text ----------

@lru_cache(maxsize=128)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    file, variation = FONT_FILES[kind]
    loaded = ImageFont.truetype(str(FONTS_DIR / file), size)
    if variation:
        loaded.set_variation_by_name(variation)
    return loaded


def wrap(text: str, kind: str, size: int, max_width: float) -> list[str]:
    """Split text into lines that each fit within max_width (a single too-long word gets its own line)."""
    lines, current = [], ""
    for word in text.split():
        attempt = f"{current} {word}".strip()
        if current and font(kind, size).getlength(attempt) > max_width:
            lines.append(current)
            current = word
        else:
            current = attempt
    return lines + [current] if current else lines


def fit_text(text: str, kind: str, size: int, max_width: float, max_lines: int) -> tuple[list[str], int]:
    """The largest size (up to `size`) at which the text fits in max_lines lines. Returns (lines, size)."""
    if len(text.split()) > 1 and max_lines > 1:
        # A short title reads better on one line, so shrink it a little (to 80%) before wrapping it.
        one_line = size
        while font(kind, one_line).getlength(text) > max_width and one_line > size * 0.8:
            one_line -= 2
        if font(kind, one_line).getlength(text) <= max_width:
            return [text], one_line
    min_size = max(12, size // 3)
    while True:
        lines = wrap(text, kind, size, max_width)
        fits = len(lines) <= max_lines and all(font(kind, size).getlength(l) <= max_width for l in lines)
        if fits or size <= min_size:
            break
        size = max(min_size, int(size * 0.92))
    # Still too long at the smallest size (too many lines, or one enormous word): cut it short with "…".
    cut = len(lines) > max_lines
    lines = lines[:max_lines]
    for i, line in enumerate(lines):
        if font(kind, size).getlength(line) > max_width or (cut and i == len(lines) - 1):
            while line and font(kind, size).getlength(line + "…") > max_width:
                line = line[:-1]
            lines[i] = line.rstrip() + "…"
    return lines, size


def rgba(color: tuple[int, int, int], alpha: float = 1.0) -> tuple[int, int, int, int]:
    return (*color, round(255 * motion.clamp(alpha)))


def text_tile(text: str, kind: str, size: int, fill, stroke: int = 0, stroke_fill=None):
    """Draw text on its own small transparent image. Returns (image, (dx, dy)): where the image's
    top-left corner sits relative to the text's left end on its baseline."""
    f = font(kind, size)
    left, top, right, bottom = f.getbbox(text, anchor="ls", stroke_width=stroke)
    tile = Image.new("RGBA", (max(1, right - left), max(1, bottom - top)), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((-left, -top), text, font=f, fill=fill, anchor="ls",
                              stroke_width=stroke, stroke_fill=stroke_fill)
    return tile, (left, top)


def faded(tile: Image.Image, alpha: float) -> Image.Image:
    """The same tile, made more see-through (alpha 0 = invisible, 1 = unchanged)."""
    if alpha >= 1:
        return tile
    tile = tile.copy()
    tile.putalpha(tile.getchannel("A").point(lambda v: round(v * motion.clamp(alpha))))
    return tile


def put(canvas: Image.Image, tile: Image.Image, x: float, y: float, alpha: float = 1.0) -> None:
    """Blend a tile onto the canvas with its top-left corner at (x, y)."""
    if alpha <= 0:
        return
    tile = faded(tile, alpha)
    x, y = round(x), round(y)
    # alpha_composite can't place a tile partly off the canvas, so crop it to the visible part.
    left, top = max(0, -x), max(0, -y)
    right, bottom = min(tile.width, W - x), min(tile.height, H - y)
    if right <= left or bottom <= top:
        return
    if (left, top, right, bottom) != (0, 0, tile.width, tile.height):
        tile = tile.crop((left, top, right, bottom))
    canvas.alpha_composite(tile, (x + left, y + top))


# ---------- The timeline ----------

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


def caption_groups(sections: list[dict]) -> list[dict]:
    """Split the spoken words into captions of 2-3 words: [{"words": [...], "start", "end"}, ...].
    A caption never crosses a section or script line, and breaks after punctuation and at pauses."""
    groups = []
    for section in sections:
        current = []
        for word in section["words"]:
            if current:
                last = current[-1]
                wider = font("caption", CAPTION_SIZE).getlength(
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


def make_timeline(sections: list[dict], settings: dict, missing: list[dict] | None = None) -> dict:
    """Add headers, title times, and caption groups to a list of sections.

    `sections` is [{"id", "name", "start", "end", "words": [{"word", "start", "end", "line"}]}],
    with every time in seconds from the start of the video.
    """
    sections = [dict(s) for s in sections]
    numbered = 0
    for section in sections:
        section["header"] = section_header(section["name"], settings["header_style"], numbered + 1)
        if section["header"]["kind"] == "numbered":
            numbered += 1
        section["title_at"] = (title_time(section) if section["header"]["kind"] == "numbered"
                               else section["start"] + motion.BEAT)
    return {
        "duration": sections[-1]["end"] if sections else 0.0,
        "sections": sections,
        "captions": caption_groups(sections),
        "settings": settings,
        "missing": missing or [],
    }


def build_timeline(project_id: str) -> dict:
    """The project's timeline from its recordings. Cleans and times any section that needs it first
    (timing a section takes a few seconds). Sections that aren't recorded yet are left out."""
    project = projects.load_project(project_id)
    by_id = {s["id"]: s for s in project["sections"]}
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
        sections.append({"id": section["id"], "name": section["name"],
                         "start": offset, "end": offset + length, "words": words})
        offset += length
    return make_timeline(sections, get_video_settings(project_id), missing)


def timeline_summary(timeline: dict) -> dict:
    """The parts of the timeline the Render page shows (no word lists)."""
    return {
        "duration": round(timeline["duration"], 3),
        "sections": [{"id": s["id"], "name": s["name"], "start": round(s["start"], 3),
                      "end": round(s["end"], 3), "header": s["header"]} for s in timeline["sections"]],
        "missing": timeline["missing"],
        "settings": timeline["settings"],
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
    for i, glow in enumerate(scene.theme["glows"]):
        # Each glow wanders a little in a slow loop (periods of 23 s and 31 s, so they never sync up).
        cx = glow["x"] + 0.05 * math.sin(2 * math.pi * t / 23 + i * 2.1)
        cy = (glow["y"] + 0.03 * math.sin(2 * math.pi * t / 31 + i * 1.3)) * H / W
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

    if header["kind"] == "numbered":
        p = motion.appear(t, section["start"] + motion.BEAT)
        tile, (dx, dy) = text_tile(f"#{header['number']}", "number", NUMBER_SIZE, rgba(colors["accent"]))
        put(canvas, tile, HEADER_X + dx, NUMBER_BASELINE + dy + HEADER_RISE * (1 - p), p * leaving)
        title_p, baseline, (lines, size) = (motion.appear(t, section["title_at"]), TITLE_BASELINE,
                                            scene.fitted(header["title"], TITLE_SIZE, max_width))
    else:
        title_p = motion.appear(t, section["start"] + motion.BEAT)
        bar = Image.new("RGBA", (80, 12), (0, 0, 0, 0))
        ImageDraw.Draw(bar).rounded_rectangle((0, 0, 79, 11), radius=6, fill=rgba(colors["accent"]))
        put(canvas, bar, HEADER_X + 4, NAME_BAR_Y + HEADER_RISE * (1 - title_p), title_p * leaving)
        baseline, (lines, size) = NAME_BASELINE, scene.fitted(header["title"], NAME_SIZE, max_width)

    for i, line in enumerate(lines):
        tile, (dx, dy) = text_tile(line, "title", size, rgba(colors["text"]))
        y = baseline + i * round(size * 1.12) + dy + HEADER_RISE * (1 - title_p)
        put(canvas, tile, HEADER_X + dx, y, title_p * leaving)


def draw_cards(scene, canvas: Image.Image, t: float) -> None:
    """Illustration cards for the section (M8a). Nothing yet."""


def draw_captions(scene, canvas: Image.Image, t: float) -> None:
    """2-3 words at a time in the lower third. The word being said is in the accent color with a small pop."""
    group = scene.caption_at(t)
    if group is None:
        return
    colors, words = scene.colors, group["words"]
    current = max([i for i, w in enumerate(words) if w["start"] <= t] or [0])
    text = " ".join(w["word"] for w in words)
    size = CAPTION_SIZE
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
        put(canvas, tile, left + dx, CAPTION_BASELINE + dy, alpha)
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
        self._fitted = {}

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

def preview_frame(project_id: str, t: float) -> Image.Image:
    timeline = build_timeline(project_id)
    if not timeline["sections"]:
        raise RenderError("Record at least one section first.")
    scene = Scene(timeline, load_theme(timeline["settings"]["theme"]))
    return scene.frame(motion.clamp(t, 0, max(0.0, timeline["duration"] - 1 / FPS)))


def export_folder(project_id: str) -> Path:
    return projects.project_folder(project_id) / "export"


def export_path(project_id: str) -> Path:
    return export_folder(project_id) / f"{project_id}.mp4"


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
    scene = Scene(timeline, load_theme(timeline["settings"]["theme"]))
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
    result = {
        "version": RENDER_VERSION,
        "file": str(export_path(project_id)),
        "duration": round(duration, 3),
        "frames": frames,
        "sections": [s["name"] for s in timeline["sections"]],
        "missing": [s["name"] for s in timeline["missing"]],
        "settings": timeline["settings"],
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
