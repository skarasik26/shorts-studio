"""Before/after edit card: a piece of writing being improved, with an optional stamp.

Like the reference's #3: a "Cover letter · draft 2" document where the old sentence is struck out,
the new one appears highlighted in green, and a "Still sounds like you" stamp lands on the corner.
Layouts:
- inline: one document; the old text, a strike-through drawn across it, then the new text.
- side: two documents side by side, BEFORE (struck out) and AFTER.
- swipe: one document; the new version sweeps across the old one from left to right.
Elements: the old text, (inline only) the strike-through, the new text, then the stamp.
"""

from PIL import ImageDraw

from app.cards import animated, piece

NAME = "Before/after edit"
DESCRIPTION = "Writing being improved: the old text struck out, the new text highlighted, and a stamp."
FIELDS = [
    {"key": "title", "label": "Document name (optional)", "kind": "text", "placeholder": "Cover letter v2"},
    {"key": "intro", "label": "Opening that stays the same (optional)", "kind": "text",
     "placeholder": "Dear Hiring Manager,"},
    {"key": "before", "label": "Before", "kind": "text", "placeholder": "I am extremely passionate and"},
    {"key": "after", "label": "After", "kind": "text", "placeholder": "I built three apps used by 2,000 students last year."},
    {"key": "stamp", "label": "Stamp (optional)", "kind": "text", "placeholder": "Still sounds like you"},
]
LAYOUTS = [("inline", "Inline (strike-through)"), ("side", "Side by side"), ("swipe", "Swipe")]
ENTRANCE = "fade"
ENTRANCES = ("fade", "slide-up", "wipe")
SAMPLE = {"title": "Cover letter v2", "intro": "Dear Hiring Manager,",
          "before": "I am so passionate",
          "after": "I built 3 apps used by 2,000 students.", "stamp": "Still sounds like you"}

LAYOUT_SAMPLES = {"side": {"title": "", "intro": "", "before": "Make it better", "after": "Cut it to 3 bullets",
                           "stamp": "Clear ask"}}
TEXT, PAD, LINE_HEIGHT = 34, 40, 1.5
SIDE_MAX = 40   # side by side: each half is narrow, so only short text suits it


def layout_fits(content: dict, layout: str) -> bool:
    if layout == "side":
        return bool(content["before"] and content["after"]) and \
            max(len(content["before"]), len(content["after"])) <= SIDE_MAX
    return True


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    out = []
    if content["before"]:
        out.append(("before", f"Before: {content['before'][:30]}"))
        if layout == "inline":
            out.append(("strike", "Strike-through"))
    if content["after"]:
        out.append(("after", f"After: {content['after'][:30]}"))
    if content["stamp"] and out:
        out.append(("stamp", f"Stamp: {content['stamp']}"))
    return out


def text_lines(kit, text: str, width: float, size: float = TEXT) -> list[str]:
    return [kit.shorten(l, "card", size, width) for l in kit.first_lines(text, "card", size, width, 4)] if text else []


def write(kit, draw, lines: list[str], x: float, top: float, color, size: float = TEXT,
          highlight=None, strike=None) -> float:
    """Draw lines of text from `top`; returns the y under them. `highlight` puts a tinted band behind
    each line; `strike` draws a line through each."""
    line_h = kit.px("card", size) * LINE_HEIGHT
    cap = kit.cap_height("card", size)
    for row, line in enumerate(lines):
        y = top + row * line_h
        width = kit.length(line, "card", size)
        if highlight:
            draw.rounded_rectangle((x - kit.u(6), y + kit.u(4), x + width + kit.u(6), y + line_h - kit.u(4)),
                                   radius=kit.u(6), fill=highlight)
        kit.text(draw, x, y + (line_h + cap) / 2, line, "card", size, color)
        if strike:
            mid = y + line_h / 2 + kit.u(2)
            draw.line((x, mid, x + width, mid), fill=strike, width=kit.u(3))
    return top + line_h * len(lines)


def doc_head(kit, draw, content: dict, width: float, tag=None) -> float:
    """The document's name (small, muted) and its unchanged opening. Returns where the body starts."""
    pad, y = kit.u(PAD), kit.u(PAD) * 0.8
    head = max(kit.u(46), kit.px("card", 22) * 1.3)   # the name's row: taller when its text is held at the minimum
    tag_w = kit.length(tag[0], "card_bold", 22) + kit.u(16) if tag else 0
    if content["title"]:
        title = kit.shorten(content["title"], "card", 22, width - 2 * pad - max(kit.u(120), tag_w))
        kit.text(draw, pad, y + head / 2 + kit.cap_height("card", 22) / 2 - kit.u(4), title, "card", 22, kit.color("muted"))
    if tag:  # ("AFTER", color) in the top-right corner
        draw.text((width - pad, y + head / 2 - kit.u(4)), tag[0], font=kit.font("card_bold", 22), fill=tag[1], anchor="rm")
    if content["title"] or tag:
        y += head
    if content["intro"]:
        y = write(kit, draw, text_lines(kit, content["intro"], width - 2 * pad), pad, y, kit.color("text"))
    return y + kit.u(4)


def placeholder_lines(kit, draw, width: float, top: float) -> float:
    """Two faint bars under the text, standing for the rest of the document."""
    pad = kit.u(PAD)
    for i, share in enumerate((0.82, 0.55)):
        y = top + kit.u(26) + i * kit.u(24)
        draw.rounded_rectangle((pad, y, pad + (width - 2 * pad) * share, y + kit.u(8)), radius=kit.u(4),
                               fill=kit.mixed("card_border", "muted", 0.25))
    return top + kit.u(26) + kit.u(24) + kit.u(8) + kit.u(PAD) * 0.8


def stamp(kit, text: str):
    """The accent pill that lands on the document's corner."""
    size = 30
    height = max(kit.u(70), kit.px("card_bold", size) * 1.45)
    text = kit.shorten(text, "card_bold", size, kit.width * 0.9 - kit.u(64))
    width = kit.length(text, "card_bold", size) + kit.u(64)
    tile = kit.box(width, height, height / 2, fill=kit.color("accent"))
    kit.text(ImageDraw.Draw(tile), kit.u(32), height / 2 + kit.cap_height("card_bold", size) / 2, text, "card_bold",
             size, kit.on("accent"))
    return tile


def panel(kit, width: float, height: float):
    return kit.box(width, height, kit.u(22), fill=kit.color("card_surface"), outline=kit.color("card_border"))


def add_stamp(pieces: list, content: dict, kit, right: float, bottom: float) -> list:
    if content["stamp"] and pieces:
        tile = stamp(kit, content["stamp"])
        pieces.append(piece("stamp", tile, right - tile.width - kit.u(PAD) / 2, bottom - tile.height / 2))
    return pieces


def draw(content: dict, layout: str, kit) -> list:
    if not (content["before"] or content["after"]):
        return []
    if layout == "side":
        return draw_side(content, kit)
    if layout == "swipe":
        return draw_swipe(content, kit)
    return draw_inline(content, kit)


def draw_inline(content: dict, kit) -> list:
    width, pad = kit.width, kit.u(PAD)
    inner = width - 2 * pad
    measure = ImageDraw.Draw(kit.canvas(1, 1))
    top = doc_head(kit, measure, content, width)
    before, after = text_lines(kit, content["before"], inner), text_lines(kit, content["after"], inner)
    line_h = kit.px("card", TEXT) * LINE_HEIGHT
    after_top = top + line_h * len(before)
    height = placeholder_lines(kit, measure, width, after_top + line_h * len(after))

    frame = panel(kit, width, height)
    draw = ImageDraw.Draw(frame)
    doc_head(kit, draw, content, width)
    placeholder_lines(kit, draw, width, after_top + line_h * len(after))
    first = "before" if before else "after"
    pieces = [piece(first, frame, 0, 0, frame=True)]
    if before:
        tile = kit.canvas(width, height)
        write(kit, ImageDraw.Draw(tile), before, pad, top, kit.color("muted"))
        pieces.append(piece("before", tile))

        def strike_at(share: float):
            """The strike-through drawn `share` of the way, line after line."""
            tile = kit.canvas(width, height)
            draw = ImageDraw.Draw(tile)
            widths = [kit.length(l, "card", TEXT) for l in before]
            left = share * sum(widths)
            for row, w in enumerate(widths):
                if left <= 0:
                    break
                mid = top + row * line_h + line_h / 2 + kit.u(2)
                draw.line((pad, mid, pad + min(w, left), mid), fill=kit.color("muted"), width=kit.u(3))
                left -= w
            return tile

        pieces.append(animated("strike", strike_at))
    if after:
        tile = kit.canvas(width, height)
        write(kit, ImageDraw.Draw(tile), after, pad, after_top, kit.color("text"),
              highlight=kit.mixed("card_surface", "success", 0.3))
        pieces.append(piece("after", tile))
    return add_stamp(pieces, content, kit, width, height)


def draw_side(content: dict, kit) -> list:
    gap = kit.u(20)
    width = (kit.width - gap) / 2
    pad = kit.u(PAD) * 0.7
    size = 28
    inner = width - 2 * pad
    sides = [("before", content["before"], "BEFORE", kit.color("muted")),
             ("after", content["after"], "AFTER", kit.color("success"))]
    body_top = kit.u(PAD) * 0.8 + kit.u(48)
    tall = max(len(text_lines(kit, text, inner, size)) for _, text, _, _ in sides)
    height = body_top + kit.px("card", size) * LINE_HEIGHT * max(1, tall) + kit.u(PAD) * 0.9
    pieces = []
    for i, (key, text, tag, tag_color) in enumerate(sides):
        if not text:
            continue
        tile = panel(kit, width, height)
        draw = ImageDraw.Draw(tile)
        # Half-width panels have no room for the document's name next to the BEFORE/AFTER tag at a readable size.
        draw.text((width - pad, kit.u(PAD) * 0.8 + kit.u(10)), tag, font=kit.font("card_bold", 20), fill=tag_color,
                  anchor="rm")
        lines = text_lines(kit, text, inner, size)
        if key == "before":
            write(kit, draw, lines, pad, body_top, kit.color("muted"), size, strike=kit.color("muted"))
        else:
            write(kit, draw, lines, pad, body_top, kit.color("text"), size,
                  highlight=kit.mixed("card_surface", "success", 0.3))
        pieces.append(piece(key, tile, i * (width + gap), 0))
    return add_stamp(pieces, content, kit, kit.width, height)


def draw_swipe(content: dict, kit) -> list:
    width, pad = kit.width, kit.u(PAD)
    inner = width - 2 * pad
    measure = ImageDraw.Draw(kit.canvas(1, 1))
    top = doc_head(kit, measure, content, width, ("BEFORE", kit.color("muted")))
    before, after = text_lines(kit, content["before"], inner), text_lines(kit, content["after"], inner)
    line_h = kit.px("card", TEXT) * LINE_HEIGHT
    height = placeholder_lines(kit, measure, width, top + line_h * max(len(before), len(after)))

    def version(lines, tag, highlight):
        tile = panel(kit, width, height)
        draw = ImageDraw.Draw(tile)
        doc_head(kit, draw, content, width, tag)
        write(kit, draw, lines, pad, top, kit.color("text"), highlight=highlight)
        placeholder_lines(kit, draw, width, top + line_h * max(len(before), len(after)))
        return tile

    pieces = []
    if before:
        pieces.append(piece("before", version(before, ("BEFORE", kit.color("muted")), None), frame=True))
    if after:
        new = version(after, ("AFTER", kit.color("success")), kit.mixed("card_surface", "success", 0.3))
        if not before:
            pieces.append(piece("after", new, frame=True))
        else:
            def swipe_at(share: float):
                """The new version covering the old one up to `share` of the width, with a bar at its edge."""
                if share >= 1:
                    return new
                edge = round(width * share)
                tile = kit.canvas(width, height)
                if edge > 0:
                    tile.alpha_composite(new.crop((0, 0, edge, height)), (0, 0))
                bar = kit.u(6)
                ImageDraw.Draw(tile).rounded_rectangle(
                    (max(0, edge - bar / 2), 0, min(width - 1, edge + bar / 2), height - 1), radius=bar / 2,
                    fill=kit.color("accent"))
                return tile

            pieces.append(animated("after", swipe_at))
    return add_stamp(pieces, content, kit, width, height)
