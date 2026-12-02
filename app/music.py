"""Background music: a generated track or one of your own, mixed under your voice.

Two places music can come from:
- **Generated** (the default): the app composes a soft track with numpy (chord pads, a bass note,
  and depending on the track a gentle arpeggio and/or a light beat). A "seed" (just a number)
  decides every choice, so the same seed always gives the same track and "New track" just picks a
  new seed. We make it ourselves, so there are no copyright worries.
- **Your music folder**: any audio file you drop into `music/` (mp3, m4a, wav, ...). It's looped
  or trimmed to the video's length. Only use music you're allowed to use (royalty-free).

The mix (made for the preview now, and reused by the video render in M6):
1. Voice: the cleaned sections (M3), one after another in the project's order.
2. Music: made exactly as long as the voice, faded in and out, and brought to a set loudness
   that the volume slider turns up or down.
3. Ducking: ffmpeg's `sidechaincompress` turns the music down while you talk and lets it rise back
   in your pauses. ("Sidechain" means the music's volume is controlled by another sound, your voice.)
4. Voice and ducked music are added together, with a limiter so the result never distorts.

Saved per project:  projects/<project>/mix/mix.wav (the full mix) and mix.json (what it was made from)
Your choices are stored in project.json under "music".
"""

import json
import os
import secrets
import tempfile
import threading
import zlib
from pathlib import Path

import numpy as np
import soundfile

from app import cleanup, projects
from app.cleanup import measure_loudness, run_ffmpeg
from app.recorder import read_take_info

MIX_VERSION = 1          # raise this when the mixing steps change, so older mixes get remade
RATE = 48_000            # samples per second for everything in the mix (what the Mac records at)

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac", ".ogg", ".opus"}

# Loudness. Your voice is at -14 LUFS (see cleanup.py; higher = louder).
MUSIC_LUFS_FULL = -16.0  # the music's loudness in your pauses with the volume slider at 100%
VOLUME_RANGE_DB = 24.0   # the slider spans this much: 1% is 24 dB quieter than 100%, 0% is off
DEFAULT_VOLUME = 70      # about -23 LUFS in pauses, and roughly 20 dB below your voice while you talk

# Ducking, ffmpeg sidechaincompress settings.
#   threshold: how loud the voice must be before the music dips (as a plain number: 0.015 ≈ -36 dB)
#   ratio:     how strongly it dips once the voice is louder than that
#   attack / release: how fast (in ms) it dips when you start talking, and comes back when you stop
# Measured with `say` speech at the default volume: the music dips ~12 dB while you talk, landing ~20 dB below your voice.
DUCKING = "sidechaincompress=threshold=0.015:ratio=3:attack=30:release=400:knee=4:detection=rms"
PEAK_LIMIT = 10 ** (-1.0 / 20)  # the final mix never goes above -1 dB, so it never distorts

FADE_IN = 1.0            # seconds
FADE_OUT = 2.0


class MusicError(projects.ProjectError):
    """The music can't be made or mixed (nothing recorded, a file is missing or unreadable, ...)."""


# ---------- Your music folder ----------

def music_dir() -> Path:
    """The `music/` folder in the app's folder. Tests point this somewhere temporary."""
    return Path(os.environ.get("SHORTS_STUDIO_MUSIC_DIR", projects.REPO_DIR / "music"))


def list_music_files() -> list[str]:
    """The audio files in the music folder, by name (other files, like the README, are skipped)."""
    folder = music_dir()
    if not folder.is_dir():
        return []
    return sorted((p.name for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS and not p.name.startswith(".")),
                  key=str.lower)


def music_file_path(name: str) -> Path:
    """The full path of a file in the music folder. Only names that are really in the list are accepted,
    so a request can never reach a file outside the folder."""
    if name not in list_music_files():
        raise MusicError(f"{name!r} isn't in the music folder (any more?).")
    return music_dir() / name


# ---------- The project's music choices (stored in project.json under "music") ----------

def default_seed(project_id: str) -> int:
    """Each project starts with its own track, worked out from its name, so they don't all sound alike."""
    return zlib.crc32(project_id.encode()) % 100_000


def get_music_settings(project_id: str) -> dict:
    """{"source": "generated" or "file", "seed": track number, "file": name or None, "volume": 0-100}"""
    saved = projects.load_project(project_id).get("music")
    saved = saved if isinstance(saved, dict) else {}
    settings = {"source": "generated", "seed": default_seed(project_id), "file": None, "volume": DEFAULT_VOLUME}
    if saved.get("source") in ("generated", "file"):
        settings["source"] = saved["source"]
    if isinstance(saved.get("seed"), int) and 0 <= saved["seed"] < 1_000_000:
        settings["seed"] = saved["seed"]
    if isinstance(saved.get("file"), str) and saved["file"]:
        settings["file"] = saved["file"]
    if isinstance(saved.get("volume"), int) and 0 <= saved["volume"] <= 100:
        settings["volume"] = saved["volume"]
    return settings


def update_music_settings(project_id: str, **changes) -> dict:
    """Change some music choices and keep the rest. Returns all of them."""
    settings = get_music_settings(project_id)
    for key, value in changes.items():
        if key not in settings:
            raise MusicError(f"Unknown music setting: {key}")
    if "source" in changes and changes["source"] not in ("generated", "file"):
        raise MusicError("Music must come from 'generated' or 'file'.")
    if changes.get("file") is not None:
        music_file_path(changes["file"])  # refuses names that aren't in the music folder
    if "volume" in changes:
        changes["volume"] = max(0, min(100, int(changes["volume"])))
    if "seed" in changes:
        changes["seed"] = int(changes["seed"]) % 1_000_000
    settings.update(changes)
    if settings["source"] == "file" and not settings["file"]:
        raise MusicError("Pick a file from the music folder first.")
    project = projects.load_project(project_id)
    project["music"] = settings
    projects.write_json(projects.project_folder(project_id) / "project.json", project)
    return settings


def new_track(project_id: str) -> dict:
    """Switch to a brand-new generated track (a new random seed)."""
    current = get_music_settings(project_id)["seed"]
    seed = current
    while seed == current:
        seed = secrets.randbelow(100_000)
    return update_music_settings(project_id, source="generated", seed=seed)


# ---------- Composing a track (pure numpy) ----------
# A little music theory, kept short:
#   - A note's pitch is a MIDI number: 60 is middle C, +12 is the same note one octave higher.
#   - A major scale picks 7 of the 12 notes in an octave. A chord stacks every other scale note.
#   - A "progression" is the order of chords, e.g. I–V–vi–IV (the chords built on scale steps 1, 5, 6, 4).

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
PROGRESSIONS = [            # scale steps (0 = the first) for each chord; all common, calm-sounding ones
    [0, 4, 5, 3],           # I  V  vi IV
    [5, 3, 0, 4],           # vi IV I  V
    [0, 5, 3, 4],           # I  vi IV V
    [3, 0, 4, 5],           # IV I  V  vi
    [0, 3, 5, 4],           # I  IV vi V
    [5, 4, 3, 4],           # vi V  IV V
]
KEY_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def track_recipe(seed: int) -> dict:
    """All the choices for one track, decided by its seed."""
    rng = np.random.default_rng(seed)
    key = int(rng.integers(0, 12))
    return {
        "seed": seed,
        "key": key,
        "progression": PROGRESSIONS[int(rng.integers(len(PROGRESSIONS)))],
        "bpm": int(rng.integers(72, 97)),         # beats per minute: relaxed to gently moving
        "sevenths": bool(rng.random() < 0.5),     # add a 4th note to each chord for a softer, jazzier sound
        "arpeggio": bool(rng.random() < 0.5),     # quiet plucked notes running through each chord
        "beat": bool(rng.random() < 0.6),         # a light kick and hi-hat
        "brightness": float(rng.uniform(0.25, 0.5)),  # how much buzz (upper harmonics) the pad has
    }


def describe_track(seed: int) -> str:
    """A short, human description, e.g. "D major · 84 BPM · arpeggio · light beat"."""
    r = track_recipe(seed)
    parts = [f"{KEY_NAMES[r['key']]} major", f"{r['bpm']} BPM"]
    if r["arpeggio"]:
        parts.append("arpeggio")
    parts.append("light beat" if r["beat"] else "no beat")
    return " · ".join(parts)


def frequency(midi_note: float) -> float:
    return 440.0 * 2 ** ((midi_note - 69) / 12)


def chord_notes(recipe: dict, step: int) -> list[int]:
    """The MIDI notes of the chord on one scale step, around middle C."""
    count = 4 if recipe["sevenths"] else 3
    notes = []
    for i in range(count):
        degree = step + 2 * i
        notes.append(48 + recipe["key"] + MAJOR_SCALE[degree % 7] + 12 * (degree // 7))
    while notes[0] > 57:  # keep every key in roughly the same, comfortable range
        notes = [n - 12 for n in notes]
    return notes


def envelope(length: int, attack: float, release: float) -> np.ndarray:
    """A volume shape: rise over `attack` seconds, hold, fall over `release` seconds."""
    env = np.ones(length, dtype=np.float64)
    a, r = min(int(attack * RATE), length // 2), min(int(release * RATE), length // 2)
    if a:
        env[:a] = np.linspace(0, 1, a)
    if r:
        env[-r:] *= np.linspace(1, 0, r)
    return env


def pad_note(freq: float, length: int, brightness: float) -> np.ndarray:
    """One soft, warm, slightly wavering note: two detuned copies with a few gentle harmonics."""
    t = np.arange(length) / RATE
    sound = np.zeros(length)
    for detune in (-0.0018, 0.0018):  # two copies ~3 cents apart make a slow, natural shimmer
        f = freq * (1 + detune)
        for k, amp in ((1, 1.0), (2, brightness), (3, brightness ** 2), (4, brightness ** 3)):
            sound += amp * np.sin(2 * np.pi * f * k * t)
    return sound


def pluck(freq: float, length: int, decay: float) -> np.ndarray:
    """A short note that fades away quickly, like a plucked string or a soft bell."""
    t = np.arange(length) / RATE
    tone = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * 2 * freq * t)
    return tone * np.exp(-t / decay) * envelope(length, 0.004, 0.02)


def kick(length: int) -> np.ndarray:
    """A soft kick drum: a low thump that quickly slides down in pitch."""
    t = np.arange(length) / RATE
    pitch = 50 + 70 * np.exp(-t / 0.04)
    phase = 2 * np.pi * np.cumsum(pitch) / RATE
    return np.sin(phase) * np.exp(-t / 0.18) * envelope(length, 0.002, 0.02)


def hihat(length: int, rng: np.random.Generator) -> np.ndarray:
    """A quiet hi-hat tick: very short high-pitched noise."""
    noise = np.diff(rng.standard_normal(length + 1))  # differences of noise keep only the hiss, not the rumble
    return noise * np.exp(-np.arange(length) / RATE / 0.025)


def place(track: np.ndarray, sound: np.ndarray, at: int) -> None:
    """Add a sound into the track starting at sample `at` (whatever doesn't fit is dropped)."""
    if at >= len(track):
        return
    end = min(len(track), at + len(sound))
    track[at:end] += sound[:end - at]


def generate_track(seed: int, seconds: float) -> np.ndarray:
    """Compose a track exactly `seconds` long (mono, 48 kHz). Its peaks stay well below distortion."""
    length = int(round(seconds * RATE))
    if length <= 0:
        return np.zeros(0, dtype=np.float32)
    recipe = track_recipe(seed)
    rng = np.random.default_rng(seed + 1)  # for the hi-hat noise
    beat = 60 / recipe["bpm"]              # seconds per beat
    bar = 4 * beat                         # one chord per bar of 4 beats
    pad, bass, arp, drums = (np.zeros(length) for _ in range(4))

    bars = int(np.ceil(seconds / bar)) + 1
    for b in range(bars):
        start = int(b * bar * RATE)
        if start >= length:
            break
        step = recipe["progression"][b % len(recipe["progression"])]
        notes = chord_notes(recipe, step)

        # Pad: the chord held for the whole bar, overlapping a little with the next one.
        held = int((bar + 0.6) * RATE)
        chord = sum(pad_note(frequency(n), held, recipe["brightness"]) for n in notes) / len(notes)
        place(pad, chord * envelope(held, 0.5, 0.8), start)

        # Bass: the chord's root note an octave lower, on beats 1 and 3.
        root = notes[0] - 12
        while root > 45:
            root -= 12
        for beat_number in (0, 2):
            place(bass, pluck(frequency(root), int(1.6 * beat * RATE), 0.6), start + int(beat_number * beat * RATE))

        # Arpeggio: the chord's notes one octave up, one after another, on every half beat.
        if recipe["arpeggio"]:
            pattern = [0, 1, 2, len(notes) - 1, 2, 1, 0, 1]
            for i, which in enumerate(pattern):
                place(arp, pluck(frequency(notes[which] + 12), int(0.5 * RATE), 0.18),
                      start + int(i * beat / 2 * RATE))

        # Light beat (from the second bar on, so the track opens softly): kick on 1 and 3, hi-hats on half beats.
        if recipe["beat"] and b >= 1:
            for beat_number in (0, 2):
                place(drums, kick(int(0.4 * RATE)), start + int(beat_number * beat * RATE))
            for i in range(8):
                place(drums, (0.35 if i % 2 else 0.2) * hihat(int(0.08 * RATE), rng), start + int(i * beat / 2 * RATE))

    track = 0.45 * pad + 0.35 * bass + 0.12 * arp + 0.25 * drums
    peak = np.max(np.abs(track))
    if peak > 0:
        track *= 10 ** (-3 / 20) / peak  # loudest moment at -3 dB: plenty of room before distortion
    return track.astype(np.float32)


# ---------- Shaping the music bed ----------

def fade(audio: np.ndarray, fade_in: float = FADE_IN, fade_out: float = FADE_OUT) -> np.ndarray:
    audio = audio.astype(np.float32)  # a copy, so the original isn't changed
    a = min(int(fade_in * RATE), len(audio) // 2)
    b = min(int(fade_out * RATE), len(audio) // 2)
    if a:
        audio[:a] *= np.linspace(0, 1, a, dtype=np.float32)
    if b:
        audio[-b:] *= np.linspace(1, 0, b, dtype=np.float32)
    return audio


def load_music_file(path: Path, seconds: float, temp: Path) -> np.ndarray:
    """Read any audio file (mp3, m4a, ...) through ffmpeg, looped or trimmed to `seconds`, mono, 48 kHz."""
    out = temp / "file-music.wav"
    try:
        # -stream_loop -1 repeats the file forever; -t then cuts it at the right length.
        run_ffmpeg("-stream_loop", "-1", "-i", str(path), "-t", f"{seconds:.3f}", "-vn",
                   "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_f32le", str(out))
    except cleanup.CleanupError as err:
        raise MusicError(f"Couldn't read the music file {path.name}. {err}") from err
    audio, _ = soundfile.read(str(out), dtype="float32")
    if audio.ndim > 1:
        audio = audio[:, 0]
    want = int(round(seconds * RATE))
    if len(audio) < want:  # ffmpeg can stop a few samples short; pad with silence
        audio = np.concatenate([audio, np.zeros(want - len(audio), np.float32)])
    return audio[:want]


def volume_gain_db(volume: int) -> float | None:
    """The slider (0-100) as a change in dB from the full level. None means off (0%)."""
    if volume <= 0:
        return None
    return -VOLUME_RANGE_DB * (1 - volume / 100)


def music_bed(settings: dict, seconds: float, temp: Path) -> np.ndarray:
    """The music, ready to go under the voice: the right length, faded, and at the slider's loudness."""
    length = int(round(seconds * RATE))
    gain = volume_gain_db(settings["volume"])
    if gain is None:
        return np.zeros(length, dtype=np.float32)
    if settings["source"] == "file":
        if not settings["file"]:
            raise MusicError("Pick a file from the music folder first.")
        raw = load_music_file(music_file_path(settings["file"]), seconds, temp)
    else:
        raw = generate_track(settings["seed"], seconds)
    raw = fade(raw)

    # Bring the music to its set loudness (measured over the whole track), then apply the slider.
    soundfile.write(str(temp / "raw-music.wav"), raw, RATE, subtype="FLOAT")
    loudness = measure_loudness(temp / "raw-music.wav")
    if loudness <= -69:  # silent file
        return np.zeros(length, dtype=np.float32)
    bed = raw * 10 ** ((MUSIC_LUFS_FULL - loudness + gain) / 20)
    peak = np.max(np.abs(bed))
    if peak > PEAK_LIMIT:  # a very spiky file could otherwise distort; turn it down a little instead
        bed *= PEAK_LIMIT / peak
    return bed.astype(np.float32)


def duck(music: np.ndarray, voice: np.ndarray, temp: Path) -> np.ndarray:
    """Turn the music down wherever the voice is talking (ffmpeg's sidechaincompress)."""
    soundfile.write(str(temp / "duck-music.wav"), music, RATE, subtype="FLOAT")
    soundfile.write(str(temp / "duck-voice.wav"), voice, RATE, subtype="FLOAT")
    run_ffmpeg("-i", str(temp / "duck-music.wav"), "-i", str(temp / "duck-voice.wav"),
               "-filter_complex", f"[0:a][1:a]{DUCKING}[out]", "-map", "[out]",
               "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_f32le", str(temp / "ducked.wav"))
    ducked, _ = soundfile.read(str(temp / "ducked.wav"), dtype="float32")
    if ducked.ndim > 1:
        ducked = ducked[:, 0]
    ducked = ducked[:len(music)]
    return np.concatenate([ducked, np.zeros(len(music) - len(ducked), np.float32)])


def mix_audio(voice: np.ndarray, settings: dict, temp: Path) -> tuple[np.ndarray, np.ndarray]:
    """Voice plus ducked music. Returns (the mix, the ducked music on its own)."""
    music = music_bed(settings, len(voice) / RATE, temp)
    ducked = duck(music, voice, temp) if np.any(music) else music
    mixed = voice.astype(np.float32) + ducked
    peak = np.max(np.abs(mixed)) if len(mixed) else 0.0
    if peak > PEAK_LIMIT:
        # A limiter: catch the few loudest moments quickly, so they never distort.
        soundfile.write(str(temp / "sum.wav"), mixed, RATE, subtype="FLOAT")
        run_ffmpeg("-i", str(temp / "sum.wav"), "-af",
                   f"alimiter=limit={PEAK_LIMIT:.4f}:attack=5:release=50:level=false:latency=true",
                   "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_f32le", str(temp / "limited.wav"))
        mixed, _ = soundfile.read(str(temp / "limited.wav"), dtype="float32")
        mixed = np.clip(mixed[:len(voice)], -PEAK_LIMIT, PEAK_LIMIT)
    return mixed, ducked


# ---------- The project's full mix ----------

_lock = threading.Lock()  # one mix at a time, so two requests never write the same file


def mix_folder(project_id: str) -> Path:
    return projects.project_folder(project_id) / "mix"


def mix_audio_path(project_id: str) -> Path:
    return mix_folder(project_id) / "mix.wav"


def read_cleaned(project_id: str, section_id: str, temp: Path) -> np.ndarray:
    path = cleanup.cleaned_audio_path(project_id, section_id)
    audio, rate = soundfile.read(str(path), dtype="float32")
    if rate != RATE:  # a mic that records at another rate: convert it
        out = temp / f"{section_id}-48k.wav"
        run_ffmpeg("-i", str(path), "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_f32le", str(out))
        audio, _ = soundfile.read(str(out), dtype="float32")
    return audio[:, 0] if audio.ndim > 1 else audio


def voice_sections(project_id: str) -> tuple[list[dict], list[dict]]:
    """The sections that have a recording (cleaned now if needed) and the ones that don't."""
    recorded, missing = [], []
    for section in projects.load_project(project_id)["sections"]:
        if read_take_info(project_id, section["id"]) is None:
            missing.append({"id": section["id"], "name": section["name"]})
        else:
            info = cleanup.ensure_cleaned(project_id, section["id"])
            recorded.append({"id": section["id"], "name": section["name"], "cleaned": info["cleaned"]})
    return recorded, missing


def mix_info(project_id: str) -> dict | None:
    """The saved mix's details, or None if it's missing or out of date (a section re-recorded or
    re-cleaned, sections reordered, or the music choices changed)."""
    if not mix_audio_path(project_id).exists():
        return None
    try:
        info = json.loads((mix_folder(project_id) / "mix.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    recorded, missing = voice_sections(project_id)
    current = {"version": MIX_VERSION, "music": get_music_settings(project_id),
               "sections": recorded, "missing": missing}
    return info if all(info.get(key) == value for key, value in current.items()) else None


def build_mix(project_id: str) -> dict:
    """Make the full mix: every recorded section's cleaned voice in order, with ducked music under it."""
    with _lock:
        recorded, missing = voice_sections(project_id)
        if not recorded:
            raise MusicError("Record at least one section first: the music is mixed under your voice.")
        settings = get_music_settings(project_id)
        folder = mix_folder(project_id)
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mix-", dir=folder) as temp_folder:
            temp = Path(temp_folder)
            voice = np.concatenate([read_cleaned(project_id, s["id"], temp) for s in recorded])
            mixed, _ = mix_audio(voice, settings, temp)
            out = temp / "mix.wav"
            soundfile.write(str(out), mixed, RATE, subtype="PCM_24")
            out.replace(mix_audio_path(project_id))  # swap in only once fully written
        info = {
            "version": MIX_VERSION,
            "music": settings,
            "sections": recorded,
            "missing": missing,
            "duration_ms": round(len(voice) * 1000 / RATE),
            "track": describe_track(settings["seed"]) if settings["source"] == "generated" else settings["file"],
            "mixed": projects.now(),
        }
        projects.write_json(folder / "mix.json", info)
        return info


def ensure_mix(project_id: str) -> dict:
    """The mix's details, making it first if it's missing or out of date."""
    return mix_info(project_id) or build_mix(project_id)
