"""M3 tests: audio cleanup.

Test recordings are made two ways, so nobody has to record anything:
- real-sounding speech from macOS's built-in `say` command, with hiss and hum added on top;
- a synthetic "voice" (a buzzing tone that wobbles like syllables), where we control every
  pause to the millisecond.
Every test uses a fresh temporary projects folder, so your real projects are never touched.
"""

import shutil
import subprocess

import numpy as np
import pytest
import soundfile

from app import cleanup, projects
from app.cleanup import CleanupError, clean_file, frame_levels, measure_loudness, tighten
from app.recorder import Take
from app.server import BackgroundServer
from tests.test_recorder import call

RATE = 48_000


@pytest.fixture(autouse=True)
def temp_projects_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    return tmp_path


# ---------- Making test recordings ----------

@pytest.fixture(scope="session")
def speech(tmp_path_factory):
    """About 5 s of a computer voice reading a sentence, with its own silence at both ends cut off."""
    if not shutil.which("say"):
        pytest.skip("needs macOS's `say` command")
    path = tmp_path_factory.mktemp("say") / "speech.wav"
    subprocess.run(["say", "-o", str(path), "--data-format=LEF32@48000",
                    "Here is the first tip of my video. Sleep earlier, and keep your phone out of the bedroom."],
                   check=True)
    audio, rate = soundfile.read(str(path), dtype="float32")
    assert rate == RATE
    audible = np.flatnonzero(np.abs(audio) > 1e-3)
    return 0.3 * audio[audible[0]:audible[-1] + 1]


def voice(seconds):
    """A stand-in voice: a buzzy 150 Hz tone whose loudness wobbles 4 times a second, like syllables.
    It never drops to silence, so the only pauses are the ones a test puts in."""
    t = np.arange(int(seconds * RATE)) / RATE
    buzz = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 6))
    return (0.1 * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)) * buzz).astype(np.float32)


def silence(seconds):
    return np.zeros(int(seconds * RATE), dtype=np.float32)


def add_room_noise(audio, hiss=0.002, hum=0.003, seed=1):
    """Add steady hiss (random noise) and mains hum (60 Hz) like a cheap mic in a real room."""
    t = np.arange(len(audio)) / RATE
    noise = hiss * np.random.default_rng(seed).standard_normal(len(audio)) + hum * np.sin(2 * np.pi * 60 * t)
    return (audio + noise).astype(np.float32)


def write(path, audio):
    soundfile.write(str(path), audio, RATE, subtype="PCM_24")
    return path


def read(path):
    audio, rate = soundfile.read(str(path), dtype="float32")
    assert rate == RATE
    return audio


def voice_above_noise(audio):
    """How far the voice stands above the background, in dB: the loud moments minus the quiet ones."""
    levels = frame_levels(audio, RATE)
    return np.percentile(levels, 95) - np.percentile(levels, 5)


def pauses(audio):
    """The length (s) of each pause inside the audio (not counting the ends), using a fixed line
    30 dB below the voice. Independent of how cleanup itself decides what's silence."""
    levels = frame_levels(audio, RATE)
    quiet = levels < np.percentile(levels, 95) - 30
    runs, start = [], None
    for i, q in enumerate(list(quiet) + [False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if start > 0 and i < len(quiet):
                runs.append((i - start) * cleanup.FRAME)
            start = None
    return [round(r, 2) for r in runs if r >= 0.15]


GAP_TEST = [voice(1.5), silence(2.0), voice(1.5), silence(0.5), voice(1.5)]  # one long pause, one short


def with_room(parts, lead=1.0, tail=1.0):
    """Put silence before and after (like a take: you start talking a moment after Record), then add noise."""
    return add_room_noise(np.concatenate([silence(lead), *parts, silence(tail)]), hiss=0.0005, hum=0.001)


# ---------- Cleaner sound ----------

def test_cleanup_lowers_the_noise_under_the_voice(speech, tmp_path):
    raw = add_room_noise(np.concatenate([silence(1.0), speech, silence(1.5), speech, silence(1.0)]))
    src = write(tmp_path / "noisy.wav", raw)
    clean_file(src, tmp_path / "clean.wav", shorten_pauses=False)
    before, after = voice_above_noise(raw), voice_above_noise(read(tmp_path / "clean.wav"))
    # The hiss and hum end up at least 6 dB further below the voice (in practice about 10-13 dB).
    assert after >= before + 6, (before, after)


@pytest.mark.parametrize("mic_volume", [0.05, 0.3, 1.0])  # a quiet mic, a normal one, a hot one
def test_loudness_lands_on_minus_14_without_distorting(speech, tmp_path, mic_volume):
    raw = add_room_noise(np.concatenate([silence(0.5), speech, silence(1.0), speech, silence(0.5)]) * mic_volume,
                         hiss=0.002 * mic_volume, hum=0.0)
    src = write(tmp_path / "take.wav", np.clip(raw, -1, 1))
    info = clean_file(src, tmp_path / "clean.wav")
    measured = measure_loudness(tmp_path / "clean.wav")
    assert abs(measured - (-14)) <= 1, measured
    assert abs(info["loudness_after"] - measured) < 0.2  # what the app shows is what's in the file
    assert info["loudness_before"] == pytest.approx(measure_loudness(src), abs=0.1)
    peak_db = 20 * np.log10(np.max(np.abs(read(tmp_path / "clean.wav"))))
    assert peak_db <= -1.0, peak_db  # the limiter keeps peaks well clear of distortion (0 dB)


def test_after_is_not_quieter_than_before(speech, tmp_path):
    src = write(tmp_path / "take.wav", add_room_noise(np.concatenate([silence(0.5), speech, silence(0.5)])))
    info = clean_file(src, tmp_path / "clean.wav")
    assert info["loudness_after"] >= info["loudness_before"]


# ---------- Silence: trimming the ends and shortening long pauses ----------

def test_a_long_pause_is_shortened_and_a_short_one_is_kept(tmp_path):
    src = write(tmp_path / "take.wav", with_room(GAP_TEST))
    info = clean_file(src, tmp_path / "clean.wav", shorten_pauses=True)
    gaps = pauses(read(tmp_path / "clean.wav"))
    assert len(gaps) == 2, gaps
    assert gaps[0] == pytest.approx(0.3, abs=0.06)  # the 2 s pause, cut to about 0.3 s
    assert gaps[1] == pytest.approx(0.5, abs=0.06)  # the 0.5 s pause, left alone
    assert info["pauses_shortened"] == 1
    # Cleanup finds the voice's edges in the *filtered* audio, and the denoiser (afftdn, which works on
    # overlapping slices of sound) blurs those edges: each stretch of voice comes out 0.02 s quieter at its
    # start and with 0.05 s of fading tail at its end (measured 2026-12-04; the sound itself isn't moved:
    # under 4 ms of delay). So every voice stretch measures EDGE_BLUR longer than it was recorded. That adds
    # EDGE_BLUR once from the take's two ends, and once more per shortened pause (it's cut from a pause that
    # measures EDGE_BLUR shorter, so EDGE_BLUR more of the take is kept).
    EDGE_BLUR = 0.05 - 0.02
    expected = 3 * 1.5 + cleanup.KEPT_PAUSE + 0.5 + cleanup.START_ROOM + cleanup.END_ROOM
    expected += EDGE_BLUR * (1 + info["pauses_shortened"])
    # Each edge is found to the nearest 10 ms slice (cleanup.FRAME), so allow one slice either way.
    assert info["cleaned_ms"] / 1000 == pytest.approx(expected, abs=cleanup.FRAME + 1e-9)


def test_with_the_setting_off_only_the_ends_are_trimmed(tmp_path):
    src = write(tmp_path / "take.wav", with_room(GAP_TEST, lead=1.2, tail=1.5))
    info = clean_file(src, tmp_path / "clean.wav", shorten_pauses=False)
    content = sum(len(part) for part in GAP_TEST) / RATE  # everything from the first word to the last
    assert info["cleaned_ms"] / 1000 == pytest.approx(content + cleanup.START_ROOM + cleanup.END_ROOM, abs=0.06)
    assert info["original_ms"] / 1000 == pytest.approx(content + 1.2 + 1.5, abs=0.001)
    assert info["pauses_shortened"] == 0
    assert pauses(read(tmp_path / "clean.wav")) == pytest.approx([2.0, 0.5], abs=0.06)


def test_shortening_real_speech_keeps_every_word(speech, tmp_path):
    # `say` has natural short gaps between phrases; only the long pause we added should change.
    raw = add_room_noise(np.concatenate([silence(1.0), speech, silence(2.0), speech, silence(1.0)]), hiss=0.0005, hum=0.001)
    src = write(tmp_path / "take.wav", raw)
    on = clean_file(src, tmp_path / "on.wav", shorten_pauses=True)
    off = clean_file(src, tmp_path / "off.wav", shorten_pauses=False)
    assert on["pauses_shortened"] == 1
    # Turning shortening on removes the 2 s pause minus the 0.3 s kept, and nothing else.
    assert (off["cleaned_ms"] - on["cleaned_ms"]) / 1000 == pytest.approx(2.0 - cleanup.KEPT_PAUSE, abs=0.1)


def test_a_click_in_the_middle_of_a_pause_does_not_save_it():
    audio = np.concatenate([voice(1.0), silence(1.0), np.full(int(0.02 * RATE), 0.5, np.float32),
                            silence(1.0), voice(1.0)])
    tightened, shortened = tighten(audio, RATE, shorten_pauses=True)
    assert shortened == 1
    # Two 1 s stretches of voice plus the kept 0.3 s; it ends on the voice, so there's no end silence to keep.
    assert len(tightened) / RATE == pytest.approx(2.0 + cleanup.KEPT_PAUSE, abs=0.03)


def test_no_pause_shortening_when_there_are_no_long_pauses():
    audio = np.concatenate([voice(1.0), silence(0.6), voice(1.0)])
    tightened, shortened = tighten(audio, RATE, shorten_pauses=True)
    assert shortened == 0
    assert len(tightened) == len(audio)  # starts and ends with voice, so nothing is trimmed


def test_a_silent_take_is_refused_with_a_clear_message(tmp_path):
    src = write(tmp_path / "silent.wav", silence(3.0))
    with pytest.raises(CleanupError, match="silent"):
        clean_file(src, tmp_path / "clean.wav")


def test_cleanup_does_not_change_the_original(tmp_path):
    raw = with_room(GAP_TEST)
    src = write(tmp_path / "take.wav", raw)
    before = src.read_bytes()
    clean_file(src, tmp_path / "clean.wav")
    assert src.read_bytes() == before


# ---------- Per project: the setting, and which cleaned files are up to date ----------

def make_recorded_project(name="Cleanup test", sections=1):
    p = projects.create_project(name, "blank")
    p = projects.save_project(p["id"], p["name"],
                              [{"id": None, "name": f"S{i}", "lines": ["Hello there."], "visual": None}
                               for i in range(sections)])
    for section in p["sections"]:
        record(p["id"], section["id"])
    return p


def record(project_id, section_id, parts=GAP_TEST):
    take = Take(project_id, section_id, ["Hello there."], RATE)
    take.add_audio(with_room(parts))
    return take.save()


def test_shorten_pauses_is_on_by_default_and_saved_per_project():
    a = projects.create_project("A", "blank")
    b = projects.create_project("B", "blank")
    assert projects.get_project_settings(a["id"]) == {"shorten_pauses": True}
    assert projects.update_project_settings(a["id"], shorten_pauses=False) == {"shorten_pauses": False}
    assert projects.get_project_settings(a["id"])["shorten_pauses"] is False
    assert projects.get_project_settings(b["id"])["shorten_pauses"] is True  # other projects untouched
    # Editing the script (what the editor saves) keeps the setting.
    projects.save_project(a["id"], "A renamed", [{"id": None, "name": "Hook", "lines": ["Hi."]}])
    assert projects.get_project_settings(a["id"])["shorten_pauses"] is False
    with pytest.raises(projects.ProjectError):
        projects.update_project_settings(a["id"], volume=11)


def test_clean_section_saves_files_and_knows_when_they_are_out_of_date(temp_projects_dir):
    p = make_recorded_project()
    sid = p["sections"][0]["id"]
    assert cleanup.cleaned_info(p["id"], sid) is None  # recorded, not cleaned yet

    info = cleanup.clean_section(p["id"], sid)
    assert cleanup.cleaned_audio_path(p["id"], sid).exists()
    assert cleanup.cleaned_info(p["id"], sid) == info
    assert info["shorten_pauses"] is True and info["pauses_shortened"] == 1
    assert info["cleaned_ms"] < info["original_ms"]
    assert abs(info["loudness_after"] - (-14)) <= 1

    # Turning the setting off makes it out of date; cleaning again keeps the pause.
    projects.update_project_settings(p["id"], shorten_pauses=False)
    assert cleanup.cleaned_info(p["id"], sid) is None
    info_off = cleanup.ensure_cleaned(p["id"], sid)
    assert info_off["pauses_shortened"] == 0 and info_off["cleaned_ms"] > info["cleaned_ms"]
    assert cleanup.ensure_cleaned(p["id"], sid) == info_off  # up to date: reused, not redone

    # A redo of the take makes it out of date too.
    record(p["id"], sid, parts=[voice(2.0)])
    assert cleanup.cleaned_info(p["id"], sid) is None


def test_an_unrecorded_section_cannot_be_cleaned():
    p = projects.create_project("Empty", "top5")
    with pytest.raises(CleanupError, match="hasn't been recorded"):
        cleanup.clean_section(p["id"], p["sections"][0]["id"])


# ---------- Through the app's server ----------

@pytest.fixture
def srv():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def test_api_clean_listen_and_toggle_setting(srv):
    p = make_recorded_project(sections=2)
    pid, sid = p["id"], p["sections"][0]["id"]

    status, takes = call(srv, "GET", f"/api/projects/{pid}/takes")
    assert status == 200 and takes[sid]["cleaned"] is None

    status, info = call(srv, "POST", f"/api/projects/{pid}/cleanup/{sid}")
    assert status == 200 and info["pauses_shortened"] == 1
    status, takes = call(srv, "GET", f"/api/projects/{pid}/takes")
    assert takes[sid]["cleaned"]["cleaned_ms"] == info["cleaned_ms"]

    status, wav = call(srv, "GET", f"/api/projects/{pid}/cleaned/{sid}.wav")
    assert status == 200 and wav[:4] == b"RIFF"
    status, _ = call(srv, "GET", f"/api/projects/{pid}/cleaned/{p['sections'][1]['id']}.wav")
    assert status == 404  # the second section isn't cleaned yet

    assert call(srv, "GET", f"/api/projects/{pid}/settings") == (200, {"shorten_pauses": True})
    assert call(srv, "PUT", f"/api/projects/{pid}/settings", {"shorten_pauses": False}) == (200, {"shorten_pauses": False})
    status, takes = call(srv, "GET", f"/api/projects/{pid}/takes")
    assert takes[sid]["cleaned"] is None  # needs redoing with the new setting
    status, info_off = call(srv, "POST", f"/api/projects/{pid}/cleanup/{sid}")
    assert info_off["pauses_shortened"] == 0


def test_api_cleanup_errors(srv):
    p = projects.create_project("Errors", "top5")
    status, body = call(srv, "POST", f"/api/projects/{p['id']}/cleanup/{p['sections'][0]['id']}")
    assert status == 400 and "hasn't been recorded" in body["detail"]
    status, body = call(srv, "POST", f"/api/projects/{p['id']}/cleanup/Not%20A%20Safe.Id")
    assert status == 400 and "Not a valid section id" in body["detail"]
    status, _ = call(srv, "PUT", f"/api/projects/{p['id']}/settings", {"shorten_pauses": "maybe"})
    assert status == 422  # refused: not a yes/no value
    status, _ = call(srv, "GET", "/api/projects/no-such-project/settings")
    assert status == 404
