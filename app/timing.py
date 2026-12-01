"""Word timing: when each word of the script is said, measured from your voice.

This is the ONLY source of caption timing. The teleprompter's scroll is never used.

For each recorded section:
1. Take the cleaned recording (M3), so times match the tidied pauses in the final video.
2. faster-whisper (a speech-to-text program that runs on this Mac) writes down what it hears,
   with a rough start and end time for each word.
3. Sharpen those times using the audio itself (see `refine`): Whisper's times are often 0.1–0.3 s
   off, but wherever there's a short silence between words, the audio shows exactly where one word
   stops and the next starts.
4. Match Whisper's words to the script's words, in order (see `match_to_script`). Captions always
   show the script's exact words; Whisper's words only supply the times. A misheard word can only
   affect itself and its neighbours, never the rest of the section.
5. Script words Whisper didn't hear (or heard as something very different) get times spread evenly
   between the nearest words that were heard. They're marked `heard: false`, so the app can show them.

Saved per section:  projects/<project>/words/<section id>.json

The speech model ("small.en", about 460 MB) is downloaded once, the first time it's needed, into
    ~/Library/Application Support/Shorts Studio/models
That's outside this project folder on purpose, so it can never be committed to git.
After that, everything runs offline.
"""

import difflib
import json
import os
import re
import tempfile
import threading
from pathlib import Path

import numpy as np
import soundfile

from app import cleanup, projects
from app.cleanup import frame_levels, silence_threshold
from app.recorder import find_section, read_take_info, section_file

TIMING_VERSION = 1       # raise this when the steps change, so older timings get redone

MODEL_NAME = "small.en"  # English-only Whisper model: a good balance of accuracy and speed
WHISPER_RATE = 16_000    # Whisper listens at 16,000 samples per second

# Sharpening times with silences (step 3). Seconds.
FRAME = cleanup.FRAME            # sound-or-silence is judged in 10 ms slices, like in cleanup
CLEAR_PAUSE = 0.10               # a silence this long between words is a sure word boundary...
CLEAR_REACH = 0.30               # ...when it's within this distance of where Whisper put a boundary
SHORT_PAUSE = 0.02               # shorter silences count too, but only...
SHORT_REACH = 0.20               # ...when they're this close to Whisper's boundary (after correction)
MAX_CORRECTION = 0.20            # the largest overall shift we'll apply to Whisper's times
MIN_WORD = 0.05                  # no word is shorter than this


class TimingError(projects.ProjectError):
    """Word timing can't be done (not recorded, nothing recognisable heard, ...)."""


# ---------- The speech model ----------

def models_dir() -> Path:
    """Where the speech model is kept: outside the project, so it's never committed."""
    default = Path.home() / "Library" / "Application Support" / "Shorts Studio" / "models"
    return Path(os.environ.get("SHORTS_STUDIO_MODELS_DIR", default))


_model = None
_model_lock = threading.Lock()   # load the model only once, even if two requests arrive together
_run_lock = threading.Lock()     # one transcription at a time (each one already uses every CPU core)


def get_model():
    """Load the Whisper model (downloading it the very first time). Kept in memory afterwards."""
    global _model
    with _model_lock:
        if _model is None:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")  # the download site gets no usage stats
            from faster_whisper import WhisperModel  # imported here: it's slow to import, and only needed now

            folder = models_dir()
            folder.mkdir(parents=True, exist_ok=True)
            options = dict(device="cpu", compute_type="int8", download_root=str(folder))
            try:
                _model = WhisperModel(MODEL_NAME, local_files_only=True, **options)  # already downloaded
            except Exception:
                try:
                    _model = WhisperModel(MODEL_NAME, **options)  # first time: download it (~460 MB)
                except Exception as err:
                    raise TimingError(
                        "Couldn't load the speech model. The first time, it needs an internet connection "
                        f"to download it (about 460 MB). Details: {err}") from err
        return _model


def transcribe(audio_16k: np.ndarray) -> list[tuple[str, float, float]]:
    """What Whisper hears: [(word, start seconds, end seconds), ...]."""
    model = get_model()
    with _run_lock:
        # We pass the audio as numbers rather than a file name, so faster-whisper's own file reader
        # (which doesn't work with the installed version of its audio library) is never used.
        segments, _ = model.transcribe(audio_16k, language="en", word_timestamps=True,
                                       condition_on_previous_text=False)
        return [(w.word.strip(), float(w.start), float(w.end)) for s in segments for w in s.words]


def load_for_whisper(path: Path) -> np.ndarray:
    """Read an audio file as Whisper wants it: one channel, 16,000 samples per second."""
    with tempfile.TemporaryDirectory(prefix="timing-") as folder:
        converted = Path(folder) / "16k.wav"
        cleanup.run_ffmpeg("-i", str(path), "-ac", "1", "-ar", str(WHISPER_RATE), "-c:a", "pcm_f32le", str(converted))
        audio, _ = soundfile.read(str(converted), dtype="float32")
    return audio


# ---------- Step 3: sharpening Whisper's times with the audio ----------

def find_silences(audio: np.ndarray, rate: int) -> list[tuple[float, float]]:
    """Every stretch of silence, as (start, end) in seconds, using the same voice-vs-noise line as cleanup."""
    levels = frame_levels(audio, rate)
    if not len(levels):
        return []
    sound = levels >= silence_threshold(levels)
    silences, start = [], None
    for i, is_sound in enumerate(sound):
        if not is_sound and start is None:
            start = i
        elif is_sound and start is not None:
            silences.append((start * FRAME, i * FRAME))
            start = None
    if start is not None:
        silences.append((start * FRAME, len(sound) * FRAME))
    return silences


def voice_span(silences: list[tuple[float, float]], total: float) -> tuple[float, float]:
    """When your voice first starts and finally stops (the silence at either end isn't counted)."""
    start = silences[0][1] if silences and silences[0][0] == 0 else 0.0
    end = silences[-1][0] if silences and silences[-1][1] >= total - FRAME else total
    return start, end


def boundary_silences(words: list[list], silences: list[tuple[float, float]],
                      min_length: float, reach: float) -> dict[int, tuple[float, float]]:
    """Pair silences with the word boundaries they belong to.

    Boundary k is the gap between word k and word k+1. Each silence (at least `min_length` long) goes
    to the boundary nearest to it, if that's within `reach`. If several silences want the same
    boundary, the closest wins. Returns {k: (silence start, silence end)}.
    """
    if len(words) < 2:
        return {}
    middles = np.array([(words[k][2] + words[k + 1][1]) / 2 for k in range(len(words) - 1)])
    chosen: dict[int, tuple[float, float, float]] = {}
    for start, end in silences:
        if end - start < min_length:
            continue
        distances = np.maximum(0, np.maximum(start - middles, middles - end))  # 0 if the boundary is inside
        k = int(np.argmin(distances))
        if distances[k] <= reach and (k not in chosen or distances[k] < chosen[k][0]):
            chosen[k] = (float(distances[k]), start, end)
    return {k: (start, end) for k, (_, start, end) in chosen.items()}


def refine(heard: list[tuple[str, float, float]], audio: np.ndarray, rate: int) -> tuple[list[list], float]:
    """Sharpen Whisper's word times using the silences in the audio.

    1. Find the clear pauses (≥0.1 s) between words. There, the audio shows exactly where words stop
       and start, so we can see how far off Whisper is *on this recording* and correct every word by
       that amount. (Whisper tends to be a little early or late in a way that depends on the voice.)
    2. Snap each word boundary that has a silence close by onto that silence: the earlier word ends
       where the silence begins, the later word starts where it ends.
    3. The first word starts where your voice starts, the last ends where it stops.

    Returns the improved [[word, start, end], ...] and the correction that was applied (seconds).
    """
    words = [[w, s, e] for w, s, e in heard]
    if not words:
        return words, 0.0
    silences = find_silences(audio, rate)
    total = len(audio) / rate
    inner = [(s, e) for s, e in silences if s > 0 and e < total]

    # 1. How far off is Whisper here? Compare its times with the clear pauses.
    clear = boundary_silences(words, inner, CLEAR_PAUSE, CLEAR_REACH)
    errors = [err for k, (s, e) in clear.items() for err in (words[k][2] - s, words[k + 1][1] - e)]
    correction = -float(np.median(errors)) if len(errors) >= 4 else 0.0
    correction = max(-MAX_CORRECTION, min(MAX_CORRECTION, correction))
    for w in words:
        w[1] += correction
        w[2] += correction

    # 2. Snap boundaries onto silences: short ones close by, and clear pauses a bit further away.
    snaps = boundary_silences(words, inner, SHORT_PAUSE, SHORT_REACH)
    snaps.update(boundary_silences(words, inner, CLEAR_PAUSE, CLEAR_REACH))
    for k, (s, e) in snaps.items():
        words[k][2] = s
        words[k + 1][1] = e

    # 3. Silence at the very start and end belongs to no word.
    voice_start, voice_end = voice_span(silences, total)
    if words[0][1] < voice_start + CLEAR_REACH:
        words[0][1] = voice_start
    if words[-1][2] > voice_end - CLEAR_REACH:
        words[-1][2] = voice_end

    # Keep words in order, never overlapping, and never impossibly short.
    for k, w in enumerate(words):
        w[1] = max(w[1], words[k - 1][2] if k else 0.0, 0.0)
        w[2] = max(w[2], w[1] + MIN_WORD)
    return words, correction


# ---------- Step 4: matching what was heard to the script ----------

NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
                "nineteen", "twenty"]


def normalize(word: str) -> str:
    """Make words comparable: "Night," and "night" match, "#5" and "five" match."""
    word = word.lower().replace("’", "'")
    word = re.sub(r"[^a-z0-9']", "", word).strip("'")
    if word.isdigit() and int(word) <= 20:
        word = NUMBER_WORDS[int(word)]
    return word


def script_words(lines: list[str]) -> list[dict]:
    """The script, word by word: [{"word": "Sleep", "line": 0}, ...]. Words are split on spaces,
    exactly as the teleprompter shows them, so the page can light up the same words."""
    return [{"word": word, "line": i} for i, line in enumerate(lines) for word in line.split()]


def match_to_script(script: list[dict], heard: list[list]) -> list[dict]:
    """Give every script word a start and end time, using the heard words (already refined).

    Words are lined up in order (a "fuzzy sequence match": the longest runs of identical words are
    paired first, then the stretches between them). Where a stretch has the same number of words on
    both sides (e.g. you said "couch" where the script says "bed"), they're paired one to one: the
    timing is right even though the word differs. Any other script word gets an estimated time.
    """
    result = [dict(w, start=None, end=None, heard=False) for w in script]
    a = [normalize(w["word"]) for w in script]
    b = [normalize(w[0]) for w in heard]
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and a2 - a1 == b2 - b1):
            pairs = zip(range(a1, a2), range(b1, b2))
        elif tag == "replace":
            pairs = similar_pairs(a, b, a1, a2, b1, b2)
        else:
            continue  # words only in the script (not heard), or only heard (extra words like "um")
        for i, j in pairs:
            if not a[i]:
                continue  # a symbol like "—" or "&": no letters to match, so it's estimated below
            result[i].update(start=round(heard[j][1], 3), end=round(heard[j][2], 3), heard=True)
            if a[i] != b[j]:
                result[i]["heard_as"] = heard[j][0]
    return result


def similar_pairs(a: list[str], b: list[str], a1: int, a2: int, b1: int, b2: int) -> list[tuple[int, int]]:
    """In a stretch where the script and Whisper have different numbers of words, pair up the words
    that look alike (e.g. "brown" heard as "crown"), keeping them in order. The rest stay unpaired."""
    pairs, next_b = [], b1
    for i in range(a1, a2):
        best, best_score = None, 0.6  # at least 60% alike, letter by letter
        for j in range(next_b, b2):
            score = difflib.SequenceMatcher(a=a[i], b=b[j]).ratio()
            if score > best_score:
                best, best_score = j, score
        if best is not None:
            pairs.append((i, best))
            next_b = best + 1
    return pairs


def fill_unheard(words: list[dict], voice_start: float, voice_end: float) -> None:
    """Script words without a time get times spread evenly between their heard neighbours."""
    i = 0
    while i < len(words):
        if words[i]["start"] is not None:
            i += 1
            continue
        j = i
        while j < len(words) and words[j]["start"] is None:
            j += 1
        # words[i:j] have no time. They fit between the previous heard word and the next one.
        begin = words[i - 1]["end"] if i > 0 else voice_start
        finish = words[j]["start"] if j < len(words) else voice_end
        finish = max(finish, begin)
        step = (finish - begin) / (j - i)
        for k in range(i, j):
            words[k]["start"] = round(begin + (k - i) * step, 3)
            words[k]["end"] = round(begin + (k - i + 1) * step, 3)
        i = j


def align(audio: np.ndarray, rate: int, lines: list[str]) -> dict:
    """Time every word of `lines` in this recording. The heart of M4, with no files involved.

    Returns {"words": [{word, line, start, end, heard}, ...], "line_times": [{start, end}, ...],
             "heard_text": what Whisper wrote down, "correction": seconds}.
    """
    script = script_words(lines)
    if not script:
        raise TimingError("This section has no script lines, so there's nothing to time.")
    if rate != WHISPER_RATE:
        raise ValueError(f"align() needs {WHISPER_RATE} Hz audio")  # load_for_whisper() converts it
    heard = transcribe(audio)
    refined, correction = refine(heard, audio, rate)
    words = match_to_script(script, refined)
    if not any(w["heard"] for w in words):
        raise TimingError("None of the script's words could be heard in this take. "
                          "Check it's the right section, then record it again.")
    fill_unheard(words, *voice_span(find_silences(audio, rate), len(audio) / rate))
    line_times = [{"start": None, "end": None} for _ in lines]
    for w in words:  # each line runs from its first word's start to its last word's end
        times = line_times[w["line"]]
        times["start"] = w["start"] if times["start"] is None else times["start"]
        times["end"] = w["end"]
    return {
        "words": words,
        "line_times": line_times,
        "heard_text": " ".join(w[0] for w in heard),
        "correction": round(correction, 3),
    }


# ---------- Timing a project's sections ----------

_lock = threading.Lock()


def words_path(project_id: str, section_id: str) -> Path:
    return section_file(project_id, section_id, "words", ".json")


def timing_info(project_id: str, section_id: str) -> dict | None:
    """The saved timing, or None if it's missing or out of date.

    Out of date means: the cleaned audio changed (a new take, or the pause setting changed),
    the script lines were edited, or the timing steps themselves changed (TIMING_VERSION).
    """
    cleaned = cleanup.cleaned_info(project_id, section_id)
    if cleaned is None:
        return None
    try:
        info = json.loads(words_path(project_id, section_id).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    current = {
        "version": TIMING_VERSION,
        "source_cleaned": cleaned.get("cleaned"),
        "lines": find_section(project_id, section_id)["lines"],
    }
    return info if all(info.get(key) == value for key, value in current.items()) else None


def time_section(project_id: str, section_id: str) -> dict:
    """Time the words of one section (cleaning the recording first if needed). Returns the saved timing."""
    if read_take_info(project_id, section_id) is None:
        raise TimingError("This section hasn't been recorded yet.")
    lines = find_section(project_id, section_id)["lines"]
    cleaned = cleanup.ensure_cleaned(project_id, section_id)
    audio = load_for_whisper(cleanup.cleaned_audio_path(project_id, section_id))
    with _lock:
        result = align(audio, WHISPER_RATE, lines)
        info = {
            "version": TIMING_VERSION,
            "section_id": section_id,
            "source_cleaned": cleaned.get("cleaned"),
            "lines": lines,
            "timed": projects.now(),
            "words_heard": sum(w["heard"] for w in result["words"]),
            "words_total": len(result["words"]),
            **result,
        }
        path = words_path(project_id, section_id)
        path.parent.mkdir(exist_ok=True)
        projects.write_json(path, info)
    return info


def ensure_timed(project_id: str, section_id: str) -> dict:
    """The section's timing, making it first if it's missing or out of date."""
    return timing_info(project_id, section_id) or time_section(project_id, section_id)


def video_words(project_id: str) -> dict:
    """One list of every word in the whole video: [{word, start, end, section, line, heard}, ...].

    Sections play one after another in the project's order, so each section's times are shifted by
    the length of the cleaned sections before it. Sections that aren't timed yet are listed in
    "missing" (and left out), so the caller can time them first.
    """
    words, missing, offset = [], [], 0.0
    for section in projects.load_project(project_id)["sections"]:
        info = timing_info(project_id, section["id"])
        if info is None:
            missing.append(section["id"])
            continue
        for w in info["words"]:
            words.append({"word": w["word"], "start": round(offset + w["start"], 3),
                          "end": round(offset + w["end"], 3), "section": section["id"],
                          "line": w["line"], "heard": w["heard"]})
        offset += cleanup.cleaned_info(project_id, section["id"])["cleaned_ms"] / 1000
    return {"words": words, "missing": missing, "duration": round(offset, 3)}
