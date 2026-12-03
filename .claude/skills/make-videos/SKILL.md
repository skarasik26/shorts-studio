---
name: make-videos
description: Make ready-to-record Shorts Studio projects ("make 5 videos", "make me a video about X"). Picks topics in the channel's niche, fact-checks every tool claim on the web, writes the scripts and cards as plan files, builds them with app/autoproduce.py, checks preview stills, and reports a table to Sean.
---

# Make videos (M10: auto-produce)

Sean only reads the script. You pick the topics, write the scripts, fill in every card, and leave
ready-to-record projects. The app has no AI: you do the research and writing here, and
`app/autoproduce.py` checks and builds what you write. Sean is new to Python: report in plain English.

Default batch: 5 videos, unless Sean asks for another number or a specific topic.
No approval stop: Sean deletes any project he doesn't like.

## 1. Context

```
.venv/bin/python -m app.autoproduce context
```
Read all of it: the channel (niche, audience, tone rules, banned wording, product names, target length,
outro styles), past topics, recent renders, templates, themes (with recent use), every card type
(fields, layouts, sample content, sample parts), Sean's speaking speed, and the suggested next outro.

## 2. Topics

Search the web for current, useful topics in the niche (new features, common beginner problems,
tools worth knowing). Pick topics that are **not** in `past_topics`, and mix the angles across the
batch: a tutorial, a list, a myth-buster, a new tool worth knowing, a before/after.

## 3. Fact-check (no exceptions)

- Every claim about a tool (a feature, price, limit, availability, release date) needs a
  **primary source you opened in this session**: the official docs, pricing page or announcement.
- Prices and dates need a **second source** too.
- A claim you can't check is cut or reworded. Prefer wording that stays true ("there's a free plan")
  over details that go stale ("$20 a month", "launched last week").
- Never write that a video or channel is official, endorsed, partnered or sponsored.
- Record each claim as a fact in the plan: `{"claim", "sources": [{"url", "title", "checked": "YYYY-MM-DD"}]}`.
  Any price ("$20", "20 dollars") or year ("2026") in a script line or card must appear, written the
  same way, in a fact's claim, or the build refuses it.

## 4. Write one plan per video

Start from `.claude/skills/make-videos/example-plan.json` (it passes every check). Write the plans to
the scratchpad folder, not the repo. Keys:

- `title` (project name), `topic` (one sentence), `keywords` (3-6 words, for the repeat check)
- `format`: a short name for the structure, e.g. `top5`, `explainer`, `story`, `myth-fact`,
  `mistake-fix`, `old-new`, `tool-spotlight`. Formats aren't limited to the 4 templates: name your own
  sections (Myth / Fact, Mistake / Fix, Old way / New way).
- `template`: `top5`, `explainer`, `story` or `blank`. It sets the header style: `top5` gives
  "#N" + title with a segmented bar; the others give section names with a plain bar. Override with
  `header_style` (`numbered` / `named`) and `progress_style` (`numbered` / `plain` / `none`) if needed.
- `series_label`: one of the channel's `series_labels` (never a product or company name).
- `theme`: spread them; favor ones with few `recent_uses`.
- `outro_style`: rotate by the weights; `suggested_next_outro` tells you which is due.
  `question` = a comment question tied to the topic; `follow` = "Follow for more ways to use AI well.";
  `save` = "Save this so you have it later."
- `tip`: `{"section": index from 0, "line": index from 0, "text": "Swap in a subject you're studying"}`:
  a "make it yours" nudge shown above that line in the teleprompter (never read aloud).
- `sections`: `[{"name", "lines": [...], "cards": [...]}]`. Name the first section `Hook` and the
  last `Outro` (they get no header; their card leads).
- `facts`: as in step 3 (an empty list only if the video makes no claim about a tool).

### Script rules
- Spoken and natural, plain words, one idea per line. Hook in the first 2 seconds. A concrete example
  the viewer can try today in every video. No hype words, no filler to reach the length.
- **No made-up first-person stories**: never write an experience as if it happened to Sean
  ("I called my function...", "I asked it...", "from my notes"). Use hypotheticals ("Say you...",
  "Here's an example") instead. Sean can swap in a real one himself via the `tip`.
- **Title phrase in the first line**: if the title has a strong phrase ("Stop typing 'my code doesn't
  work'", "bad prompt", "AI myths"), the Hook's first line says it.
- **Length**: the estimate must land in the channel's `target_seconds` (68-78 s). It is
  words × 60 / wpm + 0.6 s per section, with Sean's measured wpm from the context. Roughly 165-200
  words. The rendered video must be over 61 s, so aim for the middle, not the bottom.
- **One line per card part**: each card part appears as a new script line starts, so a section needs
  at least as many lines as its cards have parts. In a `#N` section, the line where Sean says the title
  ("Number two: flashcards.") doesn't count: parts start on the lines after it. Never set cues.
- Naming and reviewing tools in the script is fine; copying their branding isn't.

### Card rules
- Every section gets 1 card (2 stacked only when both are small). Use the field names from the context.
- Leave `layout` and `entrance` out ("Auto" spreads them over renders). Set a layout only when the
  content needs it.
- Chat cards: `name` is `"AI"` (or empty); never ChatGPT, Claude or another product.
  They must not pass for a real screenshot.
- Icons are Lucide names; no brand icons (`blocked_icons` in the context), no company logos.
- Keep card text short: cards must fit on a phone screen.

### Batch variety
- At least **3 formats** and at least **6 card types** across the batch.
- Never the same card-type order twice; spread the themes.

## 5. Build

```
.venv/bin/python -m app.autoproduce build plan1.json plan2.json ...
```
It checks every plan and creates nothing if any check fails. Fix what it lists and run it again.
Each project is added to the topic history (`projects/_topics.json`).

## 6. Look

```
.venv/bin/python -m app.autoproduce preview <project-id>
```
It saves one still per section (estimated timing, every card part in) and `all.png` side by side.
Open `all.png` and look: fix anything cramped, cut off or hard to read (edit the plan, delete that
project's folder in `projects/`, and build it again).

## 7. Report

A short table for Sean: title, format, estimated length, theme, and its sources (links). Then one
line: open the app, pick a project, and press 🎙 Record; nothing else needs setting up.
Don't commit anything: projects are Sean's data and are git-ignored.
