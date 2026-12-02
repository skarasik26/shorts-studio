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
