"""Fixes from the review of the first real render (2026-12-03): readable cards and the 3-second rule.

- Card text is never smaller than 44 px on the 1080-wide video (since 2026-12-05: capital letters 44 px tall), for every card type and layout, in every
  kind of card area (Hook/Outro, under a section name, under a "#N" title), and no card has to be
  shrunk below that. Cards are drawn bigger than their written size and centered between header and captions.
- Text on an accent-colored chat bubble (or any accent/success fill) is readable in every theme.
- The 3-second rule: something on screen changes at least every 3 s (a section, header, card part, or a
  motion beat: the cards' slow push-in), the hook changes by 3 s (after its 2-second opening hold; it was
  "within 2.5 s" while the headline built up), motion alone never carries more than 6 s, and autoproduce
  refuses a plan that breaks it.
- The opening frame (2026-12-04): the hook's whole headline and its problem card are on screen at frame 0.
- Card parts whose text is said out loud (headline phrases, bullets, ...) appear as they're said.
"""

import numpy as np
import pytest

from app import autoproduce, cards, motion, render
from app.cards import chat
from app.drawing import MIN_TEXT, Kit, cap_height, contrast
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
    """The minimum is measured on the letters (review of 2026-12-05): capitals at least 44 px tall, which
    takes a ~61 px font. (It used to be a 44 px font, whose capitals are only 32 px tall.)"""
    kit = Kit(800, 0.5, render.load_theme()["colors"])
    assert MIN_TEXT == 44
    for kind in ("card", "card_bold", "title", "code"):
        assert cap_height(kind, kit.px(kind, 20)) >= MIN_TEXT > cap_height(kind, kit.px(kind, 20) - 1), kind
    assert kit.px("icon", 20) == 10            # icons aren't text: they keep their scaled size
    kit.font("card_bold", 20)
    assert kit.shortest_caps >= MIN_TEXT and kit.smallest == kit.px("card_bold", 20)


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
    """After the hook, a headline builds up as it's said. In the video's opening Hook it doesn't: it's
    whole from frame 0 (see test_frame_0_shows_the_whole_headline_and_the_problem_card)."""
    content = {"text": "Stop typing: my code doesn't work", "highlight": "doesn't work", "marks": [],
               "marks_style": "circles"}
    script = "Stop typing: my code doesn't work.|If that's all you tell AI, you get a guess."
    opening = {"id": "s-open", "name": "Hook", "start": 0.0, "end": 1.0, "lines": [], "visual": None, "words": []}
    s = scene_of([opening, section("Outro", [card("headline", content=content)], script=script, start=1.0, end=9.0)])
    sec = s.timeline["sections"][1]
    times = sec["cards"][0]["times"]
    assert list(times) == ["text", "text-1", "highlight"]          # "Stop typing:" / "my code" / "doesn't work"
    said = {w["word"]: w["start"] for w in sec["words"]}
    assert abs(times["text-1"] - (said["my"] - cards.CUE_LEAD)) < 1e-6
    assert abs(times["highlight"] - (said["doesn't"] - cards.CUE_LEAD)) < 1e-6
    assert times["text"] < times["text-1"] < times["highlight"] < sec["start"] + 2.5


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
    assert "No new card part for 10.0 s in 'Hook'" in problems   # push-ins alone carry it for 10 s
    assert timeline["sections"][0]["beats"][0] >= render.HOOK_HOLD   # and none before the 2-second hold
    # Without the push-ins it would sit completely still, and the hook wouldn't change by 3 s.
    timeline["sections"][0]["beats"] = []
    assert not render.hook_changes_in_time(timeline)
    assert "hook doesn't change within its first 3 seconds" in " ".join(render.beat_problems(timeline))


def test_a_hook_with_its_problem_card_and_a_said_chip_keeps_moving():
    """The whole headline and the problem card are there from frame 0; the chip said after the 2-second
    hold ("a guess, not a fix") is what changes next."""
    said = {"text": "Stop typing: my code doesn't work", "highlight": "doesn't work", "marks": ["A guess, not a fix"],
            "marks_style": "chips"}
    sec = hook(said, SCRIPT, end=7.0)
    sec["visual"]["cards"].append(card("chat", "bubbles", content=PROBLEM_CHAT))
    timeline = make_timeline([sec], settings("named", "plain"))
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


# ---------- The opening frame (2026-12-04: the first video lost most viewers at 0:01) ----------

PROBLEM_CHAT = {"name": "AI", "messages": [{"who": "me", "text": "my code doesn't work"},
                                           {"who": "them", "text": "Maybe a typo? Try restarting?"}]}
HOOK_HEADLINE = {"text": "Stop typing: my code doesn't work", "highlight": "doesn't work",
                 "marks": ["A guess, not a fix"], "marks_style": "chips"}
HOOK_SCRIPT = "Stop typing: my code doesn't work.|If that's all you tell AI,|you'll get a guess, not a fix."


def opening_scene(the_cards):
    sec = {"id": "s-hook", "name": "Hook", "start": 0.0, "end": 8.0, "lines": HOOK_SCRIPT.split("|"),
           "visual": {"cards": the_cards}, "words": words(HOOK_SCRIPT, 0.02)}
    timeline = make_timeline([sec], settings("named", "plain"))
    return render.Scene(timeline, render.load_theme())


def test_frame_0_shows_the_whole_headline_and_the_problem_card():
    s = opening_scene([card("headline", "center", content=HOOK_HEADLINE), card("chat", "bubbles", content=PROBLEM_CHAT)])
    sec = s.timeline["sections"][0]
    headline, chat_card = sec["cards"]
    assert set(headline["from_start"]) == {"text", "text-1", "highlight"}   # the whole headline, not the chip
    assert set(chat_card["from_start"]) == {"message-0", "message-1"}       # the bad prompt and the bad answer
    assert render.opening_problems(s.timeline) == []
    # Drawn: at frame 0 every one of those parts is fully there (no build-in), in pixels.
    area, placed = s.placed_cards(sec)
    frame0 = np.asarray(s.frame(0.0, skip=CARD_LAYERS))
    for timed, pieces, top in placed:
        for p in pieces:
            if p.key in timed["from_start"]:
                x, y = round(area[0] + render.CARD_MARGIN + p.x), round(area[1] + top + p.y)
                drawn = frame0[y:y + p.image.height, x:x + p.image.width, 3]
                assert drawn.max() == 255, p.key
    # Nothing builds in or moves for the first 2 s (the background and captions aside).
    assert np.array_equal(frame0, np.asarray(s.frame(render.HOOK_HOLD - 0.05, skip=CARD_LAYERS)))
    # Then the chip, said after 2 s, still pops in when it's said.
    assert headline["times"]["mark-0"] >= render.HOOK_HOLD
    assert render.hook_changes_in_time(s.timeline)


def test_a_text_only_hook_is_flagged():
    s = opening_scene([card("headline", "center", content=HOOK_HEADLINE)])
    problems = render.opening_problems(s.timeline)
    assert len(problems) == 1 and "only text" in problems[0]
    assert problems[0] in render.beat_problems(s.timeline)    # so autoproduce refuses it and the Render page shows it


def test_a_video_that_does_not_open_on_a_hook_is_flagged():
    sec = section("#1 Coding", [card("code")])
    problems = render.opening_problems(make_timeline([sec], settings()))
    assert problems and "not a hook" in problems[0]


# ---------- Review of the podcast render (2026-12-05) ----------
# 1. A card's box never shows up empty: it comes in with its first part and hugs what's in it so far.
# 2. Text is checked by what the eye sees: capitals at least 44 px tall, and none of it cut short ("…").
# 3. A card on screen by itself is drawn big and centered; what's showing is always centered.

def drawn_box(s, t):
    return s.frame(t, skip=CARD_LAYERS).getchannel("A").getbbox()


@pytest.mark.parametrize("type_id,layout", list(every_type_and_layout()))
def test_capitals_are_44px_tall_and_nothing_is_cut_in_every_card_area(type_id, layout):
    for name, header in HEADERS:
        s = scene_of([section(name, [card(type_id, layout, content=sample_for(type_id, layout))])], header)
        _, width, _, drawn = s.card_rooms(s.timeline["sections"][0])
        for timed, _, _, allowed in drawn:
            assert cards.letter_height(timed["card"], width, allowed, s.colors) >= MIN_TEXT, name
            assert cards.cut_text(timed["card"], width, allowed, s.colors) == [], name


def test_text_cut_short_does_not_count_as_fitting():
    long_line = {"file": "", "code": ["result = compute_the_average_of(my_numbers)"], "badge": "", "before": []}
    s = scene_of([section("Studying", [card("code", "editor", content=long_line)])], "named")
    _, width, room, drawn = s.card_rooms(s.timeline["sections"][0])
    c = drawn[0][0]["card"]
    assert cards.cut_text(c, width, room, s.colors) == [long_line["code"][0]]
    assert not cards.fits(c, width, room, s.colors)   # so autoproduce refuses it


def test_a_card_box_hugs_the_parts_shown_so_far_and_is_never_empty():
    content = {"heading": "Audio Overview", "bullets": ["Two AI hosts", "Your key ideas", "On a walk"], "icons": []}
    script = "Then press Audio Overview.|It makes two AI hosts,|who talk through your key ideas.|So review on a walk."
    s = scene_of([section("Studying", [card("bullets", "dots", content=content)], script=script, end=12.0)], "named")
    sec = s.timeline["sections"][0]
    times = sec["cards"][0]["times"]
    assert drawn_box(s, times["heading"] - 0.05) is None            # nothing at all before the first part
    heading_only = drawn_box(s, times["bullet-0"] - 0.05)
    everything = drawn_box(s, min(sec["beats"] + [sec["end"] - 0.4]) - 0.05)
    # With only its heading, the panel is a short box around it, not the full-size panel.
    assert heading_only[3] - heading_only[1] < 0.5 * (everything[3] - everything[1])
    # The panel is drawn shorter, never squashed: same width, same corners.
    assert heading_only[2] - heading_only[0] == everything[2] - everything[0]


def test_the_call_to_action_arrives_with_its_headline():
    content = {"icon": "bookmark", "headline": "Save this", "subline": ""}
    for layout in ("banner", "centered"):
        c = card("cta", layout, content=content)
        assert [key for key, _ in cards.card_elements(c)] == ["headline"]   # the icon is part of it
        script = "Try it with your next test.|Start with one chapter.|Save this so you have it later."
        s = scene_of([section("Outro", [c], script=script, end=8.0)], "named")
        sec = s.timeline["sections"][0]
        said = next(w["start"] for w in sec["words"] if w["word"] == "Save")
        assert abs(sec["cards"][0]["times"]["headline"] - (said - cards.CUE_LEAD)) < 1e-6
        assert drawn_box(s, said - cards.CUE_LEAD - 0.05) is None          # no box with only an icon before it
    # With no headline, the icon is its own part.
    lone = card("cta", "centered", content={"icon": "bookmark", "headline": "", "subline": ""})
    assert [key for key, _ in cards.card_elements(lone)] == ["icon"]


def test_a_card_alone_is_drawn_big_and_centered_then_shrinks_into_the_stack():
    first = card("bullets", "dots", content={"heading": "", "bullets": ["Make a notebook", "Add your slides"], "icons": []})
    second = card("icongrid", "grid", content={"heading": "", "items": [
        {"icon": "file-text", "label": "A PDF"}, {"icon": "file", "label": "Google Doc"},
        {"icon": "circle-play", "label": "YouTube"}, {"icon": "globe", "label": "Website"}]})
    script = "First, make a notebook.|Then add your slides.|A PDF,|a Google Doc,|YouTube,|or a website."
    s = scene_of([section("Studying", [first, second], script=script, end=14.0)], "named")
    sec = s.timeline["sections"][0]
    area = s.card_layout(sec)["area"]
    t_alone = min(sec["cards"][1]["times"].values()) - 0.05
    alone = drawn_box(s, t_alone)
    # Centered in the card area while it's alone (not stuck at the top with the middle empty).
    above, below = alone[1] - area[1], area[3] - alone[3]
    assert abs(above - below) <= 8, (above, below)
    # Drawn bigger alone than once the second card shares the space.
    layout = s.card_layout(sec)
    assert layout["cards"][0]["ratio"] < 0.95
    stacked = render.card_state(layout, 0, sec["end"] - 0.5)
    assert stacked["alone"] == pytest.approx(0.0) and render.card_state(layout, 0, t_alone)["alone"] == 1.0
    # Both end up stacked inside the area, without overlapping.
    _, placed = s.placed_cards(sec)
    (_, top_pieces, top_y), (_, bottom_pieces, bottom_y) = placed
    assert top_y + cards.pieces_box(top_pieces)[3] <= bottom_y + cards.pieces_box(bottom_pieces)[1]


def test_layout_changes_glide_instead_of_jumping():
    first = card("bullets", "dots", content={"heading": "", "bullets": ["Make a notebook", "Add your slides"], "icons": []})
    second = card("quiz", "list", content={"label": "", "question": "Which came first?",
                                           "options": ["Printing press", "Steam engine"], "answer": "1"})
    script = "First, make a notebook.|Then add your slides.|Which came first?|The printing press,|or the steam engine?"
    s = scene_of([section("Studying", [first, second], script=script, end=14.0)], "named")
    sec = s.timeline["sections"][0]
    layout = s.card_layout(sec)
    change = min(sec["cards"][1]["times"].values())
    ys = [render.card_state(layout, 0, change + k * render.LAYOUT_MOVE / 6)["offset"]["shared"][1] for k in range(7)]
    steps = np.abs(np.diff(ys))
    assert steps.max() < 0.75 * abs(ys[-1] - ys[0]), ys     # no single jump covers the whole move


SOURCES = {"heading": "", "items": [{"icon": "file-text", "label": "A PDF"}, {"icon": "file", "label": "Google Doc"},
                                   {"icon": "circle-play", "label": "YouTube video"}]}
STEPS = {"heading": "", "bullets": ["Make a notebook", "Slides from your biology class"], "icons": []}


def test_two_cards_split_the_space_so_both_stay_readable():
    """Sharing the space in proportion to full heights can leave one card too short for readable text;
    then it gets the height it needs and the other card the rest."""
    grid = {"heading": "", "items": [{"icon": "file", "label": label} for label in ("PDF", "Doc", "Website", "Video")]}
    s = scene_of([section("Studying", [card("bullets", "dots", content=STEPS),
                                       card("icongrid", "grid", content=grid)])], "named")
    _, width, room, drawn = s.card_rooms(s.timeline["sections"][0])
    need = cards.least_height(drawn[0][0]["card"], width, s.colors)
    full = [cards.prepare(timed["card"], width, room, s.colors)[1] for timed, *_ in drawn]
    assert int((room - render.CARD_STACK_GAP) * full[0] / sum(full)) < need   # a plain split was too tight
    for timed, _, _, allowed in drawn:
        assert cards.fits(timed["card"], width, allowed, s.colors), timed["card"]["type"]


def test_an_auto_layout_that_would_be_unreadable_is_switched():
    """A 2×2 grid of long labels next to a list can't be readable; on Auto, the grid becomes a list."""
    grid = card("icongrid", "auto", content=SOURCES)
    grid["auto_layout"] = "grid"            # what Auto picked from the history of recent videos
    s = scene_of([section("Studying", [card("bullets", "dots", content=STEPS), grid])], "named")
    sec = s.timeline["sections"][0]
    assert cards.used_layout(sec["cards"][1]["card"]) != "grid"
    assert s.too_small(sec) == []
    # A layout you picked yourself is left alone (autoproduce refuses plans like that instead).
    s = scene_of([section("Studying", [card("bullets", "dots", content=STEPS),
                                       card("icongrid", "grid", content=SOURCES)])], "named")
    sec = s.timeline["sections"][0]
    assert cards.used_layout(sec["cards"][1]["card"]) == "grid" and s.too_small(sec)
