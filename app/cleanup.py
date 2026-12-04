"""Cleaning up a recording so it sounds clearer, and making every section equally loud.

For each recorded section, the cleaned version is saved next to the original (which is never changed):
      projects/<project>/cleaned/<section id>.wav    the cleaned recording
      projects/<project>/cleaned/<section id>.json   its loudness and length, before and after

The steps, in order:
1. Level: turn the take up or down so it reaches the next steps at a known volume,
   whatever your mic's gain was.
2. ffmpeg filters (small sound effects that ffmpeg applies one after another):
     highpass   removes deep rumble and hum below 80 Hz (desk bumps, fridge, mains hum)
     afftdn     removes steady hiss ("denoise"), told how loud this take's room noise is
     deesser    softens harsh "s" sounds
     acompressor  gently tames the loudest words
3. Tidy the silence (done here in Python, with numpy):
     - trims the silence before your first word (so the video's first word starts on its first frame)
       and after your last word (leaving a short breath of room there, as word endings fade slowly),
     - if "Shorten long pauses" is on: any pause longer than 0.7 s inside the take is cut to 0.3 s.
       This removes dead air from pausing the teleprompter or stumbling.
   (ffmpeg has a `silenceremove` filter for this, but on this ffmpeg version it kept the wrong
   amounts of silence, so we do it ourselves, where it's predictable and testable.)
4. Loudness: raise or lower the volume so it measures -14 LUFS, the loudness TikTok and YouTube
   aim for. A "limiter" catches the loudest peaks so they never distort. We measure the result
   and correct it, up to 3 times, until it's within 0.3 of the target.

LUFS ("loudness units") measure how loud something *sounds* to people, not just its peaks.
Higher (closer to 0) is louder: -14 LUFS is louder than -25 LUFS.

Caption timing (M4) will be measured on the cleaned audio, so captions match the shortened pauses.
"""

import json
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np
import soundfile

from app import projects
from app.recorder import audio_path, read_take_info, section_file

CLEANUP_VERSION = 2      # 2: no lead-in before the first word (2026-12-04); raise this when the steps change, so older cleaned files get redone

TARGET_LUFS = -14.0      # final loudness
LEVEL_LUFS = -20.0       # loudness going into the filters (step 1)
LOUDNESS_TOLERANCE = 0.3
PEAK_LIMIT_DB = -1.5     # the loudest any sample may get (0 would be the point of distortion)
MAX_GAIN_DB = 40.0       # never boost more than this, so an almost-silent take isn't blown up

COMPRESSOR = "acompressor=threshold=-16dB:ratio=2.5:attack=10:release=150"  # gentle: only the loudest words


def filter_chain(noise_db: float) -> str:
    """The ffmpeg filters of step 2. `noise_db` is how loud the room's hiss is (after step 1).

    The denoiser works best when told roughly how loud the noise is; left to guess, it removes
    much less. We measure it from the quietest moments of the take and aim a little above it.
    """
    noise_floor = max(-80, min(-20, round(noise_db + 10)))  # the range afftdn accepts
    return ",".join([
        "highpass=f=80,highpass=f=80",          # twice, for a steeper cut of hum and rumble
        f"afftdn=nr=15:nf={noise_floor}",       # up to 15 dB less hiss
        "deesser=i=0.4",
        COMPRESSOR,
    ])

# Silence tidying (step 3). Seconds.
LONG_PAUSE = 0.7         # pauses longer than this are shortened...
KEPT_PAUSE = 0.3         # ...down to this
START_ROOM = 0.02        # silence kept before the first word: less than one video frame, so it starts at 0.0 s
# (The denoiser leaves the first ~0.02 s of a word after silence very quiet, so the word is found that much
# late. START_ROOM 0.02 puts the cut right where you started speaking. Going lower would cut into the word.)
END_ROOM = 0.3           # silence kept after the last word (word endings fade out slowly)
FRAME = 0.01             # we judge "sound or silence" in 10 ms slices
MIN_SOUND = 0.06         # a blip shorter than this inside silence (a click, a tap) counts as silence
FADE = 0.01              # a 10 ms fade at each cut, so cuts never click
SILENT_TAKE_DB = -60.0   # if even the loud parts are quieter than this, nothing was really recorded


class CleanupError(projects.ProjectError):
    """The recording can't be cleaned (not recorded yet, silent, ffmpeg missing, ...)."""


# ---------- Running ffmpeg ----------

def find_ffmpeg() -> str:
    # When the app is started by double-clicking, the usual search path can miss Homebrew's folder.
    for candidate in (shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if candidate and Path(candidate).exists():
            return candidate
    raise CleanupError("ffmpeg isn't installed. In Terminal, run: brew install ffmpeg")


def run_ffmpeg(*args: str) -> str:
    """Run ffmpeg and return what it printed (ffmpeg prints its reports to 'stderr')."""
    result = subprocess.run([find_ffmpeg(), "-hide_banner", "-nostats", "-y", *args],
                            capture_output=True, text=True)
    if result.returncode != 0:
        last_lines = "\n".join(result.stderr.strip().splitlines()[-3:])
        raise CleanupError(f"ffmpeg couldn't process the audio: {last_lines}")
    return result.stderr


def measure_loudness(path: Path) -> float:
    """How loud a file sounds, in LUFS, measured by ffmpeg's standard loudness meter (EBU R128)."""
    report = run_ffmpeg("-i", str(path), "-af", "ebur128", "-f", "null", "-")
    summary = report[report.rfind("Summary:"):]
    match = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary)
    if not match or match.group(1) == "-inf":
        return -70.0  # the meter's floor: silence
    return float(match.group(1))


def apply_gain_and_limit(src: Path, dst: Path, gain_db: float, sample_rate: int, extra_filters: str = "") -> None:
    """Change the volume by `gain_db`, optionally run more filters, and catch peaks with a limiter."""
    gain_db = max(-MAX_GAIN_DB, min(MAX_GAIN_DB, gain_db))
    limit = 10 ** (PEAK_LIMIT_DB / 20)  # the limiter wants a plain number, not decibels
    chain = [f"volume={gain_db:.2f}dB"]
    if extra_filters:
        chain.append(extra_filters)
    # level=false: don't auto-raise the volume; latency=true: don't shift the audio in time
    chain.append(f"alimiter=limit={limit:.4f}:attack=5:release=50:level=false:latency=true")
    run_ffmpeg("-i", str(src), "-af", ",".join(chain), "-ar", str(sample_rate), "-ac", "1",
               "-c:a", "pcm_f32le", str(dst))


# ---------- Step 3: tidying silence (pure numpy, no files) ----------

def frame_levels(audio: np.ndarray, rate: int) -> np.ndarray:
    """The loudness of each 10 ms slice, in decibels (dB; 0 is the loudest possible, -60 is very quiet)."""
    size = max(1, int(FRAME * rate))
    count = int(np.ceil(len(audio) / size))
    padded = np.zeros(count * size, dtype=np.float64)
    padded[:len(audio)] = audio
    rms = np.sqrt((padded.reshape(count, size) ** 2).mean(axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-10))


def silence_threshold(levels: np.ndarray) -> float:
    """Pick the dB level that separates "you talking" from "room noise", from the take itself.

    The loudest 5% of slices tell us your voice level; the quietest 10% tell us the room's noise.
    The line goes 10 dB above the noise, but always at least 20 dB below your voice (so quiet words
    still count as sound) and no lower than 45 dB below it.
    """
    voice = np.percentile(levels, 95)
    noise = np.percentile(levels, 10)
    return float(min(voice - 20, max(noise + 10, voice - 45)))


def find_runs(flags: np.ndarray) -> list[tuple[int, int, bool]]:
    """Split a row of True/False into runs: [(start, end, value), ...], end not included."""
    runs, start = [], 0
    for i in range(1, len(flags) + 1):
        if i == len(flags) or flags[i] != flags[start]:
            runs.append((start, i, bool(flags[start])))
            start = i
    return runs


def tighten(audio: np.ndarray, rate: int, shorten_pauses: bool) -> tuple[np.ndarray, int]:
    """Trim the silence at both ends and, if asked, shorten long pauses.

    Returns the new audio and how many pauses were shortened.
    """
    levels = frame_levels(audio, rate)
    if np.percentile(levels, 95) < SILENT_TAKE_DB:
        raise CleanupError("This take is silent. Check the microphone and record it again.")
    sound = levels >= silence_threshold(levels)

    # A very short blip surrounded by silence (a click, a tap on the desk) counts as silence.
    runs = find_runs(sound)
    for i, (start, end, is_sound) in enumerate(runs):
        if is_sound and 0 < i < len(runs) - 1 and (end - start) * FRAME < MIN_SOUND:
            sound[start:end] = False
    runs = find_runs(sound)
    if not any(is_sound for _, _, is_sound in runs):
        raise CleanupError("This take is silent. Check the microphone and record it again.")

    frame = int(FRAME * rate)
    sound_frames = np.flatnonzero(sound)
    first = max(0, sound_frames[0] * frame - int(START_ROOM * rate))
    last = min(len(audio), (sound_frames[-1] + 1) * frame + int(END_ROOM * rate))

    # The pieces of the take to keep, as (start sample, end sample).
    pieces, piece_start, shortened = [], first, 0
    if shorten_pauses:
        half_kept = int(KEPT_PAUSE / 2 * rate)
        for start, end, is_sound in runs:
            inside = start > sound_frames[0] and end <= sound_frames[-1]
            if not is_sound and inside and (end - start) * FRAME > LONG_PAUSE:
                # Keep a little silence after the word before the pause, and before the word after it.
                pieces.append((piece_start, start * frame + half_kept))
                piece_start = end * frame - half_kept
                shortened += 1
    pieces.append((piece_start, last))

    parts = []
    for start, end in pieces:
        part = audio[start:end].astype(np.float32)  # astype makes a copy, so the fades don't change `audio`
        n = min(int(FADE * rate), len(part) // 2)
        if n:
            ramp = np.linspace(0, 1, n, dtype=np.float32)
            part[:n] *= ramp           # fade in
            part[-n:] *= ramp[::-1]    # fade out
        parts.append(part)
    return np.concatenate(parts), shortened


# ---------- The whole cleanup, file to file ----------

def clean_file(src: Path, dst: Path, shorten_pauses: bool = True) -> dict:
    """Clean one recording (src) into a new file (dst). Returns loudness and lengths, before and after."""
    src, dst = Path(src), Path(dst)
    original, rate = soundfile.read(str(src), dtype="float32")
    if original.ndim > 1:
        original = original[:, 0]
    loudness_before = measure_loudness(src)
    level_gain = LEVEL_LUFS - loudness_before
    noise_db = np.percentile(frame_levels(original, rate), 5) + level_gain  # the room's hiss, after step 1

    with tempfile.TemporaryDirectory(prefix="cleanup-", dir=dst.parent) as temp_folder:
        temp = Path(temp_folder)
        # Steps 1 and 2: level, then filters. (The limiter here just guards against overload.)
        apply_gain_and_limit(src, temp / "filtered.wav", level_gain, rate, filter_chain(noise_db))

        # Step 3: silence.
        audio, _ = soundfile.read(str(temp / "filtered.wav"), dtype="float32")
        if audio.ndim > 1:
            audio = audio[:, 0]
        tightened, pauses_shortened = tighten(audio, rate, shorten_pauses)
        soundfile.write(str(temp / "tightened.wav"), tightened, rate, subtype="FLOAT")

        # Step 4: loudness, measured and corrected up to 3 times.
        gain = TARGET_LUFS - measure_loudness(temp / "tightened.wav")
        for _ in range(3):
            apply_gain_and_limit(temp / "tightened.wav", temp / "loud.wav", gain, rate)
            loudness_after = measure_loudness(temp / "loud.wav")
            if abs(loudness_after - TARGET_LUFS) <= LOUDNESS_TOLERANCE:
                break
            gain += TARGET_LUFS - loudness_after

        final, _ = soundfile.read(str(temp / "loud.wav"), dtype="float32")
        soundfile.write(str(dst), final, rate, subtype="PCM_24")

    return {
        "original_ms": round(len(original) * 1000 / rate),
        "cleaned_ms": round(len(final) * 1000 / rate),
        "loudness_before": round(loudness_before, 1),
        "loudness_after": round(loudness_after, 1),
        "pauses_shortened": pauses_shortened,
    }


# ---------- Cleaning a project's sections ----------

_lock = threading.Lock()  # one cleanup at a time, so two requests never write the same file


def cleaned_audio_path(project_id: str, section_id: str) -> Path:
    return section_file(project_id, section_id, "cleaned", ".wav")


def cleaned_info_path(project_id: str, section_id: str) -> Path:
    return section_file(project_id, section_id, "cleaned", ".json")


def cleaned_info(project_id: str, section_id: str) -> dict | None:
    """The cleaned version's details, or None if it's missing or out of date.

    Out of date means: the section was recorded again, the "Shorten long pauses" setting changed,
    or the cleanup steps themselves changed (CLEANUP_VERSION) since it was made.
    """
    take = read_take_info(project_id, section_id)
    if take is None or not cleaned_audio_path(project_id, section_id).exists():
        return None
    try:
        info = json.loads(cleaned_info_path(project_id, section_id).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    current = {
        "version": CLEANUP_VERSION,
        "source_recorded": take.get("recorded"),
        "source_duration_ms": take.get("duration_ms"),
        "shorten_pauses": projects.get_project_settings(project_id)["shorten_pauses"],
    }
    return info if all(info.get(key) == value for key, value in current.items()) else None


def clean_section(project_id: str, section_id: str) -> dict:
    """Make (or remake) the cleaned version of one section's recording. Returns its details."""
    take = read_take_info(project_id, section_id)
    if take is None:
        raise CleanupError("This section hasn't been recorded yet.")
    shorten = projects.get_project_settings(project_id)["shorten_pauses"]
    out = cleaned_audio_path(project_id, section_id)
    out.parent.mkdir(exist_ok=True)
    with _lock:
        temp = out.with_name(out.stem + ".tmp.wav")
        try:
            stats = clean_file(audio_path(project_id, section_id), temp, shorten)
            temp.replace(out)  # swap in only once fully written
        finally:
            temp.unlink(missing_ok=True)
        info = {
            "version": CLEANUP_VERSION,
            "section_id": section_id,
            "source_recorded": take.get("recorded"),
            "source_duration_ms": take.get("duration_ms"),
            "shorten_pauses": shorten,
            "cleaned": projects.now(),
            **stats,
        }
        projects.write_json(cleaned_info_path(project_id, section_id), info)
    return info


def ensure_cleaned(project_id: str, section_id: str) -> dict:
    """The cleaned version's details, cleaning it first if it's missing or out of date."""
    return cleaned_info(project_id, section_id) or clean_section(project_id, section_id)
