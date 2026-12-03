"""Animation in one place: how things ease in, pop, and fade.

Every moving part of the video asks these helpers "how far along am I?" (a number from 0 to 1),
so the feel of the animation can be changed here without touching the drawing code.
"Easing" means starting or ending a movement gently instead of at a constant speed.
"""

import math

ENTRANCE = 0.35      # seconds an element takes to appear
EXIT = 0.30          # seconds the outgoing section's header takes to fade away
BEAT = 0.12          # a short pause after a section starts before its header appears
POP = 0.20           # seconds a caption word takes to pop up and settle
POP_SIZE = 0.12      # how much bigger a word gets at the top of its pop (12%)


def clamp(x: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, x))


def progress(t: float, start: float, length: float) -> float:
    """How far (0 to 1) we are through something that starts at `start` and lasts `length` seconds."""
    if length <= 0:
        return 1.0 if t >= start else 0.0
    return clamp((t - start) / length)


def ease_out(p: float) -> float:
    """Fast at first, then slowing to a gentle stop (cubic)."""
    return 1 - (1 - clamp(p)) ** 3


def ease_in_out(p: float) -> float:
    p = clamp(p)
    return 3 * p * p - 2 * p * p * p


def appear(t: float, start: float, length: float = ENTRANCE) -> float:
    """0 before `start`, easing up to 1 over `length` seconds."""
    return ease_out(progress(t, start, length))


def disappear(t: float, end: float, length: float = EXIT) -> float:
    """1 until `length` seconds before `end`, easing down to 0 at `end`."""
    return 1 - ease_in_out(progress(t, end - length, length))


def pop(t: float, start: float) -> float:
    """A word's size at time t: 1.0 normally, briefly up to 1 + POP_SIZE right after `start`."""
    p = progress(t, start, POP)
    if p <= 0 or p >= 1:
        return 1.0
    return 1 + POP_SIZE * math.sin(math.pi * p)


# ---------- Card elements: entrance styles (M8a) ----------
# A card element (a code line, a chat bubble, a bullet...) appears with one of these styles.
# Cards never animate themselves: they only say where each element sits, and the engine asks
# `entrance_look` how that element should look right now. So every card works with every style.

ENTRANCE_STYLES = ("pop", "slide-up", "fade", "type-on", "wipe")
ENTRANCE_LENGTH = {"pop": 0.30, "slide-up": 0.35, "fade": 0.35, "type-on": 0.55, "wipe": 0.40}
SLIDE_DISTANCE = 44     # pixels an element rises while sliding up
POP_FROM = 0.82         # an element pops from 82% of its size, overshoots a little, then settles
TYPE_STEPS = 18         # type-on reveals in this many jumps, like letters being typed
WIPE_EDGE = 0.12        # wipe's soft edge, as a share of the element's width
CARD_EXIT = EXIT        # cards dim and fade with the header at the end of their section


# Some elements also change while they come in (M8b): a number counting up, a bar or ring filling,
# a strike-through being drawn, a swipe. They ask `fill` how far along that change is.
FILL_LENGTH = 1.0       # seconds a count-up, fill, or swipe takes


def fill(t: float, start: float, length: float = FILL_LENGTH) -> float:
    """How far (0 to 1, eased) an element's change is: starts with its entrance, slows to a stop."""
    return ease_out(progress(t, start, length)) if t < start + length else 1.0


# ---------- Motion beats: a slow push-in or shift of the cards ----------
# When no new card part comes in for a while, the cards move a little instead (a "beat"), so the
# picture never sits still for long. Each beat eases the whole card group to the next pose in this
# cycle: (size, pixels up). The changes are small, so the cards stay inside their space.

CARD_POSES = ((1.0, 0), (1.035, 0), (1.035, 8), (1.0, 8))
PUSH_LENGTH = 0.9       # seconds one move takes
BEAT_EVERY = 2.6        # a beat comes in when nothing new has appeared for this long


def card_pose(t: float, beats: list[float]) -> tuple[float, float]:
    """The card group's (size, pixels up) at time t, given the times of the section's beats."""
    scale, up = CARD_POSES[0]
    for n, start in enumerate(beats):
        if t < start:
            break
        target = CARD_POSES[(n + 1) % len(CARD_POSES)]
        p = ease_in_out(progress(t, start, PUSH_LENGTH))
        scale, up = scale + (target[0] - scale) * p, up + (target[1] - up) * p
    return scale, up


def ease_out_back(p: float) -> float:
    """Like ease_out, but goes slightly past 1 before settling: the "pop" feel."""
    p = clamp(p)
    c = 1.70158
    return 1 + (c + 1) * (p - 1) ** 3 + c * (p - 1) ** 2


def frame_style(style: str) -> str:
    """The style for a card's background box (the code window, the list panel): typing or wiping a
    whole box in looks odd, so those fade in instead."""
    return "fade" if style in ("type-on", "wipe") else style


def entrance_look(style: str, t: float, start: float) -> dict:
    """How an element looks at time t, if its entrance starts at `start`:
        alpha   0 (invisible) to 1
        scale   its size (1 = normal), grown or shrunk around its center
        rise    pixels it sits below its final place
        reveal  the share of its width shown, from the left (1 = all of it)
        soft    whether the revealed edge is feathered (wipe) or hard (type-on)
    """
    if style not in ENTRANCE_STYLES:
        style = "fade"
    p = progress(t, start, ENTRANCE_LENGTH[style])
    look = {"alpha": 1.0, "scale": 1.0, "rise": 0.0, "reveal": 1.0, "soft": False}
    if p <= 0:
        look["alpha"] = 0.0
    elif p >= 1:
        pass
    elif style == "pop":
        look["alpha"] = clamp(p * 3)
        look["scale"] = POP_FROM + (1 - POP_FROM) * ease_out_back(p)
    elif style == "slide-up":
        look["alpha"] = ease_out(p)
        look["rise"] = SLIDE_DISTANCE * (1 - ease_out(p))
    elif style == "fade":
        look["alpha"] = ease_in_out(p)
    elif style == "type-on":
        look["reveal"] = math.ceil(p * TYPE_STEPS) / TYPE_STEPS
    elif style == "wipe":
        look["reveal"] = ease_out(p) * (1 + WIPE_EDGE)
        look["soft"] = True
    return look
