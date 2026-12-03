"""M8b tests: keeping videos from looking alike.

- Two renders of the same project, with its cards on "Auto", come out with different layouts (and
  really different frames), because each render goes into the history and Auto picks what's been
  used least.
- The repeat warning fires on an exact match (same format, theme and card types in order) within the
  last 10 renders of other projects, and not otherwise. The softer "very similar" note fires when
  most of the cards come in the same order.
- "Mix it up" changes the layouts (or the fingerprint).
Every test uses a temporary projects folder, so your real projects and history are never touched.
"""

import json
import shutil
import subprocess
import urllib.error
import urllib.request

import numpy as np
import pytest
import soundfile
from PIL import Image

from app import cards, projects, render, variety
from app.recorder import Take
from app.server import BackgroundServer

RATE = 48_000


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


def card(type_id, layout="auto", entrance="auto", content=None):
    module = cards.card_types()[type_id]
    return {"type": type_id, "layout": layout, "entrance": entrance,
            "content": content if content is not None else module.SAMPLE, "cues": {}}


# ---------- Made-up history entries ----------

def entry(project="other", the_cards=("headline", "chat", "quiz"), theme="default", format_="top5", kind="render",
          layouts=None):
    return {"kind": kind, "project": project, "name": project.title(), "time": "2026-12-01T10:00:00+00:00",
            "format": format_, "theme": theme, "cards": list(the_cards),
            "layouts": layouts if layouts is not None else [[c, "x"] for c in the_cards], "entrances": []}


LOOK = {"format": "top5", "theme": "default", "cards": ["headline", "chat", "quiz"],
        "layouts": [["headline", "x"], ["chat", "x"], ["quiz", "x"]], "entrances": []}


def test_the_warning_fires_on_an_exact_match_within_the_last_10_renders():
    match = variety.compare(LOOK, "mine", [entry("twin")])["match"]
    assert match and match["name"] == "Twin" and match["same_layouts"]
    # Still within the last 10 renders (9 newer ones): warns.
    assert variety.compare(LOOK, "mine", [entry("twin")] + [entry(f"p{i}", ["cta"]) for i in range(9)])["match"]
    # 10 newer renders push it out: no warning.
    assert variety.compare(LOOK, "mine", [entry("twin")] + [entry(f"p{i}", ["cta"]) for i in range(10)])["match"] is None
    # "Mix it up" notes don't count as renders, so they don't push a render out.
    mixes = [entry("twin", kind="mix") for _ in range(20)]
    assert variety.compare(LOOK, "mine", [entry("twin")] + mixes)["match"]


def test_no_warning_when_anything_in_the_fingerprint_differs():
    for other in [entry(theme="sunset"), entry(format_="explainer"), entry(the_cards=("chat", "headline", "quiz")),
                  entry(the_cards=("headline", "chat")), entry(project="mine")]:  # the last: this project's own render
        assert variety.compare(LOOK, "mine", [other])["match"] is None, other
    assert variety.compare(LOOK, "mine", [])["compared"] == 0
    # Different layouts still match the fingerprint, but the warning says the layouts differ.
    other = entry(layouts=[["headline", "y"], ["chat", "x"], ["quiz", "x"]])
    assert variety.compare(LOOK, "mine", [other])["match"]["same_layouts"] is False


def test_very_similar_note_when_most_of_the_card_order_matches():
    look = {**LOOK, "cards": ["headline", "code", "chat", "quiz", "cta"]}
    similar = variety.compare(look, "mine", [entry(the_cards=("headline", "code", "bullets", "quiz", "cta"))])
    assert similar["match"] is None and similar["similar"]["share"] == 0.8
    assert variety.compare(look, "mine", [entry(the_cards=("cta", "quiz", "chat", "code", "headline"))])["similar"] is None
    short = {**LOOK, "cards": ["chat", "quiz"]}  # too few cards to call it "very similar"
    assert variety.compare(short, "mine", [entry(the_cards=("chat", "code"))])["similar"] is None


def test_history_keeps_the_newest_entries_and_survives_a_damaged_file():
    for i in range(variety.KEEP + 5):
        variety.add_entry(entry(f"p{i}"))
    kept = variety.read_history()
    assert len(kept) == variety.KEEP and kept[-1]["project"] == f"p{variety.KEEP + 4}"
    variety.history_path().write_text("{not json")
    assert variety.read_history() == [] and variety.usage() == {"layouts": {}, "entrances": {}}


def test_usage_counts_recent_layouts():
    variety.add_entry(entry(layouts=[["chat", "phone"], ["chat", "phone"]]))
    variety.add_entry(entry(layouts=[["chat", "thread"]]))
    counts = variety.usage()["layouts"]
    assert counts["chat/phone"] == (2, 0) and counts["chat/thread"] == (1, 1)


# ---------- Mix it up ----------

def project_with(*section_cards, template="top5", name="Mixer"):
    p = projects.create_project(name, template)
    sections = [{"id": None, "name": f"#{i + 1}", "lines": [], "visual": {"cards": list(c)}}
                for i, c in enumerate(section_cards)]
    return projects.save_project(p["id"], p["name"], sections)


def test_mix_it_up_changes_the_layouts_of_cards_on_auto():
    p = project_with([card("chat"), card("quiz")], [card("bullets")], [card("code", "editor", "type-on")])
    before = variety.auto_picks(p["id"])
    result = variety.mix_it_up(p["id"])
    assert result["changed"] and result["before"] == before and result["after"] == variety.auto_picks(p["id"]) != before
    assert result["auto_cards"] == 3  # the code card has both picked by hand, so it isn't touched
    # Each press keeps changing them.
    assert variety.mix_it_up(p["id"])["changed"]


def test_mix_it_up_breaks_a_tie_between_two_cards_of_the_same_type():
    # Two code cards: only "editor" and "terminal" suit them, and they already use one each.
    p = project_with([card("code", entrance="type-on")], [card("code", entrance="type-on")])
    assert [l for _, l, _ in variety.auto_picks(p["id"])] == ["editor", "terminal"]
    result = variety.mix_it_up(p["id"])
    assert result["changed"] and [l for _, l, _ in result["after"]] == ["terminal", "editor"]


def test_mix_it_up_with_nothing_on_auto_changes_nothing():
    p = project_with([card("chat", "phone", "pop")])
    result = variety.mix_it_up(p["id"])
    assert result == {**result, "changed": False, "auto_cards": 0}
    assert variety.read_history() == []


# ---------- For real: renders go into the history and the next one on Auto looks different ----------

@pytest.fixture(scope="session")
def speech():
    if not shutil.which("say"):
        pytest.skip("needs macOS's `say` command")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "speech.wav"
        subprocess.run(["say", "-o", str(path), f"--data-format=LEF32@{RATE}", "Here is a quick tip for you."],
                       check=True)
        audio, _ = soundfile.read(str(path), dtype="float32")
    pad = np.zeros(RATE, np.float32)
    return 0.3 * np.concatenate([pad, audio, pad, audio, pad])


SECTIONS = [("Hook", [card("headline")]), ("#1 Studying", [card("chat"), card("quiz")]), ("Outro", [card("cta")])]


def recorded_project(speech, name):
    """A Top-5 project whose sections are 'recorded' and hold cards on Auto. The script is taken away
    after recording, so rendering skips speech-to-text (the cards use automatic timing)."""
    p = projects.create_project(name, "top5")
    p = projects.save_project(p["id"], p["name"], [{"id": None, "name": n, "lines": ["Hello there."], "visual": None}
                                                   for n, _ in SECTIONS])
    for section in p["sections"]:
        take = Take(p["id"], section["id"], section["lines"], RATE)
        take.add_audio(speech)
        take.save()
    return projects.save_project(p["id"], p["name"], [{**s, "lines": [], "visual": {"cards": c}}
                                                      for s, (_, c) in zip(p["sections"], SECTIONS)])


def frame_of(video, t, out):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", str(out)],
                   check=True)
    return np.asarray(Image.open(out).convert("L")).astype(int)


def test_two_renders_on_auto_look_different_and_go_into_the_history(speech, tmp_path):
    p = recorded_project(speech, "Twice")
    first = render.render_video(p["id"])
    shutil.copy(first["file"], tmp_path / "first.mp4")
    second = render.render_video(p["id"])

    assert [e["kind"] for e in variety.read_history()] == ["render", "render"]
    assert variety.read_history()[0]["layouts"] == first["look"]["layouts"]
    assert first["look"]["cards"] == second["look"]["cards"] == ["headline", "chat", "quiz", "cta"]
    changed = [a != b for a, b in zip(first["look"]["layouts"], second["look"]["layouts"])]
    assert all(changed), (first["look"]["layouts"], second["look"]["layouts"])  # every card got another layout
    assert first["look"]["entrances"] != second["look"]["entrances"]

    # The frames really differ: the middle of each section, settled, in both videos.
    timeline = render.build_timeline(p["id"])
    for section in timeline["sections"]:
        t = section["end"] - 0.6
        a = frame_of(tmp_path / "first.mp4", t, tmp_path / "a.png")
        b = frame_of(second["file"], t, tmp_path / "b.png")
        assert np.abs(a - b).mean() > 2, section["name"]

    # This project's own renders never count as repeats of itself.
    assert variety.check(p["id"])["match"] is None


def call(srv, method, path):
    req = urllib.request.Request(srv.url + path, method=method, data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture
def srv():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def test_a_render_matching_a_recent_one_shows_the_warning_and_mix_it_up_changes_the_layouts(srv, speech):
    a = recorded_project(speech, "Original")
    render.render_video(a["id"])
    b = recorded_project(speech, "Lookalike")  # same format, theme and card types, in the same order

    status, check = call(srv, "GET", f"/api/projects/{b['id']}/variety")
    assert status == 200 and check["match"]["name"] == "Original" and check["auto_cards"] == 4
    before = [l for _, l in check["look"]["layouts"]]

    status, mixed = call(srv, "POST", f"/api/projects/{b['id']}/variety/mix")
    assert status == 200 and mixed["changed"]
    status, after = call(srv, "GET", f"/api/projects/{b['id']}/variety")
    assert [l for _, l in after["look"]["layouts"]] != before
    assert after["match"]["same_layouts"] is False  # still the same kind of video, but it now looks different

    # The editor's card report shows the same picks the render will use.
    report = call(srv, "GET", f"/api/projects/{b['id']}/cards")[1]
    shown = [c["layout"] for s in projects.load_project(b["id"])["sections"] for c in report[s["id"]]]
    assert shown == [l for _, l in after["look"]["layouts"]]

    # A different template is a different format: no warning.
    c = project_with([card("headline")], template="explainer", name="Other format")
    assert call(srv, "GET", f"/api/projects/{c['id']}/variety")[1]["match"] is None
    assert call(srv, "GET", "/api/projects/no-such/variety")[0] == 404
    assert call(srv, "POST", "/api/projects/no-such/variety/mix")[0] == 404
