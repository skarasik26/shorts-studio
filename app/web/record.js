// Shorts Studio: the teleprompter / recorder screen.
// Python does the real recording. This page shows the script, moves the word highlight along at
// your chosen speed, and shows the mic level. The highlight is only a reading aid: caption timing
// comes from your recorded voice later (M4), so nothing about the scroll is sent to Python.
// Each saved take is then cleaned by Python (M3), and the player can switch Before / After.
// Then Python times every word from your voice (M4). The "Timing check" lights up the script's words
// as the After version plays, and clicking a word plays from there.
// It uses helpers from app.js: $, el, api, showError, project, takes, loadTakes, formatDuration.

let recSectionId = null;   // the section shown in the teleprompter
let recState = "idle";     // "idle" → "countdown" → "recording" → back to "idle"
let statusTimer = null;    // asks Python for the mic level several times a second
let countdownTimer = null;
let micOpenedAt = 0;
let savedMic = null;       // the microphone picked last time (null: the Mac's default)
let listenTo = "after";    // which version the player plays: "before" (as recorded) or "after" (cleaned)
const cleaning = new Set();  // sections being cleaned right now
const cleanFailed = {};      // section id → the take that couldn't be cleaned, so it isn't retried in a loop
const timings = {};          // section id → { key, info }: the word times Python measured (M4)
const timingBusy = new Set();  // sections being timed right now
const timingFailed = {};     // section id → the key that couldn't be timed, so it isn't retried in a loop
let playbackFrame = 0;       // the pending animation frame of the Timing check highlight

// The auto-scroll ("pacer"). `pos` counts words read so far, with a fraction: 3.5 means halfway
// through the 4th word. Each animation frame adds (time passed × words per minute).
let wpm = 150;
const pacer = {
  words: [],       // every word on screen, in order: { el: its <span>, line: which line it's on }
  lineStarts: [],  // the index (in `words`) of each line's first word
  pos: 0,
  paused: false,
  lastTick: 0,     // when the previous animation frame ran (ms)
  frame: 0,        // the pending animation frame, so it can be cancelled
  shown: null,     // the word index currently drawn, to skip redrawing when nothing changed
  endedAt: null,   // when the highlight passed the last word (for the auto-stop)
};
// How long to keep recording after the highlight passes the last word. You read a little behind the
// highlight, so this must cover your last word. 0.25 s cut it off; the extra silence costs nothing
// because cleanup (M3) trims silence at the end of every take.
const AUTO_STOP_DELAY_MS = 1000;

function recSection() {
  return project.sections.find((s) => s.id === recSectionId);
}

function scriptLines(section) {
  return section.lines.map((l) => l.trim()).filter(Boolean);  // the same tidy-up Python does when saving
}

// ---------- Opening and leaving the screen ----------

async function hideTip() {
  const tip = projectTip();
  if (!tip) return;
  try {
    Object.assign(tip, await api("PUT", `/api/projects/${encodeURIComponent(project.id)}/tip`, { hidden: true }));
  } catch (err) {
    showError("Couldn't hide the tip: " + err.message);
    return;
  }
  $("tip-box").hidden = true;
  document.querySelectorAll(".prompter-line.tip-line").forEach((row) => row.classList.remove("tip-line"));
}

async function showRecorder() {
  showView("record");
  $("rec-project-name").textContent = project.name;
  await loadTakes();
  // Start on the first section that isn't recorded yet (or the first one).
  const firstToDo = project.sections.find((s) => !takes[s.id]) || project.sections[0];
  recSectionId = firstToDo ? firstToDo.id : null;
  await loadSettings();
  await loadProjectSettings();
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
  // The mic you picked last time is remembered by Python (see loadSettings).
  const select = $("mic-select");
  try {
    const { mics } = await api("GET", "/api/mics");
    if (!mics.length) {
      select.replaceChildren(el("option", { textContent: "No microphone found" }));
      showMicWarning("No microphone found. Plug one in, then come back to this screen.");
      return;
    }
    const chosen = mics.find((m) => m.name === savedMic) || mics.find((m) => m.default) || mics[0];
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
    await api("POST", "/api/recorder/open", { name });  // Python also remembers this choice
    savedMic = name;
    micOpenedAt = Date.now();
  } catch (err) {
    showMicWarning("Couldn't open that microphone: " + err.message);
  }
}

function showMicWarning(text) {
  $("mic-warning").textContent = text || "";
  $("mic-warning").hidden = !text;
}

// ---------- Settings remembered by Python between sessions: speed and mic ----------
// (Not the page's own browser storage: the app gets a new local port each launch,
// and the page's storage is tied to that port, so it would be forgotten.)

async function loadSettings() {
  try {
    const settings = await api("GET", "/api/settings");
    setSpeed(settings.teleprompter_wpm);
    savedMic = settings.mic;
  } catch {
    setSpeed(wpm);  // keep the current speed if settings can't be read
  }
}

function setSpeed(value) {
  wpm = Number(value);
  $("wpm-slider").value = wpm;
  $("wpm-value").textContent = `${wpm} words/min`;
}

async function saveSpeed() {
  try {
    const settings = await api("PUT", "/api/settings", { teleprompter_wpm: wpm });
    setSpeed(settings.teleprompter_wpm);
  } catch (err) {
    showError("Couldn't save the speed: " + err.message);
  }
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

  // Each line becomes a paragraph, and each word in it a <span> the pacer can highlight.
  pacer.words = [];
  pacer.lineStarts = [];
  const rows = lines.map((text, lineIndex) => {
    const row = el("p", { className: "prompter-line" });
    pacer.lineStarts.push(pacer.words.length);
    text.split(/\s+/).forEach((word, i) => {
      if (i > 0) row.append(" ");
      const index = pacer.words.length;
      const span = el("span", { className: "word", textContent: word, onclick: () => playFromWord(index) });
      row.append(span);
      pacer.words.push({ el: span, line: lineIndex });
    });
    return row;
  });
  // An auto-made project's "make it yours" tip (M10): a box above the script and an outline on its line.
  const tip = projectTip();
  const showTip = Boolean(section && tip && !tip.hidden && tip.section === section.id && rows[tip.line]);
  $("tip-box").hidden = !showTip;
  if (showTip) {
    $("tip-text").textContent = `✎ Make it yours: ${tip.text}`;
    rows[tip.line].classList.add("tip-line");
  }
  $("prompter").replaceChildren(...rows);
  if (section && !lines.length) {
    $("prompter").replaceChildren(el("p", { className: "muted",
      textContent: "This section has no script lines yet. Go back to the script and add some." }));
  }
  pacer.shown = null;
  showPosition();

  const take = section && takes[section.id];
  $("start-rec-btn").textContent = take ? "● Redo section" : "● Record";
  $("start-rec-btn").disabled = !lines.length;
  const index = project.sections.indexOf(section);
  $("next-section-btn").hidden = !take || index === project.sections.length - 1;

  $("take-info").hidden = !take;
  if (take) {
    showTake(section, take);
  } else {
    $("take-player").removeAttribute("src");
  }
}

// ---------- The recorded take: Before / After, and its cleanup (M3) ----------

function showTake(section, take) {
  let details = `Recorded ✓ · ${formatDuration(take.duration_ms)}`;
  if (take.script_changed) details += " · the script changed since, so redo it";
  $("take-details").textContent = details;

  // `take.cleaned` is null when there's no cleaned version yet, or it's out of date
  // (a new take, or the "Shorten long pauses" setting changed). Then make one now.
  const cleaned = take.cleaned;
  const failed = cleanFailed[section.id] === take.recorded;
  if (!cleaned && !failed && !cleaning.has(section.id)) cleanSection(section.id);

  const playAfter = listenTo === "after" && cleaned;
  $("before-btn").classList.toggle("on", !playAfter);
  $("after-btn").classList.toggle("on", Boolean(playAfter));
  $("after-btn").disabled = !cleaned;
  if (cleaned) {
    const shortened = cleaned.pauses_shortened;
    $("cleanup-details").textContent =
      `Length ${formatSeconds(cleaned.original_ms)} → ${formatSeconds(cleaned.cleaned_ms)}` +
      ` · Loudness ${formatLufs(cleaned.loudness_before)} → ${formatLufs(cleaned.loudness_after)} LUFS (videos aim for −14)` +
      (shortened ? ` · ${shortened} long pause${shortened > 1 ? "s" : ""} shortened` : "");
  } else {
    $("cleanup-details").textContent = failed
      ? "This take couldn't be cleaned (see the message above). Try recording it again."
      : "Cleaning up the audio…";
  }

  showTiming(section, cleaned, Boolean(playAfter));

  // ?v= changes whenever the file does, so the player never plays a remembered old version.
  const base = `/api/projects/${encodeURIComponent(project.id)}`;
  $("take-player").dataset.after = playAfter ? "yes" : "";
  setPlayerSource(section.id, playAfter
    ? `${base}/cleaned/${section.id}.wav?v=${encodeURIComponent(cleaned.cleaned + cleaned.shorten_pauses)}`
    : `${base}/audio/${section.id}.wav?v=${encodeURIComponent(take.recorded)}`);
}

function setPlayerSource(sectionId, src) {
  const player = $("take-player");
  if (player.getAttribute("src") === src) return;
  // Switching Before ↔ After on the same section carries on from about the same moment, so you can compare.
  const sameSection = player.dataset.section === sectionId;
  const at = sameSection ? player.currentTime : 0;
  const wasPlaying = sameSection && !player.paused;
  player.dataset.section = sectionId;
  player.src = src;
  if (at || wasPlaying) {
    player.addEventListener("loadedmetadata", () => {
      player.currentTime = Math.min(at, player.duration || at);
      if (wasPlaying) player.play().catch(() => {});
    }, { once: true });
  }
}

function chooseVersion(which) {
  listenTo = which;
  const section = recSection();
  if (section && takes[section.id]) showTake(section, takes[section.id]);
}

async function cleanSection(sectionId) {
  cleaning.add(sectionId);
  try {
    const info = await api("POST", `/api/projects/${encodeURIComponent(project.id)}/cleanup/${sectionId}`);
    const take = takes[sectionId];
    if (take && info.source_recorded === take.recorded) take.cleaned = info;  // ignore it if a newer take came in meanwhile
  } catch (err) {
    if (takes[sectionId]) cleanFailed[sectionId] = takes[sectionId].recorded;
    showError("Couldn't clean the audio: " + err.message);
  } finally {
    cleaning.delete(sectionId);
  }
  if (sectionId === recSectionId && recState === "idle" && !$("record-view").hidden) renderRecorder();
}

async function loadProjectSettings() {
  try {
    const settings = await api("GET", `/api/projects/${encodeURIComponent(project.id)}/settings`);
    $("shorten-pauses").checked = settings.shorten_pauses;
  } catch (err) {
    showError("Couldn't load this project's settings: " + err.message);
  }
}

async function saveShortenPauses(on) {
  try {
    await api("PUT", `/api/projects/${encodeURIComponent(project.id)}/settings`, { shorten_pauses: on });
    await loadTakes();  // cleaned versions made with the old setting now count as out of date...
    renderRecorder();   // ...so the section on screen is cleaned again right away (others when you open them)
  } catch (err) {
    $("shorten-pauses").checked = !on;
    showError("Couldn't save the setting: " + err.message);
  }
}

// ---------- Timing check (M4): words lit up in time with your voice ----------

// The saved timing belongs to one cleaned version and one version of the script lines.
function timingKey(section, cleaned) {
  return cleaned ? cleaned.cleaned + "|" + JSON.stringify(scriptLines(section)) : null;
}

// The word times for this section, if they're up to date and fit the words on screen.
function currentTiming(section) {
  const take = section && takes[section.id];
  const key = take && timingKey(section, take.cleaned);
  const saved = key && timings[section.id];
  if (!saved || saved.key !== key || saved.info.words.length !== pacer.words.length) return null;
  return saved.info;
}

function showTiming(section, cleaned, playingAfter) {
  const key = timingKey(section, cleaned);
  const info = currentTiming(section);
  const failed = key && timingFailed[section.id] === key;
  if (key && !info && !failed && !timingBusy.has(section.id)) timeSection(section, key);

  // Mark the words Whisper didn't clearly hear: their times are estimates.
  pacer.words.forEach((w, i) => {
    const word = info && info.words[i];
    w.el.classList.toggle("guessed", Boolean(word && !word.heard));
    w.el.title = !word ? "" : !word.heard ? "Not clearly heard: this time is an estimate"
      : word.heard_as ? `Heard as “${word.heard_as}”` : "";
  });
  $("prompter").classList.toggle("timing", Boolean(info));

  let text = "";
  if (info) {
    const guessed = info.words_total - info.words_heard;
    text = `Timing check: ${info.words_heard} of ${info.words_total} words heard` +
      (guessed ? ` (dotted words are estimated)` : "") +
      (playingAfter ? ". Press play, or click any word to play from there." :
        ". The words light up while the After version plays; click any word to hear it.");
  } else if (failed) {
    text = "The words couldn't be timed (see the message above). Try recording it again.";
  } else if (key) {
    text = "Timing the words from your voice… (the first time after launching takes a little longer)";
  }
  $("timing-details").textContent = text;
  drawPlayback();
}

async function timeSection(section, key) {
  timingBusy.add(section.id);
  try {
    const info = await api("POST", `/api/projects/${encodeURIComponent(project.id)}/timing/${section.id}`);
    timings[section.id] = { key, info };
  } catch (err) {
    timingFailed[section.id] = key;
    showError("Couldn't time the words: " + err.message);
  } finally {
    timingBusy.delete(section.id);
  }
  if (section.id === recSectionId && recState === "idle" && !$("record-view").hidden) renderRecorder();
}

// Click a word: play the After version from just before that word.
function playFromWord(index) {
  if (recState !== "idle") return;
  const section = recSection();
  const info = currentTiming(section);
  if (!info) return;
  const player = $("take-player");
  const play = () => {
    player.currentTime = Math.max(0, info.words[index].start - 0.05);
    player.play().catch(() => {});
  };
  if (player.dataset.after !== "yes") {
    // Switch to After first (the word times belong to the cleaned audio), then jump once it's loaded.
    player.pause();
    player.dataset.section = "";  // start fresh rather than carrying on from the Before position
    chooseVersion("after");
    player.addEventListener("loadedmetadata", play, { once: true });
  } else if (player.readyState >= 1) {
    play();
  } else {
    player.addEventListener("loadedmetadata", play, { once: true });
  }
}

// Light up the word being said at the player's current moment (only for the After version).
function drawPlayback() {
  const player = $("take-player");
  const section = recSection();
  const info = recState === "idle" && player.dataset.after === "yes" &&
    player.dataset.section === recSectionId ? currentTiming(section) : null;
  const t = player.currentTime;
  const started = info && (t > 0 || !player.paused);
  // The word being said: the last one that has started. It stays lit through short pauses, until the next word.
  let now = -1;
  if (started) {
    info.words.forEach((w, i) => { if (w.start <= t) now = i; });
    if (now >= 0 && now === info.words.length - 1 && t > info.words[now].end + 0.5) now = info.words.length;
  }
  pacer.words.forEach((w, i) => {
    w.el.classList.toggle("spoken", Boolean(started) && i < now);
    w.el.classList.toggle("speaking", Boolean(started) && i === now);
  });
  const line = started && now >= 0 && now < pacer.words.length ? pacer.words[now].line : -1;
  const rows = $("prompter").querySelectorAll(".prompter-line");
  rows.forEach((row, i) => {
    if (recState !== "idle") return;
    row.classList.toggle("current", i === line);
  });
  if (line >= 0 && line !== drawPlayback.line && rows[line]) rows[line].scrollIntoView({ behavior: "smooth", block: "center" });
  drawPlayback.line = line;
}

function playbackLoop() {
  drawPlayback();
  playbackFrame = $("take-player").paused ? 0 : requestAnimationFrame(playbackLoop);
}

$("take-player").addEventListener("play", () => { cancelAnimationFrame(playbackFrame); playbackLoop(); });
$("take-player").addEventListener("pause", drawPlayback);
$("take-player").addEventListener("seeked", drawPlayback);
$("take-player").addEventListener("emptied", drawPlayback);

// 15400 ms → "0:15.4"
function formatSeconds(ms) {
  const tenths = Math.round(ms / 100);
  return `${Math.floor(tenths / 600)}:${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}`;
}

function formatLufs(value) {
  return value.toFixed(1).replace("-", "−");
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

// ---------- The pacer: moving the highlight at a steady pace ----------

function startPacer() {
  pacer.pos = 0;
  pacer.paused = false;
  pacer.shown = null;
  pacer.endedAt = null;
  pacer.lastTick = performance.now();
  cancelAnimationFrame(pacer.frame);
  pacer.frame = requestAnimationFrame(tickPacer);
  showPosition();
}

function stopPacer() {
  cancelAnimationFrame(pacer.frame);
  pacer.paused = false;
}

function tickPacer(now) {
  if (recState !== "recording") return;
  // Cap each step at half a second, so if the Mac briefly stops drawing the page
  // (e.g. the window was hidden) the highlight doesn't leap ahead when it comes back.
  const passedMs = Math.min(now - pacer.lastTick, 500);
  pacer.lastTick = now;
  if (!pacer.paused) {
    pacer.pos = Math.min(pacer.words.length, pacer.pos + passedMs * wpm / 60000);
  }
  showPosition();

  // Past the last word: wait a moment so your last word isn't cut off, then stop and save.
  // Pausing (Space) or nudging back (←/↑) during that moment cancels the auto-stop.
  const atEnd = pacer.pos >= pacer.words.length && !pacer.paused;
  pacer.endedAt = atEnd ? (pacer.endedAt ?? now) : null;
  if (atEnd && now - pacer.endedAt >= AUTO_STOP_DELAY_MS) {
    stopTake();
    return;
  }
  pacer.frame = requestAnimationFrame(tickPacer);
}

function togglePause() {
  if (recState !== "recording") return;
  pacer.paused = !pacer.paused;
  pacer.shown = null;  // redraw, so the "Paused" badge updates
  showPosition();
}

// Move the highlight by whole words (+1 / -1). It then carries on from the start of that word.
function nudgeWord(step) {
  if (recState !== "recording") return;
  pacer.pos = Math.max(0, Math.min(pacer.words.length, Math.floor(pacer.pos) + step));
  showPosition();
}

// Move the highlight to the start of the next line (+1), or back (-1): to the start of
// the current line, or to the previous line if it's already at the start of this one.
function nudgeLine(step) {
  if (recState !== "recording" || !pacer.words.length) return;
  const now = Math.min(Math.floor(pacer.pos), pacer.words.length - 1);
  const line = pacer.words[now].line;
  if (step > 0) {
    pacer.pos = line + 1 < pacer.lineStarts.length ? pacer.lineStarts[line + 1] : pacer.words.length;
  } else {
    const lineStart = pacer.lineStarts[line];
    pacer.pos = Math.floor(pacer.pos) > lineStart ? lineStart : pacer.lineStarts[Math.max(0, line - 1)];
  }
  showPosition();
}

// Draw the highlight where the pacer is. Before and after recording, nothing is highlighted.
function showPosition() {
  const recording = recState === "recording";
  const total = pacer.words.length;
  const now = recording ? Math.min(Math.floor(pacer.pos), total) : -1;  // `total` means "finished"
  if (now === pacer.shown) return;
  const previousLine = pacer.shown !== null && pacer.shown >= 0 && total
    ? pacer.words[Math.min(pacer.shown, total - 1)].line : null;
  pacer.shown = now;

  const currentLine = !recording || !total ? -1 : now < total ? pacer.words[now].line : total && pacer.words[total - 1].line + 1;
  pacer.words.forEach((w, i) => {
    w.el.classList.toggle("read", recording && i < now);
    w.el.classList.toggle("now", recording && i === now);
  });
  const rows = $("prompter").querySelectorAll(".prompter-line");
  rows.forEach((row, i) => {
    row.classList.toggle("current", recording && i === currentLine);
    row.classList.toggle("done", recording && i < currentLine);
  });

  // Badge: paused, or reached the end.
  const badge = $("pace-badge");
  if (recording && now >= total && pacer.paused) {
    badge.textContent = "End of section · held open · Enter to save";
  } else if (recording && now >= total) {
    badge.textContent = "End of section · saving…";
  } else if (recording && pacer.paused) {
    badge.textContent = "Paused · Space to resume";
  } else {
    badge.textContent = "";
  }
  badge.hidden = !badge.textContent;
  $("pause-btn").firstChild.textContent = pacer.paused ? "Resume " : "Pause ";

  // Keep the current line in the middle of the screen; scroll only when the line changes.
  const lineNow = recording && total ? pacer.words[Math.min(now, total - 1)].line : 0;
  if (lineNow !== previousLine && rows[lineNow]) rows[lineNow].scrollIntoView({ behavior: "smooth", block: "center" });
}

function setRecState(state) {
  recState = state;
  $("controls-idle").hidden = state !== "idle";
  $("controls-recording").hidden = state !== "recording";
  $("countdown").hidden = state !== "countdown";
  $("rec-back-btn").disabled = state === "recording";
  $("mic-select").disabled = state !== "idle";
  $("shorten-pauses").disabled = state !== "idle";
  document.body.classList.toggle("is-recording", state === "recording");
  if (state !== "recording") stopPacer();
  if (state !== "idle") {  // the Timing check is only for listening back, never while recording
    $("prompter").classList.remove("timing");
    pacer.words.forEach((w) => w.el.classList.remove("spoken", "speaking"));
  }
  renderSectionList();
  showPosition();
}

// ---------- Recording ----------

function startCountdown() {
  const section = recSection();
  if (!section || !scriptLines(section).length) return;
  $("take-player").pause();
  $("take-player").dataset.section = "";  // the new take starts playing from its beginning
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
    $("rec-timer").textContent = "0:00";
    setRecState("recording");
    startPacer();
  } catch (err) {
    setRecState("idle");
    showError("Couldn't start recording: " + err.message);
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

const RECORDING_KEYS = {
  " ": togglePause,
  ArrowRight: () => nudgeWord(+1),
  ArrowLeft: () => nudgeWord(-1),
  ArrowDown: () => nudgeLine(+1),
  ArrowUp: () => nudgeLine(-1),
  Enter: () => stopTake(),
  Escape: () => cancelTake(),
};

document.addEventListener("keydown", (e) => {
  if ($("record-view").hidden) return;
  if (recState === "recording") {
    const action = RECORDING_KEYS[e.key];
    if (!action) return;
    e.preventDefault();  // stops Space/arrows from scrolling the page or moving the speed slider
    const repeatable = e.key.startsWith("Arrow");  // holding an arrow keeps nudging; Space/Enter count once
    if (!e.repeat || repeatable) action();
  } else if (recState === "countdown") {
    e.preventDefault();
    if (e.key === "Escape") cancelTake();
  }
});

// ---------- Buttons ----------

// Buttons lose focus after a click, so a later Space press can't "click" them again.
function onClick(id, action) {
  $(id).onclick = (e) => { e.currentTarget.blur(); action(); };
}

onClick("rec-back-btn", leaveRecorder);
onClick("start-rec-btn", startCountdown);
onClick("next-section-btn", goToNextSection);
onClick("pause-btn", togglePause);
onClick("back-word-btn", () => nudgeWord(-1));
onClick("fwd-word-btn", () => nudgeWord(+1));
onClick("stop-rec-btn", stopTake);
onClick("cancel-rec-btn", cancelTake);
onClick("before-btn", () => chooseVersion("before"));
onClick("after-btn", () => chooseVersion("after"));
onClick("tip-close-btn", hideTip);
$("shorten-pauses").onchange = (e) => { e.target.blur(); saveShortenPauses(e.target.checked); };
$("mic-select").onchange = (e) => openMic(e.target.value);
$("wpm-slider").oninput = (e) => setSpeed(e.target.value);       // changes the pace at once, even mid-take
$("wpm-slider").onchange = (e) => { e.target.blur(); saveSpeed(); };  // saved when you let go

// If the window closes mid-take, tell Python to let go of the microphone.
window.addEventListener("pagehide", () => {
  if (!$("record-view").hidden) fetch("/api/recorder/close", { method: "POST", keepalive: true });
});
