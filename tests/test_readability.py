"""Fixes from the review of the first real render (2026-12-03): readable cards and the 3-second rule.

- Card text is never smaller than 44 px on the 1080-wide video, for every card type and layout, in every
  kind of card area (Hook/Outro, under a section name, under a "#N" title), and no card has to be
  shrunk below that. Cards are drawn bigger than their written size and centered between header and captions.
- Text on an accent-colored chat bubble (or any accent/success fill) is readable in every theme.
- The 3-second rule: something on screen changes at least every 3 s (a section, header, card part, or a
  motion beat: the cards' slow push-in), the hook changes again within 2.5 s, motion alone never carries
  more than 6 s, and autoproduce refuses a plan that breaks it.
- Card parts whose text is said out loud (headline phrases, bullets, ...) appear as they're said.
"""

import numpy as np
import pytest

from app import autoproduce, cards, motion, render
from app.cards import chat
from app.drawing import MIN_TEXT, Kit, contrast
from app.render import make_timeline
from tests.test_autoproduce import plan, refusals, section_of
from tests.test_cards import card, every_type_and_layout, sample_for, scene_of, section
from tests.test_render import settings, words


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


HEADERS = [("Hook", "numbered"), ("#1 Coding", "numbered"), ("Studying", "named")]
CARD_LAYERS = ("background", "top_bar", "header", "captions")


# ---------- Readable cards ----------

def test_the_kit_never_draws_card_text_below_the_minimum():
    kit = Kit(800, 0.5, render.load_theme()["colors"])
    assert kit.px("card", 20) == MIN_TEXT == 44
    assert kit.px("icon", 20) == 10            # icons aren't text: they keep their scaled size
    kit.font("card_bold", 20)
    assert kit.smallest == MIN_TEXT


@pytest.mark.parametrize("type_id,layout", list(every_type_and_layout()))
def test_card_text_is_at_least_44px_in_every_card_area(type_id, layout):
    for name, header in HEADERS:
        s = scene_of([section(name, [card(type_id, layout, content=sample_for(type_id, layout))])], header)
        _, width, _, drawn = s.card_rooms(s.timeline["sections"][0])
        for timed, _, _, allowed in drawn:
            assert cards.fits(timed["card"], width, allowed, s.colors), (name, "shrunk as a last resort")
            assert cards.text_size(timed["card"], width, allowed, s.colors) >= MIN_TEXT, name


def test_cards_are_drawn_bigger_than_before_and_centered_between_header_and_captions():
    s = scene_of([section("Studying", [card("chat", "bubbles")])], "named")
    sec = s.timeline["sections"][0]
    area, width, room, drawn = s.card_rooms(sec)
    timed = drawn[0][0]
    # The chat text is written at 37 px; it now gets at least 1.5x that.
    assert cards.text_size(timed["card"], width, room, s.colors) >= 1.5 * chat.TEXT_SIZE
    # Centered: the empty space above the card matches the space below it (within a few pixels).
    box = s.frame(min(sec["beats"]) - 0.1, skip=CARD_LAYERS).getchannel("A").getbbox()
    above, below = box[1] - area[1], area[3] - box[3]
    assert abs(above - below) <= 8, (above, below)
    assert box[3] - box[1] >= 0.6 * (area[3] - area[1])  # it fills most of the space, no big empty gap


@pytest.mark.parametrize("theme", ["default", "ocean", "grove", "neon"])
def test_text_on_an_accent_chat_bubble_is_readable(theme):
    colors = render.load_theme(theme)["colors"]
    kit = Kit(800, 1.6, colors)
    assert contrast(colors["accent"], (*kit.on("accent")[:3],)) >= 4.5
    assert contrast(colors["success"], (*kit.on("success")[:3],)) >= 4.5
    # In the drawn bubble: the fill is the accent, and the text on it stands out by at least 4.5:1.
    tile = np.asarray(chat.bubble(kit, "my code doesn't work, help", True, 700))
    solid = tile[tile[..., 3] == 255][:, :3]
    fill = tuple(int(v) for v in np.median(solid, axis=0))
    assert contrast(fill, colors["accent"]) < 1.1
    best = max(contrast(fill, tuple(int(v) for v in px)) for px in solid[::7])
    assert best >= 4.5, (theme, best)


# ---------- Spoken parts ----------

def test_headline_builds_up_phrase_by_phrase_as_it_is_said():
    content = {"text": "Stop typing: my code doesn't work", "highlight": "doesn't work", "marks": [],
               "marks_style": "circles"}
    script = "Stop typing: my code doesn't work.|If that's all you tell AI, you get a guess."
    s = scene_of([section("Hook", [card("headline", content=content)], script=script, end=8.0)])
    sec = s.timeline["sections"][0]
    times = sec["cards"][0]["times"]
    assert list(times) == ["text", "text-1", "highlight"]          # "Stop typing:" / "my code" / "doesn't work"
    said = {w["word"]: w["start"] for w in sec["words"]}
    assert abs(times["text-1"] - (said["my"] - cards.CUE_LEAD)) < 1e-6
    assert abs(times["highlight"] - (said["doesn't"] - cards.CUE_LEAD)) < 1e-6
    assert times["text"] < times["text-1"] < times["highlight"] < 2.5


def test_a_bullet_said_mid_line_appears_when_it_is_said():
    content = {"heading": "", "bullets": ["The full error", "What you expected"], "icons": []}
    script = "Paste two things.|First, the full error message.|Then say what you expected."
    s = scene_of([section("Studying", [card("bullets", "dots", content=content)], script=script)], "named")
    sec = s.timeline["sections"][0]
    said = {w["word"]: w["start"] for w in sec["words"]}
    times = sec["cards"][0]["times"]
    assert abs(times["bullet-0"] - (said["full"] - 0.32 - cards.CUE_LEAD)) < 1e-6   # at "the full error"
    assert abs(times["bullet-1"] - (said["expected."] - 0.64 - cards.CUE_LEAD)) < 1e-6  # at "what you expected"


# ---------- The 3-second rule ----------

def hook(content, script, end=10.0):
    return {"id": "s-hook", "name": "Hook", "start": 0.0, "end": end, "lines": script.split("|"),
            "visual": {"cards": [card("headline", content=content)]}, "words": words(script, 0.15)}


SCRIPT = "Stop typing: my code doesn't work.|If that's all you tell AI,|you get a guess, not a fix."


def test_a_headline_that_sits_still_breaks_the_rule():
    unsaid = {"text": "Debugging done right", "highlight": "", "marks": [], "marks_style": "circles"}
    timeline = make_timeline([hook(unsaid, SCRIPT)], settings("named", "plain"))
    problems = " ".join(render.beat_problems(timeline))
    assert "No new card part for 9.9 s in 'Hook'" in problems   # push-ins alone carry it for ~10 s
    # Without the push-ins it would sit completely still, and the hook wouldn't change by 2.5 s.
    timeline["sections"][0]["beats"] = []
    assert not render.hook_changes_in_time(timeline)
    assert "hook doesn't change within its first 2.5 seconds" in " ".join(render.beat_problems(timeline))


def test_a_headline_built_up_as_it_is_said_keeps_the_hook_moving():
    said = {"text": "Stop typing: my code doesn't work", "highlight": "doesn't work", "marks": [], "marks_style": "circles"}
    timeline = make_timeline([hook(said, SCRIPT, end=7.0)], settings("named", "plain"))
    assert render.hook_changes_in_time(timeline)
    assert render.still_stretches(timeline) == []
    assert render.beat_problems(timeline) == []


def test_still_stretches_are_found_and_measured():
    unsaid = {"text": "Debugging done right", "highlight": "", "marks": [], "marks_style": "circles"}
    timeline = make_timeline([hook(unsaid, SCRIPT)], settings("named", "plain"))
    timeline["sections"][0]["beats"] = []                      # without motion beats: one long still
    stills = render.still_stretches(timeline)
    assert len(stills) == 1 and stills[0]["section"] == "Hook" and stills[0]["seconds"] > 9
    gaps = np.diff([c["t"] for c in render.visual_changes(timeline)] + [timeline["duration"]])
    assert max(gaps) == pytest.approx(stills[0]["seconds"], abs=0.01)


def test_motion_beats_fill_gaps_between_card_parts_and_move_the_cards():
    s = scene_of([section("Studying", [card("stat", "count")], end=12.0)], "named")
    sec = s.timeline["sections"][0]
    assert sec["beats"], "a long gap after the last card part gets push-ins"
    assert all(b > min(sec["cards"][0]["times"].values()) for b in sec["beats"])  # only once a card is showing
    assert render.still_stretches(s.timeline) == []
    changes = [c["t"] for c in render.visual_changes(s.timeline)] + [s.timeline["duration"]]
    assert max(np.diff(changes)) <= render.MAX_STILL
    # A beat visibly moves the card.
    beat = sec["beats"][0]
    before = np.asarray(s.frame(beat - 0.05, skip=CARD_LAYERS))
    after = np.asarray(s.frame(beat + motion.PUSH_LENGTH + 0.05, skip=CARD_LAYERS))
    assert not np.array_equal(before, after)
    # ...and keeps it inside the card area.
    area, _ = s.placed_cards(sec)
    for t in np.arange(beat, sec["end"] - 0.4, 0.3):
        box = s.frame(float(t), skip=CARD_LAYERS).getchannel("A").getbbox()
        assert box[0] >= area[0] and box[1] >= area[1] and box[2] <= area[2] and box[3] <= area[3], (t, box)


def test_the_render_page_and_render_json_report_still_stretches():
    unsaid = {"text": "Debugging done right", "highlight": "", "marks": [], "marks_style": "circles"}
    summary = render.timeline_summary(make_timeline([hook(unsaid, SCRIPT)], settings("named", "plain")))
    assert summary["beats"] and "hook" in summary["beats"][0]


def test_autoproduce_refuses_a_plan_that_breaks_the_3_second_rule():
    assert autoproduce.check_plan(plan())  # the skill's example keeps moving
    p = plan()
    headline = section_of(p, "Hook")["cards"][0]["content"]
    headline.update(text="Study smarter tonight", highlight="", marks=[])   # nothing in it is said
    problems = refusals(p)
    assert "No new card part" in problems and "'Hook'" in problems
