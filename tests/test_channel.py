"""M10 tests: the channel settings file (channel.json).

- The real channel.json loads, with the niche, the 68-78 s target and the 61 s minimum.
- A missing or broken file falls back to the defaults; a value with the wrong shape falls back alone.
- The Render page's length check warns under 61 s ("won't qualify for Creator Rewards"), and not above.
"""

import json

import pytest

from app import channel, render


def test_the_real_channel_file_loads():
    ch = channel.load_channel()
    raw = json.loads(channel.CHANNEL_FILE.read_text(encoding="utf-8"))
    assert ch["niche"] == raw["niche"] and "AI" in ch["niche"]
    assert ch["target_seconds"] == [68, 78] and ch["min_render_seconds"] == 61
    assert "official" in ch["banned_phrases"] and "ChatGPT" in ch["product_names"]
    assert {s["id"] for s in ch["outro_styles"]} == {"question", "follow", "save"}
    question = next(s for s in ch["outro_styles"] if s["id"] == "question")
    assert question["weight"] == max(s["weight"] for s in ch["outro_styles"])  # the preferred outro
    assert ch["channel_name"] == ""


@pytest.mark.parametrize("contents", [None, "{ this is not json", "[1, 2, 3]"])
def test_a_missing_or_broken_file_falls_back_to_the_defaults(tmp_path, monkeypatch, contents):
    path = tmp_path / "channel.json"
    if contents is not None:
        path.write_text(contents)
    monkeypatch.setenv("SHORTS_STUDIO_CHANNEL_FILE", str(path))
    assert channel.load_channel() == channel.DEFAULTS
    assert channel.min_render_seconds() == 61


def test_a_bad_value_falls_back_on_its_own(tmp_path, monkeypatch):
    path = tmp_path / "channel.json"
    path.write_text(json.dumps({"channel_name": "My AI Channel", "target_seconds": "about a minute",
                                "banned_phrases": ["official", 7], "min_render_seconds": 65}))
    monkeypatch.setenv("SHORTS_STUDIO_CHANNEL_FILE", str(path))
    ch = channel.load_channel()
    assert ch["channel_name"] == "My AI Channel" and ch["min_render_seconds"] == 65
    assert ch["target_seconds"] == channel.DEFAULTS["target_seconds"]
    assert ch["banned_phrases"] == channel.DEFAULTS["banned_phrases"]
    ch["banned_phrases"].append("changed")  # callers get a copy: the defaults can't change
    assert "changed" not in channel.DEFAULTS["banned_phrases"]


def test_the_length_warning_fires_under_61_s_and_not_over():
    short = render.length_check(60.5)
    assert short["level"] == "short" and "Creator Rewards" in short["text"] and "1:00" in short["text"]
    assert render.length_check(61.5) == {"level": "ok", "text": ""}
