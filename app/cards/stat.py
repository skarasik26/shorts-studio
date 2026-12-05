"""Big stat card: one number that matters, what it means, and an optional comparison.

Layouts:
- count: the number, huge, counting up from zero; the label under it.
- bar: the number above a bar that fills to its share (a percentage, or compared with the other number).
- ring: a ring that fills around the number (for percentages).
Elements: the number (with its bar or ring), the label, then the comparison.
The number keeps whatever you write around it: "$1.2M", "87%", "3x", "10,000+" all count up.
"""

import re

from PIL import Image, ImageDraw

from app.cards import animated, piece

NAME = "Big stat"
DESCRIPTION = "One big number that counts up, with what it means and an optional comparison."
FIELDS = [
    {"key": "number", "label": "Number (e.g. 87%, $1.2M, 3x)", "kind": "text", "placeholder": "87%"},
    {"key": "label", "label": "What it means", "kind": "text", "placeholder": "of developers use AI every week"},
    {"key": "compare", "label": "Compare with (optional number)", "kind": "text", "placeholder": "34%"},
    {"key": "compare_label", "label": "Comparison label (optional)", "kind": "text", "placeholder": "in 2023"},
]
LAYOUTS = [("count", "Count-up"), ("bar", "Bar"), ("ring", "Ring")]
ENTRANCE = "pop"
ENTRANCES = ("pop", "fade", "slide-up")
SAMPLE = {"number": "87%", "label": "of developers use AI every week", "compare": "34%", "compare_label": "in 2023"}

NUMBER = re.compile(r"^(?P<before>[^\d]*?)(?P<value>\d[\d,]*(?:\.\d+)?)(?P<after>.*)$")
BIG, RING_NUMBER, RING, RING_LINE = 230, 120, 420, 36


def parse(text: str) -> dict | None:
    """ "$1,200.5k" → {"before": "$", "value": 1200.5, "decimals": 1, "commas": True, "after": "k"}."""
    match = NUMBER.match(text.strip())
    if not match:
        return None
    digits = match.group("value")
    return {"before": match.group("before"), "value": float(digits.replace(",", "")),
            "decimals": len(digits.split(".")[1]) if "." in digits else 0, "commas": "," in digits,
            "after": match.group("after")}


def shown(text: str, share: float) -> str:
    """The number `share` of the way through counting up (the text as written when done)."""
    number = parse(text)
    if number is None or share >= 1:
        return text
    value = number["value"] * share
    body = f"{value:,.{number['decimals']}f}" if number["commas"] else f"{value:.{number['decimals']}f}"
    return number["before"] + body + number["after"]


def is_percent(text: str) -> bool:
    number = parse(text)
    return bool(number) and number["after"].strip().startswith("%") and number["value"] <= 100


def shares(content: dict) -> tuple[float, float | None]:
    """How full the bar or ring is for the number and for the comparison (0 to 1)."""
    main, other = parse(content["number"]), parse(content["compare"])
    if is_percent(content["number"]):
        return main["value"] / 100, (other["value"] / 100 if is_percent(content["compare"]) else None)
    if main and other:
        top = max(main["value"], other["value"]) or 1
        return main["value"] / top, other["value"] / top
    return 1.0, None


def layout_fits(content: dict, layout: str) -> bool:
    if layout == "ring":
        return is_percent(content["number"])
    if layout == "bar":
        return is_percent(content["number"]) or bool(parse(content["number"]) and parse(content["compare"]))
    return True


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = [("number", f"Number: {content['number']}")] if content["number"] else []
    if content["label"]:
        out.append(("label", f"Label: {content['label'][:30]}"))
    if content["compare"] or content["compare_label"]:
        out.append(("compare", f"Comparison: {(content['compare'] + ' ' + content['compare_label']).strip()[:30]}"))
    return out


def number_size(kit, text: str, size: float, width: float) -> float:
    while size > 40 and kit.length(text, "number", size) > width:
        size *= 0.94
    return size


def label_tile(kit, text: str, width: float, size: float, color, align: str = "center"):
    lines = [kit.shorten(l, "card", size, width) for l in kit.first_lines(text, "card", size, width, 2)]
    line_h = kit.px("card", size) * 1.3
    tile = kit.canvas(width, line_h * len(lines) + kit.u(8))
    draw = ImageDraw.Draw(tile)
    for row, line in enumerate(lines):
        x = (width - kit.length(line, "card", size)) / 2 if align == "center" else 0
        kit.text(draw, x, row * line_h + (line_h + kit.cap_height("card", size)) / 2, line, "card", size, color)
    return tile


def comparison_text(content: dict) -> str:
    return " ".join(x for x in ("vs", content["compare"], content["compare_label"]) if x) if content["compare"] \
        else content["compare_label"]


def bar(kit, width: float, height: float, share: float, color):
    """A rounded track with its first `share` filled."""
    tile = kit.box(width, height, height / 2, fill=kit.color("muted", 0.3))
    if share > 0:
        filled = max(height, width * min(1.0, share))
        ImageDraw.Draw(tile).rounded_rectangle((0, 0, filled - 1, height - 1), radius=round(height / 2), fill=color)
    return tile


def draw(content: dict, layout: str, kit) -> list:
    if layout == "bar":
        return draw_bar(content, kit)
    if layout == "ring":
        return draw_ring(content, kit)
    width, pieces, y = kit.width, [], 0.0
    if content["number"]:
        size = number_size(kit, content["number"], BIG, width)
        height = kit.cap_height("number", size) + kit.u(40)

        def number_at(share: float):
            tile = kit.canvas(width, height)
            text = shown(content["number"], share)
            x = (width - kit.length(text, "number", size)) / 2
            kit.text(ImageDraw.Draw(tile), x, kit.cap_height("number", size) + kit.u(10), text, "number", size,
                     kit.color("accent"))
            return tile

        pieces.append(animated("number", number_at))
        y = height + kit.u(14)
    if content["label"]:
        tile = label_tile(kit, content["label"], width, 46, kit.color("text"))
        pieces.append(piece("label", tile, 0, y))
        y += tile.height + kit.u(22)
    if content["compare"] or content["compare_label"]:
        pieces.append(piece("compare", label_tile(kit, comparison_text(content), width, 34, kit.color("muted")), 0, y))
    return pieces


def draw_bar(content: dict, kit) -> list:
    width, pieces = kit.width, []
    main, other = shares(content)
    size = number_size(kit, content["number"], 150, width) if content["number"] else 150
    number_h = kit.cap_height("number", size) + kit.u(24)
    bar_h, gap = kit.u(40), kit.u(22)
    y = 0.0
    if content["number"]:
        number_height = number_h + gap + bar_h

        def number_at(share: float):
            tile = kit.canvas(width, number_height)
            draw = ImageDraw.Draw(tile)
            kit.text(draw, 0, kit.cap_height("number", size) + kit.u(8), shown(content["number"], share), "number",
                     size, kit.color("accent"))
            tile.alpha_composite(bar(kit, width, bar_h, main * share, kit.color("accent")), (0, round(number_h + gap)))
            return tile

        pieces.append(animated("number", number_at))
        y = number_height + kit.u(18)
    if content["label"]:
        tile = label_tile(kit, content["label"], width, 40, kit.color("text"), "left")
        pieces.append(piece("label", tile, 0, y))
        y += tile.height + kit.u(30)
    if content["compare"] or content["compare_label"]:
        text = " ".join(x for x in (content["compare"], content["compare_label"]) if x)
        thin = kit.u(22)
        compare_height = kit.u(48) + (thin if other is not None else 0)

        def compare_at(share: float):
            tile = kit.canvas(width, compare_height)
            kit.text(ImageDraw.Draw(tile), 0, kit.cap_height("card", 32) + kit.u(4),
                     kit.shorten(text, "card", 32, width), "card", 32, kit.color("muted"))
            if other is not None:
                tile.alpha_composite(bar(kit, width, thin, other * share, kit.color("muted")), (0, kit.u(48)))
            return tile

        pieces.append(animated("compare", compare_at, 0, y))
    return pieces


def ring(kit, share: float, text: str, size: float):
    """The ring filled `share` of the way round (clockwise from the top), with the number inside.
    Drawn at double size and shrunk, so the curve is smooth."""
    d, line = kit.u(RING), kit.u(RING_LINE)
    big = Image.new("RGBA", (2 * d, 2 * d), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)
    box = (line, line, 2 * d - line - 1, 2 * d - line - 1)
    draw.ellipse(box, outline=kit.color("muted", 0.3), width=2 * line)
    if share > 0:
        draw.arc(box, -90, -90 + 360 * min(1.0, share), fill=kit.color("accent"), width=2 * line)
    tile = big.resize((d, d), Image.Resampling.LANCZOS)
    if text:
        x = (d - kit.length(text, "number", size)) / 2
        kit.text(ImageDraw.Draw(tile), x, d / 2 + kit.cap_height("number", size) / 2, text, "number", size,
                 kit.color("text"))
    return tile


def draw_ring(content: dict, kit) -> list:
    width, pieces = kit.width, []
    main, _ = shares(content)
    d = kit.u(RING)
    size = number_size(kit, content["number"], RING_NUMBER, d - 2 * kit.u(RING_LINE) - kit.u(40))
    y = 0.0
    if content["number"]:
        pieces.append(animated("number", lambda share: ring(kit, main * share, shown(content["number"], share), size),
                               (width - d) / 2, 0))
        y = d + kit.u(26)
    if content["label"]:
        tile = label_tile(kit, content["label"], width, 44, kit.color("text"))
        pieces.append(piece("label", tile, 0, y))
        y += tile.height + kit.u(14)
    if content["compare"] or content["compare_label"]:
        pieces.append(piece("compare", label_tile(kit, comparison_text(content), width, 34, kit.color("muted")), 0, y))
    return pieces
