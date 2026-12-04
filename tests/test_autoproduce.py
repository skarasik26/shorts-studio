"""M10 tests: auto-produce (app/autoproduce.py), the checker between Claude's plans and real projects.

- The skill's example plan builds a project that loads, draws a preview frame, and has no cues.
- Each refusal fires on a plan made to trip it, and a refused batch creates nothing.
- Sean's speaking speed comes from his timed takes, with the teleprompter speed as the fallback.
- The "auto" block survives editing, the topic history grows and keeps its size limit, and the tip
  can be hidden through the server.
- In a real take (first word ~0.15 s in), card parts in a Hook still pop in on their lines.
Every test uses a temporary projects folder, so your real projects and histories are never touched.
"""

import copy
import json
import urllib.request
from pathlib import Path

import pytest

from app import autoproduce, cards, cleanup, projects, render, variety
from app.autoproduce import PlanError
from app.server import BackgroundServer

EXAMPLE = Path(__file__).resolve().parent.parent / ".claude" / "skills" / "make-videos" / "example-plan.json"


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


def plan(**changes) -> dict:
    p = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    p.update(changes)
    return p


def section_of(p: dict, name: str) -> dict:
    return next(s for s in p["sections"] if s["name"] == name)


def refusals(*plans) -> str:
    with pytest.raises(PlanError) as err:
        autoproduce.build(list(plans))
    return "\n".join(err.value.problems)


def project_folders() -> list[str]:
    return [p.name for p in projects.projects_dir().iterdir() if p.is_dir()]


# ---------- A good plan ----------

def test_the_example_plan_builds_a_ready_to_record_project():
    made = autoproduce.build([plan()])
    assert len(made) == 1 and 68 <= made[0]["estimated_seconds"] <= 78
    project = projects.load_project(made[0]["id"])
    assert [s["name"] for s in project["sections"]] == ["Hook", "Problem", "How it works", "Example", "Outro"]
    found = [c for s in project["sections"] for c in s["visual"]["cards"]]
    # The Hook has 2 cards: its headline and the problem (frame 0 must show both: render.opening_problems).
    assert [c["type"] for c in found] == ["headline", "bullets", "bullets", "icongrid", "chat", "quiz", "cta"]
    assert all(c["cues"] == {} and c["layout"] == "auto" and c["entrance"] == "auto" for c in found)

    video = render.get_video_settings(project["id"])
    assert video == {"series_label": "AI TIPS", "header_style": "named", "progress_style": "plain", "theme": "ocean"}
    auto = project["auto"]
    assert auto["format"] == "explainer" and auto["outro_style"] == "question"
    assert auto["tip"] == {"section": project["sections"][3]["id"], "line": 0,
                           "text": "Swap in a subject you're studying right now"}
    assert auto["facts"][0]["sources"][0]["url"].startswith("https://")

    # It draws: a preview frame of a section with its card, and the preview stills.
    frame = render.section_preview_frame(project["id"], project["sections"][1]["id"], 3.0)
    assert frame.size == (render.W, render.H)
    stills = autoproduce.preview(project["id"])
    assert len(stills) == 6 and all(p.exists() for p in stills) and stills[-1].name == "all.png"

    entry = autoproduce.read_topics()[-1]
    assert entry["project"] == project["id"] and entry["cards"] == ["headline", "bullets", "bullets", "icongrid", "chat", "quiz", "cta"]
    assert entry["format"] == "explainer" and entry["theme"] == "ocean" and entry["outro_style"] == "question"


# ---------- Refusals ----------

def test_an_unknown_field_layout_or_card_type_is_refused():
    p = plan()
    section_of(p, "Problem")["cards"][0]["content"]["subtitle"] = "Nope"
    section_of(p, "Example")["cards"][0]["layout"] = "carousel"
    section_of(p, "Outro")["cards"][0]["type"] = "poll"
    problems = refusals(p)
    assert "unknown field 'subtitle'" in problems
    assert "unknown layout 'carousel'" in problems
    assert "unknown card type 'poll'" in problems
    assert project_folders() == []


def test_a_field_that_saving_would_cut_is_refused():
    p = plan()
    section_of(p, "Hook")["cards"][0]["content"]["text"] = "word " * 40  # over 160 characters
    assert "would be changed or cut" in refusals(p)


def test_a_cue_is_refused():
    p = plan()
    section_of(p, "Hook")["cards"][0]["cues"] = {"text": {"line": 0, "word": 0, "text": "Stop"}}
    assert "cues are set" in refusals(p)


def test_a_too_short_script_is_refused():
    p = plan()
    p["sections"] = [s for s in p["sections"] if s["name"] != "How it works"]
    assert "Estimated length" in refusals(p) and "add about" in refusals(p)


def test_a_price_with_no_matching_fact_is_refused():
    p = plan()
    section_of(p, "Outro")["lines"][1] = "The paid plan is $20 but ten questions on the free one is enough."
    problems = refusals(p)
    assert "'$20'" in problems and "no matching fact" in problems

    # With a fact that has two sources, it's fine.
    p["facts"].append({"claim": "The paid plan costs $20 a month.", "sources": [
        {"url": "https://example.com/pricing", "title": "Pricing", "checked": "2026-12-01"},
        {"url": "https://example.org/news", "title": "News", "checked": "2026-12-01"}]})
    assert autoproduce.build([p])


def test_a_price_needs_two_sources_and_every_source_needs_a_url_and_date():
    p = plan()
    p["facts"] = [{"claim": "It launched in 2026.", "sources": [
        {"url": "https://example.com/a", "title": "A", "checked": "2026-12-01"}]},
        {"claim": "Claude and ChatGPT both have a free plan.", "sources": [{"url": "example.com", "title": "B"}]}]
    problems = refusals(p)
    assert "a price or date needs two sources" in problems
    assert "every source needs a URL and the date it was checked" in problems


def test_banned_wording_is_refused():
    p = plan()
    section_of(p, "Hook")["lines"][1] = "Here's the official way to study with AI, and it takes five minutes."
    assert "Banned wording 'official'" in refusals(p)


def test_a_chat_card_named_after_a_product_is_refused():
    p = plan()
    section_of(p, "How it works")["cards"][0]["content"]["name"] = "ChatGPT"
    assert "could pass for a real app's screenshot" in refusals(p)


def test_brand_icons_and_product_series_labels_are_refused():
    p = plan(series_label="CLAUDE")
    section_of(p, "Outro")["cards"][0]["content"]["icon"] = "youtube"
    problems = refusals(p)
    assert "company logo" in problems and "names a product" in problems


def test_card_parts_need_their_own_lines():
    p = plan()
    section_of(p, "Example")["cards"][0]["content"]["options"].append("Moves water around")  # one more part
    assert "4 script line(s)" in refusals(p)


def test_a_card_that_doesnt_fit_its_area_is_refused():
    p = plan()
    long = "This message is far too long for a phone screen and keeps going on and on and on and on. " * 2
    chat = section_of(p, "How it works")
    chat["cards"][0]["content"]["messages"] = [{"who": w, "text": long[:150]} for w in ["me", "them"] * 3]
    chat["lines"] += ["More words to read here."] * 4  # (this also makes it too long: both are reported)
    problems = refusals(p)
    assert "doesn't fit its area" in problems and "Estimated length" in problems


def test_a_topic_from_the_history_is_refused():
    autoproduce.build([plan()])
    again = plan(title="Quiz yourself with AI", format="myth-fact",
                 topic="Quiz yourself from your notes with an AI chat instead of rereading")
    assert "too close to an earlier one" in refusals(again)


def test_two_videos_in_one_batch_with_the_same_format_and_cards_are_refused():
    other = plan(title="Learn any recipe faster", topic="Turn a long recipe into a short checklist",
                 keywords=["cooking", "checklist"])
    problems = refusals(plan(), other)
    assert "Plan 2" in problems and "Same format and card order" in problems
    assert project_folders() == []  # one bad plan stops the whole batch


def test_a_video_matching_a_recent_render_is_refused():
    look = variety.look_of([{"id": f"s-{n}", "name": n, "lines": [], "visual": {"cards": [
        {"type": t, "layout": "auto", "entrance": "auto", "content": cards.card_types()[t].SAMPLE, "cues": {}}
        for t in types]}}
        for n, types in enumerate([["headline", "bullets"], ["bullets", "icongrid"], ["chat"], ["quiz"], ["cta"]])],
        "explainer", "ocean")   # the example plan's cards, section by section
    variety.add_entry({"kind": "render", "project": "older", "name": "Older video", "time": "2026-12-01", **look})
    assert "the recent render 'Older video'" in refusals(plan())


# ---------- Speaking speed ----------

def test_speaking_speed_comes_from_timed_takes_with_the_teleprompter_as_fallback():
    assert autoproduce.measured_wpm() == {"wpm": 150.0, "source": "teleprompter", "words": 0}
    projects.set_teleprompter_wpm(180)
    assert autoproduce.measured_wpm()["wpm"] == 180.0

    folder = projects.projects_dir() / "older" / "words"
    folder.mkdir(parents=True)
    # Two takes: 20 words over 7.5 s, and 20 words over 7.5 s (from the first word's start to the last word's end).
    for name in ("s-a", "s-b"):
        words = [{"word": "w", "start": 0.15 + i * 0.375, "end": 0.15 + i * 0.375 + 0.3} for i in range(20)]
        words[-1]["end"] = 0.15 + 7.5
        (folder / f"{name}.json").write_text(json.dumps({"words": words}))
    assert autoproduce.measured_wpm() == {"wpm": 160.0, "source": "recordings", "words": 40}


# ---------- What's kept ----------

def test_the_auto_block_survives_editing_and_the_tip_can_be_hidden():
    project = autoproduce.build([plan()])[0]
    saved = projects.load_project(project["id"])
    sections = copy.deepcopy(saved["sections"])
    sections[0]["lines"].append("One more line.")
    projects.save_project(project["id"], "Renamed", sections)
    after = projects.load_project(project["id"])
    assert after["name"] == "Renamed" and after["auto"] == saved["auto"]

    srv = BackgroundServer()
    srv.start()
    try:
        req = urllib.request.Request(f"{srv.url}/api/projects/{project['id']}/tip", method="PUT",
                                     data=json.dumps({"hidden": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            assert json.loads(resp.read())["hidden"] is True
    finally:
        srv.stop()
    assert projects.load_project(project["id"])["auto"]["tip"]["hidden"] is True


def test_the_topic_history_grows_and_keeps_its_size_limit(monkeypatch):
    monkeypatch.setattr(autoproduce, "KEEP_TOPICS", 3)
    for i in range(5):
        autoproduce.add_topic({"topic": f"Topic {i}"})
    assert [e["topic"] for e in autoproduce.read_topics()] == ["Topic 2", "Topic 3", "Topic 4"]


def test_context_lists_what_claude_needs():
    autoproduce.build([plan()])
    info = autoproduce.context()
    assert info["channel"]["target_seconds"] == [68, 78]
    assert info["past_topics"][0]["title"] == "Stop rereading your notes"
    assert {t["id"] for t in info["card_types"]} == set(cards.card_types())
    assert next(t for t in info["themes"] if t["id"] == "ocean")["recent_uses"] == 1
    assert info["suggested_next_outro"] in {"follow", "save"}  # "question" was just used
    assert "youtube" in info["blocked_icons"]


# ---------- Cards pop in on their lines in a real take ----------

def test_card_parts_follow_every_line_when_the_first_word_comes_early():
    """In a real cleaned take the first word comes right at the start (cleanup.START_ROOM, 0.02 s in), before
    a card may appear in a section without a "#N" title. The first line still brings the first part, so 3
    parts land on 3 lines. (In the video's opening Hook all 3 are on screen from frame 0 instead.)"""
    lines = ["Here is the hook.", "First point here.", "Second point here."]
    words = autoproduce.estimated_words(lines, 0.0, 150)
    assert words[0]["start"] == pytest.approx(cleanup.START_ROOM)
    bullets = {"type": "bullets", "layout": "dots", "entrance": "auto", "cues": {},
               "content": {"heading": "", "bullets": ["A", "B", "C"], "icons": []}}
    video = {"series_label": "", "header_style": "named", "progress_style": "plain", "theme": "default"}
    # After the opening Hook (a short one, with no cards), starting 1 s into the video.
    words = autoproduce.estimated_words(lines, 1.0, 150)
    opening = {"id": "s-0", "name": "Hook", "start": 0.0, "end": 1.0, "lines": [], "visual": None, "words": []}
    for name in ("Outro", "Problem"):  # no header, and a section name
        sec = {"id": "s-1", "name": name, "start": 1.0, "end": 7.0, "lines": lines,
               "visual": {"cards": [bullets]}, "words": words}
        placed = render.make_timeline([opening, sec], video)["sections"][1]
        times = placed["cards"][0]["times"]
        base = placed["title_at"] + (cards.FALLBACK_DELAY if name != "Outro" else 0)
        line_starts = [w["start"] - cards.CUE_LEAD for i, w in enumerate(words) if i == 0 or words[i - 1]["line"] != w["line"]]
        expected = [max(line_starts[0], base)] + line_starts[1:]
        assert [times[f"bullet-{i}"] for i in range(3)] == pytest.approx(expected), name
    # In the video's opening Hook, none of them waits for a line: all 3 are there from frame 0.
    hook = {"id": "s-1", "name": "Hook", "start": 0.0, "end": 6.0, "lines": lines, "visual": {"cards": [bullets]},
            "words": autoproduce.estimated_words(lines, 0.0, 150)}
    times = render.make_timeline([hook], video)["sections"][0]["cards"][0]["times"]
    assert set(times.values()) == {0.0}
