"""M6 tests: rendering the video.

- The finished MP4: ffprobe confirms 1080x1920, 30 fps, H.264 video with AAC audio, and a length
  equal to the audio's. Made end to end from a `say` script, through the app's server.
- Every header style (numbered "#N" + title, or section names) and progress bar (segments, plain,
  none) draws what it should.
- No layer uses a color that isn't from the theme: frames drawn with a test palette whose colors all
  share a property no other color has (no green at all, full blue) are checked pixel by pixel.
- The header, top bar, and captions stay inside the safe zone, even with very long text.
- Captions show the script's exact words, 2-3 at a time, and the word being said is the one lit up.
Every test uses a temporary projects folder, so your real projects are never touched.
"""

import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request

import numpy as np
import pytest
import soundfile
from PIL import Image, ImageFont

from app import motion, music, projects, render
from app.recorder import Take
from app.render import BAR_HEIGHT, BAR_WIDTH, BAR_Y, SAFE, W, H, Scene, make_timeline
from app.server import BackgroundServer


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


# ---------- A made-up video, with word times we choose ----------

def words(text, start, step=0.32):
    """Script words said one every `step` seconds from `start`; "|" starts a new script line."""
    out, t = [], start
    for line, part in enumerate(text.split("|")):
        for word in part.split():
            out.append({"word": word, "line": line, "start": round(t, 3), "end": round(t + step * 0.8, 3)})
            t += step
        t += 0.3
    return out


SECTIONS = [
    {"id": "s-hook", "name": "Hook", "start": 0.0, "end": 3.5, "words": words("Five ways to actually use Claude", 0.3)},
    {"id": "s-one", "name": "#1 Coding", "start": 3.5, "end": 8.0,
     "words": words("Number one. Coding.|Paste in a function and ask why it breaks.", 3.7)},
    {"id": "s-two", "name": "Making real stuff", "start": 8.0, "end": 12.0,
     "words": words("Number two. Making real stuff with it.", 8.2)},
    {"id": "s-three", "name": "#3", "start": 12.0, "end": 14.0, "words": words("Number three.", 12.2)},
    {"id": "s-outro", "name": "Outro", "start": 14.0, "end": 16.0, "words": words("Follow for more.", 14.2)},
]


def settings(header="numbered", progress="numbered", label="Top 5 uses of Claude"):
    return {"series_label": label, "header_style": header, "progress_style": progress, "theme": "default"}


def scene(header="numbered", progress="numbered", theme=None, sections=SECTIONS, label="Top 5 uses of Claude"):
    return Scene(make_timeline(sections, settings(header, progress, label)), theme or render.load_theme())


def near(pixel, color, tolerance=12):
    return all(abs(int(a) - int(b)) <= tolerance for a, b in zip(pixel, color))


def count_color(image, box, color, tolerance=12):
    pixels = np.asarray(image.convert("RGB").crop(box)).reshape(-1, 3).astype(int)
    return int(np.sum(np.all(np.abs(pixels - np.array(color)) <= tolerance, axis=1)))


# ---------- Fonts, icons, and themes ----------

def test_fonts_and_icons_are_bundled_with_their_licenses():
    folder = render.FONTS_DIR
    for file, _ in render.FONT_FILES.values():
        assert (folder / file).exists(), file
    for license_file in ["Poppins-OFL.txt", "Inter-OFL.txt", "JetBrainsMono-OFL.txt", "Lucide-LICENSE.txt"]:
        assert (folder / license_file).stat().st_size > 500
    # Lucide: icons are drawn straight from the font, looked up by name.
    codepoints = json.loads((folder / "lucide-codepoints.json").read_text())
    icon = ImageFont.truetype(str(folder / "lucide.ttf"), 64)
    assert len(codepoints) > 1000
    for name in ["code", "message-circle", "check"]:
        assert icon.getbbox(chr(codepoints[name]))[2] > 20  # the glyph really draws something


def test_the_default_theme_has_every_color():
    theme = render.load_theme()
    assert set(theme["colors"]) == set(render.THEME_COLORS)
    assert len(theme["glows"]) >= 2


def test_a_theme_missing_a_color_is_refused():
    data = json.loads((render.THEMES_DIR / "default.json").read_text())
    del data["colors"]["accent"]
    with pytest.raises(render.RenderError, match="accent"):
        render.parse_theme(data)
    with pytest.raises(render.RenderError):
        render.load_theme("../secrets")


# ---------- Every color comes from the theme ----------

# Every color in this palette has no green and full blue; only the red part differs. Mixing such
# colors (soft edges, glows, see-through layers) always gives another color with no green and full
# blue. Any color written into the code instead (white, black, grey, orange...) would break that.
TEST_PALETTE = {
    "background": "#0A00FF", "glow_1": "#3C00FF", "glow_2": "#5A00FF", "glow_3": "#7800FF",
    "text": "#FA00FF", "muted": "#9600FF", "accent": "#C800FF", "card_surface": "#1E00FF",
    "card_border": "#2D00FF", "success": "#DC00FF", "outline": "#0000FF",
}


@pytest.mark.parametrize("header,progress", [("numbered", "numbered"), ("named", "plain"), ("numbered", "none")])
def test_no_layer_uses_a_color_that_is_not_from_the_theme(header, progress):
    data = json.loads((render.THEMES_DIR / "default.json").read_text())
    data["colors"] = TEST_PALETTE
    theme = render.parse_theme(data)
    s = scene(header, progress, theme)
    for t in [0.5, 4.0, 4.5, 6.4, 7.9, 9.0, 12.5, 15.0]:
        pixels = np.asarray(s.frame(t)).astype(int)
        green, blue = pixels[..., 1], pixels[..., 2]
        assert green.max() <= 2 and blue.min() >= 253, f"a color not from the theme at t={t}"
    # The layers really drew in theme colors: the accent (captions, "#1", bar) and text (title) show up.
    frame = s.frame(6.4)
    assert count_color(frame, (0, 0, W, H), (200, 0, 255), 6) > 2000
    assert count_color(frame, (0, 0, W, H), (250, 0, 255), 6) > 2000


# ---------- Safe zones ----------

LONG = [
    {"id": "s-a", "name": "#12 An extraordinarily long section title that keeps on going forever and ever",
     "start": 0.0, "end": 4.0,
     "words": words("Incomprehensibilities notwithstanding, internationalization|WWWWWWWWWWWWWWWWWWWWWW", 0.2)},
    {"id": "s-b", "name": "Supercalifragilisticexpialidocious-and-then-some-more-words", "start": 4.0, "end": 8.0,
     "words": words("Supercalifragilisticexpialidocious antidisestablishmentarianism", 4.2)},
]


@pytest.mark.parametrize("header,progress", [("numbered", "numbered"), ("named", "plain")])
def test_header_and_captions_stay_inside_the_safe_zone(header, progress):
    s = scene(header, progress, sections=LONG, label="W" * 40)
    left, top, right, bottom = SAFE
    for t in np.arange(0, 8, 0.25):
        box = s.frame(float(t), skip=("background",)).getchannel("A").getbbox()
        assert box is not None
        assert box[0] >= left and box[1] >= top and box[2] <= right and box[3] <= bottom, (t, box)


def test_the_normal_layout_stays_inside_the_safe_zone_too():
    s = scene()
    for t in np.arange(0, 16, 0.2):
        box = s.frame(float(t), skip=("background",)).getchannel("A").getbbox()
        if box:
            assert box[0] >= SAFE[0] and box[1] >= SAFE[1] and box[2] <= SAFE[2] and box[3] <= SAFE[3], (t, box)


# ---------- Headers ----------

def test_section_headers_numbers_and_titles():
    tl = make_timeline(SECTIONS, settings("numbered"))
    headers = [s["header"] for s in tl["sections"]]
    assert headers[0]["kind"] == "none" and headers[-1]["kind"] == "none"          # Hook, Outro
    assert (headers[1]["number"], headers[1]["title"]) == (1, "Coding")             # "#1 Coding"
    assert (headers[2]["number"], headers[2]["title"]) == (2, "Making real stuff")  # numbered in order
    assert (headers[3]["number"], headers[3]["title"]) == (3, "")                   # just "#3"
    # You can count down: the number you write wins.
    assert render.section_header("#5: Slides", "numbered", 1) == {"kind": "numbered", "number": 5, "title": "Slides"}

    named = make_timeline(SECTIONS, settings("named"))
    assert [s["header"]["kind"] for s in named["sections"]] == ["none", "named", "named", "named", "none"]
    assert named["sections"][1]["header"]["title"] == "#1 Coding"


def test_the_title_appears_when_its_words_are_said():
    tl = make_timeline(SECTIONS, settings("numbered"))
    one, two = tl["sections"][1], tl["sections"][2]
    coding = next(w for w in one["words"] if w["word"] == "Coding.")
    assert one["title_at"] == pytest.approx(coding["start"] - 0.1)
    making = next(w for w in two["words"] if w["word"] == "Making")
    assert two["title_at"] == pytest.approx(making["start"] - 0.1)
    # Title words never said: it appears shortly after the "#N".
    quiet = [dict(SECTIONS[1], words=words("Something else entirely.", 3.7))]
    assert make_timeline(quiet, settings())["sections"][0]["title_at"] == pytest.approx(
        3.5 + motion.BEAT + render.TITLE_DELAY)


ACCENT = render.load_theme()["colors"]["accent"]
TEXT = render.load_theme()["colors"]["text"]
NUMBER_BOX = (render.HEADER_X, 280, 500, 490)     # where "#N" is drawn
TITLE_BOX = (render.HEADER_X, 500, SAFE[2], 640)   # where the title under it goes


def test_numbered_header_shows_number_then_title():
    s = scene("numbered")
    before_title = s.frame(4.0)   # "#1" showing, "Coding" not said yet
    after_title = s.frame(6.0)
    assert count_color(before_title, NUMBER_BOX, ACCENT) > 3000
    assert count_color(before_title, TITLE_BOX, TEXT) < 50
    assert count_color(after_title, TITLE_BOX, TEXT) > 3000
    # Hook and Outro: no header at all.
    for t in (1.0, 15.0):
        assert count_color(s.frame(t), (SAFE[0], 260, SAFE[2], 700), ACCENT) < 50


def test_named_header_shows_the_section_name():
    s = scene("named", "plain")
    frame = s.frame(5.0)
    assert count_color(frame, NUMBER_BOX, ACCENT) < 1500        # no big "#1", only a short accent bar
    assert count_color(frame, (render.HEADER_X, 320, SAFE[2], 460), TEXT) > 3000


def test_the_header_fades_out_as_its_section_ends():
    s = scene("numbered")
    assert count_color(s.frame(7.5), NUMBER_BOX, ACCENT) > 3000
    assert count_color(s.frame(7.99), NUMBER_BOX, ACCENT) < 500


# ---------- Progress bar ----------

def bar_segment_centers(count):
    width = (BAR_WIDTH - render.BAR_GAP * (count - 1)) / count
    left = W / 2 - BAR_WIDTH / 2
    return [round(left + i * (width + render.BAR_GAP) + width / 2) for i in range(count)]


def bar_pixel(frame, x):
    return frame.getpixel((x, BAR_Y + BAR_HEIGHT // 2))


def test_numbered_bar_has_one_segment_per_numbered_section():
    s = scene("numbered", "numbered")
    centers = bar_segment_centers(3)  # #1, #2 and #3: the Hook and Outro don't count
    assert len(s.segments) == 3
    hook = s.frame(1.0)
    assert not any(near(bar_pixel(hook, x), ACCENT) for x in centers)   # not shown yet during the Hook
    during_two = s.frame(10.0)
    assert [near(bar_pixel(during_two, x), ACCENT) for x in centers] == [True, True, False]
    end = s.frame(15.0)
    assert all(near(bar_pixel(end, x), ACCENT) for x in centers)


def test_plain_bar_fills_over_the_whole_video_and_none_shows_nothing():
    plain = scene("named", "plain").frame(8.0)   # halfway through the 16 s video
    left = W / 2 - BAR_WIDTH / 2
    assert near(bar_pixel(plain, round(left + BAR_WIDTH * 0.4)), ACCENT)
    assert not near(bar_pixel(plain, round(left + BAR_WIDTH * 0.6)), ACCENT)
    nothing = scene("named", "none").frame(8.0)
    assert count_color(nothing, (0, BAR_Y - 4, W, BAR_Y + BAR_HEIGHT + 4), ACCENT, 20) == 0


def test_an_empty_series_label_hides_the_pill():
    with_label = scene(label="Top 5").frame(1.0, skip=("background",))
    without = scene(label="").frame(1.0, skip=("background",))
    assert with_label.getchannel("A").crop((0, 120, W, 200)).getbbox() is not None
    assert without.getchannel("A").crop((0, 120, W, 200)).getbbox() is None


# ---------- Captions ----------

def test_captions_group_two_or_three_words_without_losing_any():
    tl = make_timeline(SECTIONS, settings())
    groups = tl["captions"]
    all_words = [w for s in SECTIONS for w in s["words"]]
    assert [w["word"] for g in groups for w in g["words"]] == [w["word"] for w in all_words]  # the script's exact words
    for g in groups:
        assert 1 <= len(g["words"]) <= 3
        assert len({w["line"] for w in g["words"]}) == 1                 # never across a script line
        assert all(not w["word"].endswith(".") for w in g["words"][:-1])  # a full stop ends a group
        assert g["start"] == g["words"][0]["start"] and g["end"] >= g["words"][-1]["end"]
    for a, b in zip(groups, groups[1:]):
        assert a["end"] <= b["start"]  # one caption at a time
    # Groups never cross a section.
    for s in tl["sections"]:
        for g in groups:
            inside = [s["start"] <= w["start"] < s["end"] for w in g["words"]]
            assert all(inside) or not any(inside)


def test_the_word_being_said_is_the_one_lit_up():
    s = scene()
    for word in [w for sec in SECTIONS for w in sec["words"]]:
        t = (word["start"] + word["end"]) / 2
        group = s.caption_at(t)
        assert group is not None and word in group["words"]
        lit = max(i for i, w in enumerate(group["words"]) if w["start"] <= t)
        assert group["words"][lit] is word
    # And it really is drawn in the accent color, in the caption area.
    frame = s.frame(0.45)
    assert count_color(frame, (SAFE[0], 1400, SAFE[2], SAFE[3]), ACCENT) > 1000


# ---------- Video settings ----------

def test_video_settings_default_from_the_template():
    top5 = projects.create_project("Top 5 uses of Claude", "top5")
    explainer = projects.create_project("How sleep works", "explainer")
    assert render.get_video_settings(top5["id"]) == {
        "series_label": "Top 5 uses of Claude", "header_style": "numbered", "progress_style": "numbered",
        "theme": "default"}
    got = render.get_video_settings(explainer["id"])
    assert (got["header_style"], got["progress_style"]) == ("named", "plain")


def test_video_settings_are_saved_and_checked():
    p = projects.create_project("Story time", "story")
    render.update_video_settings(p["id"], series_label="  My   series ", header_style="numbered")
    got = render.get_video_settings(p["id"])
    assert got["series_label"] == "My series" and got["header_style"] == "numbered"
    assert got["progress_style"] == "plain"  # unchanged
    assert projects.load_project(p["id"])["video"]["header_style"] == "numbered"
    with pytest.raises(render.RenderError):
        render.update_video_settings(p["id"], header_style="sideways")
    with pytest.raises(render.RenderError):
        render.update_video_settings(p["id"], volume=3)
    assert projects.get_project_settings(p["id"]) == {"shorten_pauses": True}  # cleanup settings untouched


# ---------- End to end: a `say` script → an MP4, through the app's server ----------

SCRIPT = {
    "Hook": ["Here are two quick tips for better sleep."],
    "#1 Same time": ["Number one. Same time.", "Go to bed at the same time every night."],
}


@pytest.fixture(scope="session")
def spoken_sections(tmp_path_factory):
    if not shutil.which("say"):
        pytest.skip("needs macOS's `say` command")
    folder = tmp_path_factory.mktemp("say")
    audio = {}
    for i, (name, lines) in enumerate(SCRIPT.items()):
        path = folder / f"{i}.wav"
        subprocess.run(["say", "-v", "Samantha", "-o", str(path), "--data-format=LEF32@48000", " ".join(lines)],
                       check=True)
        voice, rate = soundfile.read(str(path), dtype="float32")
        assert rate == 48_000
        pad = np.zeros(24_000, np.float32)
        audio[name] = 0.3 * np.concatenate([pad, voice, pad])
    return audio


def make_recorded_project(spoken_sections):
    p = projects.create_project("Sleep tips", "top5")
    p = projects.save_project(p["id"], p["name"], [
        {"id": None, "name": name, "lines": lines, "visual": None} for name, lines in SCRIPT.items()])
    for section in p["sections"]:
        take = Take(p["id"], section["id"], section["lines"], 48_000)
        take.add_audio(spoken_sections[section["name"]])
        take.save()
    return p


def call(srv, method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(srv.url + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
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


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def test_say_script_to_mp4_end_to_end(srv, spoken_sections, tmp_path):
    p = make_recorded_project(spoken_sections)
    pid = p["id"]

    # The video's sections: both recorded, the Hook with no header, "#1 Same time" numbered.
    status, timeline = call(srv, "POST", f"/api/projects/{pid}/timeline")
    assert status == 200
    assert [s["header"]["kind"] for s in timeline["sections"]] == ["none", "numbered"]
    assert timeline["sections"][1]["header"]["title"] == "Same time"

    # Captions are the script's exact words.
    built = render.build_timeline(pid)
    caption_words = [w["word"] for g in built["captions"] for w in g["words"]]
    assert caption_words == " ".join(" ".join(lines) for lines in SCRIPT.values()).split()

    # Preview frame: a full-size still.
    status, jpeg = call(srv, "GET", f"/api/projects/{pid}/preview.jpg?t=3.0", raw=True)
    assert status == 200
    (tmp_path / "preview.jpg").write_bytes(jpeg)
    assert Image.open(tmp_path / "preview.jpg").size == (W, H)

    # Render, following the progress until it's done.
    status, job = call(srv, "POST", f"/api/projects/{pid}/render")
    assert status == 200 and job["state"] == "working"
    deadline = time.monotonic() + 300
    while job["state"] == "working" and time.monotonic() < deadline:
        time.sleep(0.5)
        job = call(srv, "GET", f"/api/projects/{pid}/render")[1]
        assert job["done"] <= job["total"] or job["total"] == 0
    assert job["state"] == "done", job["message"]

    video = render.export_path(pid)
    assert video.exists() and job["last"]["file"] == str(video)
    info = ffprobe(video)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (v["codec_name"], v["width"], v["height"], v["r_frame_rate"]) == ("h264", 1080, 1920, "30/1")
    assert v["pix_fmt"] == "yuv420p"
    assert a["codec_name"] == "aac"
    mix_seconds = soundfile.info(str(music.mix_audio_path(pid))).duration
    assert float(info["format"]["duration"]) == pytest.approx(mix_seconds, abs=0.05)
    assert float(v["duration"]) == pytest.approx(mix_seconds, abs=1 / 30 + 0.01)

    # A frame from the MP4 during "#1" really shows the big accent-colored "#1".
    one = built["sections"][1]
    t = one["start"] + 1.0
    frame_path = tmp_path / "frame.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                    str(frame_path)], check=True)
    assert count_color(Image.open(frame_path), NUMBER_BOX, ACCENT, 25) > 2000

    # The finished file is served to the page.
    status, body = call(srv, "GET", f"/api/projects/{pid}/export.mp4", raw=True)
    assert status == 200 and len(body) == video.stat().st_size


def test_api_video_settings_and_errors(srv):
    p = projects.create_project("Explain it", "explainer")
    pid = p["id"]
    status, got = call(srv, "GET", f"/api/projects/{pid}/video")
    assert status == 200 and got["header_style"] == "named"
    status, got = call(srv, "PUT", f"/api/projects/{pid}/video", {"progress_style": "none"})
    assert status == 200 and got["progress_style"] == "none" and got["header_style"] == "named"
    assert call(srv, "PUT", f"/api/projects/{pid}/video", {"header_style": "sideways"})[0] == 422
    # Nothing recorded yet: clear messages instead of a broken video.
    status, body = call(srv, "GET", f"/api/projects/{pid}/preview.jpg?t=1")
    assert status == 400 and "Record at least one section" in body["detail"]
    assert call(srv, "GET", f"/api/projects/{pid}/export.mp4")[0] == 404
    status, job = call(srv, "GET", f"/api/projects/{pid}/render")
    assert status == 200 and job["state"] == "idle" and job["last"] is None
    assert call(srv, "GET", "/api/projects/no-such-project/video")[0] == 404
