"""M8a tests: the card library (part 1).

- Contract test: every card type's example, in every layout and every entrance style, under every
  kind of header, draws without errors and stays inside the card area. A new card file gets this
  test for free, because the test finds card types the same way the app does.
- Every card color comes from the theme (the same all-different test palette as M6).
- Cue timing with `say` audio: each cued element appears for its word, within 0.15 s.
- Fallback timing (no cues) follows the script's lines, and pops are never closer than 0.25 s.
- A cue whose word is edited out of the script is reported as broken; one whose word moved follows it.
- Sections without cards render exactly as in M6.
Every test uses a temporary projects folder, so your real projects are never touched.
"""

import io
import json
import urllib.error
import urllib.request

import numpy as np
import pytest
from PIL import Image

from app import cards, motion, projects, render
from app.render import SAFE, Scene, make_timeline
from app.server import BackgroundServer
from app.timing import align
from tests.test_render import SECTIONS, TEST_PALETTE, settings, words
from tests.test_timing import RATE, build_take, say_word  # noqa: F401 (say_word is a fixture)


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


SCRIPT = "Number one. Coding.|Paste in a function and ask why it breaks.|Claude explains every line."


def card(type_id, layout="auto", entrance="auto", content=None, cues=None):
    module = cards.card_types()[type_id]
    return {"type": type_id, "layout": layout, "entrance": entrance,
            "content": content if content is not None else module.SAMPLE, "cues": cues or {}}


def section(name="#1 Coding", the_cards=(), script=SCRIPT, start=0.0, end=9.0):
    return {"id": "s-test", "name": name, "start": start, "end": end, "lines": script.split("|"),
            "visual": {"cards": list(the_cards)}, "words": words(script, start + 0.3)}


def scene_of(sections, header="numbered", theme=None):
    return Scene(make_timeline(sections, settings(header, "numbered")), theme or render.load_theme())


def every_type_and_layout():
    for type_id, module in cards.card_types().items():
        for layout, _ in module.LAYOUTS:
            yield type_id, layout


def sample_for(type_id, layout):
    module = cards.card_types()[type_id]
    return getattr(module, "LAYOUT_SAMPLES", {}).get(layout, module.SAMPLE)


# ---------- Finding card types ----------

def test_the_four_card_types_are_found_with_their_layouts():
    types = cards.card_types()
    assert set(types) >= {"headline", "code", "chat", "bullets"}
    for type_id, module in types.items():
        assert 2 <= len(module.LAYOUTS) <= 4, type_id
        keys = [f["key"] for f in module.FIELDS]
        assert len(keys) == len(set(keys)), type_id
        assert cards.clean_content(module, module.SAMPLE) == module.SAMPLE, f"{type_id}'s example isn't tidy"
    described = cards.describe()
    assert {t["id"] for t in described["types"]} == set(types)
    assert described["entrances"] == list(motion.ENTRANCE_STYLES)


def test_a_card_file_missing_a_part_is_refused():
    class Broken:
        __name__ = "broken"
        NAME, DESCRIPTION, FIELDS, SAMPLE, ENTRANCE = "x", "x", [], {}, "pop"
        LAYOUTS = [("a", "A"), ("b", "B")]
    with pytest.raises(cards.CardError, match="elements"):
        cards.check_card_type(Broken)


# ---------- The contract test: every type × layout × entrance × header ----------

HEADERS = [("Hook", "numbered"), ("#1 Coding", "numbered"), ("Studying", "named")]


@pytest.mark.parametrize("type_id,layout", list(every_type_and_layout()))
def test_contract_every_card_draws_inside_the_card_area(type_id, layout):
    content = sample_for(type_id, layout)
    for name, header in HEADERS:
        for entrance in motion.ENTRANCE_STYLES:
            s = scene_of([section(name, [card(type_id, layout, entrance, content)])], header)
            sec = s.timeline["sections"][0]
            timed = sec["cards"][0]
            # Every element of the example gets drawn.
            area, placed = s.placed_cards(sec)
            drawn = {p.key for p in placed[0][1]}
            assert drawn == {key for key, _ in cards.card_elements(timed["card"])}, (name, entrance)
            # Mid-entrance and settled: nothing outside the card area (or the safe zone).
            moments = sorted({t + d for t in timed["times"].values() for d in (0.04, 0.12, 0.25)} | {8.5, 8.9})
            for t in moments[::2] + [moments[-1]]:
                box = s.frame(t, skip=("background", "top_bar", "header", "captions")).getchannel("A").getbbox()
                if box:
                    assert (box[0] >= area[0] and box[1] >= area[1] and box[2] <= area[2] and box[3] <= area[3]), \
                        (name, entrance, t, box, area)
                    assert box[0] >= SAFE[0] and box[2] <= SAFE[2] and box[3] <= SAFE[3]
            settled = s.frame(8.5, skip=("background", "top_bar", "header", "captions"))
            assert settled.getchannel("A").getbbox() is not None, (name, entrance, "nothing drawn")


def test_a_very_long_card_shrinks_to_fit():
    long_code = {"file": "x" * 150, "code": ["    " * 3 + "w" * 150] * 14, "badge": "W" * 150, "before": []}
    long_chat = {"name": "", "messages": [{"who": w, "text": "word " * 30} for w in ["me", "them"] * 3]}
    for c in [card("code", content=long_code), card("chat", "phone", content=long_chat),
              card("headline", content={"text": "Incomprehensibilities " * 8, "highlight": "", "marks": ["W" * 60] * 6,
                                        "marks_style": "chips"})]:
        s = scene_of([section("#12 A long title that wraps onto two lines here", [c])])
        area, _ = s.placed_cards(s.timeline["sections"][0])
        box = s.frame(8.5, skip=("background", "top_bar", "header", "captions")).getchannel("A").getbbox()
        assert box and box[1] >= area[1] and box[3] <= area[3] and box[0] >= area[0] and box[2] <= area[2]


# ---------- Colors ----------

def test_cards_only_use_theme_colors():
    data = json.loads((render.THEMES_DIR / "default.json").read_text())
    data["colors"] = TEST_PALETTE
    theme = render.parse_theme(data)
    for type_id, layout in every_type_and_layout():
        s = scene_of([section("#1 Coding", [card(type_id, layout, content=sample_for(type_id, layout))])], theme=theme)
        pixels = np.asarray(s.frame(8.5)).astype(int)
        assert pixels[..., 1].max() <= 2 and pixels[..., 2].min() >= 253, f"a color not from the theme in {type_id}/{layout}"


# ---------- Timing ----------

def test_cue_times_land_within_015_s_of_their_words_with_say_audio(say_word):
    lines = ["Paste in a function and ask why it breaks.", "Claude writes it, then explains every line."]
    audio, truth = build_take(say_word, lines, seed=2)
    result = align(audio, RATE, lines)
    cues = {"line-0": (0, 0, "Paste"), "line-1": (0, 3, "function"), "line-2": (1, 0, "Claude"),
            "line-3": (1, 4, "explains"), "badge": (1, 6, "line.")}
    c = card("code", cues={key: {"line": l, "word": w, "text": text} for key, (l, w, text) in cues.items()})
    sec = {"id": "s-say", "name": "#1 Coding", "start": 0.0, "end": len(audio) / RATE, "lines": lines,
           "visual": {"cards": [c]}, "words": result["words"]}
    times = make_timeline([sec], settings())["sections"][0]["cards"][0]["times"]
    index = {(l, w): i for i, (l, w) in enumerate((l, w) for l, line in enumerate(lines) for w in range(len(line.split())))}
    for key, (l, w, text) in cues.items():
        true_start = truth[index[l, w]][0]
        # The element starts 0.1 s early on purpose (CUE_LEAD), so it's fully in as the word lands.
        assert abs(times[key] + cards.CUE_LEAD - true_start) <= 0.15, (key, text, times[key], true_start)


def gaps(times: dict) -> list[float]:
    ordered = sorted(times.values())
    return [b - a for a, b in zip(ordered, ordered[1:])]


def after_a_hook(sec):
    """The section with a short, card-less Hook before it. The video's opening Hook is drawn whole from
    frame 0 (render.compose_opening), so ordinary card timing is tested in a section that comes later."""
    hook = {"id": "s-open", "name": "Hook", "start": 0.0, "end": sec["start"], "lines": [], "visual": None, "words": []}
    return [hook, sec]


def test_fallback_timing_never_pops_closer_than_025_s():
    crowded = card("bullets", content={"heading": "Lots", "bullets": [f"Point {i}" for i in range(6)],
                                       "icons": [{"icon": "play", "label": str(i)} for i in range(4)]})
    for script in [SCRIPT, "Short.", ""]:
        sec = section("Outro", [crowded], script=script, start=1.0, end=3.0)   # no header, like a Hook
        times = make_timeline(after_a_hook(sec), settings())["sections"][1]["cards"][0]["times"]
        assert len(times) == 11
        assert min(gaps(times)) >= cards.MIN_GAP - 1e-9, script
    # In the video's opening Hook they don't pop in at all: they're all there from frame 0.
    opening = make_timeline([section("Hook", [crowded], script="Short.", end=2.0)], settings())["sections"][0]
    assert set(opening["cards"][0]["times"].values()) == {0.0}
    # Cues on neighboring words (0.32 s apart in this made-up timing) plus un-cued parts in between.
    cued = card("code", cues={"line-0": {"line": 1, "word": 0, "text": "Paste"},
                              "line-3": {"line": 1, "word": 1, "text": "in"}})
    times = make_timeline([section(the_cards=[cued])], settings())["sections"][0]["cards"][0]["times"]
    assert min(gaps(times)) >= cards.MIN_GAP - 1e-9


def test_without_cues_elements_follow_the_script_lines():
    script = "Here is the hook.|First point here.|Second point here.|Third point here."
    sec = section("Outro", [card("bullets", "dots", content={"heading": "", "bullets": ["A", "B", "C"], "icons": []})],
                  script=script, start=1.0, end=10.0)   # no header, after the video's opening Hook
    times = make_timeline(after_a_hook(sec), settings())["sections"][1]["cards"][0]["times"]
    line_starts = [w["start"] for i, w in enumerate(sec["words"]) if i == 0 or sec["words"][i - 1]["line"] != w["line"]]
    assert [times[f"bullet-{i}"] for i in range(3)] == pytest.approx([t - cards.CUE_LEAD for t in line_starts[:3]])


def test_cards_appear_after_the_header_title_when_not_cued():
    timeline = make_timeline([section("#1 Coding", [card("code")])], settings())
    sec = timeline["sections"][0]
    assert min(sec["cards"][0]["times"].values()) >= sec["title_at"]


# ---------- Cues follow their words; removed words are flagged ----------

def test_a_cue_follows_its_word_and_a_removed_word_is_flagged():
    p = projects.create_project("Cues", "top5")
    sid = p["sections"][1]["id"]
    lines = ["Number one. Coding.", "Paste in a function and ask why it breaks."]
    c = card("code", cues={"line-0": {"line": 1, "word": 0, "text": "Paste"},
                           "badge": {"line": 1, "word": 8, "text": "breaks."}})
    sections = [dict(s) for s in p["sections"]]
    sections[1] = {**sections[1], "lines": lines, "visual": {"cards": [c]}}
    projects.save_project(p["id"], p["name"], sections)

    def report():
        section_ = projects.load_project(p["id"])["sections"][1]
        return {e["key"]: e for e in cards.cue_report(section_)[0]["elements"]}

    assert report()["line-0"]["state"] == "ok" and report()["badge"]["state"] == "ok"
    assert report()["line-1"]["state"] == "none"

    # Words added in front: both cues follow their words, and the new positions are saved.
    saved = projects.load_project(p["id"])
    saved["sections"][1]["lines"] = ["Number one. Coding.", "Okay so first, paste in a function and ask why it breaks."]
    projects.save_project(p["id"], p["name"], saved["sections"])
    got = report()
    assert got["line-0"]["state"] == "ok" and got["badge"]["state"] == "ok"
    stored = projects.load_project(p["id"])["sections"][1]["visual"]["cards"][0]["cues"]
    assert stored["line-0"] == {"line": 1, "word": 3, "text": "Paste"}

    # "breaks" edited out: that cue is broken, the other is fine.
    saved = projects.load_project(p["id"])
    saved["sections"][1]["lines"] = ["Number one. Coding.", "Okay so first, paste in a function and ask what's wrong."]
    projects.save_project(p["id"], p["name"], saved["sections"])
    got = report()
    assert got["badge"]["state"] == "broken" and got["line-0"]["state"] == "ok"
    # A broken cue just falls back to automatic timing when rendering.
    sec = {**section(the_cards=[projects.load_project(p["id"])["sections"][1]["visual"]["cards"][0]]),
           "lines": saved["sections"][1]["lines"]}
    sec["words"] = words("|".join(sec["lines"]), 0.3)
    assert "badge" in make_timeline([sec], settings())["sections"][0]["cards"][0]["times"]


def test_saving_tidies_card_data():
    p = projects.create_project("Tidy", "blank")
    raw = {"cards": [
        {"type": "code", "layout": "sideways", "entrance": "spin",
         "content": {"file": "  a.py ", "code": ["", "def f():", "    return 1", "", "  "], "badge": 5, "extra": "x"},
         "cues": {"line-1": {"line": 0, "word": 0, "text": "Hi"}, "junk": {"line": -1}}},
        "not a card",
    ]}
    saved = projects.save_project(p["id"], "Tidy", [{"id": None, "name": "S", "lines": ["Hi there"], "visual": raw}])
    c = saved["sections"][0]["visual"]["cards"]
    assert c == [{"type": "code", "layout": "auto", "entrance": "auto",
                  "content": {"file": "a.py", "code": ["def f():", "    return 1"], "badge": "", "before": []},
                  "cues": {"line-1": {"line": 0, "word": 0, "text": "Hi"}}}]


# ---------- Sections without cards look exactly as in M6 ----------

def test_sections_without_cards_render_exactly_as_in_m6():
    plain = scene_of(SECTIONS)
    variants = [
        [{**s, "lines": ["Some script."], "visual": None} for s in SECTIONS],
        [{**s, "lines": ["Some script."], "visual": {"cards": []}} for s in SECTIONS],
        [{**s, "visual": {"cards": [{"type": "no-such-card", "content": {}}]}} for s in SECTIONS],
        [{**s, "visual": {"cards": [card("code", content={"file": "", "code": [], "badge": "", "before": []})]}}
         for s in SECTIONS],  # a card with nothing filled in draws nothing
    ]
    for sections in variants:
        other = scene_of(sections)
        for t in [0.5, 4.0, 6.4, 9.0, 15.0]:
            assert np.array_equal(np.asarray(plain.frame(t)), np.asarray(other.frame(t))), t


def test_cards_dim_away_as_their_section_ends():
    s = scene_of([section("#1 Coding", [card("code")])])
    layer = lambda t: s.frame(t, skip=("background", "top_bar", "header", "captions")).getchannel("A")
    assert np.asarray(layer(8.5)).max() == 255
    assert np.asarray(layer(8.99)).max() < 60


# ---------- Through the app's server ----------

def call(srv, method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(srv.url + path, data=data, method=method, headers={"Content-Type": "application/json"})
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


def test_api_card_types_report_and_section_preview(srv):
    status, described = call(srv, "GET", "/api/cards")
    assert status == 200 and {"headline", "code", "chat", "bullets"} <= {t["id"] for t in described["types"]}
    assert call(srv, "GET", "/api/icons")[1]["icons"][:1]

    p = projects.create_project("Preview me", "top5")
    pid, sections = p["id"], [dict(s) for s in p["sections"]]
    sections[1].update(lines=["Number one. Coding.", "Paste in a function."],
                       visual={"cards": [card("code", cues={"badge": {"line": 1, "word": 0, "text": "Paste"}})]})
    status, _ = call(srv, "PUT", f"/api/projects/{pid}", {"name": p["name"], "sections": sections})
    assert status == 200
    sid = sections[1]["id"]

    status, report = call(srv, "GET", f"/api/projects/{pid}/cards")
    assert status == 200 and report[sections[0]["id"]] == []
    elements = {e["key"]: e for e in report[sid][0]["elements"]}
    assert elements["badge"]["state"] == "ok" and report[sid][0]["layout"] == "editor"

    # Not recorded yet: the preview uses estimated timing, and still draws the card.
    status, info = call(srv, "GET", f"/api/projects/{pid}/sections/{sid}/preview")
    assert status == 200 and info["estimated"] and info["length"] > 2
    assert set(info["cards"][0]["times"]) == set(elements)
    status, jpeg = call(srv, "GET", f"/api/projects/{pid}/sections/{sid}/preview.jpg?t={info['length'] - 0.5}", raw=True)
    assert status == 200
    frame = Image.open(io.BytesIO(jpeg))
    assert frame.size == (render.W, render.H)
    empty = render.section_preview_frame(pid, sections[2]["id"], 1.0)  # a section with no card, for comparison
    area = (SAFE[0], 750, SAFE[2], 1300)
    assert np.asarray(frame.convert("L").crop(area)).std() > np.asarray(empty.convert("L").crop(area)).std() + 5

    assert call(srv, "GET", f"/api/projects/{pid}/sections/s-nope/preview")[0] == 400
    assert call(srv, "GET", "/api/projects/no-such/cards")[0] == 404


# ---------- M8b: the second set of cards, stacked cards, parts that change as they appear ----------

def test_m8b_card_types_are_found():
    assert set(cards.card_types()) >= {"headline", "code", "chat", "bullets",
                                       "quiz", "edit", "icongrid", "stat", "cta"}
    assert cards.MAX_CARDS == 2
    for module in cards.card_types().values():
        assert set(cards.auto_entrances(module)) <= set(motion.ENTRANCE_STYLES)


TALL = {"code": {"file": "a.py", "code": [f"line_{i} = {i}" for i in range(14)], "badge": "Done", "before": []},
        "bullets": {"heading": "Lots", "bullets": [f"Point number {i} goes here" for i in range(6)], "icons": []}}


@pytest.mark.parametrize("name,header", HEADERS)
def test_two_stacked_cards_never_overlap_and_stay_in_the_area(name, header):
    types = list(cards.card_types())
    pairs = [(a, b) for a in types for b in types] + [("code", "bullets"), ("bullets", "code")]
    for a, b in pairs:
        first = card(a, content=TALL.get(a) if (a, b) == ("code", "bullets") else None)
        second = card(b, content=TALL.get(b) if (a, b) == ("code", "bullets") else None)
        s = scene_of([section(name, [first, second])], header)
        area, placed = s.placed_cards(s.timeline["sections"][0])
        assert len(placed) == 2, (a, b)
        (_, top_pieces, top_y), (_, bottom_pieces, bottom_y) = placed
        top_box, bottom_box = cards.pieces_box(top_pieces), cards.pieces_box(bottom_pieces)
        assert top_y + top_box[3] <= bottom_y + bottom_box[1], (a, b, "the cards overlap")
        assert bottom_y + bottom_box[3] <= area[3] - area[1], (a, b, "the second card spills out")
    # And the drawn frame, for a tall pair, stays inside the card area.
    s = scene_of([section(name, [card("code", content=TALL["code"]), card("bullets", content=TALL["bullets"])])], header)
    area, _ = s.placed_cards(s.timeline["sections"][0])
    box = s.frame(8.5, skip=("background", "top_bar", "header", "captions")).getchannel("A").getbbox()
    assert box[0] >= area[0] and box[1] >= area[1] and box[2] <= area[2] and box[3] <= area[3]


def test_two_cards_take_turns_and_keep_their_gaps():
    s = scene_of([section("#2 Studying", [card("chat"), card("quiz")])])
    first, second = s.timeline["sections"][0]["cards"]
    assert max(first["times"].values()) < min(second["times"].values())  # no cues: the top card goes first
    assert min(gaps({**{f"a{k}": v for k, v in first["times"].items()},
                     **{f"b{k}": v for k, v in second["times"].items()}})) >= cards.MIN_GAP - 1e-9


def test_a_number_counts_up_and_a_bar_fills_while_appearing():
    for layout in ("count", "bar", "ring"):
        c = card("stat", layout, content={"number": "1,250", "label": "", "compare": "500", "compare_label": ""})
        s = scene_of([section("#1 Coding", [c])])
        sec = s.timeline["sections"][0]
        _, placed = s.placed_cards(sec)
        number = next(p for p in placed[0][1] if p.key == "number")
        assert number.animate is not None
        start, middle, end = number.image_at(0.0), number.image_at(0.5), number.image_at(1.0)
        assert start.size == middle.size == end.size
        assert not np.array_equal(np.asarray(middle), np.asarray(end)), layout
        # In the video: part-way differs from settled, and it's done counting a moment later.
        area, _ = s.placed_cards(sec)
        x, y = area[0] + render.CARD_MARGIN + number.x, area[1] + placed[0][2] + number.y
        box = tuple(round(v) for v in (x, y, x + number.image.width, y + number.image.height))
        t0 = sec["cards"][0]["times"]["number"]
        shot = lambda t: np.asarray(s.frame(t, skip=("background", "top_bar", "header", "captions")).crop(box))
        assert not np.array_equal(shot(t0 + 0.4), shot(t0 + motion.FILL_LENGTH + 0.05)), layout
        # Settled: nothing changes afterwards (compared before the section's first motion beat moves the card).
        settled_at = min(sec["beats"] + [8.5]) - 0.05
        assert settled_at > t0 + motion.FILL_LENGTH + 0.05
        assert np.array_equal(shot(t0 + motion.FILL_LENGTH + 0.05), shot(settled_at)), layout


def test_count_up_keeps_the_way_the_number_is_written():
    stat = cards.card_types()["stat"]
    assert stat.shown("$1,200.5k", 0.5) == "$600.2k" or stat.shown("$1,200.5k", 0.5) == "$600.3k"
    assert stat.shown("87%", 0.0) == "0%" and stat.shown("87%", 1.0) == "87%"
    assert stat.shown("Half", 0.3) == "Half"  # not a number: shown as written
    assert stat.layout_fits({"number": "87%", "compare": ""}, "ring")
    assert not stat.layout_fits({"number": "3x", "compare": ""}, "ring")


def test_quiz_reveals_the_right_answer_only_when_asked():
    quiz = cards.card_types()["quiz"]
    keys = [k for k, _ in quiz.elements({**quiz.SAMPLE, "answer": "2"}, "list")]
    assert keys == ["question", "option-0", "option-1", "answer"]
    assert "answer" not in dict(quiz.elements({**quiz.SAMPLE, "answer": "none"}, "list"))
    assert "answer" not in dict(quiz.elements({**quiz.SAMPLE, "answer": "4"}, "list"))  # only 2 answers


# ---------- M8b: "Auto" picks what's been used least ----------

def auto_section(*the_cards, sid="s-a"):
    return {"id": sid, "name": "S", "lines": [], "visual": {"cards": list(the_cards)}}


def picked(sections):
    return [(c["type"], cards.used_layout(c), cards.used_entrance(c))
            for s in sections for c in cards.section_cards(s)]


def test_auto_with_no_history_picks_the_first_layout_that_suits():
    got = picked(cards.apply_auto([auto_section(card("code"), card("chat"))]))
    assert got == [("code", "editor", "type-on"), ("chat", "bubbles", "pop")]


def test_auto_favors_the_least_used_layout_and_entrance():
    usage = {"layouts": {"chat/bubbles": (3, 5), "chat/phone": (1, 9)},
             "entrances": {"chat/pop": (2, 4), "chat/slide-up": (1, 2)}}
    got = picked(cards.apply_auto([auto_section(card("chat"))], usage))
    assert got == [("chat", "thread", "fade")]  # thread and fade were never used
    usage["layouts"]["chat/thread"] = (1, 3)
    assert picked(cards.apply_auto([auto_section(card("chat"))], usage))[0][1] == "thread"  # tie with phone: used longer ago
    # A picked layout is never overridden, and only layouts that suit the content are used.
    assert picked(cards.apply_auto([auto_section(card("chat", "phone"))], usage))[0][1] == "phone"
    code = cards.apply_auto([auto_section(card("code", content=sample_for("code", "before_after")))], usage)
    assert picked(code)[0][1] == "before_after"


def test_cards_of_one_type_in_one_video_get_different_layouts_but_the_same_entrance():
    sections = [auto_section(card("bullets"), sid=f"s-{i}") for i in range(4)]
    got = picked(cards.apply_auto(sections))
    assert [layout for _, layout, _ in got] == ["dots", "checklist", "numbered", "cards"]
    assert len({entrance for _, _, entrance in got}) == 1


def test_auto_picks_are_never_saved():
    p = projects.create_project("No picks saved", "blank")
    c = {**card("chat"), "auto_layout": "phone", "auto_entrance": "fade"}
    saved = projects.save_project(p["id"], p["name"], [{"id": None, "name": "S", "lines": [], "visual": {"cards": [c]}}])
    stored = saved["sections"][0]["visual"]["cards"][0]
    assert "auto_layout" not in stored and "auto_entrance" not in stored


def test_a_headline_whose_lone_last_phrase_word_comes_before_the_highlight():
    """'5 fixes for a bad prompt' with 'bad prompt' highlighted: the lone 'a' joins the phrase before it
    (this used to crash, because the list was shortened before the phrase before it was looked up)."""
    content = {"text": "5 fixes for a bad prompt", "highlight": "bad prompt", "marks": [], "marks_style": "circles"}
    from app.cards import headline
    assert headline.phrases(content) == [[0, 1, 2, 3]]
    assert [key for key, _ in headline.elements(content, "center")] == ["text", "highlight"]
