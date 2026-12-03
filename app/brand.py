"""Your channel's brand (M7): what stays the same in every video, and where your own themes live.

**Brand settings** are set once for the whole channel, not per video: the captions' size and how
high they sit on the screen. They're saved in projects/_app_state.json under "brand", so every
project (old and new) uses them.

**Your own themes** (made with the "My brand" palette editor on the Render page) are saved as one
file each in projects/_themes/, next to your projects and never in the app's code. Their names
always start with "my-", so they can never clash with the ready-made themes in app/themes/.
Reading and checking themes is in render.py; this file only knows where yours are kept.
"""

from app import projects

# Caption size: the height of the caption letters, in pixels of the 1080x1920 frame.
CAPTION_SIZE_DEFAULT = 78
CAPTION_SIZE_RANGE = (60, 100)
# Caption position: where the bottom of the caption words (the "baseline") sits, in pixels from the top.
# Lower than 1540 would put big captions into the area TikTok and YouTube cover with their own text.
CAPTION_POSITION_DEFAULT = 1500
CAPTION_POSITION_RANGE = (1300, 1540)

DEFAULTS = {"caption_size": CAPTION_SIZE_DEFAULT, "caption_position": CAPTION_POSITION_DEFAULT}
RANGES = {"caption_size": CAPTION_SIZE_RANGE, "caption_position": CAPTION_POSITION_RANGE}

CUSTOM_THEMES_FOLDER = "_themes"
CUSTOM_PREFIX = "my-"


class BrandError(projects.ProjectError):
    """A brand setting that doesn't exist or isn't a number."""


def get_brand() -> dict:
    """The channel's brand settings. A missing or broken value falls back to its default."""
    saved = projects.read_state().get("brand")
    saved = saved if isinstance(saved, dict) else {}
    brand = dict(DEFAULTS)
    for key, (low, high) in RANGES.items():
        value = saved.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
            brand[key] = value
    return brand


def update_brand(**changes) -> dict:
    """Change some brand settings (each kept within its range) and keep the rest. Returns all of them."""
    brand = get_brand()
    for key, value in changes.items():
        if key not in RANGES:
            raise BrandError(f"Unknown brand setting: {key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BrandError(f"{key} must be a number.")
        low, high = RANGES[key]
        brand[key] = max(low, min(high, round(value)))
    projects.update_state(brand=brand)
    return brand


def custom_themes_dir():
    folder = projects.projects_dir() / CUSTOM_THEMES_FOLDER
    folder.mkdir(exist_ok=True)
    return folder


def is_custom(theme_id: str) -> bool:
    return isinstance(theme_id, str) and theme_id.startswith(CUSTOM_PREFIX)
