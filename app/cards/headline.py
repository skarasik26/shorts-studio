"""Headline card: big text with one highlighted word (or phrase), and optional numbered circles or chips.

Like the reference's Hook: "5 ways to actually use" with "Claude" in the accent color, and ①②③④⑤ under it.
Elements: the headline, the highlighted word (so it can pop when you say it), then each circle or chip.
"""

from PIL import ImageDraw

from app.cards import piece

NAME = "Headline"
DESCRIPTION = "Big text with a highlighted word, and optional numbered circles or chips."
FIELDS = [
    {"key": "text", "label": "Headline", "kind": "text", "placeholder": "5 ways to actually use Claude"},
    {"key": "highlight", "label": "Highlighted word(s), taken from the headline", "kind": "text",
     "placeholder": "Claude"},
    {"key": "marks", "label": "Circles or chips under it (optional, one per row)", "kind": "lines",
     "placeholder": "1\n2\n3", "max_rows": 6},
    {"key": "marks_style", "label": "Show them as", "kind": "choice",
     "options": [["circles", "Numbered circles"], ["chips", "Chips"]], "default": "circles"},
]
LAYOUTS = [("spotlight", "Spotlight (highlight on its own line)"), ("center", "Centered"), ("left", "Left-aligned")]
ENTRANCE = "pop"
ENTRANCES = ("pop", "slide-up", "fade")
SAMPLE = {"text": "5 ways to actually use Claude", "highlight": "Claude",
          "marks": ["1", "2", "3", "4", "5"], "marks_style": "circles"}

TEXT_SIZE, HIGHLIGHT_SIZE, LINE_GAP = 116, 150, 1.14
CIRCLE, CHIP_TEXT = 100, 34


def bare(word: str) -> str:
    return "".join(ch for ch in word.lower() if ch.isalnum())


def find_highlight(content: dict) -> tuple[int, int] | None:
    """Where the highlighted words are in the headline: (first word, one past the last), or None."""
    words, wanted = content["text"].split(), [bare(w) for w in content["highlight"].split()]
    wanted = [w for w in wanted if w]
    for i in range(len(words) - len(wanted) + 1):
        if wanted and [bare(w) for w in words[i:i + len(wanted)]] == wanted:
            return i, i + len(wanted)
    return None


def layout_fits(content: dict, layout: str) -> bool:
    found = find_highlight(content)
    if layout == "spotlight":  # the highlight goes on its own line, so it must start or end the headline
        return bool(found) and (found[0] == 0 or found[1] == len(content["text"].split()))
    return True


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    found, words = find_highlight(content), content["text"].split()
    out = []
    if words and (not found or found[1] - found[0] < len(words)):
        out.append(("text", "Headline"))
    if found:
        out.append(("highlight", "Highlight: " + " ".join(words[found[0]:found[1]])))
    kind = "Circle" if content["marks_style"] == "circles" else "Chip"
    out += [(f"mark-{i}", f"{kind}: {mark}") for i, mark in enumerate(content["marks"])]
    return out


def flow(kit, words: list[tuple[str, bool]], size: float, max_width: float) -> list[list[tuple[str, bool]]]:
    """Wrap (word, highlighted) pairs into lines that fit max_width."""
    lines, current = [], []
    for item in words:
        attempt = " ".join(w for w, _ in current + [item])
        if current and kit.length(attempt, "title", size) > max_width:
            lines.append(current)
            current = []
        current.append(item)
    return lines + [current] if current else lines


def draw(content: dict, layout: str, kit) -> list:
    width = kit.width
    words = content["text"].split()
    found = find_highlight(content)
    lit = set(range(*found)) if found else set()
    align = "left" if layout == "left" else "center"
    normal_canvas, lit_canvas = kit.canvas(width, 1400), kit.canvas(width, 1400)
    normal, accent = kit.color("text"), kit.color("accent")
    y = 0.0

    def place_lines(lines, size, canvas_for, baseline_y):
        """Draw lines of (word, highlighted) at a size; returns the next baseline."""
        space = kit.length(" ", "title", size)
        for line in lines:
            line_width = sum(kit.length(w, "title", size) for w, _ in line) + space * (len(line) - 1)
            x = 0 if align == "left" else (width - line_width) / 2
            baseline_y += kit.cap_height("title", size)
            for w, is_lit in line:
                canvas = canvas_for(is_lit)
                x += kit.text(ImageDraw.Draw(canvas), x, baseline_y, w, "title", size,
                              accent if is_lit else normal) + space
            baseline_y += kit.u(size) * (LINE_GAP - 0.72)
        return baseline_y

    if layout == "spotlight" and found and (found[0] == 0 or found[1] == len(words)):
        rest = [(w, False) for i, w in enumerate(words) if i not in lit]
        big = [(w, True) for i, w in enumerate(words) if i in lit]
        blocks = [big, rest] if found[0] == 0 else [rest, big]
        for block in blocks:
            if not block:
                continue
            size = HIGHLIGHT_SIZE if block[0][1] else TEXT_SIZE
            lines = fit_lines(kit, block, size, width, 3)
            y = place_lines(lines[0], lines[1], lambda is_lit: lit_canvas if is_lit else normal_canvas, y)
            y += kit.u(14)
    else:
        lines = fit_lines(kit, [(w, i in lit) for i, w in enumerate(words)], TEXT_SIZE, width, 4)
        y = place_lines(lines[0], lines[1], lambda is_lit: lit_canvas if is_lit else normal_canvas, y)

    pieces = [piece("text", normal_canvas), piece("highlight", lit_canvas)]
    y += kit.u(56)
    pieces += draw_marks(content, kit, align, y)
    return pieces


def fit_lines(kit, words, size, width, max_lines):
    """Shrink the text until it fits in max_lines lines. Returns (lines, size)."""
    while True:
        lines = flow(kit, words, size, width)
        too_wide = any(kit.length(" ".join(w for w, _ in line), "title", size) > width for line in lines)
        if (len(lines) <= max_lines and not too_wide) or size <= 40:
            return lines[:max_lines], size
        size *= 0.92


def draw_marks(content: dict, kit, align: str, top: float) -> list:
    marks, width, pieces = content["marks"], kit.width, []
    if not marks:
        return pieces
    gap = kit.u(26)
    if content["marks_style"] == "circles":
        d = kit.u(CIRCLE)
        sizes = [d] * len(marks)
    else:
        sizes = [min(width, kit.length(kit.shorten(m, "card_bold", CHIP_TEXT, width - kit.u(64)), "card_bold", CHIP_TEXT)
                     + kit.u(64)) for m in marks]
    # Wrap the marks into rows that fit the width.
    rows, row = [], []
    for i, w in enumerate(sizes):
        if row and sum(sizes[j] for j in row) + gap * len(row) + w > width:
            rows.append(row)
            row = []
        row.append(i)
    rows.append(row)
    height = kit.u(CIRCLE) if content["marks_style"] == "circles" else kit.u(76)
    y = top
    for row in rows:
        row_width = sum(sizes[i] for i in row) + gap * (len(row) - 1)
        x = 0 if align == "left" else (width - row_width) / 2
        for i in row:
            canvas = kit.canvas(sizes[i], height)
            draw = ImageDraw.Draw(canvas)
            if content["marks_style"] == "circles":
                line = kit.u(4)
                draw.ellipse((line / 2, line / 2, sizes[i] - line / 2 - 1, height - line / 2 - 1),
                             outline=kit.color("accent"), width=line)
                label = kit.shorten(marks[i], "title", 40, sizes[i] - kit.u(20))
                draw.text((sizes[i] / 2, height / 2), label, font=kit.font("title", 40), fill=kit.color("text"), anchor="mm")
            else:
                canvas = kit.box(sizes[i], height, height / 2, fill=kit.color("card_surface"), outline=kit.color("card_border"))
                label = kit.shorten(marks[i], "card_bold", CHIP_TEXT, sizes[i] - kit.u(64))
                ImageDraw.Draw(canvas).text((sizes[i] / 2, height / 2), label, font=kit.font("card_bold", CHIP_TEXT),
                                            fill=kit.color("text"), anchor="mm")
            pieces.append(piece(f"mark-{i}", canvas, x, y))
            x += sizes[i] + gap
        y += height + gap
    return pieces
