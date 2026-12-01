// Shorts Studio: the teleprompter / recorder screen.
// Python does the real recording (so the timing comes from the microphone's own clock).
// This page shows the lines, sends your keypresses, and shows the mic level.
// It uses helpers from app.js: $, el, api, showError, project, takes, loadTakes, formatDuration.

let recSectionId = null;   // the section shown in the teleprompter
let recState = "idle";     // "idle" → "countdown" → "recording" → back to "idle"
let recLine = 0;           // which line is highlighted while recording
let statusTimer = null;    // asks Python for the mic level several times a second
let countdownTimer = null;
let micOpenedAt = 0;

const MIC_CHOICE_KEY = "shorts-studio-mic";

function recSection() {
  return project.sections.find((s) => s.id === recSectionId);
}

function scriptLines(section) {
  return section.lines.map((l) => l.trim()).filter(Boolean);  // the same tidy-up Python does when saving
}

// ---------- Opening and leaving the screen ----------

async function showRecorder() {
  showView("record");
  $("rec-project-name").textContent = project.name;
  await loadTakes();
  // Start on the first section that isn't recorded yet (or the first one).
  const firstToDo = project.sections.find((s) => !takes[s.id]) || project.sections[0];
  recSectionId = firstToDo ? firstToDo.id : null;
  setRecState("idle");
  renderRecorder();
  await setUpMics();
  clearInterval(statusTimer);
  statusTimer = setInterval(pollStatus, 80);
}

async function leaveRecorder() {
  if (recState !== "idle") await cancelTake();
  clearInterval(statusTimer);
  statusTimer = null;
  api("POST", "/api/recorder/close").catch(() => {});
  $("take-player").pause();
  showEditor(project);
}

// ---------- Microphones ----------

async function setUpMics() {
  const select = $("mic-select");
  try {
    const { mics } = await api("GET", "/api/mics");
    if (!mics.length) {
      select.replaceChildren(el("option", { textContent: "No microphone found" }));
      showMicWarning("No microphone found. Plug one in, then come back to this screen.");
      return;
    }
    const saved = localStorage.getItem(MIC_CHOICE_KEY);
    const chosen = mics.find((m) => m.name === saved) || mics.find((m) => m.default) || mics[0];
    select.replaceChildren(...mics.map((m) => el("option", {
      value: m.name, textContent: m.name + (m.default ? " (Mac default)" : ""), selected: m === chosen,
    })));
    await openMic(chosen.name);
  } catch (err) {
    showMicWarning("Couldn't use the microphone: " + err.message);
  }
}

async function openMic(name) {
  try {
    showMicWarning(null);
    await api("POST", "/api/recorder/open", { name });
    localStorage.setItem(MIC_CHOICE_KEY, name);
    micOpenedAt = Date.now();
  } catch (err) {
    showMicWarning("Couldn't open that microphone: " + err.message);
  }
}

function showMicWarning(text) {
  $("mic-warning").textContent = text || "";
  $("mic-warning").hidden = !text;
}

// ---------- Level meter and status ----------

async function pollStatus() {
  if (pollStatus.busy) return;  // don't pile up requests if one is slow
  pollStatus.busy = true;
  try {
    const status = await api("GET", "/api/recorder/status");
    drawMeter(status.level);
    // A mic that gives exact silence for over 2 seconds is almost always macOS blocking it.
    if (status.open && !status.heard_anything && Date.now() - micOpenedAt > 2000) {
      showMicWarning("No sound is coming from the microphone. macOS may be blocking it: open System Settings → " +
        "Privacy & Security → Microphone, turn on Terminal, then quit and restart Shorts Studio.");
    } else if (status.heard_anything && $("mic-warning").textContent.startsWith("No sound")) {
      showMicWarning(null);
    }
    if (recState === "recording") {
      $("rec-timer").textContent = formatDuration(status.elapsed_ms);
      if (status.full) {
        showError("That take reached the 10-minute limit, so it was stopped and saved.");
        stopTake();
      }
    }
  } catch {
    // The server may be shutting down; the next poll will try again.
  } finally {
    pollStatus.busy = false;
  }
}

function drawMeter(level) {
  // Show the level on a decibel scale (how loudness is usually measured): -60 dB is empty, 0 dB is full.
  const db = level > 0 ? 20 * Math.log10(level) : -60;
  const fill = Math.min(1, Math.max(0, (db + 60) / 60));
  const meter = $("meter-fill");
  meter.style.width = `${fill * 100}%`;
  meter.className = "meter-fill" + (db > -1 ? " hot" : db > -12 ? " good" : "");
}

// ---------- Drawing the screen ----------

function renderRecorder() {
  renderSectionList();
  const section = recSection();
  $("rec-section-title").textContent = section ? section.name : "This project has no sections yet";
  const lines = section ? scriptLines(section) : [];

  $("prompter").replaceChildren(...lines.map((text, i) => el("p", { className: "prompter-line", textContent: text })));
  if (section && !lines.length) {
    $("prompter").replaceChildren(el("p", { className: "muted",
      textContent: "This section has no script lines yet. Go back to the script and add some." }));
  }
  highlightLine();

  const take = section && takes[section.id];
  $("start-rec-btn").textContent = take ? "● Redo section" : "● Record";
  $("start-rec-btn").disabled = !lines.length;
  const index = project.sections.indexOf(section);
  $("next-section-btn").hidden = !take || index === project.sections.length - 1;

  $("take-info").hidden = !take;
  if (take) {
    const player = $("take-player");
    const src = `/api/projects/${encodeURIComponent(project.id)}/audio/${section.id}.wav?v=${encodeURIComponent(take.recorded)}`;
    if (player.getAttribute("src") !== src) player.src = src;  // ?v= makes a redo load the new take
    let details = `Recorded ✓ · ${formatDuration(take.duration_ms)}`;
    if (take.lines_reached < take.lines_total) details += ` · stopped at line ${take.lines_reached} of ${take.lines_total}`;
    if (take.script_changed) details += " · the script changed since, so redo it";
    $("take-details").textContent = details;
  } else {
    $("take-player").removeAttribute("src");
  }
}

function renderSectionList() {
  const busy = recState !== "idle";
  $("rec-section-list").replaceChildren(...project.sections.map((s) => {
    const take = takes[s.id];
    const mark = !take ? "" : take.script_changed ? " ⚠" : " ✓";
    return el("li", {}, [el("button", {
      className: "rec-section" + (s.id === recSectionId ? " selected" : "") + (take ? " recorded" : ""),
      textContent: s.name + mark,
      disabled: busy,
      onclick: () => { recSectionId = s.id; $("take-player").pause(); renderRecorder(); },
    })]);
  }));
}

function highlightLine() {
  const rows = $("prompter").querySelectorAll(".prompter-line");
  rows.forEach((row, i) => {
    row.classList.toggle("current", recState === "recording" && i === recLine);
    row.classList.toggle("done", recState === "recording" && i < recLine);
  });
  const target = recState === "recording" ? rows[recLine] : rows[0];
  if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
}

function setRecState(state) {
  recState = state;
  $("controls-idle").hidden = state !== "idle";
  $("controls-recording").hidden = state !== "recording";
  $("countdown").hidden = state !== "countdown";
  $("rec-back-btn").disabled = state === "recording";
  $("mic-select").disabled = state !== "idle";
  document.body.classList.toggle("is-recording", state === "recording");
  renderSectionList();
}

// ---------- Recording ----------

function startCountdown() {
  const section = recSection();
  if (!section || !scriptLines(section).length) return;
  $("take-player").pause();
  document.activeElement.blur();  // so Space doesn't also "click" a focused button
  setRecState("countdown");
  let n = 3;
  $("countdown").textContent = n;
  countdownTimer = setInterval(() => {
    n -= 1;
    if (n > 0) { $("countdown").textContent = n; return; }
    clearInterval(countdownTimer);
    beginTake();
  }, 1000);
}

async function beginTake() {
  try {
    await api("POST", "/api/recorder/start", { project_id: project.id, section_id: recSectionId });
    recLine = 0;
    $("rec-timer").textContent = "0:00";
    setRecState("recording");
    highlightLine();
  } catch (err) {
    setRecState("idle");
    showError("Couldn't start recording: " + err.message);
  }
}

async function nextLine() {
  if (recState !== "recording") return;
  const lastLine = scriptLines(recSection()).length - 1;
  if (recLine >= lastLine) return stopTake();  // Space on the last line means "done"
  recLine += 1;
  highlightLine();  // move the highlight straight away; Python stamps the exact time
  try {
    const result = await api("POST", "/api/recorder/next-line");
    if (result.line !== recLine) { recLine = result.line; highlightLine(); }
  } catch (err) {
    showError("Couldn't mark the next line: " + err.message);
  }
}

async function stopTake() {
  if (recState !== "recording") return;
  setRecState("saving");
  try {
    await api("POST", "/api/recorder/stop");
    await loadTakes();
  } catch (err) {
    showError("Couldn't save the recording: " + err.message);
  }
  setRecState("idle");
  renderRecorder();
}

async function cancelTake() {
  clearInterval(countdownTimer);
  if (recState === "recording") await api("POST", "/api/recorder/cancel").catch(() => {});
  setRecState("idle");
  renderRecorder();
}

function goToNextSection() {
  const index = project.sections.findIndex((s) => s.id === recSectionId);
  if (index < project.sections.length - 1) {
    recSectionId = project.sections[index + 1].id;
    $("take-player").pause();
    renderRecorder();
  }
}

// ---------- Keyboard ----------

document.addEventListener("keydown", (e) => {
  if ($("record-view").hidden) return;
  if (recState === "recording") {
    if (e.key === " " || e.key === "ArrowRight") {
      e.preventDefault();
      if (!e.repeat) nextLine();  // holding the key down counts once
    } else if (e.key === "Escape") {
      e.preventDefault();
      cancelTake();
    }
  } else if (recState === "countdown") {
    e.preventDefault();
    if (e.key === "Escape") cancelTake();
  }
});

// ---------- Buttons ----------

$("rec-back-btn").onclick = leaveRecorder;
$("start-rec-btn").onclick = startCountdown;
$("next-section-btn").onclick = goToNextSection;
$("next-line-btn").onclick = (e) => { e.currentTarget.blur(); nextLine(); };
$("stop-rec-btn").onclick = () => stopTake();
$("cancel-rec-btn").onclick = () => cancelTake();
$("mic-select").onchange = (e) => openMic(e.target.value);

// If the window closes mid-take, tell Python to let go of the microphone.
window.addEventListener("pagehide", () => {
  if (!$("record-view").hidden) fetch("/api/recorder/close", { method: "POST", keepalive: true });
});
