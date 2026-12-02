"""The card engine: illustration cards that sit between a section's header and its captions.

**One file per card type.** Every .py file in this folder (except this one, and files starting
with "_") is a card type. The app finds them by itself, and the script editor builds each card's
form from the fields it declares, so adding a card type touches no other file. A card file has:

    NAME, DESCRIPTION      shown in the editor
    FIELDS                 what you fill in (see FIELD KINDS below)
    LAYOUTS                [(id, label), ...]: 2-3 ways to draw the same content
    ENTRANCE               the entrance style "Auto" uses (one of motion.ENTRANCE_STYLES)
    SAMPLE                 example content, used by "Fill with example" and by the tests
    elements(content, layout)  [(key, label), ...]: the parts that appear one by one, in order
    draw(content, layout, kit) → [Piece, ...]: where each part sits (see app/drawing.Kit)
    layout_fits(content, layout) → bool   (optional) whether "Auto" may pick that layout
    LAYOUT_SAMPLES         (optional) {layout: content} for layouts SAMPLE doesn't fill (used by tests)

FIELD KINDS: "text" (one line), "lines" (one row per item), "choice" (pick one of "options"),
"items" (repeating rows, each with its own small "fields": text / choice / icon).

**Cards never animate themselves.** They say where each element sits. The engine decides *when*
each element appears (from your voice), and motion.py decides *how* (pop, slide-up, fade, ...).

**Cues.** An element can be tied to a word of the section's script: it starts appearing 0.1 s
before you say that word. A cue is saved as {"line", "word", "text"} (the word's position and the
word itself). If you edit the script, the cue follows its word; if the word is gone, the cue is
"broken": the editor asks you to pick it again, and until then the element uses the fallback timing.

A card as saved in project.json, inside a section's "visual":
    {"cards": [{"type": "code", "layout": "auto", "entrance": "auto",
                "content": {...the fields...}, "cues": {"line-0": {"line": 1, "word": 0, "text": "Paste"}}}]}
"""

import importlib
import pkgutil
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image

from app import motion
from app.drawing import Kit, is_icon

MAX_CARDS = 1            # cards per section (two stacked cards arrive in M8b)
CUE_LEAD = 0.1           # an element starts this long before its cue word is said
MIN_GAP = 0.25           # elements never pop closer together than this (seconds)
FALLBACK_DELAY = 0.25    # with no cues, a card starts this long after its section's title appears
MAX_TEXT = 160           # longest text field (characters)
MAX_ROWS = 12            # most rows in a "lines" or "items" field
REQUIRED = ("NAME", "DESCRIPTION", "FIELDS", "LAYOUTS", "ENTRANCE", "SAMPLE", "elements", "draw")


class CardError(Exception):
    """A card file is missing something it needs."""


@dataclass
class Piece:
    """One drawn part of a card: an image placed at (x, y) inside the card.
    `key` is the element it belongs to (it appears with that element). `frame` marks background boxes
    (a code window, a list panel), which fade in rather than being typed or wiped on."""
    key: str
    image: Image.Image
    x: float
    y: float
    frame: bool = False


def piece(key: str, image: Image.Image, x: float = 0, y: float = 0, frame: bool = False) -> Piece | None:
    """A Piece from a drawing, with its empty see-through margins trimmed off (None if it's empty).
    So a card can draw each part on a big canvas without measuring it exactly."""
    box = image.getchannel("A").getbbox()
    if not box:
        return None
    return Piece(key, image.crop(box), x + box[0], y + box[1], frame)


# ---------- Finding the card types ----------

def check_card_type(module) -> None:
    missing = [name for name in REQUIRED if not hasattr(module, name)]
    if missing:
        raise CardError(f"Card file {module.__name__} is missing: {', '.join(missing)}")
    if not 2 <= len(module.LAYOUTS) <= 4:
        raise CardError(f"Card file {module.__name__} needs 2-4 layouts")
    if module.ENTRANCE not in motion.ENTRANCE_STYLES:
        raise CardError(f"Card file {module.__name__} has an unknown entrance style: {module.ENTRANCE!r}")


@lru_cache(maxsize=1)
def card_types() -> dict:
    """{type id: card module}, found by looking in this folder. The id is the file name."""
    found = {}
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        check_card_type(module)
        found[info.name] = module
    return found


def describe() -> dict:
    """Everything the script editor needs to build the Cards panel."""
    return {
        "types": [{"id": type_id, "name": m.NAME, "description": m.DESCRIPTION, "fields": m.FIELDS,
                   "layouts": [list(l) for l in m.LAYOUTS], "entrance": m.ENTRANCE, "sample": m.SAMPLE}
                  for type_id, m in card_types().items()],
        "entrances": list(motion.ENTRANCE_STYLES),
        "max_cards": MAX_CARDS,
    }


# ---------- Tidying what the editor saves ----------

def clean_text(value, keep_indent: bool = False) -> str:
    text = value if isinstance(value, str) else ""
    text = text.replace("\t", "    ").rstrip() if keep_indent else " ".join(text.split())
    return text[:MAX_TEXT]


def clean_field(field: dict, value):
    kind = field["kind"]
    if kind == "text":
        return clean_text(value)
    if kind == "icon":
        return clean_text(value).lower()
    if kind == "choice":
        options = [o[0] for o in field["options"]]
        return value if value in options else field.get("default", options[0])
    if kind == "lines":
        rows = [clean_text(row, field.get("keep_indent", False)) for row in (value if isinstance(value, list) else [])]
        if field.get("keep_indent"):
            while rows and not rows[0].strip():
                rows.pop(0)
            while rows and not rows[-1].strip():
                rows.pop()
        else:
            rows = [row for row in rows if row]
        return rows[:field.get("max_rows", MAX_ROWS)]
    if kind == "items":
        items = []
        for item in value if isinstance(value, list) else []:
            item = item if isinstance(item, dict) else {}
            cleaned = {sub["key"]: clean_field(sub, item.get(sub["key"])) for sub in field["fields"]}
            if any(cleaned[sub["key"]] for sub in field["fields"] if sub["kind"] in ("text", "icon")):
                items.append(cleaned)
        return items[:field.get("max_rows", MAX_ROWS)]
    raise CardError(f"Unknown field kind: {kind!r}")


def empty_content(module) -> dict:
    return {field["key"]: clean_field(field, None) for field in module.FIELDS}


def clean_content(module, content) -> dict:
    content = content if isinstance(content, dict) else {}
    return {field["key"]: clean_field(field, content.get(field["key"])) for field in module.FIELDS}


def clean_cue(cue) -> dict | None:
    if not isinstance(cue, dict):
        return None
    line, word, text = cue.get("line"), cue.get("word"), clean_text(cue.get("text"))
    if not (isinstance(line, int) and isinstance(word, int) and line >= 0 and word >= 0 and text):
        return None
    return {"line": line, "word": word, "text": text}


def clean_card(card) -> dict | None:
    """A tidy copy of one card, or None if it can't be a card at all. A card whose type file has been
    removed is kept unchanged (so its content isn't lost), but it isn't drawn."""
    if not isinstance(card, dict) or not isinstance(card.get("type"), str):
        return None
    module = card_types().get(card["type"])
    if module is None:
        return card
    layouts = [l[0] for l in module.LAYOUTS]
    cues = card.get("cues") if isinstance(card.get("cues"), dict) else {}
    return {
        "type": card["type"],
        "layout": card.get("layout") if card.get("layout") in layouts else "auto",
        "entrance": card.get("entrance") if card.get("entrance") in motion.ENTRANCE_STYLES else "auto",
        "content": clean_content(module, card.get("content")),
        "cues": {str(key)[:40]: cleaned for key, raw in cues.items() if (cleaned := clean_cue(raw))},
    }


def clean_visual(visual, lines: list[str]):
    """Tidy a section's "visual" before saving, and move each cue along with its word if the script changed."""
    if not isinstance(visual, dict):
        return None
    raw = visual.get("cards") if isinstance(visual.get("cards"), list) else []
    cards = [c for c in (clean_card(card) for card in raw) if c][:MAX_CARDS]
    words = script_words(lines)
    for card in cards:
        for cue in card.get("cues", {}).values():
            index = resolve_cue(cue, words)
            if index is not None:  # found it (maybe somewhere else now): remember where
                cue["line"], cue["word"] = words[index]["line"], words[index]["position"]
    return {**visual, "cards": cards}


def section_cards(section: dict) -> list[dict]:
    """The section's cards that can be drawn (known type, at least one element)."""
    visual = section.get("visual")
    raw = visual.get("cards", []) if isinstance(visual, dict) else []
    cards = []
    for card in raw[:MAX_CARDS]:
        card = clean_card(card)
        if card and card["type"] in card_types() and card_elements(card):
            cards.append(card)
    return cards


# ---------- Layouts and elements ----------

def used_layout(card: dict) -> str:
    """The layout to draw: the one picked, or on "Auto" the first one that suits the content."""
    module = card_types()[card["type"]]
    if card["layout"] != "auto":
        return card["layout"]
    fits = getattr(module, "layout_fits", lambda content, layout: True)
    for layout, _ in module.LAYOUTS:
        if fits(card["content"], layout):
            return layout
    return module.LAYOUTS[0][0]


def used_entrance(card: dict) -> str:
    return card["entrance"] if card["entrance"] != "auto" else card_types()[card["type"]].ENTRANCE


def card_elements(card: dict) -> list[tuple[str, str]]:
    return [tuple(e) for e in card_types()[card["type"]].elements(card["content"], used_layout(card))]


# ---------- Cues: script words ----------

def script_words(lines: list[str]) -> list[dict]:
    """The script word by word, split exactly like timing.script_words (so indexes match the timed words),
    with each word's position inside its line."""
    return [{"word": word, "line": i, "position": j}
            for i, line in enumerate(lines) for j, word in enumerate(line.split())]


def resolve_cue(cue: dict, words: list[dict]) -> int | None:
    """Which script word (index into `words`) a cue points to, or None if its word is gone.
    Checks the saved position first; if the script changed, finds the same word nearest to where it was."""
    from app.timing import normalize  # imported here: timing loads more of the app than cards need

    target = normalize(cue["text"])
    if not target:
        return None
    lines_before = sum(1 for w in words if w["line"] < cue["line"])
    guess = lines_before + cue["word"]
    at_guess = next((i for i, w in enumerate(words) if w["line"] == cue["line"] and w["position"] == cue["word"]), None)
    if at_guess is not None and normalize(words[at_guess]["word"]) == target:
        return at_guess
    same = [i for i, w in enumerate(words) if normalize(w["word"]) == target]
    return min(same, key=lambda i: abs(i - guess)) if same else None


def cue_report(section: dict) -> list[dict]:
    """For the editor: each card's layout in use and its elements, with each cue's state
    ("none", "ok", or "broken": its word was removed from the script)."""
    words = script_words(section.get("lines", []))
    visual = section.get("visual")
    report = []
    for card in (visual.get("cards", []) if isinstance(visual, dict) else [])[:MAX_CARDS]:
        card = clean_card(card)
        if not card or card["type"] not in card_types():
            report.append(None)
            continue
        elements = []
        for key, label in card_elements(card):
            cue = card["cues"].get(key)
            index = resolve_cue(cue, words) if cue else None
            state = "none" if not cue else ("ok" if index is not None else "broken")
            elements.append({"key": key, "label": label, "cue": cue, "state": state, "word_index": index})
        report.append({"layout": used_layout(card), "entrance": used_entrance(card), "elements": elements})
    return report


# ---------- Timing: when each element appears ----------

def element_times(cards: list[dict], words: list[dict], lines: list[str], base: float, end: float) -> list[dict]:
    """When each element of the section's cards starts its entrance: [{element key: seconds}, one per card].

    `words` are the section's timed words (from your voice, M4), in script order, with times in the
    video. `base` is the earliest an un-cued element appears (just after the header); `end` is when the
    section ends.
    - An element with a cue starts 0.1 s before its word is said.
    - The others follow the script's lines in order (each starts as a new line begins), or, if there
      aren't enough lines, are spread evenly between their neighbors.
    - Finally, no two elements start closer than 0.25 s apart.
    """
    order = [(i, key) for i, card in enumerate(cards) for key, _ in card_elements(card)]
    script = script_words(lines)
    anchors = {}
    if len(script) == len(words):  # the timing belongs to this script (it always does, unless it's out of date)
        for i, card in enumerate(cards):
            for key, cue in card["cues"].items():
                index = resolve_cue(cue, script)
                if index is not None:
                    anchors[i, key] = words[index]["start"] - CUE_LEAD
    line_starts = sorted({w["start"] - CUE_LEAD for w, prev in zip(words, [None] + words)
                          if prev is None or prev["line"] != w["line"]})
    speech_end = words[-1]["start"] if words else end - 1.0

    times, n, i = {}, len(order), 0
    while i < n:
        if order[i] in anchors:
            times[order[i]] = anchors[order[i]]
            i += 1
            continue
        j = i
        while j < n and order[j] not in anchors:
            j += 1
        run = order[i:j]
        low = times[order[i - 1]] if i > 0 else base
        high = anchors[order[j]] if j < n else max(speech_end, low + MIN_GAP * len(run))
        between = [s for s in line_starts if (s > low if i > 0 else s >= low) and s < high]
        if len(between) >= len(run):
            chosen = between[:len(run)]
        elif i == 0:   # nothing before: the first one appears at `base`
            step = max(0.0, high - low) / len(run)
            chosen = [low + k * step for k in range(len(run))]
        else:          # after a cued element: spread over the gap to the next one (or the end of speech)
            step = max(0.0, high - low) / (len(run) + (1 if j < n else 0))
            chosen = [low + (k + 1) * step for k in range(len(run))]
        times.update(zip(run, chosen))
        i = j

    # Never closer than MIN_GAP: walk through them in time order, nudging any that are too close later.
    previous = None
    for element in sorted(order, key=lambda e: (times[e], order.index(e))):
        if previous is not None and times[element] < previous + MIN_GAP:
            times[element] = previous + MIN_GAP
        previous = times[element]
    return [{key: times[c, key] for c, key in order if c == i} for i in range(len(cards))]


# ---------- Drawing: fitting a card into the space it has ----------

SCALES = (1.0, 0.92, 0.84, 0.76, 0.68, 0.6)


def pieces_box(pieces: list[Piece]) -> tuple[float, float, float, float]:
    return (min(p.x for p in pieces), min(p.y for p in pieces),
            max(p.x + p.image.width for p in pieces), max(p.y + p.image.height for p in pieces))


def prepare(card: dict, width: int, max_height: int, colors: dict) -> tuple[list[Piece], int]:
    """Draw a card's parts so that together they fit in width × max_height. Returns (pieces, height).
    Tries the normal size first, then smaller sizes; as a last resort shrinks the finished pieces."""
    module = card_types()[card["type"]]
    layout = used_layout(card)
    keys = {key for key, _ in card_elements(card)}
    for scale in SCALES:
        pieces = [p for p in module.draw(card["content"], layout, Kit(width, scale, colors)) if p and p.key in keys]
        if not pieces:
            return [], 0
        left, top, right, bottom = pieces_box(pieces)
        if bottom - top <= max_height and left >= 0 and right <= width:
            break
    for p in pieces:
        p.y -= top
    left, top, right, bottom = pieces_box(pieces)
    shrink = min(1.0, max_height / max(1, bottom), width / max(1, right - min(0, left)))
    if shrink < 1:
        for p in pieces:
            p.image = p.image.resize((max(1, int(p.image.width * shrink)), max(1, int(p.image.height * shrink))),
                                     Image.Resampling.LANCZOS)
            p.x, p.y = (p.x - min(0, left)) * shrink, p.y * shrink
        left, top, right, bottom = pieces_box(pieces)
        offset = (width - right) / 2  # keep a shrunken card centered
        for p in pieces:
            p.x += offset
    return pieces, int(bottom + 0.999)
