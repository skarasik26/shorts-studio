"""Headline card: big text with one highlighted word (or phrase), and optional numbered circles or chips.

Like the reference's Hook: "5 ways to actually use" with "Claude" in the accent color, and ①②③④⑤ under it.
Elements: the headline in short phrases (up to 3 words, split after punctuation), so it builds up as you
say it; the highlighted word(s); then each circle or chip. The first phrase is "text", the next ones
"text-1", "text-2", ... Each phrase and the highlight appear as you say them (see `said`).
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
MAX_SCALE = 1.1          # the headline is already big: it doesn't grow much more
PHRASE_WORDS = 3         # the headline appears a few words at a time
PHRASE_END = tuple(".,:;!?…—")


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


def phrases(content: dict) -> list[list[int]]:
    """The headline's words outside the highlight, in short phrases: [[word index, ...], ...].
    A phrase ends after punctuation, at the highlight, or after PHRASE_WORDS words."""
    found, words = find_highlight(content), content["text"].split()
    lit = set(range(*found)) if found else set()
    groups, current = [], []
    for i, word in enumerate(words):
        if i in lit:
            if current:
                groups.append(current)
            current = []
            continue
        current.append(i)
        if len(current) >= PHRASE_WORDS or word.endswith(PHRASE_END):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    # A lone last word reads better joined to the phrase before it ("use / Claude every / day" → "every day").
    if len(groups) > 1 and len(groups[-1]) == 1 and groups[-2][-1] + 1 == groups[-1][0] \
            and not words[groups[-2][-1]].endswith(PHRASE_END) and len(groups[-2]) < PHRASE_WORDS + 1:
        last = groups.pop()   # take it off first: `groups[-2] += groups.pop()` would look up [-2] after the pop
        groups[-1] += last
    return groups


def phrase_key(n: int) -> str:
    return "text" if n == 0 else f"text-{n}"


def said(content: dict, layout: str) -> dict:
    """The phrases and the highlight, as you'd say them: each appears when you do."""
    words, found = content["text"].split(), find_highlight(content)
    out = {phrase_key(n): " ".join(words[i] for i in group) for n, group in enumerate(phrases(content))}
    if found:
        out["highlight"] = " ".join(words[found[0]:found[1]])
    if content["marks_style"] == "chips":  # chips are words ("A faster way"); numbered circles aren't said
        out.update({f"mark-{i}": mark for i, mark in enumerate(content["marks"])})
    return out


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    found, words = find_highlight(content), content["text"].split()
    out = []
    for n, group in enumerate(phrases(content)):
        out.append((phrase_key(n), "Headline: " + " ".join(words[i] for i in group)))
    # Keep the parts in reading order: the highlight goes where it sits in the headline.
    if found:
        before = sum(1 for group in phrases(content) if group[0] < found[0])
        out.insert(before, ("highlight", "Highlight: " + " ".join(words[found[0]:found[1]])))
    kind = "Circle" if content["marks_style"] == "circles" else "Chip"
    out += [(f"mark-{i}", f"{kind}: {mark}") for i, mark in enumerate(content["marks"])]
    return out


def flow(kit, words: list[tuple], size: float, max_width: float) -> list[list[tuple]]:
    """Wrap (word index, word, highlighted) items into lines that fit max_width."""
    lines, current = [], []
    for item in words:
        attempt = " ".join(w for _, w, _ in current + [item])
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
    groups = phrases(content)
    group_of = {i: n for n, group in enumerate(groups) for i in group}
    phrase_canvases = [kit.canvas(width, 1400) for _ in groups]
    lit_canvas = kit.canvas(width, 1400)
    normal, accent = kit.color("text"), kit.color("accent")
    y = 0.0

    def place_lines(lines, size, baseline_y):
        """Draw lines of (word index, word, highlighted) at a size; returns the next baseline."""
        space = kit.length(" ", "title", size)
        for line in lines:
            line_width = sum(kit.length(w, "title", size) for _, w, _ in line) + space * (len(line) - 1)
            x = 0 if align == "left" else (width - line_width) / 2
            baseline_y += kit.cap_height("title", size)
            for i, w, is_lit in line:
                canvas = lit_canvas if is_lit else phrase_canvases[group_of[i]]
                x += kit.text(ImageDraw.Draw(canvas), x, baseline_y, w, "title", size,
                              accent if is_lit else normal) + space
            baseline_y += kit.px("title", size) * (LINE_GAP - 0.72)
        return baseline_y

    if layout == "spotlight" and found and (found[0] == 0 or found[1] == len(words)):
        rest = [(i, w, False) for i, w in enumerate(words) if i not in lit]
        big = [(i, w, True) for i, w in enumerate(words) if i in lit]
        blocks = [big, rest] if found[0] == 0 else [rest, big]
        for block in blocks:
            if not block:
                continue
            size = HIGHLIGHT_SIZE if block[0][2] else TEXT_SIZE
            lines = fit_lines(kit, block, size, width, 3)
            y = place_lines(lines[0], lines[1], y)
            y += kit.u(14)
    else:
        lines = fit_lines(kit, [(i, w, i in lit) for i, w in enumerate(words)], TEXT_SIZE, width, 4)
        y = place_lines(lines[0], lines[1], y)

    pieces = [piece(phrase_key(n), canvas) for n, canvas in enumerate(phrase_canvases)]
    pieces.append(piece("highlight", lit_canvas))
    y += kit.u(56)
    pieces += draw_marks(content, kit, align, y)
    return pieces


def fit_lines(kit, words, size, width, max_lines):
    """Shrink the text until it fits in max_lines lines. Returns (lines, size)."""
    while True:
        lines = flow(kit, words, size, width)
        too_wide = any(kit.length(" ".join(w for _, w, _ in line), "title", size) > width for line in lines)
        if (len(lines) <= max_lines and not too_wide) or size <= 40:
            if len(lines) > max_lines:
                kit.cut.append(" ".join(w for line in lines for _, w, _ in line))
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
