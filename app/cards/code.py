"""Code editor card: a file name, some code, and an optional badge ("✓ Bug fixed").

Layouts: an editor window (like the reference's #1), a terminal, or before/after (the old code
faded on top, the new code below). Elements: each code line, then the badge
(before/after starts with the whole "before" panel).

Syntax colors are simple (keywords, function names, strings, numbers, comments) and every one of
them is a theme color or a blend of two theme colors.
"""

import re

from PIL import ImageDraw

from app.cards import piece

NAME = "Code editor"
DESCRIPTION = "Code in an editor window or terminal, with an optional badge. Or before/after."
FIELDS = [
    {"key": "file", "label": "File name", "kind": "text", "placeholder": "average.py"},
    {"key": "code", "label": "Code (one line per row; spaces at the start are kept)", "kind": "lines",
     "keep_indent": True, "max_rows": 14, "placeholder": "def average(nums):\n    return sum(nums) / len(nums)"},
    {"key": "badge", "label": "Badge (optional)", "kind": "text", "placeholder": "Bug fixed"},
    {"key": "before", "label": "Before code (optional: fills the Before/after layout)", "kind": "lines",
     "keep_indent": True, "max_rows": 8, "placeholder": "def average(nums):\n    return sum(nums) / len(nums)"},
]
LAYOUTS = [("editor", "Editor window"), ("terminal", "Terminal"), ("before_after", "Before / after")]
ENTRANCE = "type-on"
ENTRANCES = ("type-on", "wipe", "fade")
# Code at a phone-readable size (capitals 44 px tall) fits about 20 characters a line: keep lines short.
SAMPLE = {
    "file": "average.py",
    "code": ["def average(xs):", "    if not xs:", "        return 0", "    n = len(xs)", "    return sum(xs)/n"],
    "badge": "Bug fixed",
    "before": [],
}
# Examples for layouts the main sample doesn't fill (used by the tests, so every layout gets drawn).
# Before / after is two windows: at a readable size it suits a short fix, like this one.
LAYOUT_SAMPLES = {"before_after": {"file": "check.py", "code": ["if xs is None:"], "badge": "Bug fixed",
                                   "before": ["if xs == None:"]}}

CODE_SIZE, MIN_CODE_SIZE, LINE_HEIGHT = 33, 20, 1.55
PAD, BAR, RADIUS = 40, 64, 22

KEYWORDS = set("""def return if elif else not and or in is for while import from as class try except finally
with lambda yield pass break continue raise async await const let var function new this true false null
undefined True False None print echo export default switch case""".split())
TOKEN = re.compile(r"(?P<comment>#.*|//.*)|(?P<string>\"[^\"]*\"?|'[^']*'?|`[^`]*`?)"
                   r"|(?P<number>\b\d+(?:\.\d+)?\b)|(?P<name>[A-Za-z_][A-Za-z0-9_]*)|(?P<other>\s+|.)")


def layout_fits(content: dict, layout: str) -> bool:
    has_before = any(line.strip() for line in content["before"])
    return has_before if layout == "before_after" else not has_before


def code_lines(content: dict) -> list[tuple[int, str]]:
    return [(i, line) for i, line in enumerate(content["code"]) if line.strip()]


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = []
    if layout == "before_after" and any(line.strip() for line in content["before"]):
        out.append(("before", "Before code"))
    out += [(f"line-{i}", f"Line {i + 1}: {line.strip()[:32]}") for i, line in code_lines(content)]
    if content["badge"]:
        out.append(("badge", f"Badge: {content['badge']}"))
    return out


def syntax_colors(kit) -> dict:
    return {
        "keyword": kit.color("accent"),
        "function": kit.mixed("glow_2", "text", 0.55),
        "string": kit.color("success"),
        "number": kit.mixed("accent", "success", 0.5),
        "comment": kit.mixed("success", "muted", 0.4),
        "other": kit.color("text"),
    }


def colored_parts(line: str, colors: dict) -> list[tuple[str, tuple]]:
    """Split a line of code into (text, color) parts."""
    parts = []
    for match in TOKEN.finditer(line):
        kind, text = match.lastgroup, match.group()
        if kind == "name":
            rest = line[match.end():].lstrip()
            kind = "keyword" if text in KEYWORDS else ("function" if rest.startswith("(") else "other")
        parts.append((text, colors[kind]))
    return parts


def code_size(kit, lines: list[str], max_width: float) -> float:
    """The largest code size (up to normal) at which the longest line fits."""
    longest = max(lines, key=len, default="")
    size = CODE_SIZE
    while size > MIN_CODE_SIZE and kit.length(longest, "code", size) > max_width:
        size -= 1
    return size


def draw_line(kit, line: str, size: float, max_width: float, colors: dict | None, plain=None):
    """One line of code on its own tile. `colors` for syntax colors, or `plain` for one color."""
    line = kit.shorten(line, "code", size, max_width)
    canvas = kit.canvas(max_width, kit.px("code", size) * LINE_HEIGHT)
    draw = ImageDraw.Draw(canvas)
    baseline = canvas.height / 2 + kit.cap_height("code", size) / 2
    x = 0.0
    for text, color in (colored_parts(line, colors) if colors else [(line, plain)]):
        x += kit.text(draw, x, baseline, text, "code", size, color)
    return canvas


def bar_height(kit) -> float:
    """The title bar's height: taller when its text is held at the readable minimum."""
    return max(kit.u(BAR), kit.px("card", 26) * 1.35)


def window(kit, width: float, height: float, title: str, dark: bool, label: str = ""):
    """The window: rounded box, a title bar with three dots, and the title in the middle (or just after the
    dots, if a label in the top-right corner leaves no room for it in the middle)."""
    surface = kit.mixed("card_surface", "outline", 0.55) if dark else kit.color("card_surface")
    canvas = kit.box(width, height, kit.u(RADIUS), fill=surface, outline=kit.color("card_border"))
    draw = ImageDraw.Draw(canvas)
    bar = bar_height(kit)
    draw.line((kit.u(2), bar, width - kit.u(3), bar), fill=kit.color("card_border"), width=kit.u(2))
    for i, color in enumerate([kit.color("accent"), kit.mixed("accent", "success", 0.5), kit.color("success")]):
        cx, r = kit.u(PAD) + i * kit.u(28), kit.u(8)
        draw.ellipse((cx - r, bar / 2 - r, cx + r, bar / 2 + r), fill=color)
    if title:
        dots_end = kit.u(PAD) + 2 * kit.u(28) + kit.u(8) + kit.u(20)
        label_w = kit.length(label, "card_bold", 22) + kit.u(PAD) + kit.u(20) if label else 0
        side = max(dots_end, label_w, kit.u(120))
        if kit.length(title, "card", 26) <= width - 2 * side:
            draw.text((width / 2, bar / 2), title, font=kit.font("card", 26), fill=kit.color("muted"), anchor="mm")
        else:
            title = kit.shorten(title, "card", 26, width - dots_end - max(label_w, kit.u(PAD)))
            draw.text((dots_end, bar / 2), title, font=kit.font("card", 26), fill=kit.color("muted"), anchor="lm")
    return canvas


def _badge(kit, text: str):
    """A green pill with a check mark and the badge text."""
    size = 34
    height = max(kit.u(76), kit.px("card_bold", size) * 1.45)
    text = kit.shorten(text, "card_bold", size, kit.width * 0.6)
    width = kit.length(text, "card_bold", size) + kit.u(48) + kit.u(48) + kit.u(10)
    canvas = kit.box(width, height, height / 2, fill=kit.color("success"))
    draw = ImageDraw.Draw(canvas)
    kit.icon(draw, kit.u(28) + kit.u(20), height / 2, "check", 36, kit.on("success"))
    kit.text(draw, kit.u(28) + kit.u(48), height / 2 + kit.cap_height("card_bold", size) / 2, text, "card_bold",
             size, kit.on("success"))
    return canvas


def draw_panel(kit, content, lines: list[tuple[int, str]], top: float, title: str, dark: bool,
               colors: dict | None, plain=None, key_for=lambda i: f"line-{i}", frame_key=None, label=None):
    """A window holding code lines. Returns (pieces, bottom)."""
    width = kit.width
    inner = width - 2 * kit.u(PAD)
    size = code_size(kit, [l for _, l in lines], inner)
    line_h = kit.px("code", size) * LINE_HEIGHT
    body_top = bar_height(kit) + kit.u(PAD) * 0.45
    height = body_top + line_h * len(lines) + kit.u(PAD) * 0.6
    pieces = []
    frame = window(kit, width, height, title, dark, label[0] if label else "")
    if label:  # (text, color), e.g. ("AFTER", green)
        ImageDraw.Draw(frame).text((width - kit.u(PAD), bar_height(kit) / 2), label[0], font=kit.font("card_bold", 22),
                                   fill=label[1], anchor="rm")
    pieces.append(piece(frame_key or key_for(lines[0][0]), frame, 0, top, frame=True))
    for row, (i, line) in enumerate(lines):
        tile = draw_line(kit, line, size, inner, colors, plain)
        pieces.append(piece(key_for(i), tile, kit.u(PAD), top + body_top + row * line_h))
    return pieces, top + height


def draw(content: dict, layout: str, kit) -> list:
    lines = code_lines(content)
    colors = syntax_colors(kit)
    pieces, bottom = [], 0.0
    if layout == "before_after" and any(l.strip() for l in content["before"]):
        before = [(i, l) for i, l in enumerate(content["before"]) if l.strip()]
        canvas = kit.canvas(kit.width, 2000)
        panel, before_bottom = draw_panel(kit, content, before, 0, content["file"], False, None,
                                          plain=kit.color("muted"), key_for=lambda i: "before",
                                          label=("BEFORE", kit.color("muted")))
        for p in panel:  # the whole "before" panel is one element: flatten it onto one canvas
            canvas.alpha_composite(p.image, (round(p.x), round(p.y)))
        # An arrow pointing down to the new code.
        draw = ImageDraw.Draw(canvas)
        kit.icon(draw, kit.width / 2, before_bottom + kit.u(32), "arrow-down", 44, kit.color("accent"))
        pieces.append(piece("before", canvas))
        bottom = before_bottom + kit.u(64)
        if lines:
            after, bottom = draw_panel(kit, content, lines, bottom, content["file"], False, colors,
                                       label=("AFTER", kit.color("success")))
            pieces += after
    elif lines:
        dark = layout == "terminal"
        title = content["file"] or ("Terminal" if dark else "")
        if dark:
            # Terminal: "$ command" lines in the text color with a green prompt; output lines muted.
            width = kit.width
            inner = width - 2 * kit.u(PAD)
            size = code_size(kit, [l for _, l in lines], inner)
            panel, bottom = draw_panel(kit, content, lines, 0, title, True, None, plain=kit.color("muted"))
            pieces += [p for p in panel if p.frame]
            line_h = kit.px("code", size) * LINE_HEIGHT
            body_top = bar_height(kit) + kit.u(PAD) * 0.45
            for row, (i, line) in enumerate(lines):
                command = line.lstrip().startswith("$")
                tile = kit.canvas(inner, line_h)
                draw = ImageDraw.Draw(tile)
                baseline = line_h / 2 + kit.cap_height("code", size) / 2
                text = kit.shorten(line, "code", size, inner)
                if command:
                    prompt, rest = text.split("$", 1)
                    x = kit.text(draw, 0, baseline, prompt + "$", "code", size, kit.color("success"))
                    kit.text(draw, x, baseline, rest, "code", size, kit.color("text"))
                else:
                    kit.text(draw, 0, baseline, text, "code", size, kit.color("muted"))
                pieces.append(piece(f"line-{i}", tile, kit.u(PAD), body_top + row * line_h))
        else:
            panel, bottom = draw_panel(kit, content, lines, 0, title, False, colors)
            pieces += panel
    if content["badge"]:
        tile = _badge(kit, content["badge"])
        # The badge sits on the window's bottom-right corner, just over its edge (not over the last code line).
        y = bottom - kit.u(28) if bottom else 0
        pieces.append(piece("badge", tile, kit.width - tile.width - kit.u(PAD) / 2, y))
    return pieces
