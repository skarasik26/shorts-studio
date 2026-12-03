"""Your channel's settings (M10), read from `channel.json` at the top of the repo.

You edit that file by hand. It says what the channel is about and the rules every auto-made video
follows: the niche and audience, tone rules, wording that's never allowed, product names that may not
pass for a brand (chat card names, series labels), the target length, and the outro styles.

If the file is missing or broken, the defaults below are used, so the app never stops because of it.
A value with the wrong shape (e.g. text where a list belongs) also falls back to its default.
"""

import json
import os
from pathlib import Path

from app import projects

CHANNEL_FILE = projects.REPO_DIR / "channel.json"

DEFAULTS = {
    "channel_name": "",
    "niche": ("Using AI well: practical tips, tutorials and best uses for AI tools like Claude and ChatGPT "
              "(prompting, studying, coding, writing, everyday tasks), plus new tools worth knowing."),
    "audience": "Students and beginners who want real results, not hype.",
    "series_labels": ["AI TIPS"],
    "tone_rules": ["Plain words a beginner understands.",
                   "Every video has at least one concrete example the viewer can try today."],
    "banned_phrases": ["official", "partnered with", "sponsored by", "by Anthropic", "by OpenAI"],
    "product_names": ["ChatGPT", "OpenAI", "Claude", "Anthropic", "Gemini", "Google", "Copilot", "Microsoft"],
    "target_seconds": [68, 78],     # the estimated length (before recording) must land in this range
    "min_render_seconds": 61,       # TikTok Creator Rewards only pays for videos over 1 minute
    "outro_styles": [
        {"id": "question", "weight": 0.5, "example": "Which of these are you trying first? Tell me in the comments."},
        {"id": "follow", "weight": 0.25, "example": "Follow for more ways to use AI well."},
        {"id": "save", "weight": 0.25, "example": "Save this so you have it later."},
    ],
}


def channel_path() -> Path:
    """Where channel.json is. Tests point this somewhere temporary with an environment variable."""
    return Path(os.environ.get("SHORTS_STUDIO_CHANNEL_FILE", CHANNEL_FILE))


def good_outro_styles(value) -> bool:
    return (isinstance(value, list) and value
            and all(isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"]
                    and isinstance(s.get("weight"), (int, float)) and s["weight"] > 0 for s in value))


def good_value(key: str, value) -> bool:
    """Whether a value from the file has the same shape as its default."""
    default = DEFAULTS[key]
    if key == "outro_styles":
        return good_outro_styles(value)
    if key == "target_seconds":
        return (isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value)
                and 0 < value[0] < value[1])
    if isinstance(default, list):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if isinstance(default, int):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    return isinstance(value, type(default))


def load_channel() -> dict:
    """The channel settings: the file's values where they're usable, the defaults for the rest."""
    try:
        saved = json.loads(channel_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    channel = json.loads(json.dumps(DEFAULTS))  # a fresh copy, so callers can't change the defaults
    for key in DEFAULTS:
        if key in saved and good_value(key, saved[key]):
            channel[key] = saved[key]
    return channel


def min_render_seconds() -> float:
    return float(load_channel()["min_render_seconds"])
