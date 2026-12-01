# Shorts Studio — Plan

## Context
Sean wants a local Mac app for making vertical short videos (1080x1920) narrated in his own voice:
write a sectioned script → record each section with a teleprompter → the app cleans the audio, adds
royalty-free music, and renders an MP4 with animated section titles and word-by-word captions.
He uploads the videos himself. The repo is empty apart from `.gitignore`. Sean is new to Python, so
the code favors few moving parts and plain names, and each milestone can be checked without reading code.

Decisions made with Sean:
- Runs in **its own app window** (pywebview). The same app can also open in a browser tab as a fallback.
- Background: **animated color-gradient themes**.
- Captions show **the script's exact words**, timed to his voice.
- On screen: **an animated section title** (e.g. "#3 Sleep earlier") **plus big word-by-word captions**.
- **Sections are flexible**: any number, any names, reorderable. New projects start from a preset
  template: **Top-5 list** (Hook, #1–#5, Outro), **Explainer** (Hook, Problem, How it works, Example,
  Takeaway), **Story** (Hook, Setup, Turning point, Lesson, Outro), or **Blank**.
- Out of scope for v1: AI writing, trends, auto-upload, hashtags, and per-section images/clips
  (planned as M8, and the v1 design leaves room for it).

Project rules for day-to-day work live in `CLAUDE.md`.

---

## Research findings (checked 2026-11-30)

Checks on this Mac: Apple Silicon, macOS 26, Python 3.12, Homebrew ffmpeg 9.1.
- ffmpeg **has** the audio filters we need: highpass, afftdn (denoise), deesser, acompressor, loudnorm,
  sidechaincompress (music ducking). It also has both video encoders: libx264 and h264_videotoolbox.
- ffmpeg **lacks** text drawing (no libass, no freetype). So we draw text in Python and use ffmpeg only to encode.

| Area | Tool | What it does | License | Maintained? | Local on Mac | Decision & why |
|---|---|---|---|---|---|---|
| Word timing | **faster-whisper** | Speech-to-text with per-word timestamps | MIT | Yes (27k★, pushed Nov 2026) | Yes, CPU | **Use.** Light install. Matching its words against one short section's script keeps errors local |
| Word timing | WhisperX | Whisper plus phoneme-level forced alignment (most precise) | BSD-2 | Yes (26k★, Nov 2026) | Yes | Backup only: pulls in PyTorch (~2 GB) |
| Word timing | mlx-whisper | Whisper on the Apple GPU | MIT | Slower (Apr 2026) | Yes | Backup if transcription feels slow |
| Word timing | ctc-forced-aligner | Aligns known text to audio | BSD-2 code, **default model CC-BY-NC** | Yes | Yes | Skip: default model is non-commercial |
| Word timing | stable-ts | Whisper timestamp tweaks | MIT | **Archived** | Yes | Skip: unmaintained |
| Word timing | whisper-timestamped | Whisper word timing | AGPL-3 | Yes | Yes | Skip: restrictive license |
| Audio cleanup | **ffmpeg filters** | Rumble cut, denoise, de-ess, compress, loudness | (part of ffmpeg) | Yes | Already installed | **Use.** Nothing extra to install |
| Audio cleanup | DeepFilterNet | Neural noise removal (best quality) | MIT/Apache-2 | Yes (Nov 2026) | Needs PyTorch; Apple Silicon wheel unconfirmed | Later upgrade if the room is noisy |
| Audio cleanup | RNNoise (ffmpeg arnndn) | Neural denoise | BSD-3 | Slow (2025) | Needs a separate model file | Skip for v1 |
| Audio cleanup | Spotify pedalboard | Audio effects | GPL-3 | Yes | Yes | Skip: ffmpeg already covers it |
| Rendering | **Pillow + ffmpeg pipe** (build) | Python draws each frame and ffmpeg encodes | HPND (MIT-like) | Yes | Yes | **Use.** Full animation control, works with current ffmpeg |
| Rendering | MoviePy 2 | Python video editing | MIT | Yes (Aug 2026) | Yes | Skip: slower layer over the same Pillow + ffmpeg |
| Rendering | Remotion | React-based video | Custom (free for individuals) | Very active | Needs Node | Skip: second language stack |
| Rendering | pycaps | CSS-styled captions | MIT | Alpha, not on PyPI | Headless Chromium | Skip: too immature |
| Rendering | ASS subs + libass/pysubs2 | Karaoke-style subtitles | ISC/MIT | Yes | Needs `ffmpeg-full` (47 deps) | Skip: needs a rebuilt ffmpeg, limited animation |
| Reference | ai-video-captions, captacity | Whisper → animated captions | MIT | 2026 / stale | Docker / Yes | Borrow ideas (caption grouping, styles) |
| Recording | **python-sounddevice** + soundfile | Mic capture to WAV | MIT / BSD-3 | Yes (Nov 2026) | Yes (PortAudio bundled) | **Use.** Avoids mic-permission problems in embedded windows |
| Teleprompter | CueFlow, MDN web-dictaphone | Teleprompter / recorder examples | (varies) | Small | Yes | Borrow ideas; build our own page |
| App window | **pywebview** | Native Mac window showing our web UI | BSD-3 | Yes (Nov 2026) | Yes | **Use** (Sean's choice) |
| App server | **FastAPI + uvicorn** | Local backend the window talks to | MIT/BSD | Yes | Yes | **Use.** Simple, and the browser fallback comes free |
| App UI alt | NiceGUI / Gradio | Python-only UIs | MIT / Apache-2 | Yes | Yes | Skip: a teleprompter needs custom keyboard handling anyway |
| Music | **Procedural generator** (build, numpy) | Soft chord pads plus an optional light beat | ours | n/a | Yes | **Use.** We generate it, so no copyright issues |
| Music | ambient-gen, LoFi Engine, continuo | Generative music | MIT / ? / AGPL | Small | Mixed | Design reference only |
| Fonts | An OFL font (e.g. Montserrat ExtraBold) | Caption typeface | SIL OFL | — | Bundled | **Use.** Free for videos, same look on any Mac |

---

## Architecture

```
┌──────────────── App window (pywebview) ─────────────────┐
│  HTML/JS pages: Script editor │ Teleprompter │ Render   │
└───────────────┬─────────────────────────────────────────┘
                │ local HTTP (127.0.0.1 only)
┌───────────────▼─────────────── Python backend (FastAPI) ┐
│ projects.py  save/load project folders (JSON + WAVs)    │
│ recorder.py  mic → WAV, plus which script it was read from│
│ cleanup.py   ffmpeg filters + numpy silence → cleaned WAV│
│ timing.py    faster-whisper words → matched to script   │
│ music.py     generate track or pick from music/; ducking│
│ render.py    Pillow frames → ffmpeg → final MP4         │
└─────────────────────────────────────────────────────────┘
```

How the pieces connect:
1. **Script editor**: an ordered list of sections, each with a name, lines, and a stable `id`.
   You can add, rename, delete, and drag to reorder. Templates live in `app/templates.json`, so adding
   one later needs no code changes. Saved to `projects/<name>/project.json`. Recordings are filed under the
   section `id`, not its position, so reordering or renaming never loses a take.
   Each section also has an empty `visual` slot (unused in v1, reserved for M8).
2. **Teleprompter / recorder**: you pick a section and press Record. Python starts the mic. The page
   shows the script large and highlights it word by word at a steady pace, set with a speed slider
   (words per minute, default 150, remembered between sessions in `projects/_app_state.json`).
   Space pauses/resumes the scroll (the recording keeps running), ←/→ nudge it one word and ↑/↓ one
   line if you get ahead or behind, Enter stops and saves. One second after the highlight
   passes the last word, the take stops and saves by itself (Space at the end holds it open). The scroll is only a reading aid: it is
   **not** used for caption timing (that comes from your voice in step 4). Python saves
   `audio/<section>.wav` and `takes/<section>.json` (length, date, and the exact script lines it was
   read from, to spot later script edits). Redo overwrites only that section.
   There's a mic level meter and playback.
3. **Cleanup** (`cleanup.py`; the original take is never changed, the result goes to `cleaned/<section>.wav`):
   level the take to a known volume → ffmpeg chain: highpass 80 Hz (twice, for a steeper cut) → afftdn
   (told this take's measured noise level, which removes far more hiss than letting it guess) → deesser →
   gentle acompressor → trim leading/trailing silence → shorten long pauses inside the take (any pause
   over 0.7 s is cut down to 0.3 s, so pausing the teleprompter or stumbling doesn't leave dead air).
   Silence trimming and pause-shortening are done in Python with numpy, with a "voice vs. noise" line
   measured from each take: ffmpeg's `silenceremove` kept the wrong amounts of silence on ffmpeg 9.1.
   Pause-shortening is on by default with an on/off setting saved per project.
   Loudness: each section is brought to −14 LUFS (suits TikTok/YouTube) by gain + a peak limiter,
   measured and corrected up to 3 times (two-pass loudnorm landed ~1 LU low on speech). So sections
   already match; the joined voice track can be checked again at render time.
   Word timing (step 4) runs on the cleaned audio, so captions match the shortened pauses.
4. **Timing**: faster-whisper (`small.en` model, downloaded once) transcribes each section with word timestamps.
   Caption timing comes only from your actual voice, never from the teleprompter scroll.
   Whisper's words are matched to that section's script words (fuzzy sequence match, in order), so a
   mishearing can only affect nearby words. Unmatched script words get times spread evenly between
   their matched neighbors. Line times come from the first and last word of each line.
   Output: `words/<section>.json`, then one list of `{word, start, end, section, line}` for the whole video.
5. **Music**: the default is a generated track, a seeded procedural chord progression made with numpy
   (a different seed gives a different track). Alternatively, any file in `music/`. It's looped or trimmed
   to length and faded in/out. ffmpeg `sidechaincompress` ducks it under the voice, about 20 dB below the voice.
6. **Render**: for each frame (30 fps), Python draws:
   - the animated gradient background (theme colors)
   - the section title with a slide/pop-in animation
   - a caption group of 1–3 words, with the current word highlighted and a small "pop" scale
   The renderer is built as **stacked layers**: background → (visual slot) → section title → captions.
   Each layer is a small piece that draws itself for a given time. In v1 the visual slot is empty.
   M8 adds an image/clip layer without changing the other layers.
   Raw frames are piped to ffmpeg, then muxed with the mixed audio. The result is an H.264 + AAC MP4
   at 1080x1920 and 30 fps, written to `projects/<name>/export/`.

Project layout (planned):
```
shorts-studio/
  start.command        double-click to launch
  requirements.txt
  app/  main.py  server.py  projects.py  recorder.py  cleanup.py
        timing.py  music.py  render.py  web/ (html, css, js)
  assets/fonts/        bundled OFL font + its license
  music/               your royalty-free tracks (optional)
  projects/            your videos' data (git-ignored)
  tests/               automated checks
```
Setup: a Python virtual environment (`.venv`, a private package folder for this project only),
`pip install -r requirements.txt`. No paid APIs, and nothing leaves your Mac after the one-time model download.

---

## Milestones
Each milestone ends with a check you can do yourself, plus automated tests that I run.

**End of every milestone (always):**
1. Run the full test suite (`pytest`). Everything must pass, and failures get fixed in the app code, never by weakening a test.
2. You do the "Done when" check in the app.
3. `git commit` with a clear message (e.g. `M2: teleprompter recording with per-line timing`), then `git push` to `origin`.

Test trick: macOS's built-in `say` command can speak a known script into a file, so tests can
check captions against text we already know without you recording anything.

**M0: Skeleton and launcher**
- Build: venv, requirements, `start.command`, an empty window titled "Shorts Studio".
- Done when: double-clicking `start.command` opens the window; closing it stops everything.
- Test: a smoke test that the server starts and answers.

**M1: Script editor and projects**
- Build: create/rename/open a project and pick a template (Top-5 list, Explainer, Story, Blank).
  Add, rename, delete, and drag-reorder sections; one line per row.
- Done when: you start a project from each template, add a section, reorder two, quit, relaunch, and it's all as you left it.
- Test: save/load round-trip; reordering keeps section ids; every template loads.

**M2: Teleprompter recording** (revised before M3: auto-paced instead of keypress-driven)
- Build: mic picker, level meter, countdown, word-by-word highlight that moves at a steady pace,
  a words-per-minute speed slider (default 150, remembered between sessions), Space to pause/resume
  the scroll, ←/→ (one word) and ↑/↓ (one line) to nudge it, auto-stop 1 s after the last word (0.25 s cut off the last word), playback, Redo section, and a
  "recorded ✓" marker per section.
- Done when: you record the Hook, hear it back, redo it, and the redo replaces the old take.
  The highlight moves on its own at the speed you set; pause and nudge work; after quitting and
  relaunching, the speed slider is where you left it.
- Test: recording with fake audio (length, saved files, redo, cancel); the speed setting is saved,
  limited to a sensible range, and survives a restart; mic permission checked once by hand.
  The scrolling itself runs in the page and is checked by hand.

**M3: Audio cleanup**
- Build: a cleaned version of each section, a Before/After toggle, and the measured loudness shown.
  Long pauses inside a take (over ~0.7 s) are shortened to ~0.3 s, with a "Shorten long pauses"
  setting (on by default, saved per project) to turn it off; the cleaned length is shown next to the original.
- Done when: the "After" version sounds clearer (less hum and hiss) and is no quieter than "Before";
  a take where you paused mid-sentence has the pause tightened in "After", and with the setting off
  the pause is kept.
- Test: a noisy test file comes out with a lower noise floor; loudness lands within ±1 LU of −14;
  a test file with a 2 s gap comes out with a gap of about 0.3 s while a 0.5 s gap is left alone;
  with the setting off, the cleaned audio is the same length as the original (after the leading/trailing trim).
- Status: done.

**M4: Word timing** (the only source of caption timing)
- Build: faster-whisper transcribes each recorded section; its words are matched to the script.
  A "Timing check" view where the script words light up in time with playback, and clicking a word plays from there.
- Done when: playing a section highlights words in step with your voice, even if you paused the
  teleprompter or read faster or slower than its scroll.
- Test: a `say`-generated script aligns with ≥95% of words within 0.15 s, with no line or keypress
  hints given; a script with a few words changed in the audio still times the other words correctly.
- How it turned out: Whisper's own word times were 0.1–0.3 s off (the first word often 2 s early), so
  `timing.py` sharpens them with the audio: it measures how far off Whisper is at the clear pauses of
  each take, shifts every word by that, then snaps word edges onto nearby silences. Test audio is built
  from one `say` clip per word (`say` can't report word positions), so every word's true time is known.
  Measured: 94–100% of word starts within 0.15 s across four `say` voices (Whisper alone: 50–90%).
  Known weak spot (tracked as expected-to-fail tests): words that touch with only short (0.05–0.12 s)
  pauses reach 88–96%; fast speech with no pauses at all reaches 96–100%. Sean's real voice looked in sync.
  The model is stored in `~/Library/Application Support/Shorts Studio/models`, outside the repo.
  Audio is handed to faster-whisper as numbers, because its own file reader fails with the installed PyAV.
- Status: done.

**M5: Music**
- Build: Generate (with a "new track" button) or pick from `music/`; volume slider; preview of the full mix.
- Done when: the preview plays your voice with music that dips while you talk and rises in pauses.
- Test: the generated track has the right length, doesn't clip, and the ducked music is quieter under the voice.

**M6: Render v1**
- Build: "Preview frame" (a still at any moment, for quick style checks) and "Render video" with a progress bar.
- Done when: the MP4 opens in QuickTime, is vertical, the captions match your words, and the section titles animate in.
- Test: ffprobe confirms 1080x1920, 30 fps, H.264/AAC, and a duration equal to the audio; an end-to-end test from a `say` script to an MP4.

**M7: Polish**
- Build: 3–4 color themes, caption style options (size/position), "Show in Finder", and a length warning (TikTok/Shorts under 3 min).
- Done when: you render the same project in two themes, and a test upload to TikTok/YouTube (as a draft or private) looks right on your phone.

**M8 (after v1): Per-section visuals**
- Build: attach an image or a short screen-recording clip to any section. It shows in the visual slot
  (behind or above the captions, your choice per section), with Ken-Burns zoom for images and trim/loop for clips.
  Files are copied into the project folder.
- Done when: a video with a screenshot on one section and a screen clip on another renders,
  and the captions stay readable on top.
- Test: the visual layer covers the right time range; clip frames are decoded in sync; sections without visuals render exactly as before.

## Verification (overall)
- `pytest` runs all automated checks (I run these at each milestone).
- The end-to-end test turns a `say`-generated script into a finished MP4 checked by ffprobe.
- At each milestone, you do the "done when" check in the real app before we move on.
