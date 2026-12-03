// Shorts Studio: the Cards panel in the script editor (M8a, M8b).
// Each section can hold up to two illustration cards, stacked (a headline, code, a chat, a quiz...).
// The form for each card type is built from the fields its Python file declares (GET /api/cards), so
// new card types appear here without changing this file.
// "Auto" layout and entrance: Python picks the ones you've used least in recent videos, and the
// report below says what it picked, so the labels can show it ("Auto (Phone frame)").
// Timing: each element of a card (a code line, a message...) can have a cue: a word in this section's
// script. Click "Pick word", then click the word. Python checks the cues after every save and says
// which ones are broken (their word was edited out of the script).
// It uses helpers from app.js: $, el, api, showError, project, scheduleSave, saveNow.

let cardTypes = null;        // {types: [...], entrances: [...], max_cards}
let cardReport = {};         // section id → [{layout, entrance, elements: [{key, label, cue, state, word_index}]}]
let iconNames = [];
const openPanels = new Set();  // sections whose Cards panel is open
let picking = null;          // {sectionId, cardIndex, key, label}: waiting for a word click
const previews = {};         // section id → {t, info, timer, count}

const ENTRANCE_LABELS = { pop: "Pop", "slide-up": "Slide up", fade: "Fade", "type-on": "Type on", wipe: "Wipe" };

async function loadCardTypes() {
  if (cardTypes) return;
  try {
    cardTypes = await api("GET", "/api/cards");
    iconNames = (await api("GET", "/api/icons")).icons;
    const list = el("datalist", { id: "lucide-icons" }, iconNames.map((name) => el("option", { value: name })));
    document.body.append(list);
  } catch (err) {
    showError("Couldn't load the card types: " + err.message);
  }
}

function cardType(id) {
  return cardTypes && cardTypes.types.find((t) => t.id === id);
}

function sectionCardsOf(section) {
  return (section.visual && Array.isArray(section.visual.cards)) ? section.visual.cards : [];
}

// ---------- After each save: ask Python about the cues, then refresh what depends on them ----------

async function refreshCardReport() {
  if (!project) return;
  try {
    cardReport = await api("GET", `/api/projects/${encodeURIComponent(project.id)}/cards`);
  } catch {
    return;  // not important enough to interrupt typing with an error
  }
  for (const section of project.sections) {
    updateCueWarning(section);
    if (openPanels.has(section.id)) {
      renderTiming(section);
      schedulePreview(section);
    }
  }
}

function brokenCues(section) {
  return (cardReport[section.id] || []).flatMap((c) => (c ? c.elements : [])).filter((e) => e.state === "broken").length;
}

// The small warning next to a section's name when one of its cues needs picking again.
function updateCueWarning(section) {
  const badge = document.querySelector(`[data-cue-warning="${section.id}"]`);
  if (!badge) return;
  const broken = brokenCues(section);
  badge.hidden = broken === 0;
  badge.textContent = `⚠ ${broken} cue${broken === 1 ? "" : "s"} to pick again`;
}

// ---------- Pieces added to each section in the editor ----------

// The button in a section's header row that opens its Cards panel.
function cardsToggle(section) {
  const names = sectionCardsOf(section).map((c) => (cardType(c.type) || {}).name || "?");
  return el("button", {
    className: "cards-toggle" + (openPanels.has(section.id) ? " on" : ""),
    textContent: names.length ? `🃏 ${names.join(" + ")}` : "🃏 Cards",
    title: "Illustration cards shown between the header and the captions",
    onclick: () => {
      if (openPanels.has(section.id)) openPanels.delete(section.id);
      else openPanels.add(section.id);
      renderSections();
    },
  });
}

function cueWarning(section) {
  const badge = el("span", { className: "take-badge changed", hidden: true,
    title: "A word a card element was tied to is no longer in the script. Open Cards and pick it again." });
  badge.dataset.cueWarning = section.id;
  setTimeout(() => updateCueWarning(section));
  return badge;
}

// The panel itself, under the script box (only when open).
function cardsPanel(section) {
  const panel = el("div", { className: "cards-panel" });
  panel.dataset.cardsPanel = section.id;
  if (openPanels.has(section.id)) fillCardsPanel(section, panel);
  else panel.hidden = true;
  return panel;
}

function rerenderPanel(section) {
  const panel = document.querySelector(`[data-cards-panel="${section.id}"]`);
  if (panel) fillCardsPanel(section, panel);
}

function fillCardsPanel(section, panel) {
  if (!cardTypes) {
    panel.replaceChildren(el("p", { className: "muted", textContent: "Loading card types…" }));
    return;
  }
  const cards = sectionCardsOf(section);
  const editors = cards.map((card, i) => cardEditor(section, card, i));
  const adders = cards.length < cardTypes.max_cards ? [
    el("p", { className: "field-label", textContent: cards.length ? "Add a second card (it goes under the first)" : "Add a card" }),
    el("div", { className: "card-type-picker" }, cardTypes.types.map((t) => el("button", {
      title: t.description, onclick: () => addCard(section, t.id),
    }, [el("strong", { textContent: t.name }), el("small", { textContent: t.description })]))),
  ] : [];
  const body = el("div", { className: "cards-main" }, [...editors, ...adders]);
  const preview = el("div", { className: "section-preview" });
  preview.dataset.sectionPreview = section.id;
  panel.replaceChildren(body, ...(cards.length ? [preview] : []));
  if (cards.length) {
    buildPreview(section, preview);
    renderTiming(section);
  }
}

// ---------- Adding, removing, and editing cards ----------

function emptyValue(field) {
  if (field.kind === "lines" || field.kind === "items") return [];
  if (field.kind === "choice") return field.default || field.options[0][0];
  return "";
}

function addCard(section, typeId) {
  const type = cardType(typeId);
  const content = Object.fromEntries(type.fields.map((f) => [f.key, emptyValue(f)]));
  section.visual = { ...(section.visual || {}), cards: [...sectionCardsOf(section),
    { type: typeId, layout: "auto", entrance: "auto", content, cues: {} }] };
  renderSections();
  saveNow();
}

// Swap a card with the one above it (the top card is drawn first, and its parts appear first).
function moveCardUp(section, index) {
  const list = section.visual.cards;
  [list[index - 1], list[index]] = [list[index], list[index - 1]];
  if (picking && picking.sectionId === section.id) picking = null;
  renderSections();
  saveNow();
}

function removeCard(section, index) {
  const card = sectionCardsOf(section)[index];
  if (!confirm(`Remove the ${(cardType(card.type) || {}).name || ""} card from "${section.name}"?`)) return;
  section.visual.cards.splice(index, 1);
  if (picking && picking.sectionId === section.id) picking = null;
  renderSections();
  saveNow();
}

function cardEditor(section, card, index) {
  const type = cardType(card.type);
  if (!type) {
    return el("div", { className: "card-editor" }, [el("p", { className: "warning",
      textContent: `This card's type ("${card.type}") isn't available any more, so it isn't drawn.` }),
      el("button", { textContent: "Remove", onclick: () => removeCard(section, index) })]);
  }
  const report = (cardReport[section.id] || [])[index];
  const autoTitle = "Auto picks the one you've used least in recent videos, so it can change after each " +
    "render (that's what keeps videos from looking alike). Pick one yourself to keep it.";
  const layoutSelect = el("select", { title: autoTitle, onchange: () => { card.layout = layoutSelect.value; saveNow(); } }, [
    el("option", { value: "auto", textContent: "Auto" + (report && card.layout === "auto"
      ? ` (${(type.layouts.find((l) => l[0] === report.layout) || [, ""])[1]})` : "") }),
    ...type.layouts.map(([id, label]) => el("option", { value: id, textContent: label })),
  ]);
  layoutSelect.value = card.layout;
  const autoEntrance = report && card.entrance === "auto" ? report.entrance : type.entrance;
  const entranceSelect = el("select", { title: autoTitle, onchange: () => { card.entrance = entranceSelect.value; saveNow(); } }, [
    el("option", { value: "auto", textContent: `Auto (${ENTRANCE_LABELS[autoEntrance] || autoEntrance})` }),
    ...cardTypes.entrances.map((id) => el("option", { value: id, textContent: ENTRANCE_LABELS[id] || id })),
  ]);
  entranceSelect.value = card.entrance;

  const head = el("div", { className: "card-editor-head" }, [
    el("strong", { textContent: type.name }),
    el("label", { className: "inline-field" }, [el("span", { textContent: "Layout" }), layoutSelect]),
    el("label", { className: "inline-field" }, [el("span", { textContent: "Entrance" }), entranceSelect]),
    el("button", { textContent: "Fill with example", title: "Replace this card's content with an example",
      onclick: () => {
        if (!confirm("Replace this card's content with the example?")) return;
        card.content = JSON.parse(JSON.stringify(type.sample));
        card.cues = {};
        rerenderPanel(section);
        saveNow();
      } }),
    index > 0 ? el("button", { className: "icon", textContent: "↑", title: "Move this card above the other one",
      onclick: () => moveCardUp(section, index) }) : "",
    el("button", { className: "icon danger", textContent: "✕", title: "Remove this card", onclick: () => removeCard(section, index) }),
  ]);
  const form = el("div", { className: "card-form" }, type.fields.map((f) => fieldEditor(section, card.content, f)));
  const timing = el("div", { className: "card-timing" });
  timing.dataset.cardTiming = `${section.id}:${index}`;
  return el("div", { className: "card-editor" }, [head, form, timing]);
}

// One form field, built from what the card file declares.
function fieldEditor(section, content, field) {
  const label = el("span", { textContent: field.label });
  if (field.kind === "text" || field.kind === "icon") {
    return el("label", { className: "field" }, [label, textInput(content, field)]);
  }
  if (field.kind === "choice") {
    return el("label", { className: "field" }, [label, choiceInput(content, field)]);
  }
  if (field.kind === "lines") {
    const rows = content[field.key] || [];
    const box = el("textarea", {
      className: "card-lines" + (field.keep_indent ? " code" : ""), value: rows.join("\n"),
      placeholder: field.placeholder || "", rows: Math.max(2, rows.length + 1), spellcheck: !field.keep_indent,
      oninput: () => { content[field.key] = box.value.split("\n"); scheduleSave(); },
    });
    if (field.keep_indent) {  // Tab types spaces in code instead of jumping to the next box
      box.addEventListener("keydown", (e) => {
        if (e.key !== "Tab" || e.shiftKey) return;
        e.preventDefault();
        box.setRangeText("    ", box.selectionStart, box.selectionEnd, "end");
        box.dispatchEvent(new Event("input"));
      });
    }
    return el("label", { className: "field" }, [label, box]);
  }
  if (field.kind === "items") {
    const items = content[field.key] = content[field.key] || [];
    const list = el("div", { className: "item-rows" });
    const draw = () => list.replaceChildren(...items.map((item, i) => el("div", { className: "item-row" }, [
      ...field.fields.map((sub) => sub.kind === "choice" ? choiceInput(item, sub) : textInput(item, sub)),
      el("button", { className: "icon", textContent: "↑", title: "Move up", disabled: i === 0,
        onclick: () => { items.splice(i - 1, 0, items.splice(i, 1)[0]); draw(); saveNow(); } }),
      el("button", { className: "icon danger", textContent: "✕", title: "Remove",
        onclick: () => { items.splice(i, 1); draw(); saveNow(); } }),
    ])));
    draw();
    const max = field.max_rows || 12;
    const add = el("button", { className: "add-item", textContent: field.add_label || "+ Add",
      onclick: () => {
        if (items.length >= max) return showError(`At most ${max} here.`);
        items.push(Object.fromEntries(field.fields.map((sub) => [sub.key, emptyValue(sub)])));
        draw();
        list.lastChild.querySelector("input").focus();
      } });
    return el("div", { className: "field" }, [label, list, add]);
  }
  return el("p", { className: "warning", textContent: `Unknown field kind: ${field.kind}` });
}

function textInput(target, field) {
  const input = el("input", { type: "text", value: target[field.key] || "", placeholder: field.placeholder || "",
    maxLength: 160, title: field.label, ariaLabel: field.label });
  if (field.kind === "icon") {
    input.setAttribute("list", "lucide-icons");
    input.classList.add("icon-input");
    const check = () => input.classList.toggle("unknown", Boolean(input.value.trim()) &&
      !iconNames.includes(input.value.trim().toLowerCase()));
    input.title = "A Lucide icon name, e.g. file-text, play, code, check. Start typing to see matches.";
    check();
    input.addEventListener("input", check);
  }
  input.addEventListener("input", () => { target[field.key] = input.value; scheduleSave(); });
  return input;
}

function choiceInput(target, field) {
  const select = el("select", { title: field.label, onchange: () => { target[field.key] = select.value; saveNow(); } },
    field.options.map(([value, label]) => el("option", { value, textContent: label })));
  select.value = target[field.key] || field.default || field.options[0][0];
  return select;
}

// ---------- Timing: elements, their cues, and the script's words to click ----------

function renderTiming(section) {
  sectionCardsOf(section).forEach((card, index) => {
    const box = document.querySelector(`[data-card-timing="${section.id}:${index}"]`);
    if (!box) return;
    const report = (cardReport[section.id] || [])[index];
    if (!report) {
      box.replaceChildren(el("p", { className: "muted", textContent: "Saving…" }));
      return;
    }
    const times = ((previews[section.id] || {}).info || {}).cards;
    const when = times && times[index] ? times[index].times : {};
    const rows = report.elements.map((e) => {
      const isPicking = picking && picking.sectionId === section.id && picking.cardIndex === index && picking.key === e.key;
      let cue;
      if (e.state === "ok") cue = el("span", { className: "cue-chip", textContent: `on “${e.cue.text}”` });
      else if (e.state === "broken") cue = el("span", { className: "cue-chip broken", textContent: `⚠ “${e.cue.text}” was removed: pick again`,
        title: "That word is no longer in this section's script. Until you pick another, this element uses automatic timing." });
      else cue = el("span", { className: "cue-chip auto", textContent: "automatic" });
      const at = when[e.key];
      return el("div", { className: "element-row" + (isPicking ? " picking" : "") }, [
        el("span", { className: "element-label", textContent: e.label }),
        cue,
        at !== undefined ? el("button", { className: "ghost element-time", textContent: `${at.toFixed(1)} s`,
          title: "Show this moment in the preview", onclick: () => setPreviewTime(section, at + 0.45) }) : "",
        el("button", { textContent: isPicking ? "Cancel" : "Pick word",
          title: "Then click the word in the script below: this element appears just before you say it",
          onclick: () => { picking = isPicking ? null : { sectionId: section.id, cardIndex: index, key: e.key, label: e.label }; renderTiming(section); } }),
        e.cue ? el("button", { className: "icon", textContent: "✕", title: "Remove the cue (back to automatic timing)",
          onclick: () => { delete card.cues[e.key]; saveNow(); } }) : "",
      ]);
    });
    box.replaceChildren(
      el("p", { className: "field-label", textContent: "When each part appears" }),
      ...(rows.length ? rows : [el("p", { className: "muted", textContent: "Fill in the card to see its parts here." })]),
      scriptWords(section, card, index, report),
      el("p", { className: "muted hint", textContent: "Automatic: parts follow your script lines in order, or are spread " +
        "evenly. A cue makes a part appear 0.1 s before you say its word." }),
    );
  });
}

// The section's script as clickable words. Words already used as cues are marked.
function scriptWords(section, card, index, report) {
  const cueWords = new Map();
  for (const e of report.elements) if (e.word_index !== null && e.word_index !== undefined) cueWords.set(e.word_index, e.label);
  const active = picking && picking.sectionId === section.id && picking.cardIndex === index;
  let n = 0;
  const lines = section.lines.map((l) => l.trim()).filter(Boolean).map((line, lineIndex) =>
    el("div", { className: "script-line" }, line.split(/\s+/).map((word, wordIndex) => {
      const i = n++;
      return el("button", {
        className: "script-word" + (cueWords.has(i) ? " cued" : ""), textContent: word,
        title: cueWords.has(i) ? `Cue for ${cueWords.get(i)}` : (active ? "Use this word" : "Press “Pick word” on a part first"),
        disabled: !active,
        onclick: () => {
          card.cues[picking.key] = { line: lineIndex, word: wordIndex, text: word };
          picking = null;
          renderTiming(section);
          saveNow();
        },
      });
    })));
  const prompt = active ? el("p", { className: "pick-prompt", textContent: `Click the word that brings in: ${picking.label}` }) : "";
  if (!lines.length) return el("p", { className: "muted", textContent: "Write this section's script above to pick cue words." });
  return el("div", { className: "script-words" + (active ? " active" : "") }, [prompt, ...lines]);
}

// ---------- Section preview: the section at any moment ----------

function buildPreview(section, box) {
  const state = previews[section.id] = previews[section.id] || { t: 1.5, info: null, timer: null, count: 0 };
  const img = el("img", { alt: "This section at the chosen moment" });
  const status = el("p", { className: "preview-status" });
  const slider = el("input", { type: "range", min: 0, max: 10, step: 0.05, value: state.t,
    oninput: () => setPreviewTime(section, Number(slider.value), 120) });
  const time = el("output", { className: "wpm-value" });
  const note = el("small", { className: "muted preview-note" });
  box.replaceChildren(
    el("div", { className: "preview-frame small" }, [img, status]),
    el("label", { className: "speed-control preview-time" }, [el("span", { textContent: "Moment" }), slider, time]),
    note,
  );
  Object.assign(state, { img, status, slider, time, note });
  schedulePreview(section, 0);
}

function setPreviewTime(section, t, delay = 0) {
  const state = previews[section.id];
  if (!state) return;
  state.t = Math.max(0, t);
  state.slider.value = state.t;
  showPreviewImage(section, delay);
}

// Ask how long the section is (after a save the script or cards may have changed), then draw.
function schedulePreview(section, delay = 300) {
  const state = previews[section.id];
  if (!state || !state.img || !state.img.isConnected) return;
  clearTimeout(state.timer);
  state.timer = setTimeout(async () => {
    try {
      state.info = await api("GET", `/api/projects/${encodeURIComponent(project.id)}/sections/${section.id}/preview`);
    } catch (err) {
      state.status.textContent = "Couldn't preview: " + err.message;
      return;
    }
    state.slider.max = Math.max(0.1, state.info.length - 0.05).toFixed(2);
    if (state.t > state.info.length) state.t = state.info.length / 2;
    state.slider.value = state.t;
    state.note.textContent = state.info.estimated
      ? "Timing is estimated from your script at your teleprompter speed. Record this section for exact timing."
      : "Timing from your recording.";
    renderTiming(section);
    showPreviewImage(section, 0);
  }, delay);
}

function showPreviewImage(section, delay) {
  const state = previews[section.id];
  state.time.textContent = `${state.t.toFixed(1)} s`;
  clearTimeout(state.imageTimer);
  state.imageTimer = setTimeout(() => {
    state.status.textContent = "Drawing…";
    state.img.onload = () => (state.status.textContent = "");
    state.img.onerror = () => (state.status.textContent = "Couldn't draw this moment.");
    state.img.src = `/api/projects/${encodeURIComponent(project.id)}/sections/${section.id}/preview.jpg?t=${state.t}&v=${++state.count}`;
  }, delay);
}
