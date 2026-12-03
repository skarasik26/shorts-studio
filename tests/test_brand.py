"""M7 tests: themes, your own palette, brand settings, and the length warning.

- The ready-made themes (3-4 of them) all load and draw.
- A palette saved from the "My brand" editor reloads exactly, and a video in it uses only its colors
  for every colored element (the same all-different test palette as M6), even with its background varied.
- Themes that vary move their glows / change their motion per project; "Mix it up" moves them again.
- Brand settings (caption size and height) are saved once and apply to every project.
- The length check warns past 3:00.
Every test uses a temporary projects folder, so your real projects and themes are never touched.
"""

import io
import json
import urllib.error
import urllib.request

import numpy as np
import pytest
from PIL import Image

from app import brand, projects, render, variety
from app.render import SAFE, H, W, Scene, make_timeline
from app.server import BackgroundServer
from tests.test_cards import card, sample_for
from tests.test_render import SECTIONS, TEST_PALETTE, count_color, settings


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


def sections_with_cards():
    """The M6 test video, with a card in each numbered section and the Hook."""
    out = [dict(s) for s in SECTIONS]
    for i, (type_id, layout) in {0: ("headline", "spotlight"), 1: ("chat", "bubbles"),
                                 2: ("quiz", "list"), 3: ("stat", "count-up")}.items():
        out[i] = {**out[i], "lines": ["Some script."],
                  "visual": {"cards": [card(type_id, layout, "pop", content=sample_for(type_id, layout))]}}
    return out


def only_theme_colors(frame) -> bool:
    """With TEST_PALETTE every theme color has no green and full blue; anything else isn't from the theme."""
    pixels = np.asarray(frame).astype(int)
    return pixels[..., 1].max() <= 2 and pixels[..., 2].min() >= 253


# ---------- The ready-made themes ----------

def test_three_or_four_ready_made_themes_all_load_and_draw():
    ready = [t for t in render.list_themes() if not t["custom"]]
    assert 3 <= len(ready) <= 5 and ready[0]["id"] == "default"  # Ember first
    assert len({t["name"] for t in ready}) == len(ready)
    tl = make_timeline(sections_with_cards(), settings())
    for t in ready:
        theme = render.load_theme(t["id"])
        assert set(theme["colors"]) == set(render.THEME_COLORS) and len(theme["glows"]) == 3
        frame = Scene(tl, theme).frame(6.4)
        # Its accent really shows up (the "#1", the bar, the spoken caption word).
        assert count_color(frame, (0, 0, W, H), theme["colors"]["accent"], 8) > 1500, t["id"]
    # The themes really differ from each other.
    accents = {tuple(render.load_theme(t["id"])["colors"]["accent"]) for t in ready}
    assert len(accents) == len(ready)


# ---------- Your own palette ----------

def test_a_saved_palette_reloads_exactly():
    colors = {key: value.lower() for key, value in TEST_PALETTE.items()}  # lower case comes back upper case
    saved = render.save_custom_theme("  My   Brand ", colors, "lively", vary_glows=True, vary_motion=False)
    assert saved["id"] == "my-my-brand" and saved["custom"] and saved["name"] == "My Brand"
    assert saved["colors"] == {k: v.upper() for k, v in TEST_PALETTE.items()}
    assert (brand.custom_themes_dir() / "my-my-brand.json").exists()

    again = render.load_theme("my-my-brand")
    assert again["colors"] == {k: render.hex_color(v) for k, v in TEST_PALETTE.items()}
    assert again["motion"] == "lively" and again["vary"] == {"glows": True, "motion": False}
    listed = [t for t in render.list_themes() if t["id"] == "my-my-brand"]
    assert listed == [saved]

    # Saving under the same name makes a second theme; editing replaces the first one.
    assert render.save_custom_theme("My Brand", colors)["id"] == "my-my-brand-2"
    changed = render.save_custom_theme("My Brand", {**colors, "accent": "#AA00FF"}, theme_id="my-my-brand")
    assert changed["id"] == "my-my-brand" and render.load_theme("my-my-brand")["colors"]["accent"] == (170, 0, 255)


def test_a_custom_palette_is_used_for_every_colored_element():
    p = projects.create_project("Branded", "top5")
    saved = render.save_custom_theme("Test palette", TEST_PALETTE, vary_glows=True, vary_motion=True)
    render.update_video_settings(p["id"], theme=saved["id"])
    assert render.get_video_settings(p["id"])["theme"] == saved["id"]
    theme = render.video_theme(p["id"], saved["id"])  # with this project's background variation
    scene = Scene(make_timeline(sections_with_cards(), settings()), theme)
    for t in [0.5, 1.6, 4.0, 6.4, 7.9, 9.0, 10.5, 12.5, 15.0]:
        assert only_theme_colors(scene.frame(t)), f"a color not from the palette at t={t}"
    frame = scene.frame(6.4)
    assert count_color(frame, (0, 0, W, H), (200, 0, 255), 6) > 2000  # its accent
    assert count_color(frame, (0, 0, W, H), (250, 0, 255), 6) > 2000  # its text


def test_bad_palettes_are_refused_and_only_your_themes_can_change():
    with pytest.raises(render.RenderError, match="accent"):
        render.save_custom_theme("Broken", {k: v for k, v in TEST_PALETTE.items() if k != "accent"})
    with pytest.raises(render.RenderError, match="color"):
        render.save_custom_theme("Broken", {**TEST_PALETTE, "text": "white"})
    with pytest.raises(render.RenderError, match="motion"):
        render.save_custom_theme("Broken", TEST_PALETTE, "wobbly")
    with pytest.raises(render.RenderError):
        render.save_custom_theme("Ember", TEST_PALETTE, theme_id="default")
    with pytest.raises(render.RenderError):
        render.delete_custom_theme("default")
    with pytest.raises(render.RenderError):
        render.load_theme("my-../../secrets")
    p = projects.create_project("Video", "explainer")
    with pytest.raises(render.RenderError):
        render.update_video_settings(p["id"], theme="no-such-theme")


def test_deleting_your_theme_sends_its_projects_back_to_ember():
    p = projects.create_project("Video", "explainer")
    saved = render.save_custom_theme("Gone soon", TEST_PALETTE)
    render.update_video_settings(p["id"], theme=saved["id"])
    render.delete_custom_theme(saved["id"])
    assert render.get_video_settings(p["id"])["theme"] == "default"
    assert saved["id"] not in [t["id"] for t in render.list_themes()]


def test_a_broken_theme_file_is_skipped_in_the_list():
    (brand.custom_themes_dir() / "my-broken.json").write_text("{not json")
    (brand.custom_themes_dir() / "my-half.json").write_text(json.dumps({"name": "Half", "colors": {}}))
    ids = [t["id"] for t in render.list_themes()]
    assert "my-broken" not in ids and "my-half" not in ids and "default" in ids


# ---------- Themes vary their background per video ----------

def test_a_varying_theme_gives_each_project_its_own_background():
    ember = render.load_theme("default")
    assert ember["vary"] == {"glows": True, "motion": True}
    picks = [render.varied_theme(ember, seed) for seed in range(12)]
    assert len({(p["variation"]["glows"], p["variation"]["motion"]) for p in picks}) >= 5
    assert render.varied_theme(ember, 3) == render.varied_theme(ember, 3)  # the same seed, the same pick
    glow_colors = {tuple(g["color"]) for g in ember["glows"]}
    for p in picks:  # only the theme's own glow colors, in new places
        assert {tuple(g["color"]) for g in p["glows"]} <= glow_colors

    # A theme that doesn't vary stays exactly as it is.
    still = render.parse_theme({**json.loads((render.THEMES_DIR / "default.json").read_text()), "vary": {}})
    for seed in range(5):
        varied = render.varied_theme(still, seed)
        assert varied["glows"] == still["glows"] and varied["drift"] == still["drift"]

    # Two projects in the same theme usually get different backgrounds; each keeps its own.
    a, b = (projects.create_project(name, "top5")["id"] for name in ("First", "Second"))
    looks = {pid: render.video_theme(pid, "default")["glows"] for pid in (a, b, a)}
    assert looks[a] == render.video_theme(a, "default")["glows"]


def test_mix_it_up_moves_the_background_of_a_varying_theme():
    p = projects.create_project("Mixed", "top5")
    before = render.video_theme(p["id"], "default")
    seen = set()
    for _ in range(6):
        result = variety.mix_it_up(p["id"])
        assert result["background"] is True
        theme = render.video_theme(p["id"], "default")
        seen.add((theme["variation"]["glows"], theme["variation"]["motion"]))
    assert projects.load_project(p["id"])["variety"]["background"] == 6
    assert len(seen | {(before["variation"]["glows"], before["variation"]["motion"])}) >= 3

    # With a theme that keeps its background fixed, there's nothing to move.
    fixed = render.save_custom_theme("Fixed", TEST_PALETTE, vary_glows=False, vary_motion=False)
    render.update_video_settings(p["id"], theme=fixed["id"])
    assert variety.mix_it_up(p["id"])["background"] is False
    assert variety.check(p["id"])["background_varies"] is False


def test_mix_it_up_suggests_the_theme_used_least_lately():
    entries = [{"kind": "render", "theme": theme} for theme in ("ocean", "ocean", "grove", "neon", "neon")]
    assert variety.other_theme("default", entries) == "Grove"
    assert variety.other_theme("grove", entries) == "Ember"
    assert variety.other_theme("default", []) == render.list_themes()[1]["name"]


# ---------- Brand settings: the same for every project ----------

def test_brand_settings_are_saved_checked_and_kept_in_range():
    assert brand.get_brand() == {"caption_size": 78, "caption_position": 1500}
    assert brand.update_brand(caption_size=90) == {"caption_size": 90, "caption_position": 1500}
    assert brand.update_brand(caption_position=5000)["caption_position"] == brand.CAPTION_POSITION_RANGE[1]
    assert brand.update_brand(caption_size=1)["caption_size"] == brand.CAPTION_SIZE_RANGE[0]
    with pytest.raises(brand.BrandError):
        brand.update_brand(caption_font="Comic Sans")
    with pytest.raises(brand.BrandError):
        brand.update_brand(caption_size="big")
    assert brand.get_brand() == {"caption_size": 60, "caption_position": 1540}
    assert projects.get_settings() == {"teleprompter_wpm": 150, "mic": None}  # other settings untouched


def test_brand_settings_apply_to_all_projects():
    a = projects.create_project("Old video", "top5")
    b = projects.create_project("Another", "explainer")
    brand.update_brand(caption_size=96, caption_position=1320)
    c = projects.create_project("New video", "story")
    for p in (a, b, c):
        assert render.preview_timeline(p["id"])["brand"] == {"caption_size": 96, "caption_position": 1320}


def caption_rows(frame, color):
    """The rows (y) where the caption's lit-up word shows, in the caption's own color."""
    pixels = np.asarray(frame.convert("RGB")).astype(int)
    hits = np.all(np.abs(pixels - np.array(color)) <= 8, axis=2)
    rows = np.where(hits[:, SAFE[0]:SAFE[2]].sum(axis=1) > 3)[0]
    return rows[rows > 1000]  # below the header and cards


def test_captions_move_and_grow_with_the_brand_settings_and_cards_make_room():
    theme = render.load_theme()
    accent = theme["colors"]["accent"]
    t = 0.45  # a caption word is lit up in the Hook
    default = Scene(make_timeline(SECTIONS, settings()), theme)
    raised = Scene(make_timeline(SECTIONS, settings(), brand_settings={"caption_size": 96, "caption_position": 1320}),
                   theme)
    low, high = caption_rows(default.frame(t), accent), caption_rows(raised.frame(t), accent)
    assert 1420 < low.max() <= 1530 and 1240 < high.max() <= 1350
    assert (high.max() - high.min()) > (low.max() - low.min())  # bigger letters
    assert default.card_bottom == render.CARD_AREA[3]  # the default leaves the M6/M8 card area as it was
    assert raised.card_bottom < 1320 - 96  # cards stop above the raised captions
    area = render.card_area(raised, raised.timeline["sections"][1])
    assert area[3] == raised.card_bottom


@pytest.mark.parametrize("size,position", [(100, 1540), (100, 1300), (60, 1540)])
def test_captions_stay_inside_the_safe_zone_at_any_brand_setting(size, position):
    long_words = [dict(w, word="Unbelievably") for w in SECTIONS[0]["words"]]
    sections = [{**SECTIONS[0], "words": long_words}] + SECTIONS[1:]
    scene = Scene(make_timeline(sections, settings(), brand_settings={"caption_size": size,
                                                                     "caption_position": position}),
                  render.load_theme())
    for t in [w["start"] + 0.05 for w in long_words]:  # mid-pop, the biggest a word gets
        frame = scene.frame(t, skip=("background", "top_bar", "header", "cards"))
        box = frame.getchannel("A").getbbox()
        assert box and box[0] >= SAFE[0] and box[2] <= SAFE[2] and box[3] <= SAFE[3], box


# ---------- Length warning ----------

def test_the_length_check_warns_past_three_minutes():
    assert render.length_check(90)["level"] == "ok" and render.length_check(90)["text"] == ""
    assert render.length_check(59)["level"] == "short"  # M10: under 61 s won't qualify for Creator Rewards
    assert render.length_check(170)["level"] == "close" and "2:50" in render.length_check(170)["text"]
    assert render.length_check(180)["level"] == "close"
    over = render.length_check(181.5)
    assert over["level"] == "too_long" and "3:01" in over["text"]
    assert "length" in render.timeline_summary(make_timeline(SECTIONS, settings()))


# ---------- Through the app's server ----------

def call(srv, method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else (b"" if method in ("POST", "PUT") else None)
    req = urllib.request.Request(srv.url + path, method=method, data=data,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            content = resp.read()
            return resp.status, content if raw else json.loads(content)
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture
def srv():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def test_themes_brand_and_finder_through_the_server(srv):
    status, listed = call(srv, "GET", "/api/themes")
    assert status == 200 and {"default", "ocean", "grove", "neon"} <= {t["id"] for t in listed["themes"]}

    palette = {"name": "Studio", "colors": TEST_PALETTE, "motion": "calm", "vary_glows": False, "vary_motion": True}
    status, saved = call(srv, "POST", "/api/themes", palette)
    assert status == 200 and saved["id"] == "my-studio" and saved["vary"] == {"glows": False, "motion": True}
    status, edited = call(srv, "PUT", "/api/themes/my-studio", {**palette, "name": "Studio 2"})
    assert status == 200 and edited["name"] == "Studio 2" and edited["id"] == "my-studio"
    assert call(srv, "PUT", "/api/themes/default", palette)[0] == 400
    assert call(srv, "POST", "/api/themes", {**palette, "colors": {"text": "#FFFFFF"}})[0] == 400

    p = projects.create_project("Served", "top5")
    status, video = call(srv, "PUT", f"/api/projects/{p['id']}/video", {"theme": "my-studio"})
    assert status == 200 and video["theme"] == "my-studio"
    assert call(srv, "PUT", f"/api/projects/{p['id']}/video", {"theme": "nope"})[0] == 400

    # The palette editor's preview needs a recorded section; without one it says so instead of failing.
    status, detail = call(srv, "POST", f"/api/projects/{p['id']}/theme-preview.jpg?t=1", palette)
    assert status == 400 and "Record" in detail["detail"]

    status, got = call(srv, "PUT", "/api/brand", {"caption_size": 88})
    assert status == 200 and got == {"caption_size": 88, "caption_position": 1500}
    assert call(srv, "GET", "/api/brand")[1] == got
    assert call(srv, "PUT", "/api/brand", {"caption_size": "huge"})[0] == 422

    # Show in Finder: only once there's a video.
    assert call(srv, "POST", f"/api/projects/{p['id']}/export/reveal")[0] == 404
    assert call(srv, "DELETE", "/api/themes/my-studio")[0] == 200
    assert call(srv, "GET", f"/api/projects/{p['id']}/video")[1]["theme"] == "default"
    assert call(srv, "DELETE", "/api/themes/default")[0] == 400


def test_the_palette_preview_draws_in_the_new_colors(srv, monkeypatch):
    # A stand-in for a recorded project, so the preview has something to draw.
    p = projects.create_project("Previewed", "top5")
    monkeypatch.setattr(render, "build_timeline", lambda project_id: make_timeline(sections_with_cards(), settings()))
    palette = {"name": "Studio", "colors": TEST_PALETTE, "motion": "drift", "vary_glows": True, "vary_motion": True}
    status, jpeg = call(srv, "POST", f"/api/projects/{p['id']}/theme-preview.jpg?t=6.4", palette, raw=True)
    assert status == 200
    frame = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)
    assert frame.shape == (H, W, 3)
    # JPEG smudges colors a little at sharp edges, so check the picture as a whole: in the test palette
    # there's no green at all (Ember's frame averages well above this), and its accent shows up.
    assert frame[..., 1].mean() < 2 and frame[..., 2].mean() > 245
    assert count_color(Image.fromarray(frame.astype(np.uint8)), (0, 0, W, H), (200, 0, 255), 16) > 1500
