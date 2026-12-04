# Shorts Studio — Plan

## Context
Sean wants a local Mac app for making vertical short videos (1080x1920) narrated in his own voice:
write a sectioned script → record each section with a teleprompter → the app cleans the audio, adds
royalty-free music, and renders an MP4 with animated section titles and word-by-word captions.
He uploads the videos himself. The repo is empty apart from `.gitignore`. Sean is new to Python, so
the code favors few moving parts and plain names, and each milestone can be checked without reading code.

Decisions made with Sean:
- Runs in **its own app window** (pywebview). The same app can also open in a browser tab as a fallback.
- The look follows `reference/example.mp4` (decided 2026-12-02, replacing the earlier "color-gradient
  background" idea): a dark background with soft drifting color glows, a top bar (series label pill +
  progress), a section header, an **animated illustration card** per section, and big word-by-word captions.
- **Header and top bar depend on the format**: list formats (Top-5) show a big "#N" + title and a
  progress bar split into one segment per numbered section; Explainer/Story show the section name as
  the header with a plain progress bar (or none). Set per project, defaulting from the template.
- **All colors come from the theme** (background, glows, text, accent, card surfaces, success green),
  so Sean can use his own brand palette instead of the reference's orange. Nothing hard-codes a color.
- **Brand stays constant across videos**: fonts (Poppins for headings/captions, Inter for card text,
  JetBrains Mono for code), caption style and position, header style, safe zones.
  **Variety comes from** format, theme, card types, card layouts, and animation style.
- Captions show **the script's exact words**, timed to his voice.
- **Sections are flexible**: any number, any names, reorderable. New projects start from a preset
  template: **Top-5 list** (Hook, #1–#5, Outro), **Explainer** (Hook, Problem, How it works, Example,
  Takeaway), **Story** (Hook, Setup, Turning point, Lesson, Outro), or **Blank**.
- Out of scope for v1: AI writing *inside the app*, auto-upload, hashtags. From M10, Claude Code
  (in a chat session, not the app) picks topics and writes ready-to-record projects; the app only
  checks them and shows them. Per-section images/screen clips are planned for M9.
- Milestone order: M5 → M6 → **M8a → M8b** (card library) → M7 (polish) → **M10 (auto-produce)**
  → M9 (images & clips). Numbers were kept so earlier notes stay accurate; only the order changed.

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
| Rendering | **Pillow + ffmpeg pipe** (build) | Python draws each frame and ffmpeg encodes | HPND (MIT-like) | Yes | Yes | **Use** (approved 2026-12-02). Full animation control, works with current ffmpeg |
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
| Fonts | **Poppins, Inter, JetBrains Mono** | Headings/captions, card text, code | SIL OFL | — | Bundled | **Use** (approved 2026-12-02). Match the reference; free for videos; bundled with license files |
| Icons | **Lucide** (icon font, `lucide.ttf`) | ~1,500 simple line icons for cards | ISC (MIT-like) | Yes | Bundled | **Use** (approved 2026-12-02). Pillow draws icons straight from the font, no SVG library needed |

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
   Each section also has a `visual` slot; from M8a it holds that section's cards (`{"cards": [...]}`).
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
6. **Render**: for each frame (30 fps), Python draws **stacked layers**, back to front:
   background → top bar → section header → cards → captions. Each layer is a small piece that
   draws itself for a given time, so a layer can be added or changed without touching the others.
   - **Background**: dark base with soft blurred color glows drifting slowly (colors from the theme).
   - **Top bar**: a pill with the project's series label (e.g. "TOP 5 USES OF CLAUDE") and a progress
     bar. Its style comes from the project's **header style**: `numbered` (one segment per numbered
     section, filling as they pass), `plain` (one bar filling over the whole video), or `none`.
   - **Section header**: `numbered` style shows a big "#N" in the accent color when the section starts
     and the title under it when the title words are spoken (else shortly after the start).
     `named` style shows just the section name. Hook/Outro sections have no header; their card leads.
     The template sets the default (Top-5 → numbered; Explainer, Story, Blank → named + plain bar);
     Sean can change it per project.
   - **Cards** (from M8a): see "Card library" below. Empty in M6.
   - **Captions**: 2–3 words in the lower third, bold Poppins with a dark outline, the spoken word in
     the accent color with a small pop. Same style in every video.
   - **Between sections**: the outgoing header and cards dim and fade, a short beat, then the next appears.
   Every color is read from the theme (a JSON file in `app/themes/`): background, glow colors, text,
   muted text, accent, card surface, card border, success. Safe zones keep content away from the
   right edge and bottom, where TikTok/YouTube put their buttons.
   Raw frames are piped to ffmpeg, then muxed with the mixed audio. The result is an H.264 + AAC MP4
   at 1080x1920 and 30 fps, written to `projects/<name>/export/`.
7. **Card library** (M8a/M8b): reusable illustration cards filled in per section.
   - Each card type is **one file in `app/cards/`** that declares its fields (what you fill in),
     its layouts (2–3 ways to draw the same content), sample content, and a draw function.
     The app discovers the files by itself and the script editor builds each card's form from its
     fields, so **adding a card type touches no other file**.
   - A section holds 0–2 cards, stacked (e.g. chat then quiz). Layout can be picked or left on "Auto".
   - **Timing from your voice (M4)**: each card element (a code line, a bubble, a bullet, a badge)
     has a cue, a word in that section's script you pick by clicking it. The element starts its entrance
     0.1 s before you say that word. With no cue picked, elements follow your script lines in order,
     or are spread evenly; pops are never closer than 0.25 s. A cue remembers its word, so if a script
     edit removes it, the editor flags it to pick again.
   - **Animation in one place** (`app/motion.py`): entrance styles (pop, slide-up, fade, type-on, wipe)
     and the end-of-section dim. Cards only ask "how far along is this element's entrance", so every
     card works with every style.
   - Cards draw only inside the card area (between header and captions, inside the safe zones).
   - **Variety**: "Auto" layouts pick the ones least used in recent videos. Each render saves a
     fingerprint (format + theme + card types in order) to `projects/_history.json`. If a new video
     matches one of the last 10 renders, the Render page warns and offers **"Mix it up"** (re-picks
     layouts and animation, suggests another theme). A softer "very similar" note shows when most of
     the card order matches. Warnings never block a render.

Project layout (planned):
```
shorts-studio/
  start.command        double-click to launch
  requirements.txt
  channel.json         your channel's niche, audience, tone, length and outro rules (M10)
  .claude/skills/make-videos/SKILL.md   the "make 5 videos" steps Claude Code follows (M10)
  app/  main.py  server.py  projects.py  recorder.py  cleanup.py
        timing.py  music.py  render.py  brand.py  variety.py  web/ (html, css, js)
        cards/ (one file per card type)  motion.py  themes/ (one JSON per theme)
        channel.py  autoproduce.py (M10)
  assets/fonts/        Poppins, Inter, JetBrains Mono, Lucide icons + their licenses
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
- How it turned out: `app/music.py` composes each track from a seed (key, chord progression, tempo
  72–96 BPM, and per track an optional arpeggio and light beat), so "New track" just picks a new seed and
  each project starts with its own. Files in `music/` are looped or trimmed with ffmpeg. The music is set
  to −16 LUFS at 100% volume (the slider spans 24 dB; 0% is off; default 70%). Ducking settings were tuned
  on `say` speech: the music dips ~12 dB while you talk, landing ~20 dB below the voice. The music choice
  is stored in `project.json` under `"music"`. The full mix is saved to `mix/mix.wav` for the render to
  reuse and is remade only when a section, the section order, or the music changes. Sections not recorded
  yet are left out of the preview and listed. Everything in `music/` except its README is git-ignored.
- Status: done.

**M6: Render v1** (in the reference video's look)
- Build: bundle the fonts (Poppins, Inter, JetBrains Mono) and Lucide icons with their licenses;
  one default theme file holding all colors; the layers from Architecture step 6 (glow background,
  top bar with series label, format-dependent header, captions, section transitions); a series label
  and header style (`numbered` / `named`, progress `numbered` / `plain` / `none`) in project settings,
  defaulting from the template; "Preview frame" (a still at any moment, for quick style checks) and
  "Render video" with a progress bar.
- Done when: the MP4 opens in QuickTime, is vertical, the captions match your words, and it looks like
  the reference minus the cards: a Top-5 project shows "#N" + title with a segmented bar, and an
  Explainer shows section names with a plain bar.
- Test: ffprobe confirms 1080x1920, 30 fps, H.264/AAC, and a duration equal to the audio; an end-to-end
  test from a `say` script to an MP4; each header style renders; no layer uses a color that isn't from
  the theme (render with an all-different test palette and check the pixels); header and captions stay
  inside the safe zones.
- How it turned out: `app/render.py` builds a timeline from the recorded sections (cleaned lengths,
  M4 word times) and draws each frame as layers (background → top bar → header → cards → captions),
  each one a function, so M8a only fills in the empty `draw_cards`. Animation timings live in
  `app/motion.py`; all colors come from `app/themes/default.json` ("Ember"). The look settings are stored in
  `project.json` under `"video"` (series label, `header_style`, `progress_style`), defaulting from the
  template, with the series label starting as the project name.
  Headers: Hook, Intro and Outro have none. In numbered style, sections are numbered in order, or a
  name like "#3 Coding" picks its own number (so countdowns work), and the title appears 0.1 s before
  you say its first words (else 0.6 s after the "#N"). Captions break after 3 words, at punctuation,
  at script lines, and at pauses over 0.35 s. Long titles shrink a little to stay on one line, then
  wrap to two lines, then end with "…". Glows are worked out at 1/8 size and enlarged, with a faint
  fixed grain against banding. Frames draw at ~80 per second, so a 60 s video renders in about
  25 s. Encoding: libx264 CRF 18, bt709 colors, AAC 192k stereo, cut to the mix's exact length.
  The color test draws frames with a palette where every color has no green and full blue; any pixel
  outside that would mean a color that isn't from the theme. Safe zone: x 70–950, y 100–1600.
  Pillow (HPND) was added as a dependency; fonts and Lucide (ISC) are in `assets/fonts/` with licenses.
- Status: done.

**M8a: Card library, part 1** (comes right after M6)
- Build: the card engine (`app/cards/` discovery, card area, cue timing from M4 words, `motion.py`
  with all entrance styles), a "Cards" panel per section in the script editor (pick type, form built
  from the card's fields, layout picker with "Auto", click a script word to set a cue, flag broken cues),
  a section preview at any moment, and 4 card types with 2–3 layouts each:
  **Headline** (text with a highlighted word, optional numbered circles or chips),
  **Code editor** (file name, lines, badge; editor window / terminal / before-after),
  **Chat** (me/them messages; bubbles / phone frame / thread),
  **Bullet list** (heading, bullets, optional icons above; dots / checklist / numbered / mini-cards).
- Done when: you rebuild the reference's Hook, #1, and #2 (chat part) with your own script and voice,
  and each element pops in as you say its word.
- Test: a **contract test** draws every card type's sample in every layout and entrance style without
  errors and checks it stays inside the card area (new cards get this test for free); with `say` audio,
  cue times land within 0.15 s of their words; fallback timing never puts pops closer than 0.25 s;
  a broken cue is detected; sections without cards render exactly as in M6.
- How it turned out: the engine is `app/cards/__init__.py` (finding card files, tidying saved cards,
  cues, element timing, fitting a card into its area); the four types are `headline.py`, `code.py`,
  `chat.py`, `bullets.py`. Shared font/text/icon helpers moved from `render.py` to `app/drawing.py`.
  Cards only say where each element sits; `render.draw_cards` animates them with `motion.entrance_look`
  (pop, slide-up, fade, type-on, wipe; background boxes fade instead of typing or wiping in), on a layer
  the size of the card area, so nothing can spill out. The card area depends on the header: under a
  one-line "#N" title it starts at y 700, lower for a two-line title, higher under a section name,
  and at y 290 (cards centered) in Hook/Intro/Outro. Too-tall cards are redrawn smaller, then shrunk.
  Cues are saved as the word's position plus the word; when the script changes, a cue follows the same
  word nearest its old spot, and is flagged ("⚠ pick again") only if the word is gone. Un-cued elements
  start at new script lines after the title, or are spread evenly up to the last word, with ≥0.25 s gaps.
  The editor's 🃏 Cards panel shows the section preview at any moment; before a section is recorded it
  uses estimated timing (at your teleprompter speed). "Auto" layout picks the first layout that suits
  the content (Code picks Before/after when "Before" is filled); the least-used choice comes in M8b.
  One card per section for now (`MAX_CARDS`); M8b raises it to two. Syntax colors are theme colors or
  blends of two theme colors, so no new theme keys were needed.
- Status: done.

**M8b: Card library, part 2**
- Build: 5 more card types with 2–3 layouts each:
  **Quiz** (question, options, correct answer; list / 2×2 grid / true-false),
  **Before/after edit** (before text, after text, stamp; inline strike / side by side / swipe),
  **Icon grid** (Lucide icon + label items; 2×2 grid / row / list),
  **Big stat** (number, label, optional comparison; count-up / bar / ring),
  **Call to action** (icon, headline, subline; centered / banner);
  two stacked cards per section; "Auto" layouts that favor ones least used recently; the render
  fingerprint history, the repeat warning, the "very similar" note, and "Mix it up".
- Done when: you remake the whole reference structure with your own script; two renders of the same
  project on "Auto" look clearly different; a render matching a recent one shows the warning.
- Test: the contract test covers the new cards; stacked cards don't overlap; the warning fires on an
  exact match within the last 10 renders and not otherwise; "Mix it up" changes the fingerprint
  or the layouts.
- How it turned out: the five types are `quiz.py`, `edit.py`, `icongrid.py`, `stat.py`, `cta.py`.
  Some parts change while they appear (a number counting up, a bar or ring filling, the strike-through
  being drawn, the swipe): a card gives a "draw me this far along" function instead of a finished
  picture (`cards.animated`), and `motion.fill` sets the pace (1 s), so cards still never time themselves.
  Quiz: "Auto" uses the 2×2 grid only for 3–4 answers and the big buttons only for 2. Big stat: the
  ring needs a percentage, and the bar needs a percentage or a number to compare with.
  Two cards stack in a section; if both don't fit at full size, they share the room in proportion to their size.
  The variety logic is `app/variety.py`. History (`projects/_history.json`, last 60 entries): each render
  adds its format (the template), theme, card types in order, and the layouts and entrances used.
  "Auto" picks the layout used least in the last 12 history entries (ties: used longest ago, then the
  card's own order). Each pick counts straight away, so two cards of one type in one video differ.
  Entrances work the same, from a short list of styles each card declares (`ENTRANCES`), and stay the
  same per card type within one video. Picks are worked out fresh each time and never saved, and the
  editor, previews and render all use the same ones. So after a render, the editor's "Auto (…)" label
  may change: that is the next video's pick.
  The warning compares with the last 10 renders of *other* projects (re-rendering the same project
  makes the same video, so it isn't counted). It says whether the layouts also match.
  "Very similar": ≥60% of the cards in the same order, in a video with ≥3 cards.
  "Mix it up" logs the current Auto picks as used, so "least used" moves elsewhere. If that alone
  changes nothing (a tie), it turns the tie-breaker, saved as `"variety": {"turn": n}` in project.json.
  It only touches cards on Auto, and it names another theme when there is one (only "Ember" until M7).
- Status: done.

**M7: Polish** (after M8b)
- Build: 3–4 ready-made themes plus a **"My brand" palette** editor (pick each theme color, preview it,
  save it as your own theme in `projects/_themes/`); themes can also vary the glow positions and motion,
  so a single brand palette doesn't make every video look alike; **Brand settings** for caption size
  and position, set once for the whole channel rather than per video; "Show in Finder"; and a length
  warning (TikTok/Shorts under 3 min).
- Done when: you render the same project in two themes and in your own palette, and a test upload to
  TikTok/YouTube (as a draft or private) looks right on your phone.
- Test: a saved custom palette reloads exactly and is used for every colored element; brand settings
  apply to all projects.
- How it turned out: four ready-made themes in `app/themes/`: Ember (the reference), Ocean (navy/cyan),
  Grove (green/lime), Neon (violet/pink). The Render page's Look panel has a theme picker and
  "🎨 New palette": a color picker for each of the 11 theme colors with a live preview of your own video
  at the chosen moment; "Save theme" writes `projects/_themes/my-<name>.json` (your themes always start
  with "my-", so they can't clash with the ready-made ones) and uses it for the project. Your themes can be
  edited or deleted; projects using a deleted theme go back to Ember. The theme is stored per project in
  `"video": {"theme": ...}`.
  Variation: a theme file can say `"vary": {"glows": true, "motion": true}` (all four ready-made ones do,
  and the palette editor has a checkbox for each). Then each project gets its own pick of where the three
  glows sit (the theme's own spots or one of 5 arrangements, with its glow colors shuffled around them) and
  how they drift (calm / drift / lively). The pick comes from the project's id, so it stays the same
  between renders; "Mix it up" moves it (saved as `"variety": {"background": n}`) and now suggests the
  theme used least in your recent renders.
  Brand settings (`app/brand.py`, saved in `projects/_app_state.json` under `"brand"`): caption size
  60-100 px (default 78) and caption height (baseline y 1300-1540, default 1500), on the Render page's
  "Brand" panel, for every project. Cards stop 32 px above the captions, so raising them gives the cards
  less room; the defaults leave the M6/M8 layout exactly as it was. Captions stay in the safe zone at
  every setting. "Show in Finder" opens Finder with the MP4 selected. The length check warns past 3:00
  (YouTube's limit for Shorts) and gives a softer note past 2:45. No new dependencies.
- Status: done.

**M10: Auto-produce** (after M7; design approved 2026-12-03)
Goal: all Sean does is read a script. When he tells Claude Code "make 5 videos", Claude picks the
topics, writes the scripts, fills in every card, and saves 5 ready-to-record projects. The app gains
no AI and calls no outside service: the web searching happens in the Claude Code session. The app
gets a channel settings file, a checker that refuses broken or risky projects, and a teleprompter tip.
- Build:
  - **`channel.json`** (repo root, committed, edit by hand; loaded by `app/channel.py`, with defaults
    if the file is missing or broken). It holds the niche, "Using AI well": practical tips,
    tutorials and best uses for AI tools like Claude and ChatGPT (prompting, studying, coding,
    writing, everyday tasks), plus new tools worth knowing. Audience: students and beginners who
    want real results, not hype. Also tone rules (plain words, a concrete example in every video),
    banned wording ("official", "partnered with", "sponsored by", "by Anthropic/OpenAI", …),
    and `channel_name` (empty until Sean adds it).
    Length: an estimated `target_seconds` of 68–78 s. Estimates come before recording and his real
    pace varies, so this leaves room. The final video must be over 60 s
    (`min_render_seconds: 61`), because TikTok Creator Rewards only pays for videos over 1 minute.
    The hook comes in the first 2 seconds, and no filler is added to reach the length.
    Outros rotate between styles with weights: a comment question tied to the topic (preferred,
    about half), a follow line ("Follow for more ways to use AI well"), and a save prompt
    ("Save this so you have it later").
  - **The "make 5 videos" steps** live in a project skill, `.claude/skills/make-videos/SKILL.md`
    (a skill is an instruction file Claude Code finds by itself in future sessions). CLAUDE.md
    gets one line that points to it. The steps:
    1. **Context**: `.venv/bin/python -m app.autoproduce context` prints the channel settings, past
       topics, recent formats, themes, card types and outro styles, and Sean's measured speaking speed.
    2. **Topics**: search the web for current, useful topics in the niche. Pick ones not in the
       topic history, and mix the angles (a tutorial, a list, a myth-buster, a new tool worth
       knowing). No approval stop: Sean deletes any project he doesn't like.
    3. **Fact-check**: every claim about a tool (feature, price, limit, availability) needs a
       primary source opened in that session (the official docs, pricing page or announcement),
       plus a second source for prices and dates. Claims that can't be checked are cut or reworded.
       Prefer wording that stays true ("there's a free plan") over details that go stale.
    4. **Write**: one plan file per video (JSON) with the format, sections, lines, cards, theme,
       series label, the "make it yours" tip, the outro style, and the facts with their sources.
       Scripts are spoken and natural, with one line per card part, so cards time themselves.
    5. **Build**: `autoproduce build plan.json` checks the plan, creates the project, and adds it
       to the topic history. If any check fails, nothing is created.
    6. **Look**: `autoproduce preview <project>` saves one still per section (estimated timing),
       for Claude to look at and fix anything cramped.
    7. **Report**: a short table for Sean with each title, its format, its estimated length,
       and its sources.
  - **`app/autoproduce.py`**: the `context`, `build` and `preview` commands. `build` refuses a plan when:
    - a card type, field, layout or entrance is unknown (cards go through `cards.clean_card`,
      and the build fails if that would drop or change anything)
    - a card doesn't fit its area (`cards.prepare`, same area as the render)
    - any cue is set: cues stay empty so timing is automatic. Un-cued parts already appear as each
      new script line starts (`cards.element_times`), so Sean never picks words.
    - a section has more card parts than script lines after its title (the parts would be spread
      evenly instead of following lines)
    - the estimated length is outside 68–78 s. The speaking speed comes from Sean's own cleaned
      takes (`words/*.json`, not counting removed pauses), or from the teleprompter speed if
      there are none.
    - a tool claim has no source with a URL and a date checked, or a sentence names a price,
      "$" amount or year without a matching fact
    - it uses banned wording, a brand-like icon name (a short blocklist), or a chat card named
      after a real product. Chat cards say "AI" or "You", never "ChatGPT" or "Claude", so they can't
      pass for a real screenshot. Naming and reviewing tools in the script is fine; copying their
      branding isn't. No company logos. The series label is the channel's own (e.g. "AI TIPS"),
      never just a company name.
    - the topic is too close to one in the history (word-overlap check; Claude still judges)
    - the batch repeats itself: two videos with the same format and card-type order, or one
      matching a recent render (reuses `variety.fingerprint` / `compare`)
  - **Variety** (rules in the skill): each batch uses at least 3 formats and at least 6 card types,
    never repeats the same card-type order, and spreads the themes. Formats aren't limited to
    the 4 templates: a plan can name its own sections (Myth/Fact, Mistake/Fix, Old way/New way),
    and its template says which header style to use. Layouts and entrances stay on "Auto", so the
    least-used picks spread them as the videos are rendered one by one. A layout is set only when
    the content needs it.
  - **Topic history**: `projects/_topics.json` (git-ignored, beside `_history.json`). It holds one
    entry per auto-made video: topic, keywords, format, theme, card types, outro style, date and project id.
  - **project.json** gets an `"auto"` block: the topic, the facts with sources and dates checked,
    the outro style, and the tip `{"section": id, "line": n, "text": "…"}`. `save_project`
    keeps keys it doesn't edit, so it survives editing.
  - **"Make it yours" tip**: on its section, the teleprompter shows a small box above the script
    ("✎ Make it yours: swap in a subject you're studying") and outlines that line. "×" hides it for
    that project, and it's never read aloud or captioned. The Script editor shows the same tip
    and a **Sources** list with dates checked, with a note if any are over 30 days old.
  - **Length warning**: `render.length_check` warns under `min_render_seconds` ("Under 1:00, so it
    won't qualify for Creator Rewards"). It never blocks a render.
- Done when: Sean says "make 5 videos" in a new session. Five projects appear, in at least 3 formats
  and with varied cards, each 68–78 s by estimate. He records one straight through without touching
  the editor. The cards pop in on their lines, the tip shows and can be dismissed, the render is over
  1:00, and every tool claim in it has a source listed.
- Test (`tests/test_autoproduce.py`, `tests/test_channel.py`):
  - A good sample plan builds a project that loads, draws a preview frame, and has no cues.
  - Each refusal fires on a plan made to trip it: an unknown field, a cue set, a too-short script,
    "$20" with no fact, "official", a chat card named "ChatGPT", a topic from the history, and two
    videos in one batch with the same fingerprint.
  - The speaking speed measured from sample `words/*.json` is right, with the teleprompter
    speed as fallback.
  - The `"auto"` block survives `save_project`, and the topic history grows and keeps its size limit.
  - `channel.json` loads, and a missing or broken file falls back to defaults.
  - The length warning fires for a 60.5 s render and not for a 61.5 s one.
- No new dependencies.
- How it turned out: `app/autoproduce.py` (`context`, `build`, `preview`) and `app/channel.py`; the skill
  is `.claude/skills/make-videos/SKILL.md` with `example-plan.json` beside it (the tests build that
  example, so the file Claude copies from always passes). `build` takes several plans at once, checks
  them against each other too, and lists every problem of every plan before creating anything.
  Length estimate: words × 60 / Sean's wpm + 0.6 s per section (cleaned takes run 0.4-0.95 s past their
  words). Sean's wpm is measured from all `words/*.json` (first word to last, ~163 wpm so far); under 30
  recorded words it uses the teleprompter speed. "Doesn't fit" means a card needs the last-resort shrink
  (`cards.fits`), checked for every layout Auto might pick and with the same stacking as the render
  (`Scene.card_rooms`). A price or year must appear, written the same way, in a fact's claim, and that
  fact needs two sources. Series labels may not contain a product name at all (stricter than "not just a
  company name"). Topics are "too close" at ≥50% shared words (rough stemming, common words like "AI" and
  "tips" ignored). Same format + card order is compared with the batch and the last 10 auto-made videos.
  Card timing fix: in a real cleaned take the first word comes ~0.15 s in, just before a Hook card may
  appear, so the first line was skipped and parts landed one line late. Now, in sections without a "#N"
  title, a line that starts just before the card may appear counts as starting when it may
  (`early_lines_at_base` in `cards.element_times`). In "#N" sections the line where the title is said still
  doesn't count. The M7 length test was updated (with Sean's OK) for the new under-61 s warning.
  `autoproduce preview` saves stills to `projects/<id>/previews/` plus `all.png` side by side.
- Status: built and committed as a checkpoint (2026-12-03); Sean's hands-on "Done when" check is still pending.
- Review fixes after the first real render (2026-12-03):
  - **Bigger, readable cards**: cards are drawn up to 1.8x their written size, centered between header and
    captions; card text is never under 44 px (`drawing.MIN_TEXT`). Layouts that can't fit readable text
    (a phone-frame chat with long messages, icon tiles with long labels, side-by-side edits with long text)
    aren't offered by Auto.
  - **Contrast**: text on accent or success fills uses whichever of the theme's text or outline color reads
    better (`Kit.on`), so a light accent bubble gets dark text.
  - **The 3-second rule** (`render.beat_problems`): something besides captions changes at least every 3 s
    (a section, header, card part, or a *motion beat*: the cards slowly push in or shift when nothing new has
    come for ~3 s), the hook changes again within 2.5 s, and motion alone never carries more than 6 s.
    autoproduce refuses plans that break it; the Render page shows a note. Headlines build up a few words at
    a time, and card parts whose text is said word for word appear as it's said. Aim: ~15-20 card parts per
    video, 2 stacked cards in long sections.
- Hook fix after the first video's numbers (2026-12-04: TikTok 1.4% watched to the end, average 9.3 s of
  74 s, most viewers gone at 0:01 on a mostly empty dark first frame):
  - **Frame 0 is fully drawn** (`render.compose_opening`): in the video's first section, the whole headline
    and every other card part are on screen from the first frame, with no build-in, and nothing moves for
    2 s (`HOOK_HOLD`). Only parts said word for word after 2 s (usually chips) pop in later. The hook must
    then change by 3 s (`HOOK_CHANGE_BY`, was 2.5 s while the headline built up).
  - **The hook shows the problem** (`render.opening_problems`): the first frame needs a headline card and
    at least one other card (the bad prompt and its bad answer, the error, a surprising number).
    autoproduce refuses plans without it; the Render page shows a note.
  - **No silence before the first word**: cleanup keeps 0.02 s before a take's first word (was 0.15 s),
    under one video frame. `CLEANUP_VERSION` 2 re-cleans older takes.

**M9 (after v1): Images and screen clips**
- Build: attach an image or a short screen-recording clip to any section, shown in the card area
  as another kind of card (behind or above the captions, your choice per section), with Ken-Burns
  zoom for images and trim/loop for clips. Files are copied into the project folder.
- Done when: a video with a screenshot on one section and a screen clip on another renders,
  and the captions stay readable on top.
- Test: the image/clip covers the right time range; clip frames are decoded in sync; sections without them render exactly as before.

## Verification (overall)
- `pytest` runs all automated checks (I run these at each milestone).
- The end-to-end test turns a `say`-generated script into a finished MP4 checked by ffprobe.
- At each milestone, you do the "done when" check in the real app before we move on.
