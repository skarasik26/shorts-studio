"""M5 tests: background music.

- The generated track: exactly the right length, never clips, and the seed decides the track.
- Ducking: the music is clearly quieter while the voice talks than in the pauses, and sits
  about 20 dB below the voice.
- Files from the music folder: looped or trimmed to length; only real audio files in the folder are offered.
- The project's full mix: made from the cleaned sections in order, reused until something changes.
Every test uses temporary projects and music folders, so your real ones are never touched.
"""

import json
import shutil
import subprocess
import urllib.error
import urllib.request

import numpy as np
import pytest
import soundfile

from app import music, projects
from app.cleanup import measure_loudness
from app.music import RATE, MusicError
from app.recorder import Take
from app.server import BackgroundServer


@pytest.fixture(autouse=True)
def temp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORTS_STUDIO_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SHORTS_STUDIO_MUSIC_DIR", str(tmp_path / "music"))
    (tmp_path / "music").mkdir()
    return tmp_path


def rms_db(audio):
    return 20 * np.log10(np.sqrt(np.mean(np.square(audio, dtype=np.float64))) + 1e-12)


def silence(seconds):
    return np.zeros(int(seconds * RATE), dtype=np.float32)


# ---------- The generated track ----------

@pytest.mark.parametrize("seconds", [0.5, 7.3, 61.0])
def test_generated_track_has_exactly_the_right_length(seconds):
    track = music.generate_track(7, seconds)
    assert len(track) == round(seconds * RATE)


@pytest.mark.parametrize("seed", range(8))
def test_generated_track_never_clips_and_is_not_silent(seed):
    track = music.generate_track(seed, 20)
    assert np.max(np.abs(track)) <= 10 ** (-1 / 20)   # at least 1 dB below the point of distortion
    assert rms_db(track) > -40                          # there's real music in it


def test_the_seed_decides_the_track():
    assert np.array_equal(music.generate_track(42, 5), music.generate_track(42, 5))
    assert not np.allclose(music.generate_track(42, 5), music.generate_track(43, 5))
    assert music.describe_track(42) == music.describe_track(42)
    # Across many seeds, the choices really vary.
    recipes = [music.track_recipe(s) for s in range(40)]
    assert len({r["key"] for r in recipes}) > 5
    assert {r["beat"] for r in recipes} == {True, False}


# ---------- Ducking ----------

@pytest.fixture(scope="session")
def speech():
    """A computer voice reading a sentence (about 5 s), with its silences cut off."""
    if not shutil.which("say"):
        pytest.skip("needs macOS's `say` command")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "speech.wav"
        subprocess.run(["say", "-o", str(path), f"--data-format=LEF32@{RATE}",
                        "Here is the first tip of my video. Sleep earlier, and keep your phone out of the bedroom."],
                       check=True)
        audio, _ = soundfile.read(str(path), dtype="float32")
    audible = np.flatnonzero(np.abs(audio) > 1e-3)
    return audio[audible[0]:audible[-1] + 1]


def at_minus_14(audio, folder):
    """Turn a voice up or down to -14 LUFS, the loudness cleanup gives every section."""
    soundfile.write(str(folder / "level.wav"), audio, RATE, subtype="FLOAT")
    return (audio * 10 ** ((-14 - measure_loudness(folder / "level.wav")) / 20)).astype(np.float32)


def test_music_dips_under_the_voice_and_rises_in_the_pauses(speech, tmp_path):
    # 3 s pause, speech, 3 s pause, speech, 3 s pause
    voice = at_minus_14(np.concatenate([silence(3), speech, silence(3), speech, silence(3)]), tmp_path)
    talking = slice(int(3.5 * RATE), int((3 + len(speech) / RATE - 0.5) * RATE))
    pause_start = 3 + len(speech) / RATE
    pause = slice(int((pause_start + 0.8) * RATE), int((pause_start + 2.6) * RATE))  # after the music has risen again

    settings = {"source": "generated", "seed": 5, "file": None, "volume": music.DEFAULT_VOLUME}
    mixed, ducked = music.mix_audio(voice, settings, tmp_path)

    dip = rms_db(ducked[pause]) - rms_db(ducked[talking])
    below_voice = rms_db(voice[talking]) - rms_db(ducked[talking])
    assert dip >= 8, f"the music only dipped {dip:.1f} dB while talking"
    assert 15 <= below_voice <= 26, f"the music sat {below_voice:.1f} dB below the voice (aim: about 20)"
    assert len(mixed) == len(voice)
    assert np.max(np.abs(mixed)) <= 10 ** (-1 / 20) + 1e-4  # the mix never clips


def test_volume_slider_turns_the_music_up_and_down_and_zero_is_off(tmp_path):
    def bed(volume):
        return music.music_bed({"source": "generated", "seed": 3, "file": None, "volume": volume}, 10, tmp_path)
    loud, quiet = bed(100), bed(50)
    assert rms_db(loud) - rms_db(quiet) == pytest.approx(music.VOLUME_RANGE_DB / 2, abs=0.5)
    assert not np.any(bed(0))
    soundfile.write(str(tmp_path / "full.wav"), loud, RATE, subtype="FLOAT")
    assert measure_loudness(tmp_path / "full.wav") == pytest.approx(music.MUSIC_LUFS_FULL, abs=1)


# ---------- Your music folder ----------

def make_music_file(temp_dirs, name, seconds=2.0):
    """A short test 'song': a 440 Hz tone, encoded with ffmpeg if the name asks for mp3/m4a."""
    t = np.arange(int(seconds * RATE)) / RATE
    tone = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    wav = temp_dirs / "source.wav"
    soundfile.write(str(wav), tone, RATE)
    target = temp_dirs / "music" / name
    if target.suffix == ".wav":
        shutil.copy(wav, target)
    else:
        from app.cleanup import run_ffmpeg
        run_ffmpeg("-i", str(wav), str(target))
    return target


def test_only_audio_files_in_the_music_folder_are_offered(temp_dirs):
    folder = temp_dirs / "music"
    for name in ["b.mp3", "A.wav", "c.M4A", "README.md", "notes.txt", ".hidden.mp3"]:
        (folder / name).write_bytes(b"x")
    (folder / "sub.mp3").mkdir()
    assert music.list_music_files() == ["A.wav", "b.mp3", "c.M4A"]
    with pytest.raises(MusicError):
        music.music_file_path("../projects/secret.wav")
    with pytest.raises(MusicError):
        music.music_file_path("README.md")


@pytest.mark.parametrize("name", ["loop.wav", "loop.mp3", "loop.m4a"])
def test_a_short_file_is_looped_to_the_videos_length(temp_dirs, name, tmp_path):
    make_music_file(temp_dirs, name, seconds=2.0)
    audio = music.load_music_file(music.music_file_path(name), 7.5, tmp_path)
    assert len(audio) == round(7.5 * RATE)
    assert rms_db(audio[int(6.0 * RATE):int(7.0 * RATE)]) > -20  # still playing after the file's 2 s: it looped


def test_a_long_file_is_trimmed(temp_dirs, tmp_path):
    make_music_file(temp_dirs, "long.wav", seconds=10.0)
    assert len(music.load_music_file(music.music_file_path("long.wav"), 3.0, tmp_path)) == 3 * RATE


def test_an_unreadable_file_gives_a_clear_error(temp_dirs, tmp_path):
    (temp_dirs / "music" / "broken.mp3").write_bytes(b"this is not audio")
    with pytest.raises(MusicError, match="Couldn't read the music file broken.mp3"):
        music.load_music_file(music.music_file_path("broken.mp3"), 3.0, tmp_path)


# ---------- The project's music choices ----------

def test_music_settings_defaults_save_and_validate(temp_dirs):
    a = projects.create_project("A", "blank")
    b = projects.create_project("B", "blank")
    settings = music.get_music_settings(a["id"])
    assert settings["source"] == "generated" and settings["volume"] == music.DEFAULT_VOLUME
    assert settings["seed"] == music.get_music_settings(a["id"])["seed"]  # stable until you change it
    assert music.default_seed(a["id"]) != music.default_seed(b["id"])     # each project its own track

    assert music.update_music_settings(a["id"], volume=40)["volume"] == 40
    assert music.get_music_settings(a["id"])["volume"] == 40
    assert music.get_music_settings(b["id"])["volume"] == music.DEFAULT_VOLUME  # other projects untouched

    new = music.new_track(a["id"])
    assert new["seed"] != settings["seed"] and new["volume"] == 40

    with pytest.raises(MusicError):
        music.update_music_settings(a["id"], source="file")             # no file picked
    with pytest.raises(MusicError):
        music.update_music_settings(a["id"], source="file", file="nope.mp3")
    make_music_file(temp_dirs, "song.wav")
    assert music.update_music_settings(a["id"], source="file", file="song.wav")["file"] == "song.wav"
    with pytest.raises(MusicError):
        music.update_music_settings(a["id"], tempo=3)

    # The music choices don't disturb the other project settings (M3's "Shorten long pauses").
    assert projects.get_project_settings(a["id"]) == {"shorten_pauses": True}


# ---------- The full mix of a project ----------

def make_recorded_project(speech, sections=2, record=None):
    """A project whose sections are 'recorded' with the `say` voice and a pause either side."""
    p = projects.create_project("Mix test", "blank")
    p = projects.save_project(p["id"], p["name"], [{"id": None, "name": f"Part {i + 1}", "lines": ["Hello there."],
                                                   "visual": None} for i in range(sections)])
    take_audio = 0.3 * np.concatenate([silence(0.5), speech, silence(0.5)])
    for i, section in enumerate(p["sections"]):
        if record is None or i in record:
            take = Take(p["id"], section["id"], ["Hello there."], RATE)
            take.add_audio(take_audio.astype(np.float32))
            take.save()
    return p


def test_the_mix_joins_the_cleaned_sections_and_is_reused_until_something_changes(speech):
    p = make_recorded_project(speech, sections=3, record={0, 2})
    pid = p["id"]
    assert music.mix_info(pid) is None

    info = music.build_mix(pid)
    from app import cleanup
    s1, s2, s3 = (s["id"] for s in p["sections"])
    expected_ms = sum(cleanup.cleaned_info(pid, s)["cleaned_ms"] for s in (s1, s3))
    assert info["duration_ms"] == pytest.approx(expected_ms, abs=2)
    assert [s["id"] for s in info["sections"]] == [s1, s3]
    assert info["missing"] == [{"id": s2, "name": "Part 2"}]

    mix, rate = soundfile.read(str(music.mix_audio_path(pid)), dtype="float32")
    assert rate == RATE and len(mix) == pytest.approx(expected_ms * RATE / 1000, abs=RATE * 0.002)
    assert np.max(np.abs(mix)) <= 10 ** (-1 / 20) + 1e-3

    assert music.ensure_mix(pid) == info               # nothing changed: reused
    music.update_music_settings(pid, volume=30)
    assert music.mix_info(pid) is None                 # music changed: needs remaking
    info = music.ensure_mix(pid)
    projects.save_project(pid, p["name"], [p["sections"][2], p["sections"][0], p["sections"][1]])
    assert music.mix_info(pid) is None                 # sections reordered: needs remaking
    assert [s["id"] for s in music.ensure_mix(pid)["sections"]] == [s3, s1]


def test_a_project_with_nothing_recorded_cannot_be_mixed():
    p = projects.create_project("Silent", "top5")
    with pytest.raises(MusicError, match="Record at least one section"):
        music.build_mix(p["id"])


def test_mixing_with_a_file_from_the_music_folder(speech, temp_dirs):
    p = make_recorded_project(speech, sections=1)
    make_music_file(temp_dirs, "song.mp3", seconds=1.5)
    music.update_music_settings(p["id"], source="file", file="song.mp3")
    info = music.build_mix(p["id"])
    assert info["track"] == "song.mp3"
    (temp_dirs / "music" / "song.mp3").unlink()
    with pytest.raises(MusicError, match="isn't in the music folder"):
        music.build_mix(p["id"])


# ---------- Through the app's server ----------

def call(srv, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(srv.url + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
            return resp.status, raw if resp.headers.get_content_type() == "audio/wav" else json.loads(raw)
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture
def srv():
    s = BackgroundServer()
    s.start()
    yield s
    s.stop()


def test_api_music_choices_and_mix(srv, speech, temp_dirs):
    p = make_recorded_project(speech, sections=1)
    pid = p["id"]
    status, state = call(srv, "GET", f"/api/projects/{pid}/music")
    assert status == 200 and state["source"] == "generated" and state["files"] == []
    assert state["track"] == music.describe_track(state["seed"])

    status, state2 = call(srv, "POST", f"/api/projects/{pid}/music/new-track")
    assert status == 200 and state2["seed"] != state["seed"]
    status, state3 = call(srv, "PUT", f"/api/projects/{pid}/music", {"volume": 55})
    assert status == 200 and state3["volume"] == 55 and state3["seed"] == state2["seed"]

    status, _ = call(srv, "GET", f"/api/projects/{pid}/mix.wav")
    assert status == 404  # not mixed yet
    status, info = call(srv, "POST", f"/api/projects/{pid}/mix")
    assert status == 200 and info["music"]["volume"] == 55
    status, wav = call(srv, "GET", f"/api/projects/{pid}/mix.wav")
    assert status == 200 and wav[:4] == b"RIFF"

    make_music_file(temp_dirs, "song.wav")
    status, state = call(srv, "GET", f"/api/projects/{pid}/music")
    assert state["files"] == ["song.wav"]
    status, state = call(srv, "PUT", f"/api/projects/{pid}/music", {"source": "file", "file": "song.wav"})
    assert status == 200 and state["source"] == "file"


def test_api_music_errors(srv):
    p = projects.create_project("Errors", "top5")
    pid = p["id"]
    status, body = call(srv, "POST", f"/api/projects/{pid}/mix")
    assert status == 400 and "Record at least one section" in body["detail"]
    status, _ = call(srv, "PUT", f"/api/projects/{pid}/music", {"volume": 150})
    assert status == 422  # refused: outside 0-100
    status, _ = call(srv, "PUT", f"/api/projects/{pid}/music", {"source": "radio"})
    assert status == 422
    status, body = call(srv, "PUT", f"/api/projects/{pid}/music", {"source": "file", "file": "../../etc/passwd"})
    assert status == 400 and "isn't in the music folder" in body["detail"]
    status, _ = call(srv, "GET", "/api/projects/no-such-project/music")
    assert status == 404
