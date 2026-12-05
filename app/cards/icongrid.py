"""Icon grid card: a few things, each a Lucide icon with a label.

Like the reference's #5 ("Making real stuff": Slides, Docs, Dashboards, Videos as tiles).
Layouts: a 2-column grid of tiles, one row of tiles, or a list (icon on the left, label beside it).
Elements: the heading (if any), then each item.
"""

from PIL import ImageDraw

from app.cards import piece

NAME = "Icon grid"
DESCRIPTION = "A few things, each an icon with a label."
FIELDS = [
    {"key": "heading", "label": "Heading (optional)", "kind": "text", "placeholder": "What you can make"},
    {"key": "items", "label": "Items", "kind": "items", "max_rows": 6, "add_label": "+ Add item",
     "fields": [
         {"key": "icon", "label": "Icon", "kind": "icon", "placeholder": "presentation"},
         {"key": "label", "label": "Label", "kind": "text", "placeholder": "Slides"},
     ]},
]
LAYOUTS = [("grid", "2×2 grid"), ("row", "Row"), ("list", "List")]
ENTRANCE = "pop"
ENTRANCES = ("pop", "slide-up", "fade")
SAMPLE = {"heading": "", "items": [
    {"icon": "presentation", "label": "Slides"}, {"icon": "file-text", "label": "Docs"},
    {"icon": "chart-column", "label": "Dashboards"}, {"icon": "circle-play", "label": "Videos"},
]}


TILE_LABEL_MAX = 14   # grid and row tiles are narrow: longer labels only suit the list
ROW_MAX, ROW_LABEL_MAX = 3, 6   # a row splits the width: more tiles or longer labels get cut at a readable size
LAYOUT_SAMPLES = {"row": {"heading": "", "items": [
    {"icon": "presentation", "label": "Slides"}, {"icon": "file-text", "label": "Docs"},
    {"icon": "circle-play", "label": "Videos"},
]}}


def layout_fits(content: dict, layout: str) -> bool:
    count = len(content["items"])
    short = all(len(item["label"]) <= TILE_LABEL_MAX for item in content["items"])
    if layout == "grid":
        return count >= 2 and short
    if layout == "row":
        return count <= ROW_MAX and all(len(item["label"]) <= ROW_LABEL_MAX for item in content["items"])
    return True


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = [("heading", f"Heading: {content['heading']}")] if content["heading"] else []
    return out + [(f"item-{i}", f"Item: {item['label'] or item['icon']}") for i, item in enumerate(content["items"])]


def said(content: dict, layout: str) -> dict:
    """Parts you'd say out loud, so each appears as you say it."""
    out = {f"item-{i}": item["label"] for i, item in enumerate(content["items"]) if item["label"]}
    if content["heading"]:
        out["heading"] = content["heading"]
    return out


def icon_color(kit, i: int):
    return [kit.color("accent"), kit.mixed("muted", "text", 0.45), kit.color("success"),
            kit.mixed("glow_2", "text", 0.55)][i % 4]


def label_lines(kit, label: str, width: float, label_size: float) -> list[str]:
    """A tile's label, wrapped onto up to 2 lines (a long word is cut short, which doesn't count as fitting)."""
    if not label:
        return []
    return [kit.shorten(l, "card_bold", label_size, width - kit.u(20))
            for l in kit.first_lines(label, "card_bold", label_size, width - kit.u(20), 2)]


def tile_height(kit, items: list, width: float, least: float, icon_size: float, label_size: float) -> float:
    """How tall the tiles must be: `least`, or more for the icon and a label held at the readable minimum."""
    rows = max([len(label_lines(kit, item["label"], width, label_size)) for item in items] or [0])
    return max(least, kit.u(icon_size) + rows * kit.px("card_bold", label_size) * 1.2 + kit.u(56))


def tile(kit, item: dict, i: int, width: float, height: float, icon_size: float, label_size: float):
    """A tile with the icon in the middle and the label under it."""
    canvas = kit.box(width, height, kit.u(20), fill=kit.color("card_surface"), outline=kit.color("card_border"))
    draw = ImageDraw.Draw(canvas)
    lines = label_lines(kit, item["label"], width, label_size)
    line_h = kit.px("card_bold", label_size) * 1.2
    text_h = line_h * len(lines)
    icon_y = (height - text_h) / 2 if lines else height / 2
    kit.icon(draw, width / 2, icon_y, item["icon"] or "circle", icon_size, icon_color(kit, i))
    top = height - kit.u(18) - text_h
    for row, line in enumerate(lines):
        draw.text((width / 2, top + row * line_h + line_h / 2), line, font=kit.font("card_bold", label_size),
                  fill=kit.color("text"), anchor="mm")
    return canvas


def row_tile(kit, item: dict, i: int, width: float):
    """A list row: the icon in a tinted circle, then the label."""
    height, d = kit.u(116), kit.u(80)
    canvas = kit.box(width, height, kit.u(20), fill=kit.color("card_surface"), outline=kit.color("card_border"))
    draw = ImageDraw.Draw(canvas)
    x, cy = kit.u(22), height / 2
    draw.ellipse((x, cy - d / 2, x + d, cy + d / 2), fill=kit.mixed("card_surface", "accent", 0.18))
    kit.icon(draw, x + d / 2, cy, item["icon"] or "circle", 44, icon_color(kit, i))
    room = width - x - d - kit.u(50)
    size = 40   # a long label gets a little smaller (never under the readable minimum) before it's cut short
    while kit.length(item["label"], "title", size) > room and kit.px("title", size * 0.94) > kit.px("title", 0):
        size *= 0.94
    label = kit.shorten(item["label"], "title", size, room)
    kit.text(draw, x + d + kit.u(26), cy + kit.cap_height("title", size) / 2, label, "title", size, kit.color("text"))
    return canvas


def draw(content: dict, layout: str, kit) -> list:
    items, width = content["items"], kit.width
    pieces, y = [], 0.0
    if content["heading"]:
        heading = kit.canvas(width, kit.px("card_bold", 24) * 1.3)
        text = kit.shorten(content["heading"].upper(), "card_bold", 24, width)
        kit.text(ImageDraw.Draw(heading), 0, kit.cap_height("card_bold", 24) + kit.u(4), text, "card_bold", 24,
                 kit.color("accent"))
        pieces.append(piece("heading", heading))
        y = heading.height + kit.u(16)
    gap = kit.u(22)
    if layout == "list":
        for i, item in enumerate(items):
            canvas = row_tile(kit, item, i, width)
            pieces.append(piece(f"item-{i}", canvas, 0, y))
            y += canvas.height + kit.u(16)
        return pieces
    if layout == "row":
        cols = max(1, len(items))
        w = (width - gap * (cols - 1)) / cols
        h, icon, label = kit.u(200), 64 if cols >= 4 else 76, 26 if cols >= 4 else 30
    else:
        cols = 2 if len(items) <= 4 else 3
        w = (width - gap * (cols - 1)) / cols
        h, icon, label = kit.u(210) if cols == 2 else kit.u(190), 84 if cols == 2 else 66, 30 if cols == 2 else 26
    h = tile_height(kit, items, w, h, icon, label)
    for i, item in enumerate(items):
        x, top = (i % cols) * (w + gap), y + (i // cols) * (h + gap)
        pieces.append(piece(f"item-{i}", tile(kit, item, i, w, h, icon, label), x, top))
    return pieces
