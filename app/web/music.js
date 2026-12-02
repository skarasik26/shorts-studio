// Shorts Studio: the Music screen (M5).
// Pick a generated track or one from the music/ folder, set the volume, and hear the full mix:
// your cleaned voice for every recorded section with the music ducking under it.
// Every change is saved straight away, and the preview is remade a moment later.

let musicState = null;   // {source, seed, file, volume, track, files, folder}
let mixTimer = null;
let mixRequest = 0;      // counts mix requests, so an older one finishing late can't overwrite a newer one

function projectApi(path) {
  return `/api/projects/${encodeURIComponent(project.id)}${path}`;
}

async function showMusic() {
  showView("music");
  $("music-project-name").textContent = project.name;
  $("mix-player").removeAttribute("src");
  $("mix-status").textContent = "";
  $("mix-missing").hidden = true;
  try {
    musicState = await api("GET", projectApi("/music"));
  } catch (err) {
    showError("Couldn't load the music settings: " + err.message);
    return;
  }
  renderMusic();
  makeMix();
}

function leaveMusic() {
  clearTimeout(mixTimer);
  mixRequest++;  // any mix still on its way is no longer wanted
  $("mix-player").pause();
  showEditor(project);
}

function renderMusic() {
  const s = musicState;
  const fromFile = s.source === "file";
  $("source-generated").classList.toggle("on", !fromFile);
  $("source-file").classList.toggle("on", fromFile);
  $("generated-options").hidden = fromFile;
  $("file-options").hidden = !fromFile;

  $("track-name").textContent = `Track ${s.seed}`;
  $("track-description").textContent = s.track;

  const select = $("music-file-select");
  select.replaceChildren(...s.files.map((name) => el("option", { value: name, textContent: name })));
  if (s.file && !s.files.includes(s.file)) {
    select.prepend(el("option", { value: s.file, textContent: `${s.file} (missing from the folder)`, disabled: true }));
  }
  select.value = s.file || "";
  select.closest(".field").hidden = s.files.length === 0;
  $("no-music-files").hidden = s.files.length > 0;
  $("music-folder").textContent = s.folder;

  $("volume-slider").value = s.volume;
  $("volume-value").textContent = s.volume === 0 ? "Off" : `${s.volume}%`;
}

async function saveMusic(changes) {
  try {
    musicState = await api("PUT", projectApi("/music"), changes);
    renderMusic();
    scheduleMix();
  } catch (err) {
    showError("Couldn't save the music choice: " + err.message);
  }
}

async function chooseSource(source) {
  if (source === musicState.source) return;
  if (source === "file") {
    musicState = await api("GET", projectApi("/music"));  // the folder may have new files
    const file = musicState.files.includes(musicState.file) ? musicState.file : musicState.files[0];
    if (!file) {
      // Nothing to pick yet: show the folder tip, but keep mixing with the generated track.
      musicState.source = "file";
      renderMusic();
      return;
    }
    return saveMusic({ source: "file", file });
  }
  saveMusic({ source: "generated" });
}

async function newTrack() {
  try {
    musicState = await api("POST", projectApi("/music/new-track"));
    renderMusic();
    scheduleMix(0);
  } catch (err) {
    showError("Couldn't make a new track: " + err.message);
  }
}

async function refreshMusicFiles() {
  const wasShowingFiles = musicState.source === "file";
  musicState = await api("GET", projectApi("/music"));
  if (wasShowingFiles && musicState.source !== "file" && musicState.files.length) {
    return saveMusic({ source: "file", file: musicState.files[0] });
  }
  if (wasShowingFiles) musicState.source = "file";
  renderMusic();
}

// ---------- The full-mix preview ----------

function scheduleMix(delay = 500) {
  clearTimeout(mixTimer);
  $("mix-status").textContent = "Mixing…";
  mixTimer = setTimeout(makeMix, delay);
}

async function makeMix() {
  const request = ++mixRequest;
  const player = $("mix-player");
  const wasPlaying = !player.paused;
  const position = player.currentTime || 0;
  $("mix-status").textContent = "Mixing… (the first time, this also cleans any sections that need it)";
  try {
    const info = await api("POST", projectApi("/mix"));
    if (request !== mixRequest) return;  // a newer change is already being mixed
    // The ?v= part makes the player fetch the new file instead of one it remembers.
    player.src = projectApi(`/mix.wav?v=${encodeURIComponent(info.mixed)}`);
    player.addEventListener("loadedmetadata", () => {
      // Carry on from the same moment, so you can hear what the change did.
      player.currentTime = Math.min(position, player.duration || 0);
      if (wasPlaying) player.play();
    }, { once: true });
    $("mix-status").textContent = `Full mix: ${formatDuration(info.duration_ms)} · ` +
      (info.music.volume === 0 ? "music off" : `music: ${info.track}`);
    const missing = info.missing.map((s) => s.name);
    $("mix-missing").hidden = missing.length === 0;
    $("mix-missing").textContent = missing.length
      ? `Not recorded yet, so left out of the preview: ${missing.join(", ")}.`
      : "";
  } catch (err) {
    if (request !== mixRequest) return;
    player.removeAttribute("src");
    $("mix-status").textContent = "";
    $("mix-missing").hidden = false;
    $("mix-missing").textContent = err.message;
  }
}

// ---------- Buttons ----------

$("music-back-btn").onclick = leaveMusic;
$("source-generated").onclick = () => chooseSource("generated");
$("source-file").onclick = () => chooseSource("file");
$("new-track-btn").onclick = newTrack;
$("refresh-music-btn").onclick = refreshMusicFiles;
$("music-file-select").onchange = (e) => saveMusic({ source: "file", file: e.target.value });
$("volume-slider").oninput = (e) => {
  const value = Number(e.target.value);
  $("volume-value").textContent = value === 0 ? "Off" : `${value}%`;
};
$("volume-slider").onchange = (e) => saveMusic({ volume: Number(e.target.value) });
