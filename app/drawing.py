"""Drawing helpers shared by the video layers (render.py) and the illustration cards (app/cards/).

Fonts, text, rounded boxes, Lucide icons, and mixing theme colors. Nothing here picks a color by
itself: every color is passed in, and in the app they all come from the theme.
"""

import json
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from app import motion, projects

FONTS_DIR = projects.REPO_DIR / "assets" / "fonts"

# Brand constants: the same in every video. Colors come from the theme.
FONT_FILES = {
    "number": ("Poppins-ExtraBold.ttf", None),   # the big "#3"
    "title": ("Poppins-Bold.ttf", None),         # section titles and names; card headlines
    "caption": ("Poppins-Bold.ttf", None),       # word-by-word captions
    "label": ("Inter-Variable.ttf", "Medium"),   # the series label in the top pill
    "card": ("Inter-Variable.ttf", "Regular"),   # card text
    "card_bold": ("Inter-Variable.ttf", "SemiBold"),  # card labels and emphasis
    "code": ("JetBrainsMono-Variable.ttf", "Regular"),  # code on cards
    "icon": ("lucide.ttf", None),                # Lucide line icons, looked up by name
}


# ---------- Fonts and text ----------

@lru_cache(maxsize=256)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    file, variation = FONT_FILES[kind]
    loaded = ImageFont.truetype(str(FONTS_DIR / file), max(1, int(size)))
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


def shorten(text: str, kind: str, size: int, max_width: float) -> str:
    """The text, cut short with "…" if it's wider than max_width."""
    if font(kind, size).getlength(text) <= max_width:
        return text
    while text and font(kind, size).getlength(text + "…") > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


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


def luminance(color: tuple[int, int, int]) -> float:
    """How bright a color looks to the eye (0 = black, 1 = white), as the web's contrast rules measure it."""
    def channel(v: int) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(v) for v in color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """The contrast ratio of two colors, from 1 (the same) to 21 (black on white). 4.5 or more reads well."""
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def rgba(color: tuple[int, int, int], alpha: float = 1.0) -> tuple[int, int, int, int]:
    return (*color, round(255 * motion.clamp(alpha)))


def mix(a: tuple[int, int, int], b: tuple[int, int, int], share_of_b: float) -> tuple[int, int, int]:
    """A blend of two theme colors (0 = all a, 1 = all b). Still a theme color: it moves with the palette."""
    return tuple(round(x + (y - x) * share_of_b) for x, y in zip(a, b))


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


# ---------- Icons (Lucide) ----------

@lru_cache(maxsize=1)
def icon_codepoints() -> dict[str, int]:
    return json.loads((FONTS_DIR / "lucide-codepoints.json").read_text(encoding="utf-8"))


def icon_names() -> list[str]:
    return sorted(icon_codepoints())


def is_icon(name: str) -> bool:
    return isinstance(name, str) and name.strip().lower() in icon_codepoints()


# ---------- A small toolbox handed to every card's draw function ----------

MIN_TEXT = 44   # the smallest card text: capital letters at least this tall, in pixels on the 1080-wide video
# Measured on the letters themselves, not the font size: a "44 px" font draws capitals only ~32 px tall,
# which looked small on a phone (review of 2026-12-05). In these fonts that means a ~61 px font.


def cap_height(kind: str, size: int) -> int:
    """How tall a capital letter is, in pixels, in this font at this size."""
    return -font(kind, size).getbbox("H", anchor="ls")[1]


@lru_cache(maxsize=None)
def min_size(kind: str) -> int:
    """The smallest font size (pixels) whose capital letters are at least MIN_TEXT tall."""
    size = MIN_TEXT
    while cap_height(kind, size) < MIN_TEXT:
        size += 1
    return size


class Kit:
    """What a card needs to draw itself: the width it has, a size multiplier, the theme's colors,
    and helpers that make small transparent images ("tiles") of text, boxes and icons.

    Sizes in card files are written for the normal size; `u(...)` scales them, so the engine can
    draw a card bigger or smaller to suit the space it has.
    Text is never drawn with capitals shorter than MIN_TEXT pixels (readable on a phone), whatever the scale.
    `smallest` remembers the smallest font size this kit drew and `shortest_caps` its shortest capital
    letters (both in pixels), and `cut` any text it had to cut short, so the engine can check them.
    """

    def __init__(self, width: int, scale: float, colors: dict):
        self.width = width
        self.scale = scale
        self.colors = colors
        self.smallest = None
        self.shortest_caps = None
        self.cut = []   # text that had to be cut short ("…") to fit

    def u(self, size: float) -> int:
        return max(1, round(size * self.scale))

    def px(self, kind: str, size: float) -> int:
        """The font size text of this kind is drawn at: scaled, and never so small that its capitals are
        shorter than MIN_TEXT (icons excepted)."""
        return self.u(size) if kind == "icon" else max(min_size(kind), self.u(size))

    def on(self, fill: str):
        """The color for text or an icon drawn on a fill of theme color `fill`: the theme's text color or its
        dark outline color, whichever stands out more (light text on a light accent is hard to read)."""
        best = max(("text", "outline"), key=lambda name: contrast(self.colors[name], self.colors[fill]))
        return self.color(best)

    def color(self, name: str, alpha: float = 1.0):
        return rgba(self.colors[name], alpha)

    def mixed(self, a: str, b: str, share_of_b: float, alpha: float = 1.0):
        return rgba(mix(self.colors[a], self.colors[b], share_of_b), alpha)

    def font(self, kind: str, size: float):
        """The font to draw with (so it counts toward `smallest`)."""
        px = self.px(kind, size)
        if kind != "icon":
            letters = cap_height(kind, px)
            self.smallest = px if self.smallest is None else min(self.smallest, px)
            self.shortest_caps = letters if self.shortest_caps is None else min(self.shortest_caps, letters)
        return font(kind, px)

    def length(self, text: str, kind: str, size: float) -> float:
        return font(kind, self.px(kind, size)).getlength(text)

    def wrap(self, text: str, kind: str, size: float, max_width: float) -> list[str]:
        return wrap(text, kind, self.px(kind, size), max_width)

    def first_lines(self, text: str, kind: str, size: float, max_width: float, most: int) -> list[str]:
        """The text wrapped to max_width, at most `most` lines; anything left over is remembered in `cut`."""
        lines = self.wrap(text, kind, size, max_width)
        if len(lines) > most:
            self.cut.append(text)
        return lines[:most]

    def shorten(self, text: str, kind: str, size: float, max_width: float) -> str:
        """The text, cut short with "…" if it's wider than max_width (and remembered in `cut`)."""
        short = shorten(text, kind, self.px(kind, size), max_width)
        if short != text:
            self.cut.append(text)
        return short

    def canvas(self, width: float, height: float) -> Image.Image:
        return Image.new("RGBA", (max(1, round(width)), max(1, round(height))), (0, 0, 0, 0))

    def box(self, width: float, height: float, radius: float, fill=None, outline=None, line: float = 2) -> Image.Image:
        """A rounded rectangle on its own tile. `fill` and `outline` are RGBA colors (from kit.color)."""
        tile = self.canvas(width, height)
        ImageDraw.Draw(tile).rounded_rectangle((0, 0, tile.width - 1, tile.height - 1), radius=round(radius),
                                               fill=fill, outline=outline, width=max(1, round(line)) if outline else 0)
        return tile

    def text(self, draw: ImageDraw.ImageDraw, x: float, baseline: float, text: str, kind: str, size: float, fill) -> float:
        """Draw text with its left end at (x, baseline). Returns its width."""
        f = self.font(kind, size)
        draw.text((round(x), round(baseline)), text, font=f, fill=fill, anchor="ls")
        return f.getlength(text)

    def icon(self, draw: ImageDraw.ImageDraw, cx: float, cy: float, name: str, size: float, fill) -> bool:
        """Draw a Lucide icon centered on (cx, cy). Unknown names draw nothing. Returns whether it drew."""
        name = (name or "").strip().lower()
        if name not in icon_codepoints():
            return False
        draw.text((round(cx), round(cy)), chr(icon_codepoints()[name]), font=font("icon", self.u(size)),
                  fill=fill, anchor="mm")
        return True

    def cap_height(self, kind: str, size: float) -> int:
        """How tall a capital letter is: used to center text vertically in boxes."""
        return cap_height(kind, self.px(kind, size))
