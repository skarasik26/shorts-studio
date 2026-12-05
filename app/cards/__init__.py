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
    ENTRANCES              (optional) the entrance styles "Auto" may vary between (ENTRANCE first)
    LAYOUT_SAMPLES         (optional) {layout: content} for layouts SAMPLE doesn't fill (used by tests)
    MAX_SCALE              (optional) the biggest size the card may be drawn at (default: SCALES[0])
    said(content, layout) → {key: text}   (optional) parts whose text you'll likely say out loud: each
                           appears as you say it (see "Spoken parts" below)

FIELD KINDS: "text" (one line), "lines" (one row per item), "choice" (pick one of "options"),
"items" (repeating rows, each with its own small "fields": text / choice / icon).

**Cards never animate themselves.** They say where each element sits. The engine decides *when*
each element appears (from your voice), and motion.py decides *how* (pop, slide-up, fade, ...).
A part that changes as it comes in (a number counting up, a bar filling) gives a function instead of
a finished picture: "draw me when the change is this far along (0 to 1)". See `animated`.

**Auto.** A card left on "Auto" layout or entrance gets one picked for it by `apply_auto`: of the
layouts that suit its content, the one used least in recent videos (app/variety.py keeps that history).

**Cues.** An element can be tied to a word of the section's script: it starts appearing 0.1 s
before you say that word. **Spoken parts.** A part with no cue whose text you actually say (a headline phrase, a bullet, a chat
message) appears 0.1 s before you say it, as if it had a cue. That keeps something changing on screen
as you talk, instead of a whole card sitting still. A cue is saved as {"line", "word", "text"} (the word's position and the
word itself). If you edit the script, the cue follows its word; if the word is gone, the cue is
"broken": the editor asks you to pick it again, and until then the element uses the fallback timing.

A card as saved in project.json, inside a section's "visual":
    {"cards": [{"type": "code", "layout": "auto", "entrance": "auto",
                "content": {...the fields...}, "cues": {"line-0": {"line": 1, "word": 0, "text": "Paste"}}}]}
"""

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image

from app import motion
from app.drawing import Kit, is_icon

MAX_CARDS = 2            # cards per section, stacked one under the other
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
    (a code window, a list panel), which fade in rather than being typed or wiped on. `animate`, if
    set, draws the piece part-way through its change (0 to 1); `image` is how it looks at the end."""
    key: str
    image: Image.Image
    x: float
    y: float
    frame: bool = False
    animate: Callable[[float], Image.Image] | None = None

    def image_at(self, share: float) -> Image.Image:
        """The piece `share` of the way through its change (the finished image if it has none)."""
        if self.animate is None or share >= 1:
            return self.image
        image = self.animate(max(0.0, share))
        if image.size != self.image.size:  # the engine shrank this card to fit: shrink the same way
            image = image.resize(self.image.size, Image.Resampling.LANCZOS)
        return image


def piece(key: str, image: Image.Image, x: float = 0, y: float = 0, frame: bool = False) -> Piece | None:
    """A Piece from a drawing, with its empty see-through margins trimmed off (None if it's empty).
    So a card can draw each part on a big canvas without measuring it exactly."""
    box = image.getchannel("A").getbbox()
    if not box:
        return None
    return Piece(key, image.crop(box), x + box[0], y + box[1], frame)


def animated(key: str, draw_at: Callable[[float], Image.Image], x: float = 0, y: float = 0,
             frame: bool = False) -> Piece | None:
    """A Piece that changes as it comes in. `draw_at(share)` draws it `share` (0 to 1) of the way
    through its change, always on a canvas of the same size; draw_at(1) is how it ends up.
    The piece's box covers it at the start, middle and end (a number counting up can be a little wider
    part-way, e.g. "8" before "11")."""
    image = draw_at(1.0)
    boxes = [b for b in (draw_at(s).getchannel("A").getbbox() for s in (0.0, 0.5)) if b]
    final_box = image.getchannel("A").getbbox()
    if not final_box:
        return None
    box = (min(b[0] for b in boxes + [final_box]), min(b[1] for b in boxes + [final_box]),
           max(b[2] for b in boxes + [final_box]), max(b[3] for b in boxes + [final_box]))
    return Piece(key, image.crop(box), x + box[0], y + box[1], frame, lambda share: draw_at(share).crop(box))


# ---------- Finding the card types ----------

def check_card_type(module) -> None:
    missing = [name for name in REQUIRED if not hasattr(module, name)]
    if missing:
        raise CardError(f"Card file {module.__name__} is missing: {', '.join(missing)}")
    if not 2 <= len(module.LAYOUTS) <= 4:
        raise CardError(f"Card file {module.__name__} needs 2-4 layouts")
    if module.ENTRANCE not in motion.ENTRANCE_STYLES:
        raise CardError(f"Card file {module.__name__} has an unknown entrance style: {module.ENTRANCE!r}")
    if any(style not in motion.ENTRANCE_STYLES for style in auto_entrances(module)):
        raise CardError(f"Card file {module.__name__} lists an unknown style in ENTRANCES")


def auto_entrances(module) -> list[str]:
    """The entrance styles "Auto" may use for this card type: its own first, then any others it lists."""
    extra = getattr(module, "ENTRANCES", ())
    return [module.ENTRANCE] + [style for style in extra if style != module.ENTRANCE]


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
                  for type_id, m in sorted(card_types().items(), key=lambda item: item[1].NAME.lower())],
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
    cleaned = {
        "type": card["type"],
        "layout": card.get("layout") if card.get("layout") in layouts else "auto",
        "entrance": card.get("entrance") if card.get("entrance") in motion.ENTRANCE_STYLES else "auto",
        "content": clean_content(module, card.get("content")),
        "cues": {str(key)[:40]: cleaned for key, raw in cues.items() if (cleaned := clean_cue(raw))},
    }
    # What "Auto" picked for this video (set by apply_auto; never saved in project.json).
    if card.get("auto_layout") in layouts:
        cleaned["auto_layout"] = card["auto_layout"]
    if card.get("auto_entrance") in motion.ENTRANCE_STYLES:
        cleaned["auto_entrance"] = card["auto_entrance"]
    return cleaned


def clean_visual(visual, lines: list[str]):
    """Tidy a section's "visual" before saving, and move each cue along with its word if the script changed."""
    if not isinstance(visual, dict):
        return None
    raw = visual.get("cards") if isinstance(visual.get("cards"), list) else []
    cards = [c for c in (clean_card(card) for card in raw) if c][:MAX_CARDS]
    for card in cards:  # Auto's picks are worked out fresh for every video, so they're never saved
        card.pop("auto_layout", None)
        card.pop("auto_entrance", None)
    words = script_words(lines)
    for card in cards:
        for cue in card.get("cues", {}).values():
            index = resolve_cue(cue, words)
            if index is not None:  # found it (maybe somewhere else now): remember where
                cue["line"], cue["word"] = words[index]["line"], words[index]["position"]
    return {**visual, "cards": cards}


def section_cards(section: dict) -> list[dict]:
    """The section's cards that can be drawn (known type, at least one element). Each remembers its
    place in the section's list as "index" (the editor counts empty cards too)."""
    visual = section.get("visual")
    raw = visual.get("cards", []) if isinstance(visual, dict) else []
    cards = []
    for index, card in enumerate(raw[:MAX_CARDS]):
        card = clean_card(card)
        if card and card["type"] in card_types() and card_elements(card):
            cards.append({**card, "index": index})
    return cards


# ---------- Layouts and elements ----------

def fitting_layouts(card: dict) -> list[str]:
    """The layouts that suit the card's content (all of them if the card doesn't say)."""
    module = card_types()[card["type"]]
    fits = getattr(module, "layout_fits", lambda content, layout: True)
    return [layout for layout, _ in module.LAYOUTS if fits(card["content"], layout)] or [module.LAYOUTS[0][0]]


def used_layout(card: dict) -> str:
    """The layout to draw: the one picked, or on "Auto" what apply_auto chose (else the first that suits)."""
    if card["layout"] != "auto":
        return card["layout"]
    fitting = fitting_layouts(card)
    return card["auto_layout"] if card.get("auto_layout") in fitting else fitting[0]


def used_entrance(card: dict) -> str:
    if card["entrance"] != "auto":
        return card["entrance"]
    return card.get("auto_entrance") or card_types()[card["type"]].ENTRANCE


# ---------- Auto: pick what's been used least lately ----------

def least_used(prefix: str, options: list[str], counts: dict, turn: int) -> str:
    """The option used least (by `counts`: {"type/option": (times used, when last used)}). Ties go to the
    one used longest ago, then to the card's own order, rotated by `turn` (what "Mix it up" changes)."""
    n = len(options)

    def rank(item):
        i, option = item
        used, last = counts.get(f"{prefix}/{option}", (0, -1))
        return used, last, (i - turn) % n

    return min(enumerate(options), key=rank)[1]


def apply_auto(sections: list[dict], usage: dict | None = None, turn: int = 0) -> list[dict]:
    """Copies of the sections where every card on "Auto" knows the layout and entrance it gets.

    `usage` says how often each layout and entrance appeared in recent videos (from app/variety.py):
    {"layouts": {"code/editor": (times used, when last used)}, "entrances": {"code/type-on": (...)}}.
    - Layout: of those that suit the content, the least used. Cards are taken in video order and each
      pick counts as a use, so two cards of the same type in one video get different layouts.
    - Entrance: the least used of the card type's styles, the same for that type all through the video.
    `turn` changes how ties are broken ("Mix it up" turns it when a new history alone isn't enough).
    """
    usage = usage or {}
    layouts = dict(usage.get("layouts", {}))
    entrances = dict(usage.get("entrances", {}))
    per_type, now = {}, 10 ** 6  # picks made for this video count as more recent than any history
    result = []
    for section in sections:
        visual = section.get("visual")
        if not isinstance(visual, dict) or not isinstance(visual.get("cards"), list):
            result.append(section)
            continue
        picked = []
        for raw in visual["cards"]:
            card = clean_card(raw)
            if not card or card["type"] not in card_types():
                picked.append(raw)
                continue
            card.pop("auto_layout", None)
            card.pop("auto_entrance", None)
            if card["layout"] == "auto":
                choice = least_used(card["type"], fitting_layouts(card), layouts, turn)
                key = f"{card['type']}/{choice}"
                layouts[key] = (layouts.get(key, (0, -1))[0] + 1, now)
                now += 1
                card["auto_layout"] = choice
            if card["entrance"] == "auto":
                if card["type"] not in per_type:
                    per_type[card["type"]] = least_used(card["type"], auto_entrances(card_types()[card["type"]]),
                                                        entrances, turn)
                card["auto_entrance"] = per_type[card["type"]]
            picked.append(card)
        result.append({**section, "visual": {**visual, "cards": picked}})
    return result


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
        report.append({"layout": used_layout(card), "entrance": used_entrance(card),
                       "fitting": fitting_layouts(card), "elements": elements})
    return report


# ---------- Timing: when each element appears ----------

def spoken_words(text: str) -> list[str]:
    from app.timing import normalize
    return [w for w in (normalize(x) for x in text.split()) if w]


def find_spoken(text: str, script: list[str], after: int) -> int | None:
    """Where you start saying `text` in the script (an index into `script`, the normalized script words),
    looking only past index `after`. The whole text must be said in a row, or, for longer text, its first
    3 words. A single short word ("a", "it") is too common to count."""
    wanted = spoken_words(text)
    if len(wanted) > 3:
        wanted = wanted[:3]
    if not wanted or (len(wanted) == 1 and len(wanted[0]) < 4):
        return None
    for i in range(after + 1, len(script) - len(wanted) + 1):
        if script[i:i + len(wanted)] == wanted:
            return i
    return None


def spoken_anchors(cards: list[dict], lines: list[str], cued: set = frozenset()) -> dict:
    """{(card number, element key): script word index} for the parts without a cue that you say out loud
    (from the card's `said`), in order: within a card, each must be said after the one before it.
    Two stacked cards are matched separately, so their parts can take turns."""
    from app.timing import normalize
    script = [normalize(w["word"]) for w in script_words(lines)]
    found = {}
    for i, card in enumerate(cards):
        after = -1
        said = getattr(card_types()[card["type"]], "said", None)
        texts = said(card["content"], used_layout(card)) if said else {}
        for key, _ in card_elements(card):
            if (i, key) in cued or key in card["cues"]:
                continue
            if key in texts:
                index = find_spoken(texts[key], script, after)
                if index is not None:
                    found[i, key] = index
                    after = index
    return found


def anchor_times(cards: list[dict], words: list[dict], lines: list[str], base: float) -> dict:
    """{(card number, element key): seconds} for the parts tied to a word: by a cue (0.1 s before the word)
    or because you say their text (the same, but never before `base`). Other parts follow the lines."""
    script = script_words(lines)
    anchors = {}
    if len(script) == len(words):  # the timing belongs to this script (it always does, unless it's out of date)
        for i, card in enumerate(cards):
            for key, cue in card["cues"].items():
                index = resolve_cue(cue, script)
                if index is not None:
                    anchors[i, key] = words[index]["start"] - CUE_LEAD
        for element, index in spoken_anchors(cards, lines, set(anchors)).items():
            anchors[element] = max(base, words[index]["start"] - CUE_LEAD)
    return anchors


def element_times(cards: list[dict], words: list[dict], lines: list[str], base: float, end: float,
                  early_lines_at_base: bool = False) -> list[dict]:
    """When each element of the section's cards starts its entrance: [{element key: seconds}, one per card].

    `words` are the section's timed words (from your voice, M4), in script order, with times in the
    video. `base` is the earliest an un-cued element appears (just after the header); `end` is when the
    section ends.
    - An element with a cue starts 0.1 s before its word is said.
    - So does an element whose text you say (see `spoken_anchors`), but never before `base`.
    - The others follow the script's lines in order (each starts as a new line begins), or, if there
      aren't enough lines, are spread evenly between their neighbors.
    - Finally, no two elements start closer than 0.25 s apart.
    `early_lines_at_base`: a line that starts before `base` counts as starting at `base`. Used where
    nothing is said before the cards may appear (no header, or a section name): in a real take your
    first word comes ~0.15 s in, just before `base`, and that line should still bring the first element.
    """
    order = [(i, key) for i, card in enumerate(cards) for key, _ in card_elements(card)]
    anchors = anchor_times(cards, words, lines, base)
    line_starts = sorted({w["start"] - CUE_LEAD for w, prev in zip(words, [None] + words)
                          if prev is None or prev["line"] != w["line"]})
    if early_lines_at_base:
        line_starts = sorted({max(base, s) for s in line_starts})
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

# Cards are drawn as big as fits their space, from 1.8x their written size down. Text never has capitals
# shorter than drawing.MIN_TEXT pixels; a card that only fits with smaller text is shrunk as a last resort,
# the renderer tries another layout first (render.Scene), and autoproduce refuses it (see `fits`).
SCALES = (1.8, 1.7, 1.6, 1.5, 1.4, 1.3, 1.2, 1.1, 1.0, 0.9, 0.8)


def pieces_box(pieces: list[Piece]) -> tuple[float, float, float, float]:
    return (min(p.x for p in pieces), min(p.y for p in pieces),
            max(p.x + p.image.width for p in pieces), max(p.y + p.image.height for p in pieces))


def card_scales(card: dict) -> list[float]:
    top = getattr(card_types()[card["type"]], "MAX_SCALE", SCALES[0])
    return [s for s in SCALES if s <= top] or [SCALES[-1]]


def draw_scaled(card: dict, width: int, max_height: int, colors: dict) -> tuple[list[Piece], bool, Kit | None]:
    """Draw a card at the biggest of its scales where it fits width × max_height with none of its text
    cut short. Returns (pieces, fitted, the kit it was drawn with: see its `smallest`, `shortest_caps`
    and `cut`). `fitted` is False if no size fits like that: the pieces are then at the biggest size
    that fits the space with some text cut short ("…"), or else at the smallest size."""
    module = card_types()[card["type"]]
    layout = used_layout(card)
    keys = {key for key, _ in card_elements(card)}
    fallback = None
    for scale in card_scales(card):
        kit = Kit(width, scale, colors)
        pieces = [p for p in module.draw(card["content"], layout, kit) if p and p.key in keys]
        if not pieces:
            return [], True, None
        left, top, right, bottom = pieces_box(pieces)
        if bottom - top <= max_height and left >= 0 and right <= width:
            if not kit.cut:
                return pieces, True, kit
            fallback = fallback or (pieces, kit)
    if fallback:
        return fallback[0], False, fallback[1]
    return pieces, False, kit


def least_height(card: dict, width: int, colors: dict) -> int:
    """The least height the card needs to fit with readable text: its height at the smallest size where
    none of its text is cut short (or, if it's cut at every size, at its smallest size)."""
    module = card_types()[card["type"]]
    keys = {key for key, _ in card_elements(card)}
    heights = []
    for scale in reversed(card_scales(card)):   # smallest first
        kit = Kit(width, scale, colors)
        pieces = [p for p in module.draw(card["content"], used_layout(card), kit) if p and p.key in keys]
        if not pieces:
            return 0
        left, top, right, bottom = pieces_box(pieces)
        heights.append(int(bottom - top + 0.999))
        if not kit.cut and left >= 0 and right <= width:
            return heights[-1]
    return heights[0]


def fits(card: dict, width: int, max_height: int, colors: dict) -> bool:
    """Whether the card fits width × max_height at one of its drawn sizes, with none of its text cut short
    and without being shrunk as a last resort (which can make its text too small to read on a phone).
    Used by app/autoproduce.py and the renderer."""
    return draw_scaled(card, width, max_height, colors)[1]


def cut_text(card: dict, width: int, max_height: int, colors: dict) -> list[str]:
    """The card's text that gets cut short ("…") as it's drawn in width × max_height."""
    _, _, kit = draw_scaled(card, width, max_height, colors)
    return list(dict.fromkeys(kit.cut)) if kit else []


def shrink_factor(card: dict, width: int, max_height: int, colors: dict) -> float:
    """How much the card is shrunk as a last resort to fit width × max_height (1: not at all)."""
    pieces, fitted, _ = draw_scaled(card, width, max_height, colors)
    if not pieces:
        return 1.0
    left, top, right, bottom = pieces_box(pieces)
    return min(1.0, max_height / max(1, bottom - top), width / max(1, right - min(0, left)))


def text_size(card: dict, width: int, max_height: int, colors: dict) -> int | None:
    """The card's smallest font size, in pixels, as it ends up in width × max_height (after any last-resort
    shrinking). None if the card has no text."""
    _, _, kit = draw_scaled(card, width, max_height, colors)
    if not kit or kit.smallest is None:
        return None
    return int(kit.smallest * shrink_factor(card, width, max_height, colors))


def letter_height(card: dict, width: int, max_height: int, colors: dict) -> int | None:
    """How tall the card's smallest capital letters are, in pixels, as it ends up in width × max_height
    (after any last-resort shrinking): what drawing.MIN_TEXT is about. None if the card has no text."""
    _, _, kit = draw_scaled(card, width, max_height, colors)
    if not kit or kit.shortest_caps is None:
        return None
    return int(kit.shortest_caps * shrink_factor(card, width, max_height, colors))


def prepare(card: dict, width: int, max_height: int, colors: dict) -> tuple[list[Piece], int]:
    """Draw a card's parts so that together they fit in width × max_height. Returns (pieces, height).
    Tries the biggest size first, then smaller sizes; as a last resort shrinks the finished pieces."""
    pieces, _, _ = draw_scaled(card, width, max_height, colors)
    if not pieces:
        return [], 0
    left, top, right, bottom = pieces_box(pieces)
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
