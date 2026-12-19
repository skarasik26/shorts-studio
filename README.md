# Shorts Studio

A local Mac app that turns a script and your own voice into finished vertical short videos (1080×1920) for TikTok and YouTube Shorts. It handles everything from the teleprompter to the final MP4: audio cleanup, word-by-word captions, animated illustration cards, and background music.

Everything runs on your machine. There are no paid APIs and no accounts, nothing gets uploaded, and each video costs $0 to make.

It produces every video on [@prompology](https://www.youtube.com/@prompology) ([TikTok](https://www.tiktok.com/@prompology)), a channel with practical tips for using AI tools well.

<!-- TODO: add a GIF or screenshot of a finished video here, e.g. ![Demo](docs/demo.gif) -->

## What it does

1. **Write**: a script editor with sections you can reorder, started from templates (Top-5 list, Explainer, Story, Blank).
2. **Record**: a teleprompter that scrolls at your speaking pace while it records each section from the mic.
3. **Clean**: removes rumble, hiss, and harsh "s" sounds, shortens long pauses, and evens out loudness at −14 LUFS for each section.
4. **Time**: faster-whisper transcribes each take with a timestamp for every word, then matches those words to the script, so captions show your exact script words timed to your voice.
5. **Score**: generates a royalty-free procedural music track and lowers its volume automatically ("ducks" it) whenever you speak.
6. **Render**: draws every frame in Python (background glows, top bar, section headers, animated cards, captions) and pipes the frames into FFmpeg to produce an H.264 MP4.

```mermaid
flowchart LR
    A[Script editor] --> B[Teleprompter<br/>mic → WAV]
    B --> C[Audio cleanup<br/>FFmpeg filters + numpy]
    C --> D[Word timing<br/>faster-whisper]
    D --> F[Render<br/>Pillow frames → FFmpeg]
    E[Procedural music<br/>+ sidechain ducking] --> F
    F --> G[1080×1920 MP4]
```

## Features

- **9 animated card types**: headline, bullets, chat, code, quiz, stat, icon grid, edit, and call-to-action. Each card type lives in one file in `app/cards/` and is picked up automatically, so adding a new one doesn't touch any other file.
- **Voice-cued animation**: a card element pops in the moment you say its words.
- **Themes and variety**: 4 color themes, several layouts per card, and 5 entrance styles. The "Auto" layout picks whatever was used least in recent videos, so videos don't all look the same.
- **Auto-produce**: a Claude Code skill (`.claude/skills/make-videos/`) researches topics, fact-checks claims against sources, and writes video plans. `app/autoproduce.py` checks each plan against strict rules (pacing, fact sources, length, repeated topics) before turning it into a ready-to-record project. The app itself calls no AI.
- **Fully local**: the speech model downloads once and runs on the CPU.

## Tech stack

| Area | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, uvicorn |
| App window | pywebview (a native Mac window around the web UI), HTML/CSS/JavaScript |
| Speech-to-text | faster-whisper (`small.en`, word-level timestamps) |
| Audio | sounddevice, soundfile, numpy, FFmpeg audio filters |
| Rendering | Pillow (frame drawing) → FFmpeg (H.264 + AAC encoding) |
| Testing | pytest (13 test files) |

## Architecture

```
┌──────────────── App window (pywebview) ─────────────────┐
│  HTML/JS pages: Script editor │ Teleprompter │ Render   │
└───────────────┬─────────────────────────────────────────┘
                │ local HTTP (127.0.0.1 only)
┌───────────────▼──────────────── Python backend (FastAPI)┐
│ projects.py   save/load projects (JSON + WAV files)     │
│ recorder.py   mic → WAV                                  │
│ cleanup.py    FFmpeg filters + numpy silence trimming    │
│ timing.py     faster-whisper words → matched to script   │
│ music.py      procedural track + ducking                 │
│ render.py     Pillow frames → FFmpeg → MP4               │
└──────────────────────────────────────────────────────────┘
```

### Design decisions

- **Pillow + an FFmpeg pipe instead of MoviePy or Remotion:** full control over every frame's animation, with no extra layer slowing things down and no second language stack. Homebrew's FFmpeg has no text drawing (libass/drawtext), so all text is drawn in Python.
- **faster-whisper instead of WhisperX:** precise enough word timing without pulling in PyTorch (~2 GB). Each section is matched separately, so a timing mistake can't spill into other sections.
- **Silence trimming in numpy instead of FFmpeg's `silenceremove`:** `silenceremove` kept the wrong amount of silence, so the app measures a "voice vs. noise" level for each take and trims it in Python.

See [PLAN.md](PLAN.md) for the full design, the research comparing the alternatives, and the milestone history.

## Getting started

Requirements: an Apple Silicon Mac, [Homebrew](https://brew.sh), Python 3.12, and FFmpeg.

```bash
brew install python@3.12 ffmpeg
git clone https://github.com/skarasik26/shorts-studio.git
cd shorts-studio
./start.command
```

The first launch creates a private Python environment (`.venv`) and installs the packages. You can also double-click `start.command` in Finder. To use it in a browser tab instead of its own window, run `.venv/bin/python -m app.main --browser`.

Your projects, recordings, and renders are saved in `projects/`, which is git-ignored.

## Running tests

```bash
.venv/bin/pytest
```

## Project structure

```
app/
  cards/        one file per card type (bullets, chat, code, quiz, ...)
  themes/       color themes (JSON)
  web/          the UI: HTML, CSS, JavaScript
  render.py     frame drawing and encoding
  timing.py     word timing from faster-whisper
  cleanup.py    audio cleanup
  music.py      procedural music and ducking
  autoproduce.py  checks and builds auto-produced video plans
assets/fonts/   Poppins, Inter, JetBrains Mono, Lucide icons (licenses included)
tests/          pytest suite
```

## How it was built

Built with Claude Code as a pair programmer, milestone by milestone. The project rules are in [CLAUDE.md](CLAUDE.md) and the architecture and design reasoning are in [PLAN.md](PLAN.md).

## Credits

Fonts: [Poppins](https://fonts.google.com/specimen/Poppins), [Inter](https://rsms.me/inter/), and [JetBrains Mono](https://www.jetbrains.com/lp/mono/) (SIL Open Font License). Icons: [Lucide](https://lucide.dev) (ISC). License files are in `assets/fonts/`.
