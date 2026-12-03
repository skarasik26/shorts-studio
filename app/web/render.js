// Shorts Studio: the Render screen (M6, M8b).
// Set the video's look (series label, header style, progress bar), look at any moment as a still
// ("Preview frame"), and render the finished MP4 with a progress bar.
// Variety (M8b): warns when this video looks like a recent render of another project, and
// "Mix it up" re-picks the layouts and animation of cards left on Auto.
// M7: the theme picker, palette editor and brand settings are in brand.js; this file adds the
// length warning and "Show in Finder".

let videoSettings = null;   // {series_label, header_style, progress_style, theme}
let renderTimeline = null;  // {duration, sections: [{id, name, start, end, header}], missing}
let previewTimer = null;
let labelTimer = null;
let renderPoll = null;
let previewCount = 0;       // makes each preview address unique, so the picture is never a remembered old one
let renderWasRunning = false;

function formatMoment(seconds) {
  const tenths = Math.round(seconds * 10);
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, "0")}.${tenths % 10}`;
}

async function showRender() {
  showView("render");
  $("render-project-name").textContent = project.name;
  $("preview-image").removeAttribute("src");
  $("preview-sections").replaceChildren();
  $("render-missing").hidden = true;
  $("length-note").hidden = true;
  $("beats-note").hidden = true;
  $("render-result").hidden = true;
  $("preview-slider").value = 0;
  $("render-status").textContent = "";
  try {
    videoSettings = await api("GET", projectApi("/video"));
  } catch (err) {
    showError("Couldn't load the video settings: " + err.message);
    return;
  }
  renderVideoSettings();
  loadThemes();   // brand.js
  loadBrand();    // brand.js
  checkRender();
  await loadTimeline();
  loadVariety();
}

function leaveRender() {
  clearTimeout(previewTimer);
  clearTimeout(renderPoll);   // the render itself keeps going in the background
  renderPoll = null;
  $("render-player").pause();
  showEditor(project);
}

// ---------- The video's sections ----------

async function loadTimeline() {
  $("preview-status").textContent = "Getting your sections ready… (a new recording takes a few seconds to time)";
  try {
    renderTimeline = await api("POST", projectApi("/timeline"));
  } catch (err) {
    renderTimeline = null;
    $("preview-status").textContent = "";
    showMissing(err.message);
    return;
  }
  const t = renderTimeline;
  $("preview-slider").max = Math.max(0, t.duration - 0.05).toFixed(2);
  showMissing(t.missing.length
    ? `Not recorded yet, so left out of the video: ${t.missing.map((s) => s.name).join(", ")}.` : "");
  // Length check (M7): YouTube Shorts and TikTok short videos must be 3:00 or less.
  $("length-note").hidden = !t.length.text;
  $("length-note").textContent = t.length.text;
  $("length-note").classList.toggle("note", t.length.level === "close");
  // The 3-second rule: something on screen should change at least every 3 s (a heads-up, never a block).
  const beats = t.beats || [];
  $("beats-note").hidden = !beats.length;
  $("beats-note").textContent = beats.length
    ? `Still stretches (aim for a change every 3 s): ${beats.join(" ")}` : "";
  if (!t.sections.length) {
    $("preview-status").textContent = "";
    showMissing("Record at least one section first.");
    return;
  }
  // One button per section, to jump to a moment where its header is fully showing.
  $("preview-sections").replaceChildren(...t.sections.map((s) => el("button", {
    textContent: s.name,
    title: `Starts at ${formatMoment(s.start)}`,
    onclick: () => setMoment(Math.min(s.end - 0.4, Math.max(s.start + 1.5, (s.start + s.end) / 2))),
  })));
  const first = t.sections.find((s) => s.header.kind !== "none") || t.sections[0];
  setMoment(Number($("preview-slider").value) || Math.min(first.end - 0.4, first.start + 1.5));
}

function showMissing(text) {
  $("render-missing").hidden = !text;
  $("render-missing").textContent = text;
}

// ---------- Preview frame ----------

function setMoment(seconds) {
  $("preview-slider").value = Math.max(0, seconds);
  showPreview(0);
}

function showPreview(delay = 150) {
  $("preview-time").textContent = formatMoment(Number($("preview-slider").value));
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => {
    if (!renderTimeline || !renderTimeline.sections.length) return;
    const img = $("preview-image");
    $("preview-status").textContent = "Drawing…";
    img.onload = () => ($("preview-status").textContent = "");
    img.onerror = () => ($("preview-status").textContent = "Couldn't draw this moment.");
    img.src = projectApi(`/preview.jpg?t=${$("preview-slider").value}&v=${++previewCount}`);
  }, delay);
}

// ---------- The look ----------

function renderVideoSettings() {
  const s = videoSettings;
  if (document.activeElement !== $("series-label")) $("series-label").value = s.series_label;
  for (const [group, value] of [["header-style", s.header_style], ["progress-style", s.progress_style]]) {
    for (const button of $(group).querySelectorAll("button")) button.classList.toggle("on", button.dataset.value === value);
  }
}

async function saveVideoSettings(changes) {
  try {
    videoSettings = await api("PUT", projectApi("/video"), changes);
    renderVideoSettings();
    showPreview(0);
  } catch (err) {
    showError("Couldn't save the video settings: " + err.message);
  }
}

// ---------- Rendering ----------

async function startRender() {
  try {
    await api("POST", projectApi("/render"));
  } catch (err) {
    showError("Couldn't start the render: " + err.message);
    return;
  }
  checkRender();
}

// Ask the server how the render is going, every half second while it's working.
async function checkRender() {
  clearTimeout(renderPoll);
  renderPoll = null;
  let status;
  try {
    status = await api("GET", projectApi("/render"));
  } catch (err) {
    $("render-status").textContent = "Couldn't check the render: " + err.message;
    return;
  }
  if ($("render-view").hidden) return;
  const working = status.state === "working";
  if (working) renderWasRunning = true;
  $("render-video-btn").disabled = working;
  $("render-progress").hidden = !working;
  if (working) {
    const share = status.total ? status.done / status.total : 0;
    $("render-progress-fill").style.width = `${Math.round(share * 100)}%`;
    $("render-status").textContent = {
      preparing: "Getting the voice, music and word timing ready…",
      frames: `Drawing frames: ${status.done} of ${status.total} (${Math.round(share * 100)}%)`,
      finishing: "Finishing the file…",
    }[status.stage] || "Rendering…";
    renderPoll = setTimeout(checkRender, 500);
    return;
  }
  if (status.state === "error") {
    $("render-status").textContent = "";
    showError("The render didn't finish: " + status.message);
  }
  if (status.state === "done" && renderWasRunning) {
    // The render was added to the history, so cards on Auto now pick other layouts for next time.
    loadVariety();
    showPreview(0);
  }
  renderWasRunning = false;
  showLastRender(status.last, status.state === "done");
}

function showLastRender(last, justFinished) {
  $("render-result").hidden = !last;
  if (!last) {
    $("render-status").textContent = "Not rendered yet.";
    return;
  }
  const when = formatDate(last.rendered);
  $("render-status").textContent = (justFinished ? "Done! " : "") +
    `Last render: ${formatDuration(last.duration * 1000)} long, made ${when}.`;
  $("render-file").textContent = last.file;
  const src = projectApi(`/export.mp4?v=${encodeURIComponent(last.rendered)}`);
  if (!$("render-player").src.endsWith(src)) $("render-player").src = src;
}

// ---------- Variety: repeat warning and "Mix it up" ----------

function shortDate(iso) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "recently";
}

async function loadVariety() {
  let v;
  try {
    v = await api("GET", projectApi("/variety"));
  } catch (err) {
    $("variety-status").textContent = "Couldn't compare with recent renders: " + err.message;
    return;
  }
  const status = $("variety-status");
  status.className = "variety-status";
  if (v.match) {
    status.classList.add("warning");
    status.textContent = `⚠ This looks like “${v.match.name}” (rendered ${shortDate(v.match.time)}): ` +
      "same format, theme, and cards in the same order. " + (v.match.same_layouts
        ? "Even the layouts and animation are the same. Try “Mix it up”."
        : "The layouts or animation differ, but the overall look is close. “Mix it up” can change more.");
  } else if (v.similar) {
    status.classList.add("note");
    status.textContent = `Very similar to “${v.similar.name}” (rendered ${shortDate(v.similar.time)}): ` +
      "most of the cards come in the same order.";
  } else if (v.compared) {
    status.textContent = `✓ Looks different from your last ${v.compared} render${v.compared === 1 ? "" : "s"} of other projects.`;
  } else {
    status.textContent = "No renders of other projects to compare with yet.";
  }
  $("mix-btn").classList.toggle("primary", Boolean(v.match || v.similar));
  $("mix-btn").disabled = v.auto_cards === 0 && !v.background_varies;
  $("mix-btn").title = $("mix-btn").disabled
    ? "All cards have a layout and entrance picked by you, and this theme keeps its background fixed. " +
      "Set some cards to Auto to let Mix it up change them."
    : "Pick other layouts and animation for every card left on Auto, and move the background glows";
}

async function mixItUp() {
  let result;
  try {
    result = await api("POST", projectApi("/variety/mix"));
  } catch (err) {
    showError("Couldn't mix it up: " + err.message);
    return;
  }
  const note = $("mix-result");
  note.hidden = false;
  const parts = [];
  if (result.changed) {
    parts.push(`Re-picked the layouts and animation of ${result.auto_cards} card${result.auto_cards === 1 ? "" : "s"} on Auto.`);
  } else if (result.auto_cards) {
    parts.push("No other card layouts to pick: these cards each have only one layout that suits their content.");
  }
  if (result.background) parts.push("Moved the background glows.");
  if (result.theme) parts.push(`For an even bigger change, try the “${result.theme}” theme.`);
  note.textContent = parts.join(" ");
  showPreview(0);
  loadVariety();
}

// ---------- Buttons ----------

$("render-back-btn").onclick = leaveRender;
$("preview-slider").oninput = () => showPreview();
$("series-label").oninput = () => {
  clearTimeout(labelTimer);
  labelTimer = setTimeout(() => saveVideoSettings({ series_label: $("series-label").value }), 400);
};
for (const [group, key] of [["header-style", "header_style"], ["progress-style", "progress_style"]]) {
  for (const button of $(group).querySelectorAll("button")) {
    button.onclick = () => saveVideoSettings({ [key]: button.dataset.value });
  }
}
$("render-video-btn").onclick = startRender;
$("mix-btn").onclick = mixItUp;
$("open-video-btn").onclick = () => api("POST", projectApi("/export/open")).catch((err) => showError(err.message));
$("reveal-video-btn").onclick = () => api("POST", projectApi("/export/reveal")).catch((err) => showError(err.message));
