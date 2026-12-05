"""Bullet list card: a heading and a few short points, with optional icon tiles above them.

Like the reference's #4: three file icons (PDF, XLSX, MP4), an arrow, then "KEY POINTS" with bullets.
Layouts: dots, checklist (green check circles), numbered, or mini-cards (each point in its own box).
Elements: each icon tile, then the heading, then each bullet.
"""

from PIL import ImageDraw

from app.cards import piece

NAME = "Bullet list"
DESCRIPTION = "A heading and short points, with optional icons above."
FIELDS = [
    {"key": "heading", "label": "Heading (optional)", "kind": "text", "placeholder": "Key points"},
    {"key": "bullets", "label": "Points (one per row)", "kind": "lines", "max_rows": 6,
     "placeholder": "Revenue up 18% in Q3\nBiggest cost: shipping"},
    {"key": "icons", "label": "Icons above (optional)", "kind": "items", "max_rows": 4, "add_label": "+ Add icon",
     "fields": [
         {"key": "icon", "label": "Icon", "kind": "icon", "placeholder": "file-text"},
         {"key": "label", "label": "Label", "kind": "text", "placeholder": "PDF"},
     ]},
]
LAYOUTS = [("dots", "Dots"), ("checklist", "Checklist"), ("numbered", "Numbered"), ("cards", "Mini-cards")]
ENTRANCE = "slide-up"
ENTRANCES = ("slide-up", "pop", "fade")
SAMPLE = {
    "heading": "Key points",
    "bullets": ["Revenue up 18% in Q3", "Biggest cost: shipping", "Deadline: Dec 12"],
    "icons": [{"icon": "file-text", "label": "PDF"}, {"icon": "sheet", "label": "XLSX"}, {"icon": "play", "label": "MP4"}],
}
# Mini-cards take more room than a list: at a readable size they suit points without the icon row.
LAYOUT_SAMPLES = {"cards": {**SAMPLE, "icons": []}}

TEXT_SIZE, LINE_HEIGHT, PAD = 36, 1.4, 40
TILE_W, TILE_H, ICON_SIZE = 168, 140, 58


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = [(f"icon-{i}", f"Icon: {item['label'] or item['icon']}") for i, item in enumerate(content["icons"])]
    if content["heading"]:
        out.append(("heading", f"Heading: {content['heading']}"))
    out += [(f"bullet-{i}", f"Point {i + 1}: {b[:32]}") for i, b in enumerate(content["bullets"])]
    return out


def said(content: dict, layout: str) -> dict:
    """Parts you'd say out loud, so each appears as you say it."""
    out = {f"icon-{i}": item["label"] for i, item in enumerate(content["icons"]) if item["label"]}
    out.update({f"bullet-{i}": b for i, b in enumerate(content["bullets"])})
    if content["heading"]:
        out["heading"] = content["heading"]
    return out


def icon_colors(kit) -> list:
    return [kit.color("accent"), kit.color("success"), kit.mixed("glow_2", "text", 0.55), kit.color("text")]


def draw_icons(content: dict, kit) -> tuple[list, float]:
    """The row of icon tiles. Returns (pieces, bottom)."""
    items = content["icons"]
    if not items:
        return [], 0.0
    gap = kit.u(24)
    widest = max(kit.length(item["label"], "card_bold", 26) for item in items) + kit.u(32)
    tile_w = min(max(kit.u(TILE_W), widest), (kit.width - gap * (len(items) - 1)) / len(items))
    any_label = any(item["label"] for item in items)
    label_h = kit.px("card_bold", 26) * 1.25 if any_label else 0
    # Tall enough for the icon and the label under it (the label may be held at the readable minimum).
    tile_h = max(kit.u(TILE_H), kit.u(ICON_SIZE) + label_h + kit.u(36))
    pieces = []
    for i, item in enumerate(items):
        tile = kit.box(tile_w, tile_h, kit.u(20), fill=kit.color("card_surface"), outline=kit.color("card_border"))
        draw = ImageDraw.Draw(tile)
        label = kit.shorten(item["label"], "card_bold", 26, tile_w - kit.u(16))
        icon_y = (tile_h - label_h) / 2 if label else tile_h / 2
        kit.icon(draw, tile_w / 2, icon_y, item["icon"] or "circle", ICON_SIZE, icon_colors(kit)[i % 4])
        if label:
            draw.text((tile_w / 2, tile_h - kit.u(14) - label_h / 2), label, font=kit.font("card_bold", 26),
                      fill=kit.color("text"), anchor="mm")
        pieces.append(piece(f"icon-{i}", tile, i * (tile_w + gap), 0))
    return pieces, tile_h


def marker(kit, draw, layout: str, i: int, x: float, cy: float) -> None:
    """The dot, check, or number in front of a bullet."""
    if layout == "checklist":
        kit.icon(draw, x + kit.u(18), cy, "circle-check", 38, kit.color("success"))
    elif layout == "numbered":
        draw.text((x + kit.u(18), cy), str(i + 1), font=kit.font("title", 34), fill=kit.color("accent"), anchor="mm")
    else:
        r = kit.u(7)
        draw.ellipse((x + kit.u(18) - r, cy - r, x + kit.u(18) + r, cy + r), fill=kit.color("accent"))


def bullet_tile(kit, text: str, width: float, layout: str, i: int):
    """One bullet: marker and up to two lines of text."""
    text_left = kit.u(58)
    lines = kit.wrap(text, "card", TEXT_SIZE, width - text_left)
    if len(lines) > 2:
        lines = [lines[0], kit.shorten(" ".join(lines[1:]), "card", TEXT_SIZE, width - text_left)]
    lines = [kit.shorten(l, "card", TEXT_SIZE, width - text_left) for l in lines]
    line_h = kit.px("card", TEXT_SIZE) * LINE_HEIGHT
    tile = kit.canvas(width, line_h * len(lines))
    draw = ImageDraw.Draw(tile)
    cap = kit.cap_height("card", TEXT_SIZE)
    for row, line in enumerate(lines):
        kit.text(draw, text_left, row * line_h + (line_h + cap) / 2, line, "card", TEXT_SIZE, kit.color("text"))
    marker(kit, draw, layout, i, 0, line_h / 2)
    return tile


def heading_tile(kit, text: str, width: float):
    text = kit.shorten(text.upper(), "card_bold", 24, width)
    tile = kit.canvas(width, kit.px("card_bold", 24) * 1.3)
    kit.text(ImageDraw.Draw(tile), 0, kit.cap_height("card_bold", 24) + kit.u(4), text, "card_bold", 24, kit.color("accent"))
    return tile


def draw(content: dict, layout: str, kit) -> list:
    pieces, top = draw_icons(content, kit)
    bullets = content["bullets"]
    if not content["heading"] and not bullets:
        return pieces
    if pieces:  # an arrow from the icons down to the list
        arrow = kit.canvas(kit.u(60), kit.u(60))
        kit.icon(ImageDraw.Draw(arrow), arrow.width / 2, arrow.height / 2, "arrow-down", 44, kit.color("accent"))
        top += kit.u(14)
        first = "heading" if content["heading"] else "bullet-0"
        pieces.append(piece(first, arrow, (kit.width - arrow.width) / 2, top, frame=True))
        top += arrow.height + kit.u(14)

    if layout == "cards":
        return pieces + draw_mini_cards(content, kit, top)

    pad = kit.u(PAD)
    inner = kit.width - 2 * pad
    parts, y = [], pad * 0.8
    if content["heading"]:
        heading = heading_tile(kit, content["heading"], inner)
        parts.append(("heading", heading, y))
        y += max(kit.u(40), heading.height) + kit.u(16)
    for i, text in enumerate(bullets):
        tile = bullet_tile(kit, text, inner, layout, i)
        parts.append((f"bullet-{i}", tile, y))
        y += tile.height + kit.u(10)
    height = y - kit.u(10) + pad * 0.8
    panel = kit.box(kit.width, height, kit.u(22), fill=kit.color("card_surface"), outline=kit.color("card_border"))
    pieces.append(piece(parts[0][0], panel, 0, top, frame=True))
    pieces += [piece(key, tile, pad, top + y) for key, tile, y in parts]
    return pieces


def draw_mini_cards(content: dict, kit, top: float) -> list:
    """Each bullet in its own small box with an accent stripe on the left."""
    pieces, y = [], top
    if content["heading"]:
        heading = heading_tile(kit, content["heading"], kit.width)
        pieces.append(piece("heading", heading, 0, y))
        y += max(kit.u(40), heading.height) + kit.u(16)
    pad = kit.u(28)
    for i, text in enumerate(content["bullets"]):
        inner = bullet_tile(kit, text, kit.width - 2 * pad - kit.u(12), "numbered", i)
        box = kit.box(kit.width, inner.height + 2 * pad, kit.u(18), fill=kit.color("card_surface"),
                      outline=kit.color("card_border"))
        ImageDraw.Draw(box).rounded_rectangle((0, 0, kit.u(10), box.height - 1), radius=kit.u(5), fill=kit.color("accent"))
        box.alpha_composite(inner, (pad + kit.u(12), pad))
        pieces.append(piece(f"bullet-{i}", box, 0, y))
        y += box.height + kit.u(16)
    return pieces
