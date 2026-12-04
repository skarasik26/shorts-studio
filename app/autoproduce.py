"""Auto-produce (M10): turning plans that Claude Code writes into ready-to-record projects.

The app itself has no AI and calls no outside service. In a Claude Code chat, you say "make 5 videos";
Claude follows `.claude/skills/make-videos/SKILL.md`: it searches the web for topics, checks the
facts, and writes one **plan** per video (a JSON file). This file checks those plans and builds them.

Three commands (run from the repo folder):

    .venv/bin/python -m app.autoproduce context                 what Claude needs to know before writing
    .venv/bin/python -m app.autoproduce build plan1.json ...    check the plans, then create the projects
    .venv/bin/python -m app.autoproduce preview <project>       one still per section, to look for cramped cards

`build` checks every plan first and creates nothing if any check fails, so a broken or risky plan
never becomes a project. It refuses a plan when:
- a card's type, field, layout or entrance is unknown, or saving it would drop or change anything
- a card doesn't fit its area (with every layout "Auto" might pick)
- a cue is set (cues stay empty: parts appear as their text is said, or as each new script line starts)
- a section has more card parts that aren't said word for word than script lines after its title
- its first frame isn't fully drawn (render.opening_problems): the hook needs a headline and a second
  card showing the problem, both on screen from frame 0
- it breaks the 3-second rule (render.beat_problems): nothing new for over 3 s, the hook not changing
  by 3 s (after its 2-second opening hold), or over 6 s with only the cards' motion beats moving
- the estimated length is outside the channel's target (68-78 s)
- a fact has no source with a URL and a date checked, or a sentence names a price or year with no
  matching fact (a price or year needs two sources)
- it uses banned wording, a brand icon, a chat card named after a real product, or a series label
  that names a product
- its topic is too close to an earlier one, or it repeats the format and card order of another video
  in the batch, a recent auto-made video, or a recent render

A plan (all keys shown; "header_style", "progress_style", "keywords", "layout" and "entrance" are optional):
    {"title": "3 study tricks with AI", "topic": "...", "keywords": ["flashcards", "studying"],
     "format": "top5", "template": "top5", "header_style": "numbered", "progress_style": "numbered",
     "series_label": "AI TIPS", "theme": "ocean", "outro_style": "question",
     "tip": {"section": 1, "line": 1, "text": "Swap in a subject you're studying"},
     "sections": [{"name": "Hook", "lines": ["...", "..."],
                   "cards": [{"type": "headline", "content": {...}}]}, ...],
     "facts": [{"claim": "...", "sources": [{"url": "https://...", "title": "...", "checked": "2026-12-03"}]}]}

Saved per auto-made project: an "auto" block in project.json (topic, format, facts and sources, outro
style, the "make it yours" tip), and one entry in projects/_topics.json (the topic history).
"""

import argparse
import itertools
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from app import cards, channel, cleanup, motion, projects, render, variety
from app.drawing import is_icon

TOPICS_FILE = "_topics.json"
KEEP_TOPICS = 100          # topic history entries kept (older ones are dropped)
RECENT_AUTO = 10           # a new video's format + card order may not match any of this many recent auto-made ones
TOPIC_OVERLAP = 0.5        # topics sharing this share of their words (or more) are "too close"
MIN_MEASURED_WORDS = 30    # below this many recorded words, the teleprompter speed is used instead
SECTION_PAD = 0.6          # seconds a cleaned section lasts beyond its words (measured on real takes: 0.4-0.95)
START_PAD = cleanup.START_ROOM  # where the first word lands in a cleaned take (cleanup trims to this)
LINE_PAUSE = 0.3           # a pause between lines (cleanup shortens longer ones to this)
STALE_DAYS = 30            # sources checked longer ago than this get a note in the Script editor

# Lucide icons that are a company's logo. Cards never show logos.
BRAND_ICONS = {"apple", "chrome", "chromium", "codepen", "codesandbox", "dribbble", "facebook", "figma",
               "framer", "github", "gitlab", "instagram", "linkedin", "pocket", "slack", "trello", "twitch",
               "twitter", "youtube"}

PLAN_KEYS = {"title", "topic", "keywords", "format", "template", "header_style", "progress_style",
             "series_label", "theme", "outro_style", "tip", "sections", "facts"}
REQUIRED_KEYS = PLAN_KEYS - {"keywords", "header_style", "progress_style"}
SECTION_KEYS = {"name", "lines", "cards"}
CARD_KEYS = {"type", "content", "layout", "entrance", "cues"}

NUMBER_WORDS = ("one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|"
                "forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand")
PRICE_OR_YEAR = re.compile(
    r"[$€£]\s?\d[\d,]*(?:\.\d+)?"                                             # $20, € 9.99
    r"|\b\d[\d,]*(?:\.\d+)?\s?(?:dollars?|bucks|usd|euros?|pounds?)\b"        # 20 dollars
    rf"|\b(?:{NUMBER_WORDS})(?:[\s-](?:{NUMBER_WORDS}))*\s(?:dollars?|bucks)\b"  # twenty dollars
    r"|\b(?:19|20)\d\d\b",                                                    # 2026
    re.IGNORECASE)

STOP_WORDS = set("""a an and are as at be best better by can do does for from get how i in into is it its
make makes making more most my of on or out than that the this to use used uses using way ways what when
why with without you your ai tip tips trick tricks""".split())


class PlanError(projects.ProjectError):
    """A plan can't be built. `problems` lists every reason, so they can all be fixed in one go."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


# ---------- Small helpers ----------

def squash(text: str) -> str:
    """Lowercase with spaces tidied, for comparing short bits of text."""
    return " ".join(str(text).lower().replace("$ ", "$").replace("€ ", "€").replace("£ ", "£").split())


def contains_phrase(text: str, phrase: str) -> bool:
    """Whether `phrase` appears in `text` as whole words, ignoring case."""
    return re.search(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)", text.lower()) is not None


def strings_in(value) -> list[str]:
    """Every piece of text inside a card's content (lists and items included)."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [s for v in value for s in strings_in(v)]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings_in(v)]
    return []


def topic_words(topic: str, keywords: list[str]) -> set[str]:
    """The topic's meaningful words, roughly stemmed ("flashcards" and "flashcard" match)."""
    found = set()
    for word in re.findall(r"[a-z0-9]+", " ".join([topic, *keywords]).lower()):
        if word in STOP_WORDS:
            continue
        for ending in ("ing", "es", "ed", "s"):
            if len(word) > len(ending) + 3 and word.endswith(ending):
                word = word[: -len(ending)]
                break
        found.add(word)
    return found


def overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def is_iso_date(value) -> bool:
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


# ---------- Speaking speed and length ----------

def measured_wpm() -> dict:
    """Your speaking speed: words per minute in your cleaned takes (all projects' words/*.json), from
    each take's first word to its last, so removed pauses don't count. With fewer than
    MIN_MEASURED_WORDS recorded words, the teleprompter speed is used instead.
    Returns {"wpm", "source": "recordings" | "teleprompter", "words"}."""
    total_words, total_seconds = 0, 0.0
    for path in projects.projects_dir().glob("*/words/*.json"):
        try:
            words = json.loads(path.read_text(encoding="utf-8")).get("words") or []
            span = words[-1]["end"] - words[0]["start"] if len(words) >= 2 else 0
        except (OSError, json.JSONDecodeError, AttributeError, KeyError, TypeError):
            continue
        if span > 0:
            total_words, total_seconds = total_words + len(words), total_seconds + span
    if total_words >= MIN_MEASURED_WORDS:
        return {"wpm": round(total_words / total_seconds * 60, 1), "source": "recordings", "words": total_words}
    return {"wpm": float(projects.get_settings()["teleprompter_wpm"]), "source": "teleprompter", "words": total_words}


def section_seconds(lines: list[str], wpm: float) -> float:
    """How long a section is likely to be once recorded and cleaned."""
    return sum(len(line.split()) for line in lines) * 60 / wpm + SECTION_PAD


def estimated_words(lines: list[str], start: float, wpm: float) -> list[dict]:
    """Made-up word times shaped like a real cleaned take: first word right at the start, short line pauses."""
    step, t, words = 60 / wpm, start + START_PAD, []
    for i, line in enumerate(lines):
        for word in line.split():
            words.append({"word": word, "line": i, "start": round(t, 3), "end": round(t + step * 0.85, 3)})
            t += step
        t += LINE_PAUSE
    return words


# ---------- History of auto-made topics (projects/_topics.json) ----------

def topics_path() -> Path:
    return projects.projects_dir() / TOPICS_FILE


def read_topics() -> list[dict]:
    try:
        data = json.loads(topics_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def add_topic(entry: dict) -> None:
    entries = (read_topics() + [entry])[-KEEP_TOPICS:]
    projects.write_json(topics_path(), {"version": 1, "entries": entries})


# ---------- Checking a plan ----------

def check_card(card, where: str, ch: dict, problems: list[str]) -> dict | None:
    """Check one card from a plan. Returns it as it will be saved, or None if it's unusable."""
    if not isinstance(card, dict):
        problems.append(f"{where}: a card must be an object with \"type\" and \"content\".")
        return None
    module = cards.card_types().get(card.get("type"))
    if module is None:
        problems.append(f"{where}: unknown card type {card.get('type')!r} "
                        f"(known: {', '.join(sorted(cards.card_types()))}).")
        return None
    for key in sorted(set(card) - CARD_KEYS):
        problems.append(f"{where}: unknown card key {key!r}.")
    if card.get("cues"):
        problems.append(f"{where}: cues are set. Leave them out: each part appears as its script line starts.")
    layouts = [layout for layout, _ in module.LAYOUTS]
    if card.get("layout", "auto") not in layouts + ["auto"]:
        problems.append(f"{where}: unknown layout {card['layout']!r} for {card['type']} (known: {', '.join(layouts)}).")
    styles = motion.ENTRANCE_STYLES
    if card.get("entrance", "auto") not in (*styles, "auto"):
        problems.append(f"{where}: unknown entrance {card['entrance']!r} (known: {', '.join(styles)}).")
    content = card.get("content")
    if not isinstance(content, dict):
        problems.append(f"{where}: \"content\" must be an object with the card's fields.")
        return None
    fields = {field["key"]: field for field in module.FIELDS}
    for key in sorted(set(content) - set(fields)):
        problems.append(f"{where}: unknown field {key!r} for {card['type']} (fields: {', '.join(fields)}).")
    saved = cards.clean_card({**card, "cues": {}})
    for key in sorted(set(content) & set(fields)):
        if not covers(content[key], saved["content"][key]):
            problems.append(f"{where}: field {key!r} would be changed or cut when saved "
                            f"(check the type, length ≤ {cards.MAX_TEXT} characters, row limits and choices).")
    for field in module.FIELDS:  # icon names, including inside "items"
        values = [content.get(field["key"])] if field["kind"] == "icon" else []
        if field["kind"] == "items":
            icon_keys = [sub["key"] for sub in field["fields"] if sub["kind"] == "icon"]
            values = [item.get(k) for item in content.get(field["key"]) or [] if isinstance(item, dict) for k in icon_keys]
        for name in values:
            if not name:
                continue
            if not is_icon(str(name)):
                problems.append(f"{where}: {name!r} isn't a Lucide icon name.")
            elif str(name).lower() in BRAND_ICONS:
                problems.append(f"{where}: the icon {name!r} is a company logo. Pick a plain icon instead.")
    if card["type"] == "chat":
        name = str(content.get("name") or "")
        if any(contains_phrase(name, product) for product in ch["product_names"]):
            problems.append(f"{where}: a chat card named {name!r} could pass for a real app's screenshot. "
                            "Call it \"AI\" (or leave the name empty).")
    if not cards.card_elements(saved):
        problems.append(f"{where}: this card has nothing to draw.")
        return None
    return {key: saved[key] for key in ("type", "layout", "entrance", "content", "cues")}


def covers(given, saved) -> bool:
    """Whether everything in `given` survives as-is in `saved` (missing optional parts are fine)."""
    if isinstance(given, dict):
        return isinstance(saved, dict) and all(k in saved and covers(v, saved[k]) for k, v in given.items())
    if isinstance(given, list):
        return isinstance(saved, list) and len(given) == len(saved) and all(map(covers, given, saved))
    return given == saved


def check_fit(sections: list[dict], settings: dict, wpm: float, problems: list[str]) -> list[dict]:
    """Check that every card fits its area (for every layout Auto might pick) and that each section has
    enough script lines after its title for its card parts. Returns the timeline sections."""
    timeline_sections, offset = [], 0.0
    for section in sections:
        length = section_seconds(section["lines"], wpm)
        timeline_sections.append({"id": section["key"], "name": section["name"], "lines": section["lines"],
                                  "visual": {"cards": section["cards"]}, "start": offset, "end": offset + length,
                                  "words": estimated_words(section["lines"], offset, wpm)})
        offset += length
    timeline = render.make_timeline(timeline_sections, settings)
    theme = render.load_theme(settings["theme"])
    for section, plain, placed in zip(sections, timeline_sections, timeline["sections"]):
        if not section["cards"]:
            continue
        # Lines after the title. With a "#N" header, the lines that start once its title is shown (the
        # line where you say the title doesn't count); otherwise every line (see cards.element_times).
        # The video's first section is drawn whole from frame 0 (render.compose_opening): its parts
        # don't wait for lines, so they need none.
        starts = [w["start"] - cards.CUE_LEAD for i, w in enumerate(placed["words"])
                  if i == 0 or placed["words"][i - 1]["line"] != w["line"]]
        usable = len(starts)
        if placed["header"]["kind"] == "numbered":
            usable = sum(1 for s in starts if s >= placed["title_at"] + cards.FALLBACK_DELAY)
        # Parts whose text is said out loud (headline phrases, bullets, ...) appear on their words, so
        # they don't need a line of their own.
        drawn = cards.section_cards(placed)
        spoken = len(cards.spoken_anchors(drawn, section["lines"]))
        parts = sum(len(cards.card_elements(c)) for c in drawn) - spoken
        if parts > usable and not placed["opening"]:
            problems.append(f"Section {section['name']!r}: its cards have {parts} parts that aren't said word for "
                            f"word but only {usable} script line(s) after the title. Give each part its own line "
                            "(or trim the card).")
        # Every layout Auto might pick, in every combination with the other card.
        choices = [[c["layout"]] if c["layout"] != "auto" else cards.fitting_layouts(c) for c in section["cards"]]
        for combo in itertools.product(*choices):
            trial = [{**c, "layout": layout} for c, layout in zip(section["cards"], combo)]
            scene = render.Scene(render.make_timeline([{**plain, "visual": {"cards": trial}}], settings), theme)
            _, width, _, drawn = scene.card_rooms(scene.timeline["sections"][0])
            for timed, _, _, allowed in drawn:
                if not cards.fits(timed["card"], width, allowed, theme["colors"]):
                    problems.append(f"Section {section['name']!r}: the {timed['card']['type']} card doesn't fit "
                                    f"its area in the {cards.used_layout(timed['card'])!r} layout. Shorten it, "
                                    "or use fewer rows.")
    # The 3-second rule (render.beat_problems), on the estimated timing.
    problems.extend(render.beat_problems(timeline))
    return timeline["sections"]


def check_plan(plan, others: list[dict] = (), today: date | None = None) -> dict:
    """Check one plan. Returns what `create` needs. Raises PlanError listing every problem.
    `others` are the plans checked before this one in the same batch (as returned by this function)."""
    today = today or date.today()
    ch = channel.load_channel()
    problems = []
    if not isinstance(plan, dict):
        raise PlanError(["A plan must be a JSON object."])
    missing = sorted(REQUIRED_KEYS - set(plan))
    if missing:
        raise PlanError([f"Missing: {', '.join(missing)}."])
    problems += [f"Unknown plan key {key!r}." for key in sorted(set(plan) - PLAN_KEYS)]

    # ----- Basics: names, template, look -----
    title, topic = str(plan["title"]).strip(), str(plan["topic"]).strip()
    keywords = plan.get("keywords") or []
    if not title or len(title) > projects.MAX_NAME_LENGTH:
        problems.append(f"The title must be 1-{projects.MAX_NAME_LENGTH} characters.")
    if not topic:
        problems.append("The topic is empty.")
    if not (isinstance(keywords, list) and all(isinstance(k, str) for k in keywords)):
        problems.append("\"keywords\" must be a list of words.")
        keywords = []
    format_ = str(plan["format"]).strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", format_):
        problems.append("\"format\" must be a short name like \"top5\" or \"myth-fact\".")
    try:
        template = projects.get_template(plan["template"])["id"]
    except projects.ProjectError:
        template = "blank"
        problems.append(f"Unknown template {plan['template']!r} "
                        f"(known: {', '.join(t['id'] for t in projects.load_templates())}).")
    settings = render.default_video_settings({"name": title or "x", "template": template})
    for key, allowed in (("header_style", render.HEADER_STYLES), ("progress_style", render.PROGRESS_STYLES)):
        if key in plan:
            if plan[key] in allowed:
                settings[key] = plan[key]
            else:
                problems.append(f"Unknown {key} {plan[key]!r} (known: {', '.join(allowed)}).")
    label = " ".join(str(plan["series_label"]).split())
    if not label or len(label) > render.MAX_LABEL_LENGTH:
        problems.append(f"The series label must be 1-{render.MAX_LABEL_LENGTH} characters.")
    if any(contains_phrase(label, product) for product in ch["product_names"]):
        problems.append(f"The series label {label!r} names a product. Use the channel's own label "
                        f"(e.g. {ch['series_labels'][0]!r}).")
    settings["series_label"] = label
    if not render.theme_exists(str(plan["theme"])):
        problems.append(f"Unknown theme {plan['theme']!r} (known: {', '.join(t['id'] for t in render.list_themes())}).")
    else:
        settings["theme"] = plan["theme"]
    outro_ids = [s["id"] for s in ch["outro_styles"]]
    if plan["outro_style"] not in outro_ids:
        problems.append(f"Unknown outro style {plan['outro_style']!r} (known: {', '.join(outro_ids)}).")

    # ----- Sections and cards -----
    fit_ready = render.theme_exists(str(plan["theme"])) and plan["template"] == template
    sections = []
    raw_sections = plan["sections"] if isinstance(plan["sections"], list) else []
    if not raw_sections:
        problems.append("A plan needs at least one section.")
    for n, raw in enumerate(raw_sections, start=1):
        if not isinstance(raw, dict):
            problems.append(f"Section {n} must be an object with \"name\", \"lines\" and \"cards\".")
            continue
        name = " ".join(str(raw.get("name", "")).split())
        lines = [" ".join(str(l).split()) for l in raw.get("lines") or [] if str(l).strip()]
        where = f"Section {n} ({name or 'no name'})"
        problems += [f"{where}: unknown key {key!r}." for key in sorted(set(raw) - SECTION_KEYS)]
        if not name:
            problems.append(f"{where}: it needs a name.")
        if not lines:
            problems.append(f"{where}: it has no script lines.")
        raw_cards = raw.get("cards") or []
        if not isinstance(raw_cards, list) or len(raw_cards) > cards.MAX_CARDS:
            problems.append(f"{where}: at most {cards.MAX_CARDS} cards per section.")
            raw_cards = []
        before = len(problems)
        checked = [check_card(c, f"{where}, card {i}", ch, problems) for i, c in enumerate(raw_cards, start=1)]
        fit_ready = fit_ready and len(problems) == before
        sections.append({"key": f"s-plan{n}", "name": name or f"Section {n}", "lines": lines,
                         "cards": [c for c in checked if c]})

    # ----- Length -----
    wpm = measured_wpm()
    seconds = sum(section_seconds(s["lines"], wpm["wpm"]) for s in sections)
    low, high = ch["target_seconds"]
    if not low <= seconds <= high:
        per_word = 60 / wpm["wpm"]
        need = (low - seconds) / per_word if seconds < low else (seconds - high) / per_word
        problems.append(f"Estimated length {seconds:.1f} s is outside {low}-{high} s at {wpm['wpm']:.0f} words/min: "
                        f"{'add' if seconds < low else 'cut'} about {need + 1:.0f} words. Don't pad: add a real example.")

    # ----- Words on screen and in the script -----
    texts = [title, label] + [s["name"] for s in sections] + [l for s in sections for l in s["lines"]] \
        + [t for s in sections for c in s["cards"] for t in strings_in(c["content"])]
    tip = plan["tip"] if isinstance(plan["tip"], dict) else {}
    texts.append(str(tip.get("text", "")))
    for phrase in ch["banned_phrases"]:
        hits = [t for t in texts if contains_phrase(t, phrase)]
        if hits:
            problems.append(f"Banned wording {phrase!r} in: {hits[0]!r}.")

    # ----- Facts and their sources -----
    facts = plan["facts"] if isinstance(plan["facts"], list) else []
    if not isinstance(plan["facts"], list):
        problems.append("\"facts\" must be a list (it can be empty).")
    clean_facts = []
    for i, fact in enumerate(facts, start=1):
        claim = str(fact.get("claim", "")).strip() if isinstance(fact, dict) else ""
        sources = fact.get("sources") if isinstance(fact, dict) and isinstance(fact.get("sources"), list) else []
        good = [s for s in sources if isinstance(s, dict)
                and re.match(r"https?://[^\s/]+\.[^\s]+", str(s.get("url", "")))
                and is_iso_date(s.get("checked")) and date.fromisoformat(s["checked"]) <= today]
        if not claim:
            problems.append(f"Fact {i}: the claim is empty.")
        if not good or len(good) != len(sources):
            problems.append(f"Fact {i} ({claim[:50]!r}): every source needs a URL and the date it was checked "
                            "(YYYY-MM-DD, not in the future).")
        if PRICE_OR_YEAR.search(claim) and len(good) < 2:
            problems.append(f"Fact {i} ({claim[:50]!r}): a price or date needs two sources.")
        clean_facts.append({"claim": claim, "sources": [{"url": s["url"], "title": str(s.get("title", "")),
                                                         "checked": s["checked"]} for s in good]})
    claims = [squash(f["claim"]) for f in clean_facts]
    for text in texts:
        for token in PRICE_OR_YEAR.findall(text):
            if not any(squash(token) in claim for claim in claims):
                problems.append(f"{token!r} (in {text[:60]!r}) has no matching fact. Add a fact whose claim "
                                f"contains {token!r} with its sources, or reword it.")

    # ----- The "make it yours" tip -----
    tip_section, tip_line = tip.get("section"), tip.get("line")
    tip_text = " ".join(str(tip.get("text", "")).split())
    if not (isinstance(tip_section, int) and 0 <= tip_section < len(sections)
            and isinstance(tip_line, int) and 0 <= tip_line < len(sections[tip_section]["lines"])):
        problems.append("The tip needs \"section\" (index from 0) and \"line\" (index from 0 in that section).")
    if not tip_text or len(tip_text) > cards.MAX_TEXT:
        problems.append(f"The tip text must be 1-{cards.MAX_TEXT} characters.")

    # ----- Fit and timing on the real card areas -----
    if fit_ready and sections:  # fitting needs well-formed cards, a known theme and template
        check_fit(sections, settings, wpm["wpm"], problems)

    # ----- Not a repeat: topic, format + card order, recent renders -----
    words = topic_words(topic, keywords)
    history = read_topics()
    for earlier in history + [{"topic": o["topic"], "keywords": o["keywords"]} for o in others]:
        if overlap(words, topic_words(earlier.get("topic", ""), earlier.get("keywords") or [])) >= TOPIC_OVERLAP:
            problems.append(f"The topic is too close to an earlier one: {earlier.get('topic')!r}.")
            break
    card_order = [c["type"] for s in sections for c in s["cards"]]
    for earlier in history[-RECENT_AUTO:] + list(others):
        if earlier.get("format") == format_ and list(earlier.get("cards", [])) == card_order:
            problems.append(f"Same format and card order as {earlier.get('title') or earlier.get('topic')!r}. "
                            "Change the format or the cards.")
            break
    as_project = [{"id": s["key"], "name": s["name"], "lines": s["lines"], "visual": {"cards": s["cards"]}}
                  for s in sections]
    look = variety.look_of(cards.apply_auto(as_project, variety.usage()), template, settings["theme"])
    match = variety.compare(look, "")["match"]
    if match:
        problems.append(f"Same format, theme and cards as the recent render {match['name']!r}. "
                        "Change the theme or the cards.")

    if problems:
        raise PlanError(problems)
    return {"title": title, "topic": topic, "keywords": keywords, "format": format_, "template": template,
            "settings": settings, "outro_style": plan["outro_style"], "sections": sections, "facts": clean_facts,
            "tip": {"section": tip_section, "line": tip_line, "text": tip_text}, "cards": card_order,
            "seconds": round(seconds, 1), "wpm": wpm}


# ---------- Building ----------

def create(checked: dict) -> dict:
    """Create the project for a checked plan and add it to the topic history. Returns the project."""
    project = projects.create_project(checked["title"], checked["template"])
    try:
        sections = [{"id": None, "name": s["name"], "lines": s["lines"],
                     "visual": {"cards": s["cards"]} if s["cards"] else None} for s in checked["sections"]]
        project = projects.save_project(project["id"], checked["title"], sections)
        render.update_video_settings(project["id"], **{k: checked["settings"][k] for k in
                                                       ("series_label", "header_style", "progress_style", "theme")})
        project = projects.load_project(project["id"])
        tip = checked["tip"]
        project["auto"] = {
            "topic": checked["topic"], "keywords": checked["keywords"], "format": checked["format"],
            "made": projects.now(), "estimated_seconds": checked["seconds"],
            "outro_style": checked["outro_style"], "facts": checked["facts"],
            "tip": {"section": project["sections"][tip["section"]]["id"], "line": tip["line"], "text": tip["text"]},
        }
        projects.write_json(projects.project_folder(project["id"]) / "project.json", project)
    except Exception:
        shutil.rmtree(projects.project_folder(project["id"]), ignore_errors=True)
        raise
    add_topic({"topic": checked["topic"], "keywords": checked["keywords"], "format": checked["format"],
               "theme": checked["settings"]["theme"], "cards": checked["cards"], "outro_style": checked["outro_style"],
               "date": date.today().isoformat(), "project": project["id"], "title": checked["title"]})
    return project


def build(plans: list[dict]) -> list[dict]:
    """Check every plan (against each other too), then create them all. If any plan fails, nothing is
    created and PlanError lists the problems of every plan."""
    checked, problems = [], []
    for n, plan in enumerate(plans, start=1):
        try:
            checked.append(check_plan(plan, checked))
        except PlanError as err:
            name = plan.get("title") if isinstance(plan, dict) else None
            problems += [f"Plan {n}{f' ({name})' if name else ''}: {p}" for p in err.problems]
    if problems:
        raise PlanError(problems)
    return [{**create(c), "estimated_seconds": c["seconds"]} for c in checked]


# ---------- Preview stills ----------

def preview(project_id: str) -> list[Path]:
    """Save one still per section (estimated timing, every card part in) to projects/<id>/previews/,
    plus all.png with them side by side. Returns the paths, all.png last."""
    from PIL import Image

    project = projects.load_project(project_id)
    folder = projects.project_folder(project_id) / "previews"
    folder.mkdir(exist_ok=True)
    paths, stills = [], []
    for n, section in enumerate(project["sections"], start=1):
        info = render.section_preview_info(project_id, section["id"])
        times = [t for c in info["cards"] if c for t in c["times"].values()]
        moment = min(info["length"] - 0.35, max(times) + 0.8) if times else info["length"] / 2
        still = render.section_preview_frame(project_id, section["id"], max(0.0, moment))
        path = folder / f"{n:02d}-{re.sub(r'[^a-z0-9]+', '-', section['name'].lower()).strip('-') or 'section'}.png"
        still.save(path)
        paths.append(path)
        stills.append(still.resize((270, 480), Image.Resampling.LANCZOS))
    sheet = Image.new("RGB", (max(1, len(stills)) * 280, 480), (40, 40, 40))
    for i, still in enumerate(stills):
        sheet.paste(still, (i * 280, 0))
    sheet.save(folder / "all.png")
    return paths + [folder / "all.png"]


# ---------- Context: what Claude reads before writing ----------

def context() -> dict:
    ch = channel.load_channel()
    topics = read_topics()
    renders = [e for e in variety.read_history() if e.get("kind") == "render"]
    recent_outros = [t.get("outro_style") for t in topics[-RECENT_AUTO:]]
    total = sum(s["weight"] for s in ch["outro_styles"])
    n = len(recent_outros) + 1
    next_outro = max(ch["outro_styles"], key=lambda s: s["weight"] / total * n - recent_outros.count(s["id"]))["id"]
    wpm = measured_wpm()
    recent_themes = [t.get("theme") for t in topics[-RECENT_AUTO:]] + [r.get("theme") for r in renders[-10:]]
    return {
        "today": date.today().isoformat(),
        "channel": ch,
        "speaking_speed": {**wpm, "seconds_per_word": round(60 / wpm["wpm"], 3), "seconds_per_section": SECTION_PAD,
                           "how_length_is_estimated": "words × 60 / wpm, plus seconds_per_section for each section"},
        "past_topics": [{k: t.get(k) for k in ("date", "title", "topic", "format", "theme", "cards", "outro_style")}
                        for t in topics],
        "recent_renders": [{k: r.get(k) for k in ("time", "name", "format", "theme", "cards")} for r in renders[-10:]],
        "templates": [{"id": t["id"], "sections": t["sections"],
                       "header_style": render.default_video_settings({"name": "x", "template": t["id"]})["header_style"],
                       "progress_style": render.default_video_settings({"name": "x", "template": t["id"]})["progress_style"]}
                      for t in projects.load_templates()],
        "headerless_section_names": sorted(render.NO_HEADER_NAMES),
        "themes": [{"id": t["id"], "name": t["name"], "recent_uses": recent_themes.count(t["id"])}
                   for t in render.list_themes()],
        "card_types": [{"id": type_id, "name": m.NAME, "description": m.DESCRIPTION,
                        "layouts": [layout for layout, _ in m.LAYOUTS], "entrances": cards.auto_entrances(m),
                        "fields": m.FIELDS, "sample": m.SAMPLE,
                        "sample_parts": [key for key, _ in m.elements(m.SAMPLE, m.LAYOUTS[0][0])]}
                       for type_id, m in sorted(cards.card_types().items())],
        "outro_styles": [{**s, "recent_uses": recent_outros.count(s["id"])} for s in ch["outro_styles"]],
        "suggested_next_outro": next_outro,
        "blocked_icons": sorted(BRAND_ICONS),
    }


# ---------- Command line ----------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.autoproduce", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("context", help="print what Claude needs before writing plans (JSON)")
    build_cmd = commands.add_parser("build", help="check plans and create their projects")
    build_cmd.add_argument("plans", nargs="+", type=Path)
    preview_cmd = commands.add_parser("preview", help="save one still per section")
    preview_cmd.add_argument("project")
    args = parser.parse_args(argv)

    if args.command == "context":
        print(json.dumps(context(), indent=1, ensure_ascii=False))
        return 0
    if args.command == "build":
        try:
            plans = [json.loads(path.read_text(encoding="utf-8")) for path in args.plans]
        except (OSError, json.JSONDecodeError) as err:
            print(f"Couldn't read a plan: {err}", file=sys.stderr)
            return 1
        try:
            made = build(plans)
        except PlanError as err:
            print("Nothing was created. Fix these and run build again:", file=sys.stderr)
            for problem in err.problems:
                print(f"- {problem}", file=sys.stderr)
            return 1
        for project in made:
            print(f"Created {project['id']}: {project['name']} (about {project['estimated_seconds']:.0f} s)")
        return 0
    try:
        for path in preview(args.project):
            print(path)
    except projects.ProjectError as err:
        print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
