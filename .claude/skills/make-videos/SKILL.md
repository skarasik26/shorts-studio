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

### The hook: frame 0 does the work (the build refuses plans that break it)
Most viewers decide in the first second, before Sean has finished a sentence. The first video lost most
of them at 0:01 because frame 0 was an empty dark screen with the headline still building in. So:
- **Every hook opens on a visual of the problem or a surprising claim, never text alone.** The first
  section has 2 cards: a `headline` card (the hook phrase) **and** a second card that shows the problem:
  a `chat` with the bad prompt and its bad answer, `code` with the error, an `edit` with the weak
  version, `bullets` listing the bad habit, or a `stat` with the surprising (fact-checked) number.
- **Frame 0 is fully drawn**: the app shows the whole headline, large, plus every part of the second card
  from the very first frame, with no build-in. Nothing moves for the first 2 s (captions aside).
- Only parts that Sean **says word for word after 2 s** (usually the headline's chips) pop in later. Use
  them: something new must come by **3 s**, so make a chip that the second hook line says.
- Write the problem card so it reads on its own in one glance, with the sound off: the bad prompt in
  the user's words, a vague or wrong answer back ("Maybe a typo? Try restarting?").
- Sean's first word starts at 0.0 s (the app trims the silence before it), so the first line is heard
  over the finished frame: make the first line the hook phrase itself.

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
- **Naming and reviewing tools** in the script is fine; copying their branding isn't.

### Keep it moving (the 3-second rule; the build refuses plans that break it)
Viewers scroll away from a still picture. Captions don't count: something else on screen must change
**at least every 3 s**. The hook holds its full opening frame for 2 s, then must change **by 3 s**. What counts as a change:
a new section, its header popping in, a card part coming in, and a **motion beat** (the app pushes the
cards in or shifts them slowly whenever nothing new has come for ~3 s). Motion beats fill the small
gaps for you, but **a new card part must still come at least every 6 s** (or a new section/header).
Aim for **~15-20 card parts per video** plus motion: not one per line, not one per section.

How a card part gets its moment:
- **Said out loud**: a headline phrase, a chip, a bullet, a chat message, an icon label, a quiz question
  or answer, or a CTA line whose text Sean **says word for word** (at least its first 3 words, in a row)
  appears the moment he says it. Use this: write card text that the script actually says.
- **Otherwise, by line**: a part whose text isn't said appears as the next script line starts.
  (Not in the hook: there, every part not said after 2 s is already on screen at frame 0.) A
  section needs at least as many lines as it has parts that aren't said. In a `#N` section, the line
  where Sean says the title ("Number two: flashcards.") doesn't count: parts start on the lines after it.
- Never set cues.

Writing for it:
- **Hook**: a headline whose words are the first line, said word for word (it's on screen whole from
  frame 0; see "The hook" above), plus the problem card. Add 1-2 chips (`marks_style: "chips"`) that
  later hook lines say ("A guess, not a fix"), so the hook changes after its 2-second hold.
- **Lines**: one idea each, about 6-12 words (2.5-5 s). A line over ~12 words needs a part said inside it.
- **Long sections** (over ~12 s, or 4+ lines): give them **2 stacked cards** (e.g. bullets + an icon row,
  a quiz + a chat reply) or a card with more parts. Two stacked cards each take turns as their text is said.
- When `build` reports "Nothing new appears for X s" or "No new card part for X s", add a part that is
  said in that stretch, or split the line; don't just add filler lines.

### Readable on a phone
- Cards are drawn big (card text is never under 44 px on the 1080-wide video). So card text must be
  short: bullets and chips ~2-5 words, chat messages under ~60 characters, headlines under ~6 words.
- **Code lines: at most ~26 characters** each (longer ones get cut off with "…"), 4-5 lines per window.
- A phone-frame chat only gets picked for up to 3 short messages; longer chats show as bubbles.

### Card rules
- Every section gets 1 card; long sections get 2 stacked (see "Keep it moving"). The build checks that
  both fit. Use the field names from the context.
- Leave `layout` and `entrance` out ("Auto" spreads them over renders). Set a layout only when the
  content needs it.
- Chat cards: `name` is `"AI"` (or empty); never ChatGPT, Claude or another product.
  They must not pass for a real screenshot.
- Icons are Lucide names; no brand icons (`blocked_icons` in the context), no company logos.
- Keep card text short: cards must fit on a phone screen (see "Readable on a phone").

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
Open `all.png` and look. The hook's still is frame 0: it must show the whole headline and the problem
card, big and readable. Fix anything cramped, cut off (a "…" in a card) or hard to read (edit the plan, delete that
project's folder in `projects/`, and build it again).

## 7. Report

A short table for Sean: title, format, estimated length, theme, and its sources (links). Then one
line: open the app, pick a project, and press 🎙 Record; nothing else needs setting up.
Don't commit anything: projects are Sean's data and are git-ignored.
