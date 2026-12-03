// Shorts Studio: themes and brand settings on the Render screen (M7).
// - Theme picker: the ready-made themes and your own; picking one saves it for this project.
// - "My brand" palette editor: a color for every part of the video, a live preview on your own
//   video, and Save, which keeps it as a theme of your own in projects/_themes/.
// - Brand settings: caption size and height, the same for every project.

let themes = [];          // [{id, name, description, custom, colors: {background: "#RRGGBB", ...}, motion, vary}]
let brandSettings = null; // {caption_size, caption_position}
let editingTheme = null;  // the theme id being edited in the palette editor, or null for a new one
let palettePreviewTimer = null;
let palettePreviewUrl = null;
let brandTimer = null;

// What each theme color paints, in plain words, in the order the editor shows them.
const COLOR_LABELS = {
  background: "Background",
  glow_1: "Glow 1",
  glow_2: "Glow 2",
  glow_3: "Glow 3",
  text: "Text: titles and captions",
  accent: "Accent: the spoken word, #N, the bar",
  muted: "Soft text and the empty bar",
  card_surface: "Cards",
  card_border: "Card edges",
  success: "Success: ticks and right answers",
  outline: "Caption outline",
};
const BRAND_DEFAULTS = { caption_size: 78, caption_position: 1500 };

// ---------- Theme picker ----------

async function loadThemes() {
  try {
    themes = (await api("GET", "/api/themes")).themes;
  } catch (err) {
    showError("Couldn't load the themes: " + err.message);
    themes = [];
  }
  renderThemePicker();
}

function renderThemePicker() {
  const current = videoSettings ? videoSettings.theme : "default";
  $("theme-picker").replaceChildren(...themes.map((t) => el("button", {
    className: "theme-chip" + (t.id === current ? " on" : ""),
    title: t.description,
    onclick: () => pickTheme(t.id),
  }, [
    el("span", { className: "theme-swatches" },
      ["background", "glow_1", "glow_2", "accent"].map((key) => el("i", { style: `background:${t.colors[key]}` }))),
    el("span", { textContent: t.name + (t.custom ? " ★" : "") }),
  ])));
  const chosen = themes.find((t) => t.id === current);
  $("edit-palette-btn").hidden = !(chosen && chosen.custom);
}

async function pickTheme(id) {
  await saveVideoSettings({ theme: id });  // render.js; also redraws the preview
  renderThemePicker();
  loadVariety();  // the theme is part of the video's fingerprint
}

// ---------- The palette editor ----------

function openPalette(theme) {
  // A new palette starts from the theme the project uses now; "Edit" opens your own theme as saved.
  const current = themes.find((t) => t.id === (videoSettings && videoSettings.theme)) || themes[0];
  const start = theme || current;
  editingTheme = theme ? theme.id : null;
  $("palette-title").textContent = theme ? `Edit “${theme.name}”` : "New palette";
  $("palette-name").value = theme ? theme.name : "My brand";
  $("palette-delete-btn").hidden = !theme;
  $("palette-colors").replaceChildren(...Object.entries(COLOR_LABELS).map(([key, label]) => el("label", {
    className: "palette-color",
  }, [
    el("input", { type: "color", value: start ? start.colors[key].toLowerCase() : "#000000",
                  oninput: () => showPalettePreview(), id: `palette-${key}` }),
    el("span", { textContent: label }),
  ])));
  $("palette-vary-glows").checked = start ? start.vary.glows : true;
  $("palette-vary-motion").checked = start ? start.vary.motion : true;
  $("palette-motion").value = start ? start.motion : "drift";
  $("palette-dialog").showModal();
  showPalettePreview(0);
}

function paletteData() {
  const colors = {};
  for (const key of Object.keys(COLOR_LABELS)) colors[key] = $(`palette-${key}`).value.toUpperCase();
  return {
    name: $("palette-name").value.trim() || "My brand",
    colors,
    motion: $("palette-motion").value,
    vary_glows: $("palette-vary-glows").checked,
    vary_motion: $("palette-vary-motion").checked,
  };
}

// The same moment as the Render page's preview, drawn in the colors being picked (not saved yet).
function showPalettePreview(delay = 250) {
  clearTimeout(palettePreviewTimer);
  palettePreviewTimer = setTimeout(async () => {
    if (!renderTimeline || !renderTimeline.sections.length) {
      $("palette-preview-status").textContent = "Record a section to see your colors on your video.";
      return;
    }
    $("palette-preview-status").textContent = "Drawing…";
    try {
      const response = await fetch(projectApi(`/theme-preview.jpg?t=${$("preview-slider").value}`), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(paletteData()),
      });
      if (!response.ok) throw new Error((await response.json()).detail || response.statusText);
      if (palettePreviewUrl) URL.revokeObjectURL(palettePreviewUrl);
      palettePreviewUrl = URL.createObjectURL(await response.blob());
      $("palette-preview-image").src = palettePreviewUrl;
      $("palette-preview-status").textContent = "";
    } catch (err) {
      $("palette-preview-status").textContent = "Couldn't draw the preview: " + err.message;
    }
  }, delay);
}

async function savePalette() {
  let saved;
  try {
    saved = editingTheme
      ? await api("PUT", `/api/themes/${encodeURIComponent(editingTheme)}`, paletteData())
      : await api("POST", "/api/themes", paletteData());
  } catch (err) {
    showError("Couldn't save the theme: " + err.message);
    return;
  }
  $("palette-dialog").close();
  await loadThemes();
  await pickTheme(saved.id);  // use it for this project straight away
}

async function deletePalette() {
  const theme = themes.find((t) => t.id === editingTheme);
  if (!theme || !confirm(`Delete the theme “${theme.name}”? Projects using it go back to Ember.`)) return;
  try {
    await api("DELETE", `/api/themes/${encodeURIComponent(theme.id)}`);
  } catch (err) {
    showError("Couldn't delete the theme: " + err.message);
    return;
  }
  $("palette-dialog").close();
  videoSettings = await api("GET", projectApi("/video"));  // back to Ember if this project used it
  await loadThemes();
  showPreview(0);
  loadVariety();
}

// ---------- Brand settings: the same for every project ----------

async function loadBrand() {
  try {
    brandSettings = await api("GET", "/api/brand");
  } catch (err) {
    showError("Couldn't load the brand settings: " + err.message);
    return;
  }
  renderBrand();
}

function renderBrand() {
  $("caption-size").value = brandSettings.caption_size;
  $("caption-position").value = brandSettings.caption_position;
  showBrandValues();
}

function showBrandValues() {
  $("caption-size-value").textContent = `${$("caption-size").value} px`;
  // The slider's value is how far down the screen the captions sit; show it as a share of the height.
  $("caption-position-value").textContent = `${Math.round(($("caption-position").value / 1920) * 100)}% down`;
}

function saveBrand(changes, delay = 300) {
  showBrandValues();
  clearTimeout(brandTimer);
  brandTimer = setTimeout(async () => {
    try {
      brandSettings = await api("PUT", "/api/brand", changes);
      renderBrand();
      showPreview(0);
    } catch (err) {
      showError("Couldn't save the brand settings: " + err.message);
    }
  }, delay);
}

// ---------- Buttons ----------

$("new-palette-btn").onclick = () => openPalette(null);
$("edit-palette-btn").onclick = () => openPalette(themes.find((t) => t.id === videoSettings.theme));
$("palette-save-btn").onclick = savePalette;
$("palette-cancel-btn").onclick = () => $("palette-dialog").close();
$("palette-delete-btn").onclick = deletePalette;
for (const id of ["palette-vary-glows", "palette-vary-motion", "palette-motion"]) $(id).onchange = () => showPalettePreview(0);
$("caption-size").oninput = () => saveBrand({ caption_size: Number($("caption-size").value) });
$("caption-position").oninput = () => saveBrand({ caption_position: Number($("caption-position").value) });
$("brand-reset-btn").onclick = () => saveBrand(BRAND_DEFAULTS, 0);
