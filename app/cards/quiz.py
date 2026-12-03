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
    if layout == "true_false":
        return count == 2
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
    lines = kit.wrap(content["question"], kind, size, width)[:3] if content["question"] else []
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


def option_box(kit, text: str, letter: str, width: float, height: float, right: bool, style: str):
    """One answer. `right` draws it revealed: green edge, a tint, and a check mark.
    style "row" (letter + text on one line), "box" (centered, up to 2 lines), or "big" (large centered text)."""
    if right:
        fill, outline, line = kit.mixed("card_surface", "success", 0.2), kit.color("success"), 3
    else:
        fill, outline, line = kit.mixed("card_surface", "background", 0.35), kit.color("card_border"), 2
    tile = kit.box(width, height, kit.u(16), fill=fill, outline=outline, line=kit.u(line))
    draw = ImageDraw.Draw(tile)
    check = kit.u(44) if right else 0
    if style == "row":
        size = 31
        prefix = f"{letter})  "
        kind = "card_bold" if right else "card"
        room = width - kit.u(28) - kit.length(prefix, "card_bold", size) - check - kit.u(28)
        baseline = height / 2 + kit.cap_height("card", size) / 2
        x = kit.u(28) + kit.text(draw, kit.u(28), baseline, prefix, "card_bold", size,
                                 kit.color("success") if right else kit.color("muted"))
        kit.text(draw, x, baseline, kit.shorten(text, kind, size, room), kind, size, kit.color("text"))
        if right:
            kit.icon(draw, width - kit.u(28) - check / 2, height / 2, "check", 36, kit.color("success"))
    else:
        big = style == "big"
        kind, size = ("title", 54) if big else ("card_bold", 32)
        lines = kit.wrap(text, kind, size, width - kit.u(40))[:2] if not big else [text]
        lines = [kit.shorten(l, kind, size, width - kit.u(40)) for l in lines]
        line_h = kit.px(kind, size) * 1.25
        top = height / 2 - line_h * len(lines) / 2 + (kit.u(26) if big and right else 0)
        for row, line in enumerate(lines):
            x = (width - kit.length(line, kind, size)) / 2
            kit.text(draw, x, top + row * line_h + (line_h + kit.cap_height(kind, size)) / 2, line, kind, size,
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
    box_h = kit.u(190) if layout == "true_false" else kit.u(150)
    style = "big" if layout == "true_false" else "box"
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
    row_h, gap = kit.u(78), kit.u(14)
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
