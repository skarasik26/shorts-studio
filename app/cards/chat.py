"""Chat card: a short conversation between you ("me") and someone else ("them").

Layouts: plain bubbles (like the reference's #2: yours on the right in the accent color, theirs on
the left), bubbles inside a phone frame, or a thread (avatar, name, message, one under another).
Elements: each message, in order.
"""

from PIL import ImageDraw

from app.cards import piece

NAME = "Chat"
DESCRIPTION = "A short conversation: your messages and their replies."
FIELDS = [
    {"key": "name", "label": "Who you're chatting with (optional)", "kind": "text", "placeholder": "Claude"},
    {"key": "messages", "label": "Messages", "kind": "items", "max_rows": 6, "add_label": "+ Add message",
     "fields": [
         {"key": "who", "label": "From", "kind": "choice", "options": [["me", "Me"], ["them", "Them"]], "default": "me"},
         {"key": "text", "label": "Message", "kind": "text", "placeholder": "Explain recursion step by step"},
     ]},
]
LAYOUTS = [("bubbles", "Bubbles"), ("phone", "Phone frame"), ("thread", "Thread")]
ENTRANCE = "pop"
ENTRANCES = ("pop", "slide-up", "fade")
SAMPLE = {"name": "Claude", "messages": [
    {"who": "me", "text": "Explain recursion step by step"},
    {"who": "them", "text": "Step 1: a function that calls itself on a smaller version of the problem..."},
]}

TEXT_SIZE, LINE_HEIGHT, MAX_LINES = 37, 1.34, 5
# The phone frame only suits a short chat (see layout_fits), so the tests draw it with this one.
LAYOUT_SAMPLES = {"phone": {"name": "Claude", "messages": [
    {"who": "me", "text": "Explain recursion simply"},
    {"who": "them", "text": "A function that calls itself, on a smaller problem."}]}}
PHONE_MAX_MESSAGES, PHONE_MAX_CHARS = 3, 90   # the phone frame takes room: it only suits a short chat


def layout_fits(content: dict, layout: str) -> bool:
    if layout == "phone":
        shown = [m["text"] for _, m in messages(content)]
        return len(shown) <= PHONE_MAX_MESSAGES and sum(len(t) for t in shown) <= PHONE_MAX_CHARS
    return True


def messages(content: dict) -> list[tuple[int, dict]]:
    return [(i, m) for i, m in enumerate(content["messages"]) if m["text"]]


def elements(content: dict, layout: str) -> list[tuple[str, str]]:
    return [(f"message-{i}", ("Me: " if m["who"] == "me" else "Them: ") + m["text"][:32]) for i, m in messages(content)]


def said(content: dict, layout: str) -> dict:
    """Parts you'd say out loud, so each appears as you say it."""
    return {f"message-{i}": m["text"] for i, m in messages(content)}


def their_name(content: dict) -> str:
    return content["name"] or "Them"


def text_lines(kit, text: str, size: float, max_width: float) -> list[str]:
    lines = kit.wrap(text, "card", size, max_width)
    if len(lines) > MAX_LINES:
        kit.cut.append(text)   # too long for a bubble: cut short, which doesn't count as fitting
        lines = lines[:MAX_LINES]
        lines[-1] = kit.shorten(lines[-1] + " …", "card", size, max_width)
    return [kit.shorten(line, "card", size, max_width) for line in lines]


def bubble(kit, text: str, mine: bool, max_width: float, size: float = TEXT_SIZE):
    """One chat bubble on its own tile."""
    pad_x, pad_y = kit.u(30), kit.u(22)
    lines = text_lines(kit, text, size, max_width - 2 * pad_x)
    line_h = kit.px("card", size) * LINE_HEIGHT
    width = max(kit.length(l, "card", size) for l in lines) + 2 * pad_x
    height = line_h * len(lines) + 2 * pad_y - (line_h - kit.px("card", size) * 1.1)
    fill = kit.color("accent") if mine else kit.color("card_surface")
    outline = None if mine else kit.color("card_border")
    tile = kit.box(width, height, kit.u(26), fill=fill, outline=outline)
    draw = ImageDraw.Draw(tile)
    for row, line in enumerate(lines):
        baseline = pad_y + row * line_h + kit.cap_height("card", size) + kit.px("card", size) * 0.12
        kit.text(draw, pad_x, baseline, line, "card", size, kit.on("accent") if mine else kit.color("text"))
    return tile


def stack_bubbles(kit, content: dict, left: float, width: float, top: float, size: float) -> tuple[list, float]:
    pieces, y = [], top
    for i, m in messages(content):
        mine = m["who"] == "me"
        tile = bubble(kit, m["text"], mine, width * 0.7, size)
        x = left + width - tile.width if mine else left
        pieces.append(piece(f"message-{i}", tile, x, y))
        y += tile.height + kit.u(20)
    return pieces, y - kit.u(20)


def draw(content: dict, layout: str, kit) -> list:
    if not messages(content):
        return []
    if layout == "phone":
        return draw_phone(content, kit)
    if layout == "thread":
        return draw_thread(content, kit)
    return stack_bubbles(kit, content, 0, kit.width, 0, TEXT_SIZE)[0]


def draw_phone(content: dict, kit) -> list:
    """Bubbles inside a phone outline with the other person's name at the top."""
    grow = kit.px("card", 28) / kit.u(28)   # more than 1 when the text is held at the readable minimum
    phone_w = min(kit.width, kit.u(600) * max(1.0, grow))
    left = (kit.width - phone_w) / 2
    pad, header = kit.u(26), kit.u(104)
    bubbles, bottom = stack_bubbles(kit, content, left + pad, phone_w - 2 * pad, header + kit.u(24), 28)
    height = max(kit.u(440), bottom + kit.u(40))
    frame = kit.box(phone_w, height, kit.u(56), fill=kit.mixed("card_surface", "background", 0.45),
                    outline=kit.color("card_border"), line=kit.u(5))
    draw = ImageDraw.Draw(frame)
    # The notch, the name with a round avatar, and a thin line under them.
    notch = kit.u(120)
    draw.rounded_rectangle(((phone_w - notch) / 2, kit.u(16), (phone_w + notch) / 2, kit.u(34)), radius=kit.u(9),
                           fill=kit.color("card_border"))
    r, cy = kit.u(24), kit.u(74)
    name = kit.shorten(their_name(content), "card_bold", 28, phone_w - kit.u(200))
    name_w = kit.length(name, "card_bold", 28)
    x = (phone_w - (2 * r + kit.u(14) + name_w)) / 2
    draw.ellipse((x, cy - r, x + 2 * r, cy + r), fill=kit.color("accent"))
    draw.text((x + r, cy), name[:1].upper(), font=kit.font("card_bold", 26), fill=kit.on("accent"), anchor="mm")
    kit.text(draw, x + 2 * r + kit.u(14), cy + kit.cap_height("card_bold", 28) / 2, name, "card_bold", 28, kit.color("text"))
    draw.line((kit.u(4), header, phone_w - kit.u(5), header), fill=kit.color("card_border"), width=kit.u(2))
    first = bubbles[0].key if bubbles else "message-0"
    return [piece(first, frame, left, 0, frame=True)] + bubbles


def draw_thread(content: dict, kit) -> list:
    """Each message as a row: a round avatar, the name, and the message under it."""
    pieces, y, size = [], 0.0, 35
    avatar = kit.u(64)
    text_left = avatar + kit.u(22)
    for i, m in messages(content):
        mine = m["who"] == "me"
        lines = text_lines(kit, m["text"], size, kit.width - text_left)
        line_h = kit.px("card", size) * LINE_HEIGHT
        height = max(avatar, kit.u(40) + line_h * len(lines))
        tile = kit.canvas(kit.width, height + kit.u(8))
        draw = ImageDraw.Draw(tile)
        draw.ellipse((0, 0, avatar - 1, avatar - 1), fill=kit.color("accent") if mine else kit.color("card_border"))
        kit.icon(draw, avatar / 2, avatar / 2, "user" if mine else "bot", 34, kit.on("accent") if mine else kit.color("text"))
        name = "You" if mine else their_name(content)
        kit.text(draw, text_left, kit.cap_height("card_bold", 26), kit.shorten(name, "card_bold", 26, kit.width - text_left),
                 "card_bold", 26, kit.color("accent") if mine else kit.color("muted"))
        for row, line in enumerate(lines):
            baseline = kit.u(40) + row * line_h + kit.cap_height("card", size) + kit.px("card", size) * 0.12
            kit.text(draw, text_left, baseline, line, "card", size, kit.color("text"))
        pieces.append(piece(f"message-{i}", tile, 0, y))
        y += height + kit.u(30)
    return pieces
