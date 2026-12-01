"""Recording your voice, one section at a time, with the teleprompter's line timing.

How it works:
- When the teleprompter opens, the microphone is opened and kept running, so the level meter
  moves and recording can start instantly (no warm-up delay).
- Pressing Record starts a "take" (one recording attempt of one section). From then on every
  little block of sound from the mic is kept.
- Each time you press Space/→, we write down how many sound samples (tiny slices of audio,
  e.g. 48,000 per second) have been kept so far. That number *is* the time, measured by the
  microphone's own clock, so the line times can never drift away from the audio.
- Stopping saves two files, replacing any older take of that section:
      projects/<project>/audio/<section id>.wav     the recording
      projects/<project>/timing/<section id>.json   when each script line started and ended
  Cancelling throws the take away and keeps the older one.

The `Take` class holds the timing logic and never touches the microphone, so tests can feed it
fake audio. `Recorder` connects a `Take` to a real microphone.
"""

import json
import threading
from pathlib import Path

import numpy as np
import soundfile

from app import projects

MAX_TAKE_SECONDS = 10 * 60  # a safety limit, in case recording is left running by accident
WAV_FORMAT = "PCM_24"       # 24-bit WAV: plenty of quiet-to-loud range for later cleanup


class RecorderError(projects.ProjectError):
    """Something about recording can't be done (no mic, nothing to record, ...)."""


# ---------- Where takes are stored ----------

def audio_path(project_id: str, section_id: str) -> Path:
    return _section_file(project_id, section_id, "audio", ".wav")


def timing_path(project_id: str, section_id: str) -> Path:
    return _section_file(project_id, section_id, "timing", ".json")


def _section_file(project_id: str, section_id: str, folder: str, suffix: str) -> Path:
    if not projects.SAFE_ID.match(section_id or ""):
        raise RecorderError(f"Not a valid section id: {section_id!r}")
    return projects.project_folder(project_id) / folder / (section_id + suffix)


def find_section(project_id: str, section_id: str) -> dict:
    for section in projects.load_project(project_id)["sections"]:
        if section["id"] == section_id:
            return section
    raise RecorderError(f"This project has no section {section_id!r}")


def list_takes(project_id: str) -> dict:
    """Which sections have a recording: {section id: summary}. Used for the "recorded ✓" markers."""
    project = projects.load_project(project_id)
    takes = {}
    for section in project["sections"]:
        path = timing_path(project_id, section["id"])
        if not (path.exists() and audio_path(project_id, section["id"]).exists()):
            continue
        try:
            timing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        recorded_lines = [line["text"] for line in timing["lines"]]
        takes[section["id"]] = {
            "duration_ms": timing["duration_ms"],
            "recorded": timing["recorded"],
            "lines_reached": sum(1 for line in timing["lines"] if line["start_ms"] is not None),
            "lines_total": len(timing["lines"]),
            # True if the script was edited after this take was recorded.
            "script_changed": recorded_lines != section["lines"],
        }
    return takes


# ---------- One recording attempt ----------

class Take:
    """One recording of one section. Feed it audio with add_audio() and keypresses with next_line()."""

    def __init__(self, project_id: str, section_id: str, lines: list[str], sample_rate: int):
        if not lines:
            raise RecorderError("This section has no script lines yet. Add some in the editor first.")
        self.project_id = project_id
        self.section_id = section_id
        self.lines = list(lines)
        self.sample_rate = sample_rate
        self.max_samples = MAX_TAKE_SECONDS * sample_rate
        self.chunks: list[np.ndarray] = []
        self.samples = 0                # how many samples have been kept so far
        self.line_starts = [0]          # sample count when each line began; line 1 starts at once
        self.full = False               # True once the safety limit is reached

    @property
    def current_line(self) -> int:
        return len(self.line_starts) - 1

    def add_audio(self, chunk: np.ndarray) -> None:
        room = self.max_samples - self.samples
        if room <= 0:
            self.full = True
            return
        chunk = np.asarray(chunk, dtype=np.float32).reshape(-1)[:room]
        self.chunks.append(chunk.copy())  # copy: the mic reuses its buffer for the next block
        self.samples += len(chunk)

    def next_line(self) -> bool:
        """Mark that the next line starts now. Returns False if already on the last line."""
        if self.current_line >= len(self.lines) - 1:
            return False
        self.line_starts.append(self.samples)
        return True

    def to_ms(self, samples: int) -> int:
        return round(samples * 1000 / self.sample_rate)

    def timing(self) -> dict:
        """When each line started and ended, in milliseconds from the start of the recording.
        Lines you never reached (you stopped early) get None for both times."""
        bounds = self.line_starts + [self.samples]
        lines = []
        for index, text in enumerate(self.lines):
            reached = index < len(self.line_starts)
            lines.append({
                "index": index,
                "text": text,
                "start_ms": self.to_ms(bounds[index]) if reached else None,
                "end_ms": self.to_ms(bounds[index + 1]) if reached else None,
            })
        return {
            "version": 1,
            "section_id": self.section_id,
            "sample_rate": self.sample_rate,
            "duration_ms": self.to_ms(self.samples),
            "recorded": projects.now(),
            "lines": lines,
        }

    def save(self) -> dict:
        """Write the WAV and timing files, replacing any older take of this section."""
        if self.samples == 0:
            raise RecorderError("Nothing was recorded.")
        audio = np.concatenate(self.chunks)
        timing = self.timing()

        wav = audio_path(self.project_id, self.section_id)
        wav.parent.mkdir(exist_ok=True)
        temp_wav = wav.with_name(wav.stem + ".tmp.wav")
        soundfile.write(temp_wav, audio, self.sample_rate, subtype=WAV_FORMAT)
        temp_wav.replace(wav)  # swap in only once fully written, so a crash never leaves half a file

        json_file = timing_path(self.project_id, self.section_id)
        json_file.parent.mkdir(exist_ok=True)
        projects.write_json(json_file, timing)
        return timing


# ---------- The live microphone ----------

def list_mics() -> list[dict]:
    """Every input device the Mac offers, with the system default marked."""
    import sounddevice  # imported here so the rest of the app works even if audio is unavailable

    default_input = sounddevice.default.device[0]
    return [
        {"name": d["name"], "default": i == default_input}
        for i, d in enumerate(sounddevice.query_devices())
        if d["max_input_channels"] > 0
    ]


def open_mic_stream(device_name: str | None, callback):
    """Open a real microphone. Returns (stream, sample_rate). `callback(chunk)` gets each block of sound."""
    import sounddevice

    device = None  # None means the Mac's default input
    if device_name:
        matches = [i for i, d in enumerate(sounddevice.query_devices())
                   if d["name"] == device_name and d["max_input_channels"] > 0]
        if not matches:
            raise RecorderError(f"Microphone not found: {device_name}. Is it plugged in?")
        device = matches[0]
    sample_rate = int(sounddevice.query_devices(device, "input")["default_samplerate"])

    def on_audio(indata, frames, time_info, status):
        callback(indata[:, 0])  # first channel only: a voice recording is mono

    stream = sounddevice.InputStream(device=device, channels=1, samplerate=sample_rate, dtype="float32",
                                     blocksize=sample_rate // 100, callback=on_audio)  # 10 ms blocks
    stream.start()
    return stream, sample_rate


class Recorder:
    """Keeps one microphone open while the teleprompter is showing, and runs one take at a time.

    The mic delivers sound on its own background thread while the app's requests arrive on others,
    so a lock makes sure they never change things at the same moment.
    """

    def __init__(self, open_stream=open_mic_stream):
        self._open_stream = open_stream  # tests swap in a fake microphone here
        self._lock = threading.Lock()
        self.stream = None
        self.device_name = None
        self.sample_rate = None
        self.take: Take | None = None
        self.peak = 0.0  # loudest sample since the level meter last asked
        self.heard_anything = False  # stays False if macOS is silently blocking the mic

    def open(self, device_name: str | None) -> None:
        self.close()
        stream, sample_rate = self._open_stream(device_name, self._on_audio)
        with self._lock:
            self.stream, self.sample_rate, self.device_name = stream, sample_rate, device_name
            self.peak, self.heard_anything = 0.0, False

    def close(self) -> None:
        with self._lock:
            stream, self.stream, self.take = self.stream, None, None
        if stream is not None:
            stream.stop()
            stream.close()

    def _on_audio(self, chunk: np.ndarray) -> None:
        with self._lock:
            if chunk.size:
                loudest = float(np.max(np.abs(chunk)))
                self.peak = max(self.peak, loudest)
                self.heard_anything = self.heard_anything or loudest > 0
            if self.take is not None:
                self.take.add_audio(chunk)

    def start_take(self, project_id: str, section_id: str) -> None:
        section = find_section(project_id, section_id)  # the script comes from the saved project
        with self._lock:
            if self.stream is None:
                raise RecorderError("The microphone isn't open. Pick a mic first.")
            if self.take is not None:
                raise RecorderError("Already recording.")
            self.take = Take(project_id, section_id, section["lines"], self.sample_rate)

    def next_line(self) -> dict:
        with self._lock:
            if self.take is None:
                raise RecorderError("Not recording.")
            self.take.next_line()
            return {"line": self.take.current_line, "at_ms": self.take.to_ms(self.take.samples)}

    def stop_take(self) -> dict:
        with self._lock:
            take, self.take = self.take, None
        if take is None:
            raise RecorderError("Not recording.")
        return take.save()

    def cancel_take(self) -> None:
        with self._lock:
            self.take = None

    def status(self) -> dict:
        """What the page shows: mic level (0 to 1), and the take's progress. Reading resets the peak."""
        with self._lock:
            peak, self.peak = self.peak, 0.0
            take = self.take
            return {
                "open": self.stream is not None,
                "device": self.device_name,
                "level": round(peak, 4),
                "heard_anything": self.heard_anything,
                "recording": take is not None,
                "section_id": take.section_id if take else None,
                "line": take.current_line if take else None,
                "elapsed_ms": take.to_ms(take.samples) if take else 0,
                "full": take.full if take else False,
            }
