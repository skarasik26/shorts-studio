// Shorts Studio: the Render screen (M6).
// Set the video's look (series label, header style, progress bar), look at any moment as a still
// ("Preview frame"), and render the finished MP4 with a progress bar.

let videoSettings = null;   // {series_label, header_style, progress_style}
let renderTimeline = null;  // {duration, sections: [{id, name, start, end, header}], missing}
let previewTimer = null;
let labelTimer = null;
let renderPoll = null;
let previewCount = 0;       // makes each preview address unique, so the picture is never a remembered old one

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
  checkRender();
  await loadTimeline();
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
$("open-video-btn").onclick = () => api("POST", projectApi("/export/open")).catch((err) => showError(err.message));
