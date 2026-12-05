"""Call to action card: what you want viewers to do next.

Like the reference's Outro: a big bookmark icon, "Save this", and "and try one today." under it.
Layouts: centered (big icon over big text), or a banner (icon in a circle beside the text, in a box).
Elements: the headline (with the icon: the card arrives with its headline, never as an empty box
with only an icon), then the subline. With no headline, the icon is its own element.
"""

from PIL import ImageDraw

from app.cards import piece
from app.drawing import is_icon

NAME = "Call to action"
DESCRIPTION = "What viewers should do next: an icon, a headline, and a line under it."
FIELDS = [
    {"key": "icon", "label": "Icon", "kind": "icon", "placeholder": "bookmark"},
    {"key": "headline", "label": "Headline", "kind": "text", "placeholder": "Save this"},
    {"key": "subline", "label": "Line under it (optional)", "kind": "text", "placeholder": "and try one today."},
]
LAYOUTS = [("centered", "Centered"), ("banner", "Banner")]
ENTRANCE = "pop"
ENTRANCES = ("pop", "slide-up", "fade")
SAMPLE = {"icon": "bookmark", "headline": "Save this", "subline": "and try one today."}


def icon_key(content: dict) -> str:
    """The element the icon appears with: the headline's, so the card never shows up with only an icon."""
    return "headline" if content["headline"] else "icon"


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = []
    if content["headline"]:
        out.append(("headline", f"Headline: {content['headline'][:30]}"))
    elif is_icon(content["icon"]):
        out.append(("icon", f"Icon: {content['icon']}"))
    if content["subline"]:
        out.append(("subline", f"Line under it: {content['subline'][:30]}"))
    return out


def said(content: dict, layout: str) -> dict:
    """Parts you'd say out loud, so each appears as you say it. The icon comes in with the headline, so
    the card arrives as its headline is said (not as an icon in an empty box, waiting for it)."""
    return {key: content[key] for key in ("headline", "subline") if content[key]}


def text_block(kit, text: str, kind: str, size: float, width: float, color, align: str, max_lines: int):
    """Text wrapped to the width (shrinking a little if needed) on its own tile."""
    while True:
        lines = kit.wrap(text, kind, size, width)
        if len(lines) <= max_lines or size <= 24:
            break
        size *= 0.92
    if len(lines) > max_lines:
        kit.cut.append(text)
    lines = [kit.shorten(l, kind, size, width) for l in lines[:max_lines]]
    line_h = kit.px(kind, size) * 1.2
    tile = kit.canvas(width, line_h * len(lines) + kit.px(kind, size) * 0.3)
    draw = ImageDraw.Draw(tile)
    for row, line in enumerate(lines):
        x = (width - kit.length(line, kind, size)) / 2 if align == "center" else 0
        kit.text(draw, x, row * line_h + kit.cap_height(kind, size) + kit.px(kind, size) * 0.12, line, kind, size, color)
    return tile


def draw(content: dict, layout: str, kit) -> list:
    if layout == "banner":
        return draw_banner(content, kit)
    width, pieces, y = kit.width, [], 0.0
    if is_icon(content["icon"]):
        size = kit.u(210)
        tile = kit.canvas(size, size)
        if kit.icon(ImageDraw.Draw(tile), size / 2, size / 2, content["icon"], 190, kit.color("accent")):
            pieces.append(piece(icon_key(content), tile, (width - size) / 2, 0))
            y = size + kit.u(20)
    if content["headline"]:
        tile = text_block(kit, content["headline"], "title", 112, width, kit.color("text"), "center", 2)
        pieces.append(piece("headline", tile, 0, y))
        y += tile.height
    if content["subline"]:
        tile = text_block(kit, content["subline"], "card", 46, width, kit.color("muted"), "center", 2)
        pieces.append(piece("subline", tile, 0, y))
    return pieces


def draw_banner(content: dict, kit) -> list:
    width, pad = kit.width, kit.u(40)
    d = kit.u(150)
    has_icon = is_icon(content["icon"])
    text_left = pad + (d + kit.u(34) if has_icon else 0)
    text_w = width - text_left - pad
    headline = text_block(kit, content["headline"], "title", 64, text_w, kit.color("text"), "left", 2) \
        if content["headline"] else None
    subline = text_block(kit, content["subline"], "card", 36, text_w, kit.color("muted"), "left", 2) \
        if content["subline"] else None
    text_h = sum(t.height for t in (headline, subline) if t) + (kit.u(6) if headline and subline else 0)
    height = max(d, text_h) + 2 * pad
    first = elements(content, "banner")
    if not first:
        return []
    box = kit.box(width, height, kit.u(26), fill=kit.color("card_surface"), outline=kit.color("card_border"))
    ImageDraw.Draw(box).rounded_rectangle((0, 0, kit.u(12), height - 1), radius=kit.u(6), fill=kit.color("accent"))
    pieces = [piece(first[0][0], box, 0, 0, frame=True)]
    if has_icon:
        circle = kit.canvas(d, d)
        draw = ImageDraw.Draw(circle)
        draw.ellipse((0, 0, d - 1, d - 1), fill=kit.color("accent"))
        kit.icon(draw, d / 2, d / 2, content["icon"], 76, kit.on("accent"))
        pieces.append(piece(icon_key(content), circle, pad, (height - d) / 2))
    y = (height - text_h) / 2
    if headline:
        pieces.append(piece("headline", headline, text_left, y))
        y += headline.height + kit.u(6)
    if subline:
        pieces.append(piece("subline", subline, text_left, y))
    return pieces
