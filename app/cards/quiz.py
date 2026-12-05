"""Quiz card: a question, a few answers, and the right one lighting up green with a check.

Like the reference's #2 ("QUICK CHECK · What stops a recursive call?" under the chat).
Layouts: a list of answers in a panel, a 2×2 grid of answer boxes, or two big side-by-side buttons
(true / false). Elements: the question, each answer, then the reveal of the right one.
"""

from PIL import ImageDraw

from app.cards import piece

NAME = "Quiz"
DESCRIPTION = "A quick question with answers; the right one lights up."
FIELDS = [
    {"key": "label", "label": "Small label (optional)", "kind": "text", "placeholder": "Quick check"},
    {"key": "question", "label": "Question", "kind": "text", "placeholder": "What stops a recursive call?"},
    {"key": "options", "label": "Answers (one per row, up to 4)", "kind": "lines", "max_rows": 4,
     "placeholder": "A base case\nA for loop"},
    {"key": "answer", "label": "Right answer", "kind": "choice", "default": "1",
     "options": [["1", "1st answer"], ["2", "2nd answer"], ["3", "3rd answer"], ["4", "4th answer"],
                 ["none", "Don't reveal it"]]},
]
LAYOUTS = [("list", "List"), ("grid", "2×2 grid"), ("true_false", "Two big buttons (true / false)")]
ENTRANCE = "pop"
ENTRANCES = ("pop", "slide-up", "fade")
SAMPLE = {"label": "Quick check", "question": "What stops a recursive call?",
          "options": ["A base case", "A for loop"], "answer": "1"}
LAYOUT_SAMPLES = {
    "grid": {"label": "Quick check", "question": "Which one is a Python list?",
             "options": ["(1, 2)", "[1, 2]", "{1, 2}", "'1, 2'"], "answer": "2"},
    "true_false": {"label": "True or false?", "question": "Every recursive function needs a base case.",
                   "options": ["True", "False"], "answer": "1"},
}

LETTERS = "ABCD"
TRUE_FALSE_MAX = 14   # longest answer the big true / false buttons suit (2 short lines at a readable size)
PAD = 36


def right_answer(content: dict) -> int | None:
    """Which answer is right (0-based), or None if it isn't revealed or there's no such answer."""
    if content["answer"] == "none":
        return None
    index = int(content["answer"]) - 1
    return index if index < len(content["options"]) else None


def layout_fits(content: dict, layout: str) -> bool:
    count = len(content["options"])
    if layout == "grid":
        return count in (3, 4)
    if layout == "true_false":   # two big buttons, side by side: for short answers like "True" / "False"
        return count == 2 and all(len(o) <= TRUE_FALSE_MAX for o in content["options"])
    return True


def shown_options(content: dict, layout: str) -> list[str]:
    return content["options"][:2] if layout == "true_false" else content["options"]


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = [("question", f"Question: {content['question'][:32]}")] if content["question"] or content["label"] else []
    options = shown_options(content, layout)
    out += [(f"option-{i}", f"Answer {LETTERS[i]}: {o[:28]}") for i, o in enumerate(options)]
    right = right_answer(content)
    if right is not None and right < len(options):
        out.append(("answer", f"Reveal: {options[right][:28]}"))
    return out


def said(content: dict, layout: str) -> dict:
    """Parts you'd say out loud, so each appears as you say it."""
    out = {"question": content["question"]} if content["question"] else {}
    out.update({f"option-{i}": o for i, o in enumerate(shown_options(content, layout))})
    return out


def question_block(kit, content: dict, width: float, size: float, kind: str, align: str = "left"):
    """The small label and the question, on one tile (None if both are empty)."""
    label = content["label"].upper()
    lines = kit.first_lines(content["question"], kind, size, width, 3) if content["question"] else []
    line_h = kit.px(kind, size) * 1.25
    label_h = kit.px("card_bold", 22) * 1.3 if label else 0
    tile = kit.canvas(width, label_h + line_h * len(lines) + kit.u(6))
    draw = ImageDraw.Draw(tile)
    if label:
        label = kit.shorten(label, "card_bold", 22, width)
        x = 0 if align == "left" else (width - kit.length(label, "card_bold", 22)) / 2
        kit.text(draw, x, kit.cap_height("card_bold", 22) + kit.u(2), label, "card_bold", 22, kit.color("accent"))
    for row, line in enumerate(lines):
        line = kit.shorten(line, kind, size, width)
        x = 0 if align == "left" else (width - kit.length(line, kind, size)) / 2
        kit.text(draw, x, label_h + row * line_h + kit.cap_height(kind, size) + kit.px(kind, size) * 0.1, line, kind, size,
                 kit.color("text"))
    return tile if (label or lines) else None


ROW_SIZE, BOX_SIZE, BIG_SIZE = 31, 32, 54   # answer text: list rows, grid boxes, big true/false buttons


def answer_lines(kit, text: str, style: str, width: float, right: bool) -> tuple[list[str], str, float]:
    """An answer's text wrapped for its box (up to 2 lines): (lines, font kind, size)."""
    if style == "row":
        kind, size = ("card_bold" if right else "card"), ROW_SIZE
        room = width - kit.u(28) - kit.length("A)  ", "card_bold", size) - kit.u(44) - kit.u(28)
    else:
        kind, size = ("title", BIG_SIZE) if style == "big" else ("card_bold", BOX_SIZE)
        room = width - kit.u(40)
    lines = kit.first_lines(text, kind, size, room, 2)
    return [kit.shorten(l, kind, size, room) for l in lines], kind, size


def option_height(kit, text: str, style: str, width: float, least: float) -> float:
    """How tall an answer's box must be: `least`, or more if its text wraps (or is held at the readable minimum)."""
    lines, kind, size = answer_lines(kit, text, style, width, True)
    extra = kit.u(26) + kit.u(46) if style == "big" else kit.u(24) + (kit.u(30) if style == "box" else 0)
    return max(least, kit.px(kind, size) * 1.25 * len(lines) + extra)


def option_box(kit, text: str, letter: str, width: float, height: float, right: bool, style: str):
    """One answer. `right` draws it revealed: green edge, a tint, and a check mark.
    style "row" (letter + text, up to 2 lines), "box" (centered, up to 2 lines), or "big" (large centered text)."""
    if right:
        fill, outline, line = kit.mixed("card_surface", "success", 0.2), kit.color("success"), 3
    else:
        fill, outline, line = kit.mixed("card_surface", "background", 0.35), kit.color("card_border"), 2
    tile = kit.box(width, height, kit.u(16), fill=fill, outline=outline, line=kit.u(line))
    draw = ImageDraw.Draw(tile)
    lines, kind, size = answer_lines(kit, text, style, width, right)
    line_h = kit.px(kind, size) * 1.25
    if style == "row":
        prefix = f"{letter})  "
        top = height / 2 - line_h * len(lines) / 2
        first = top + (line_h + kit.cap_height("card", size)) / 2
        x = kit.u(28) + kit.text(draw, kit.u(28), first, prefix, "card_bold", size,
                                 kit.color("success") if right else kit.color("muted"))
        for row, l in enumerate(lines):
            kit.text(draw, x, first + row * line_h, l, kind, size, kit.color("text"))
        if right:
            kit.icon(draw, width - kit.u(28) - kit.u(22), height / 2, "check", 36, kit.color("success"))
    else:
        big = style == "big"
        top = height / 2 - line_h * len(lines) / 2 + (kit.u(26) if big and right else 0)
        for row, l in enumerate(lines):
            x = (width - kit.length(l, kind, size)) / 2
            kit.text(draw, x, top + row * line_h + (line_h + kit.cap_height(kind, size)) / 2, l, kind, size,
                     kit.color("text"))
        if not big:
            draw.text((kit.u(20), kit.u(16)), letter, font=kit.font("card_bold", 22),
                      fill=kit.color("success") if right else kit.color("muted"), anchor="lt")
        if right:
            cy = kit.u(46) if big else kit.u(30)
            kit.icon(draw, width - kit.u(34) if not big else width / 2, cy, "circle-check", 40 if big else 32,
                     kit.color("success"))
    return tile


def draw(content: dict, layout: str, kit) -> list:
    options = shown_options(content, layout)
    right = right_answer(content)
    if layout == "list":
        return draw_list(content, options, right, kit)
    pieces, width = [], kit.width
    align = "center" if layout == "true_false" else "left"
    block = question_block(kit, content, width, 50 if layout == "true_false" else 44, "title", align)
    y = 0.0
    if block:
        pieces.append(piece("question", block, 0, 0))
        y = block.height + kit.u(30)
    gap = kit.u(20)
    cols = 2
    box_w = (width - gap) / cols
    style = "big" if layout == "true_false" else "box"
    box_h = max(option_height(kit, text, style, box_w, kit.u(190) if layout == "true_false" else kit.u(150))
                for text in options) if options else 0
    for i, text in enumerate(options):
        x, row_y = (i % cols) * (box_w + gap), y + (i // cols) * (box_h + gap)
        pieces.append(piece(f"option-{i}", option_box(kit, text, LETTERS[i], box_w, box_h, False, style), x, row_y))
        if i == right:
            pieces.append(piece("answer", option_box(kit, text, LETTERS[i], box_w, box_h, True, style), x, row_y))
    return pieces


def draw_list(content: dict, options: list[str], right: int | None, kit) -> list:
    """The reference's look: everything in one panel, answers as rows."""
    width, pad = kit.width, kit.u(PAD)
    inner = width - 2 * pad
    block = question_block(kit, content, inner, 38, "card_bold")
    row_h, gap = max([option_height(kit, text, "row", inner, kit.u(78)) for text in options] or [0]), kit.u(14)
    y = pad
    parts = []
    if block:
        parts.append(("question", block, y))
        y += block.height + kit.u(18)
    for i, text in enumerate(options):
        parts.append((f"option-{i}", option_box(kit, text, LETTERS[i], inner, row_h, False, "row"), y))
        if i == right:
            parts.append(("answer", option_box(kit, text, LETTERS[i], inner, row_h, True, "row"), y))
        y += row_h + gap
    if not parts:
        return []
    height = y - gap + pad
    panel = kit.box(width, height, kit.u(22), fill=kit.color("card_surface"), outline=kit.color("card_border"))
    return [piece(parts[0][0], panel, 0, 0, frame=True)] + [piece(key, tile, pad, top) for key, tile, top in parts]
