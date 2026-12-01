"""M2 tests: teleprompter recording.

No real microphone is used. A fake mic feeds in generated sound (a tone, or silence), so we know
exactly how much audio arrived and can check the recording's length to the millisecond.
The teleprompter's auto-scroll runs in the page and isn't used for timing, so it isn't tested here.
Every test uses a fresh temporary projects folder, so your real projects are never touched.
"""

import io
import json
import urllib.error
import urllib.request

import numpy as np
import pytest
import soundfile

from app import projects, recorder, server as server_module
from app.recorder import Recorder, RecorderError, Take
from app.server import BackgroundServer

RATE = 48_000  # samples per second, a common microphone setting


@pytest.fixture(autouse=True)
def temp_projects_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path))
    return tmp_path


def make_project(lines_per_section=(["Line one.", "Line two.", "Line three."],)):
    p = projects.create_project("Recording test", "blank")
    sections = [{"id": None, "name": f"S{i}", "lines": lines, "visual": None}
                for i, lines in enumerate(lines_per_section)]
    return projects.save_project(p["id"], p["name"], sections)


def tone(seconds, rate=RATE, loudness=0.5):
    """A plain 220 Hz hum: stands in for a voice."""
    t = np.arange(int(seconds * rate)) / rate
    return (loudness * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def feed(take_or_mic, audio, block=480):
    """Deliver audio in small blocks, the way a real microphone does (480 samples = 10 ms)."""
    for start in range(0, len(audio), block):
        take_or_mic(audio[start:start + block])


class FakeMic:
    """Stands in for the real microphone. Tests push sound into it with .play()."""

    def __init__(self, rate=RATE):
        self.rate = rate
        self.callback = None
        self.closed = False
        self.device_name = None

    def open(self, device_name, callback):
        self.device_name, self.callback = device_name, callback
        return self, self.rate

    def play(self, audio):
        feed(self.callback, audio)

    def stop(self):
        pass

    def close(self):
        self.closed = True


# ---------- The Take class ----------

def test_take_length_comes_from_the_audio_itself():
    # 44.1 kHz and uneven block sizes: the length still comes out right to the millisecond.
    take = Take("x", "s-1", ["A", "B"], 44_100)
    feed(take.add_audio, tone(1.234, rate=44_100), block=441 + 7)
    feed(take.add_audio, tone(0.5, rate=44_100), block=1000)
    assert take.info()["duration_ms"] == 1734


def test_take_info_keeps_the_script_but_no_scroll_or_line_times():
    take = Take("x", "s-1", ["One", "Two", "Three"], RATE)
    feed(take.add_audio, tone(1.0))
    info = take.info()
    assert info["lines"] == ["One", "Two", "Three"]
    assert info["duration_ms"] == 1000
    assert set(info) == {"version", "section_id", "sample_rate", "duration_ms", "recorded", "lines"}


def test_a_section_without_lines_cannot_be_recorded():
    with pytest.raises(RecorderError):
        Take("x", "s-1", [], RATE)


def test_take_stops_growing_at_the_safety_limit(monkeypatch):
    monkeypatch.setattr(recorder, "MAX_TAKE_SECONDS", 1)
    take = Take("x", "s-1", ["A"], RATE)
    feed(take.add_audio, tone(1.5))
    assert take.samples == RATE
    assert take.full


# ---------- Saving files ----------

def test_saving_writes_the_wav_and_timing_files():
    p = make_project()
    section = p["sections"][0]
    take = Take(p["id"], section["id"], section["lines"], RATE)
    audio = tone(2.0)
    feed(take.add_audio, audio)
    take.save()

    wav = recorder.audio_path(p["id"], section["id"])
    assert wav == projects.projects_dir() / p["id"] / "audio" / f"{section['id']}.wav"
    saved, rate = soundfile.read(wav, dtype="float32")
    assert rate == RATE
    assert len(saved) == len(audio)
    assert np.max(np.abs(saved - audio)) < 1e-5  # the same sound came back (24-bit is very precise)

    info = json.loads(recorder.take_info_path(p["id"], section["id"]).read_text())
    assert info["section_id"] == section["id"]
    assert info["sample_rate"] == RATE
    assert info["duration_ms"] == 2000
    assert info["lines"] == section["lines"]
    assert not list(wav.parent.glob("*.tmp*"))  # no leftover half-written files


def test_redo_replaces_the_old_take():
    p = make_project()
    s = p["sections"][0]

    first = Take(p["id"], s["id"], s["lines"], RATE)
    feed(first.add_audio, tone(3.0))
    first.save()

    redo = Take(p["id"], s["id"], s["lines"], RATE)
    feed(redo.add_audio, tone(1.0, loudness=0.2))
    redo.save()

    audio, _ = soundfile.read(recorder.audio_path(p["id"], s["id"]))
    assert len(audio) == RATE  # 1 second: the redo, not the 3-second original
    assert recorder.list_takes(p["id"])[s["id"]]["duration_ms"] == 1000
    assert len(list(recorder.audio_path(p["id"], s["id"]).parent.iterdir())) == 1


def test_takes_are_filed_by_section_id_so_reordering_keeps_them():
    p = make_project((["Hook line."], ["Second section."]))
    hook, second = p["sections"]
    take = Take(p["id"], hook["id"], hook["lines"], RATE)
    feed(take.add_audio, tone(1.0))
    take.save()

    hook["name"] = "Renamed hook"
    projects.save_project(p["id"], p["name"], [second, hook])  # rename and move it

    takes = recorder.list_takes(p["id"])
    assert set(takes) == {hook["id"]}
    assert takes[hook["id"]]["script_changed"] is False


def test_editing_the_script_after_recording_is_noticed():
    p = make_project()
    s = p["sections"][0]
    take = Take(p["id"], s["id"], s["lines"], RATE)
    feed(take.add_audio, tone(1.0))
    take.save()
    s["lines"] = ["A different first line."] + s["lines"][1:]
    projects.save_project(p["id"], p["name"], p["sections"])
    assert recorder.list_takes(p["id"])[s["id"]]["script_changed"] is True


def test_takes_from_the_first_m2_version_still_count():
    # Takes recorded before the auto-scroll change kept their details in timing/<id>.json,
    # with keypress line times. They should still show as recorded, and a redo replaces them.
    p = make_project()
    s = p["sections"][0]
    wav = recorder.audio_path(p["id"], s["id"])
    wav.parent.mkdir()
    soundfile.write(wav, tone(1.5), RATE)
    old = recorder.old_timing_path(p["id"], s["id"])
    old.parent.mkdir()
    old.write_text(json.dumps({
        "version": 1, "section_id": s["id"], "sample_rate": RATE, "duration_ms": 1500,
        "recorded": "2026-11-29T12:00:00+00:00",
        "lines": [{"index": i, "text": t, "start_ms": None, "end_ms": None} for i, t in enumerate(s["lines"])],
    }))
    takes = recorder.list_takes(p["id"])
    assert takes[s["id"]]["duration_ms"] == 1500
    assert takes[s["id"]]["script_changed"] is False

    redo = Take(p["id"], s["id"], s["lines"], RATE)
    feed(redo.add_audio, tone(1.0))
    redo.save()
    assert not old.exists()
    assert recorder.list_takes(p["id"])[s["id"]]["duration_ms"] == 1000


def test_unsafe_section_ids_are_refused():
    p = make_project()
    for bad in ["../x", "", "a/b", "UPPER"]:
        with pytest.raises(RecorderError):
            recorder.audio_path(p["id"], bad)


# ---------- The Recorder, with a fake microphone ----------

def test_recorder_full_take_with_fake_mic():
    p = make_project()
    s = p["sections"][0]
    mic = FakeMic()
    rec = Recorder(open_stream=mic.open)
    rec.open("Fake mic")

    mic.play(tone(0.5))  # sound before Record is pressed is NOT kept
    rec.start_take(p["id"], s["id"])
    mic.play(tone(1.0))
    assert rec.status()["elapsed_ms"] == 1000
    mic.play(tone(2.0))
    info = rec.stop_take()

    assert info["duration_ms"] == 3000  # the 0.5 s before Record isn't included
    assert info["lines"] == s["lines"]
    assert rec.status()["recording"] is False
    rec.close()
    assert mic.closed


def test_cancel_keeps_the_previous_take():
    p = make_project()
    s = p["sections"][0]
    mic = FakeMic()
    rec = Recorder(open_stream=mic.open)
    rec.open(None)

    rec.start_take(p["id"], s["id"])
    mic.play(tone(2.0))
    rec.stop_take()

    rec.start_take(p["id"], s["id"])
    mic.play(tone(0.5))
    rec.cancel_take()

    assert recorder.list_takes(p["id"])[s["id"]]["duration_ms"] == 2000


def test_recorder_refuses_bad_requests():
    p = make_project((["Has a line."], []))
    has_lines, empty = p["sections"]
    mic = FakeMic()
    rec = Recorder(open_stream=mic.open)

    with pytest.raises(RecorderError):
        rec.start_take(p["id"], has_lines["id"])  # mic not open yet
    rec.open(None)
    with pytest.raises(RecorderError):
        rec.start_take(p["id"], empty["id"])  # no lines to read
    with pytest.raises(RecorderError):
        rec.start_take(p["id"], "s-00000000")  # no such section
    with pytest.raises(RecorderError):
        rec.stop_take()  # not recording
    rec.start_take(p["id"], has_lines["id"])
    with pytest.raises(RecorderError):
        rec.start_take(p["id"], has_lines["id"])  # already recording
    with pytest.raises(RecorderError):
        rec.stop_take()  # nothing was recorded yet
    rec.close()


def test_level_meter_and_silent_mic_detection():
    mic = FakeMic()
    rec = Recorder(open_stream=mic.open)
    rec.open(None)

    mic.play(np.zeros(RATE, dtype=np.float32))  # what a mic blocked by macOS sends
    status = rec.status()
    assert status["level"] == 0
    assert status["heard_anything"] is False

    mic.play(tone(0.1, loudness=0.25))
    status = rec.status()
    assert status["level"] == pytest.approx(0.25, abs=0.01)
    assert status["heard_anything"] is True
    assert rec.status()["level"] == 0  # reading the level resets it for the next reading
    rec.close()


# ---------- The same things through the app's server ----------

def call(srv, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(srv.url + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read()
            is_json = resp.headers.get_content_type() == "application/json"
            return resp.status, json.loads(raw) if is_json else raw
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture
def mic(monkeypatch):
    fake = FakeMic()
    monkeypatch.setattr(server_module, "recorder", Recorder(open_stream=fake.open))
    yield fake
    server_module.recorder.close()


@pytest.fixture
def srv():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def test_api_record_play_and_redo(srv, mic):
    p = make_project()
    pid, sid = p["id"], p["sections"][0]["id"]

    assert call(srv, "POST", "/api/recorder/open", {"name": "Fake mic"})[0] == 200
    assert mic.device_name == "Fake mic"
    assert call(srv, "GET", f"/api/projects/{pid}/takes") == (200, {})

    # First take
    assert call(srv, "POST", "/api/recorder/start", {"project_id": pid, "section_id": sid})[0] == 200
    mic.play(tone(2.0))
    status, info = call(srv, "POST", "/api/recorder/stop")
    assert status == 200 and info["duration_ms"] == 2000

    status, takes = call(srv, "GET", f"/api/projects/{pid}/takes")
    assert takes[sid]["duration_ms"] == 2000
    assert takes[sid]["script_changed"] is False

    # Playback: the page fetches the WAV file
    status, wav = call(srv, "GET", f"/api/projects/{pid}/audio/{sid}.wav")
    assert status == 200
    audio, rate = soundfile.read(io.BytesIO(wav))
    assert rate == RATE and len(audio) == 2 * RATE

    # Redo replaces it
    call(srv, "POST", "/api/recorder/start", {"project_id": pid, "section_id": sid})
    mic.play(tone(0.5))
    call(srv, "POST", "/api/recorder/stop")
    _, wav = call(srv, "GET", f"/api/projects/{pid}/audio/{sid}.wav")
    assert len(soundfile.read(io.BytesIO(wav))[0]) == RATE // 2

    assert call(srv, "POST", "/api/recorder/close")[0] == 200
    assert mic.closed


def test_mic_choice_is_remembered_between_sessions(srv, mic):
    assert projects.get_settings()["mic"] is None  # nothing picked yet: use the Mac's default
    assert call(srv, "POST", "/api/recorder/open", {"name": "Fake mic"})[0] == 200
    # Stored in the state file, so it survives quitting and relaunching the app.
    saved = json.loads((projects.projects_dir() / projects.STATE_FILE_NAME).read_text())
    assert saved["mic"] == "Fake mic"
    assert call(srv, "GET", "/api/settings")[1]["mic"] == "Fake mic"


def test_a_mic_that_fails_to_open_is_not_remembered(srv, monkeypatch):
    def broken_mic(device_name, callback):
        raise RecorderError(f"Microphone not found: {device_name}. Is it plugged in?")
    monkeypatch.setattr(server_module, "recorder", Recorder(open_stream=broken_mic))
    projects.set_mic("Good mic")
    assert call(srv, "POST", "/api/recorder/open", {"name": "Unplugged mic"})[0] == 400
    assert projects.get_settings()["mic"] == "Good mic"


def test_api_recording_errors(srv, mic):
    p = make_project()
    pid, sid = p["id"], p["sections"][0]["id"]
    assert call(srv, "POST", "/api/recorder/start", {"project_id": pid, "section_id": sid})[0] == 400  # mic not open
    assert call(srv, "POST", "/api/recorder/stop")[0] == 400  # not recording
    assert call(srv, "GET", f"/api/projects/{pid}/audio/{sid}.wav")[0] == 404  # not recorded yet
    assert call(srv, "GET", f"/api/projects/{pid}/audio/BAD.wav")[0] == 400
    assert call(srv, "GET", "/api/projects/missing/takes")[0] == 404
