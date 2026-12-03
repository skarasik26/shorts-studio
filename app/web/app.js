// Shorts Studio: the project list and the script editor. (Each section's Cards panel is in cards.js.)
// The page keeps the open project in `project`, and every change is saved to the
// Python server automatically (typing waits half a second; other changes save right away).

const $ = (id) => document.getElementById(id);

let templates = [];
let selectedTemplate = "top5";
let project = null;      // the open project: {id, name, sections: [{id, name, lines, visual}]}
let saveTimer = null;
let saving = false;
let unsavedChanges = false;
let takes = {};          // which sections have a recording: {section id: {duration_ms, script_changed, ...}}

// Show one screen ("home", "editor", "record", "music" or "render") and hide the others.
function showView(name) {
  for (const view of ["home", "editor", "record", "music", "render"]) $(`${view}-view`).hidden = view !== name;
}

// ---------- Talking to the server ----------

async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return response.json();
}

function showError(message) {
  const banner = $("error-banner");
  banner.textContent = message;
  banner.hidden = false;
  clearTimeout(showError.timer);
  showError.timer = setTimeout(() => (banner.hidden = true), 6000);
}

function el(tag, props = {}, children = []) {
  const node = Object.assign(document.createElement(tag), props);
  for (const child of children) node.append(child);
  return node;
}

// ---------- Home: project list and new-project form ----------

async function showHome() {
  await flushSave();
  project = null;
  await api("PUT", "/api/last-opened", { project_id: null });
  showView("home");
  renderTemplatePicker();
  const { projects } = await api("GET", "/api/projects");
  const list = $("project-list");
  list.replaceChildren(...projects.map((p) => el("li", {}, [
    el("button", { onclick: () => openProject(p.id) }, [
      el("span", { textContent: p.name }),
      el("small", { textContent: `${p.sections} sections · ${formatDate(p.updated)}` }),
    ]),
  ])));
  $("no-projects").hidden = projects.length > 0;
  $("new-name").focus();
}

function renderTemplatePicker() {
  $("template-picker").replaceChildren(...templates.map((t) => el("button", {
    className: "template-card" + (t.id === selectedTemplate ? " selected" : ""),
    onclick: () => { selectedTemplate = t.id; renderTemplatePicker(); },
  }, [el("strong", { textContent: t.name }), el("small", { textContent: t.description })])));
}

function formatDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

async function createProject() {
  try {
    const created = await api("POST", "/api/projects", { name: $("new-name").value, template: selectedTemplate });
    $("new-name").value = "";
    showEditor(created);
  } catch (err) {
    showError("Couldn't create the project: " + err.message);
  }
}

async function openProject(id) {
  try {
    showEditor(await api("GET", `/api/projects/${encodeURIComponent(id)}`));
  } catch (err) {
    showError("Couldn't open the project: " + err.message);
    showHome();
  }
}

// ---------- Editor ----------

function showEditor(p) {
  project = p;
  showView("editor");
  $("project-name").value = project.name;
  setStatus("Saved ✓");
  renderAutoPanel();
  renderSections();
  loadTakes().then(renderSections);
  loadCardTypes().then(() => { renderSections(); refreshCardReport(); });  // cards.js
}

async function loadTakes() {
  try {
    takes = await api("GET", `/api/projects/${encodeURIComponent(project.id)}/takes`);
  } catch (err) {
    takes = {};
    showError("Couldn't check which sections are recorded: " + err.message);
  }
}

// The small "Recorded ✓" label on a section.
function takeBadge(section) {
  const take = takes[section.id];
  if (!take) return el("span", { className: "take-badge none", textContent: "Not recorded" });
  if (take.script_changed) {
    return el("span", { className: "take-badge changed", textContent: "Recorded · script changed since",
      title: "You edited this section's lines after recording it. Redo it so the captions match." });
  }
  return el("span", { className: "take-badge done", textContent: `Recorded ✓ ${formatDuration(take.duration_ms)}` });
}

function formatDuration(ms) {
  const seconds = Math.round(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function newSectionId() {
  const hex = Array.from(crypto.getRandomValues(new Uint8Array(4)), (b) => b.toString(16).padStart(2, "0")).join("");
  return "s-" + hex;
}

function renderSections() {
  const list = $("section-list");
  list.replaceChildren(...project.sections.map((section, index) => sectionCard(section, index)));
}

function sectionCard(section, index) {
  const count = () => {
    const n = section.lines.filter((l) => l.trim()).length;
    return n === 1 ? "1 line" : `${n} lines`;
  };
  const lineCount = el("div", { className: "line-count", textContent: count() });

  const nameInput = el("input", {
    type: "text", className: "section-name", value: section.name, maxLength: 80,
    ariaLabel: "Section name",
    oninput: () => { section.name = nameInput.value; scheduleSave(); },
  });

  const linesBox = el("textarea", {
    className: "section-lines",
    value: section.lines.join("\n"),
    placeholder: "Type your script here, one line per row…",
    rows: Math.max(3, section.lines.length + 1),
    oninput: () => {
      section.lines = linesBox.value.split("\n");
      lineCount.textContent = count();
      scheduleSave();
    },
  });

  const last = project.sections.length - 1;
  const head = el("div", { className: "section-head" }, [
    el("span", { className: "drag-handle", textContent: "⠿", title: "Drag to reorder" }),
    el("span", { className: "section-number", textContent: `${index + 1}.` }),
    nameInput,
    cueWarning(section),
    takeBadge(section),
    cardsToggle(section),
    el("button", { className: "icon", textContent: "↑", title: "Move up", disabled: index === 0,
      onclick: () => moveSection(index, index - 1) }),
    el("button", { className: "icon", textContent: "↓", title: "Move down", disabled: index === last,
      onclick: () => moveSection(index, index + 1) }),
    el("button", { className: "icon danger", textContent: "✕", title: "Delete section",
      onclick: () => deleteSection(index) }),
  ]);

  const tip = projectTip();
  const tipNote = tip && tip.section === section.id
    ? el("p", { className: "tip-note", textContent: `✎ Make it yours (line ${tip.line + 1}): ${tip.text}` }) : "";
  const card = el("li", { className: "section-card" }, [head, linesBox, lineCount, tipNote, cardsPanel(section)]);
  card.dataset.index = index;
  enableDragging(card, head.querySelector(".drag-handle"));
  return card;
}

function addSection() {
  project.sections.push({ id: newSectionId(), name: `Section ${project.sections.length + 1}`, lines: [], visual: null });
  renderSections();
  saveNow();
  const inputs = document.querySelectorAll(".section-name");
  const newest = inputs[inputs.length - 1];
  newest.scrollIntoView({ behavior: "smooth", block: "center" });
  newest.select();
}

function deleteSection(index) {
  const section = project.sections[index];
  if (!confirm(`Delete the section "${section.name}"? Its script lines will be removed.`)) return;
  project.sections.splice(index, 1);
  renderSections();
  saveNow();
}

function moveSection(from, to) {
  if (from === to || to < 0 || to >= project.sections.length) return;
  const [moved] = project.sections.splice(from, 1);
  project.sections.splice(to, 0, moved);
  renderSections();
  saveNow();
}

// Drag-and-drop reordering. A card only becomes draggable while the ⠿ handle is held,
// so selecting text inside the boxes still works normally.
let dragFrom = null;

function enableDragging(card, handle) {
  handle.addEventListener("mousedown", () => (card.draggable = true));
  card.addEventListener("dragstart", (e) => {
    dragFrom = Number(card.dataset.index);
    card.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(dragFrom));
  });
  card.addEventListener("dragend", () => {
    card.draggable = false;
    dragFrom = null;
    document.querySelectorAll(".section-card").forEach((c) => c.classList.remove("dragging", "drop-before", "drop-after"));
  });
  card.addEventListener("dragover", (e) => {
    if (dragFrom === null) return;
    e.preventDefault();
    const below = e.clientY > card.getBoundingClientRect().top + card.offsetHeight / 2;
    card.classList.toggle("drop-after", below);
    card.classList.toggle("drop-before", !below);
  });
  card.addEventListener("dragleave", () => card.classList.remove("drop-before", "drop-after"));
  card.addEventListener("drop", (e) => {
    e.preventDefault();
    if (dragFrom === null) return;
    const over = Number(card.dataset.index);
    const below = card.classList.contains("drop-after");
    let to = below ? over + 1 : over;
    if (dragFrom < to) to -= 1;  // removing the dragged card first shifts the later ones up
    moveSection(dragFrom, to);
  });
}

// ---------- Auto-made projects (M10): topic, "make it yours" tip, sources ----------

const STALE_DAYS = 30;  // sources checked longer ago than this get a note: prices and features change

// The project's "make it yours" tip, {section, line, text, hidden}, or null if it has none.
function projectTip() {
  const tip = project && project.auto && project.auto.tip;
  return tip && tip.text ? tip : null;
}

function renderAutoPanel() {
  const auto = project.auto;
  const panel = $("auto-panel");
  panel.hidden = !auto;
  if (!auto) return;
  const parts = [el("h2", { textContent: "Made by Claude" }),
    el("p", {}, [el("strong", { textContent: "Topic: " }), auto.topic || ""])];
  const tip = projectTip();
  if (tip) {
    const section = project.sections.find((s) => s.id === tip.section);
    parts.push(el("p", {}, [el("strong", { textContent: "✎ Make it yours: " }), tip.text,
      el("span", { className: "muted", textContent: section ? ` (${section.name}, line ${tip.line + 1})` : "" })]));
  }
  const facts = auto.facts || [];
  parts.push(el("p", {}, [el("strong", { textContent: "Sources" }),
    el("span", { className: "muted", textContent: facts.length ? " for every claim about a tool" : ": none (no tool claims)" })]));
  const today = new Date();
  let stale = false;
  const items = facts.map((fact) => el("li", {}, [fact.claim, el("ul", {}, (fact.sources || []).map((source) => {
    const days = Math.floor((today - new Date(source.checked + "T00:00:00")) / 86400000);
    stale = stale || days > STALE_DAYS;
    return el("li", {}, [
      el("a", { href: source.url, target: "_blank", rel: "noreferrer", textContent: source.title || source.url }),
      el("span", { className: days > STALE_DAYS ? "stale" : "muted", textContent: ` · checked ${source.checked}` }),
    ]);
  }))]));
  if (items.length) parts.push(el("ul", {}, items));
  if (stale) {
    parts.push(el("p", { className: "stale",
      textContent: `⚠ Some sources were checked over ${STALE_DAYS} days ago. Prices and features change: check them again before you post.` }));
  }
  panel.replaceChildren(...parts);
}

// ---------- Saving ----------

function setStatus(text, isError = false) {
  const status = $("save-status");
  status.textContent = text;
  status.classList.toggle("error", isError);
}

function scheduleSave() {
  unsavedChanges = true;
  setStatus("Editing…");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 500);
}

async function saveNow() {
  clearTimeout(saveTimer);
  saveTimer = null;
  unsavedChanges = true;
  if (!project) return;
  if (saving) return; // the save in progress will notice unsavedChanges and save again
  saving = true;
  try {
    while (unsavedChanges && project) {
      unsavedChanges = false;
      setStatus("Saving…");
      const saved = await api("PUT", `/api/projects/${encodeURIComponent(project.id)}`, {
        name: project.name,
        sections: project.sections,
      });
      project.updated = saved.updated;
    }
    setStatus("Saved ✓");
    refreshCardReport();  // cards.js: cue checks and the section preview follow the saved script
  } catch (err) {
    unsavedChanges = true;
    setStatus("Not saved", true);
    showError("Couldn't save: " + err.message);
  } finally {
    saving = false;
  }
}

async function flushSave() {
  if (saveTimer || unsavedChanges) await saveNow();
  while (saving) await new Promise((r) => setTimeout(r, 50));
}

// If the window is closing, send any last unsaved typing straight away.
window.addEventListener("pagehide", () => {
  if (project && unsavedChanges) {
    fetch(`/api/projects/${encodeURIComponent(project.id)}`, {
      method: "PUT", keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: project.name, sections: project.sections }),
    });
  }
});

// ---------- Start-up ----------

async function start() {
  $("create-btn").onclick = createProject;
  $("new-name").addEventListener("keydown", (e) => { if (e.key === "Enter") createProject(); });
  $("back-btn").onclick = showHome;
  $("add-section-btn").onclick = addSection;
  $("record-btn").onclick = async () => { await flushSave(); showRecorder(); };
  $("music-btn").onclick = async () => { await flushSave(); showMusic(); };
  $("render-btn").onclick = async () => { await flushSave(); showRender(); };
  $("project-name").addEventListener("input", (e) => { project.name = e.target.value; scheduleSave(); });

  try {
    templates = await api("GET", "/api/templates");
    const { last_opened } = await api("GET", "/api/projects");
    if (last_opened) await openProject(last_opened);
    else await showHome();
  } catch (err) {
    showError("Can't reach the app server: " + err.message);
  }
}

start();
