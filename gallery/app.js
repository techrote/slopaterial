(function () {
  "use strict";

  const $ = function (id) { return document.getElementById(id); };
  const core = window.SlopaterialCore;
  const catalog = window.SLOPATERIAL_CATALOG;
  if (!core || !catalog || !window.SlopaterialInkPreview || !Array.isArray(catalog.assets) || catalog.schema_version !== 1) {
    $("load-error").hidden = false;
    $("load-error").textContent = "The gallery could not load. Keep catalog.js, core.js, ink.js and app.js beside this page. To rebuild catalog data, run python tools/build_gallery.py from the repository root.";
    return;
  }

  const assets = catalog.assets.filter(function (asset) { return core.safeAssetPath(asset.path); });
  const byId = new Map(assets.map(function (asset) { return [asset.id, asset]; }));
  const palettes = Array.isArray(catalog.collections) ? catalog.collections.filter(function (palette) {
    return typeof palette.id === "string" && Array.isArray(palette.asset_ids) && palette.asset_ids.every(function (id) { return byId.has(id); });
  }) : [];
  const palettesById = new Map(palettes.map(function (palette) { return [palette.id, palette]; }));
  const storageKey = "slopaterial.selection.v1";
  const controls = { query: $("search"), pack: $("filter-pack"), category: $("filter-category"),
    stage: $("filter-stage"), kind: $("filter-kind"), sort: $("sort") };
  let state = core.readHash(location.hash);
  let lastTargetColor = state.color || "#b4a48b";
  let saved = new Set();
  let storageAvailable = true;
  let results = [];
  let activeAsset = null;
  let opener = null;
  let toastTimer;
  let previewRequest = 0;
  let isFitted = true;
  let fittedScale = null;
  let repeats = 2;
  let companionId = "";
  let importRequest = 0;
  let bundleControls = null;
  const inkPreview = window.SlopaterialInkPreview.create({
    canvas: $("ink-tint"), stage: $("preview-stage"), viewport: $("preview-scroll"), sourceUrl: core.sourceUrl,
    onError: function () {
      $("preview-error").textContent = "The ink tint could not render. Choose Source colour to view its original PNG.";
      $("preview-error").hidden = false;
    },
  });

  try {
    const stored = localStorage.getItem(storageKey);
    if (stored) {
      const parsed = JSON.parse(stored);
      if (parsed && parsed.schema_version === 1 && Array.isArray(parsed.asset_ids)) {
        saved = new Set(parsed.asset_ids.filter(function (id) { return typeof id === "string" && byId.has(id); }));
      }
    }
  } catch (_) { storageAvailable = false; }

  function text(tag, content, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = content;
    return node;
  }

  function pretty(value) {
    return String(value || "").replace(/[_-]/g, " ").replace(/\b\w/g, function (char) { return char.toUpperCase(); });
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  function announce(message) {
    clearTimeout(toastTimer);
    const liveParent = $("detail-dialog").open ? $("detail-dialog") : $("guide-dialog").open ? $("guide-dialog") : document.body;
    if ($("toast").parentNode !== liveParent) liveParent.append($("toast"));
    $("toast").textContent = message;
    $("toast").hidden = false;
    toastTimer = setTimeout(function () { $("toast").hidden = true; }, 5000);
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a"); link.href = url; link.download = filename;
    const parent = $("detail-dialog").open ? $("detail-dialog") : document.body;
    parent.append(link); link.click(); link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 30000);
  }

  function downloadJson(payload, filename) {
    downloadBlob(new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" }), filename);
  }

  function persistSelection() {
    try { localStorage.setItem(storageKey, JSON.stringify(core.selectionDocument(saved))); }
    catch (_) { storageAvailable = false; }
  }

  function updateHash() {
    const hash = core.writeHash(state);
    if (location.hash !== hash) {
      try { history.replaceState(null, "", location.pathname + location.search + hash); }
      catch (_) { /* File viewers can disallow history writes; the browser still works. */ }
    }
  }

  function optionList(control, list, label) {
    const first = control.options[0];
    control.replaceChildren(first);
    list.forEach(function (value) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label(value);
      control.append(option);
    });
  }

  const unique = function (field) { return Array.from(new Set(assets.map(function (asset) { return asset[field]; }))).filter(Boolean).sort(); };
  optionList(controls.pack, unique("pack"), function (value) {
    const asset = assets.find(function (item) { return item.pack === value; });
    return asset.pack_title || pretty(value);
  });
  optionList(controls.category, unique("category"), pretty);
  optionList(controls.stage, unique("stage"), function (value) { return core.STAGES[value] || pretty(value); });

  function syncControls() {
    if (!palettesById.has(state.palette)) state.palette = "";
    Object.keys(controls).forEach(function (name) {
      const control = controls[name];
      if (control.tagName === "SELECT" && !Array.from(control.options).some(function (option) { return option.value === state[name]; })) state[name] = name === "sort" ? "relevance" : "";
      control.value = state[name];
    });
    syncColorControls();
  }

  function syncColorSort() {
    controls.sort.disabled = Boolean(state.color);
    $("color-sort-option").hidden = !state.color;
    $("color-sort-option").disabled = !state.color;
    controls.sort.value = state.color ? "color" : state.sort;
  }

  function colorError(message) {
    $("target-color-error").textContent = message || "";
    $("target-color-error").hidden = !message;
    $("target-color-hex").setAttribute("aria-invalid", String(Boolean(message)));
    $("target-color-hex").setCustomValidity(message || "");
  }

  function syncColorControls() {
    const active = Boolean(state.color);
    if (active) lastTargetColor = state.color;
    $("match-color").checked = active;
    $("target-color").disabled = !active;
    $("target-color-hex").disabled = !active;
    $("target-color").value = lastTargetColor;
    $("target-color-hex").value = lastTargetColor;
    colorError(""); syncColorSort();
  }

  function applyTargetColor(value, canonicalize) {
    let color;
    try { color = core.colorHex(value); }
    catch (_) { return false; }
    const changed = state.color !== color;
    state.color = color; lastTargetColor = color;
    $("target-color").value = color;
    if (canonicalize) $("target-color-hex").value = color;
    colorError("");
    if (changed) renderResults();
    return true;
  }

  function renderPalettes() {
    const focusedPalette = document.activeElement && document.activeElement.dataset.paletteId;
    $("palette-section").hidden = !palettes.length;
    $("palette-list").replaceChildren();
    palettes.forEach(function (palette) {
      const button = text("button", "", "palette-card"); button.type = "button";
      button.dataset.paletteId = palette.id;
      button.setAttribute("aria-pressed", String(state.palette === palette.id));
      button.setAttribute("aria-label", "Browse " + palette.title + " palette, " + palette.asset_ids.length + " textures");
      const swatches = text("span", "", "palette-swatches"); swatches.setAttribute("aria-hidden", "true");
      palette.asset_ids.slice(0, 4).forEach(function (id) {
        const asset = byId.get(id); const swatch = document.createElement("img");
        swatch.src = asset.preview || core.sourceUrl(asset.path); swatch.alt = ""; swatch.loading = "lazy";
        swatches.append(swatch);
      });
      button.append(swatches, text("span", palette.title, "palette-name"), text("span", palette.asset_ids.length + " textures", "palette-count"));
      button.addEventListener("click", function () {
        const next = state.palette === palette.id ? "" : palette.id;
        state = Object.assign(core.readHash(""), { palette: next, asset: activeAsset ? activeAsset.id : "" });
        syncControls(); renderResults();
      });
      $("palette-list").append(button);
    });
    const active = palettesById.get(state.palette);
    $("clear-palette").hidden = !active;
    $("palette-detail").hidden = !active;
    if (active) {
      $("palette-title").textContent = active.title;
      $("palette-description").textContent = active.description;
      const practicalNotes = (active.notes || []).slice(1);
      $("palette-notes").textContent = practicalNotes[practicalNotes.length - 1] || "";
      $("download-palette").href = core.sourceUrl(active.source_path);
      $("download-palette").download = active.id + ".json";
      const gpl = active.gpl;
      const gplLink = $("download-palette-gpl");
      const colourNote = $("palette-colour-note");
      gplLink.hidden = !gpl; colourNote.hidden = !gpl;
      if (gpl) {
        gplLink.href = core.sourceUrl("gallery/" + gpl.path);
        gplLink.download = active.id + ".gpl";
        colourNote.textContent = gpl.swatch_count + " catalogued base colours for GIMP" +
          (gpl.skipped_count ? "; transparent ink is omitted" : "") + ". Authored and approximate values are labelled in the palette.";
      } else {
        gplLink.removeAttribute("href"); colourNote.textContent = "";
      }
      $("add-palette").disabled = active.asset_ids.every(function (id) { return saved.has(id); });
    }
    if (focusedPalette) {
      const replacement = Array.from($("palette-list").children).find(function (button) { return button.dataset.paletteId === focusedPalette; });
      if (replacement) replacement.focus({ preventScroll: true });
    }
  }

  function updateSelectionControls() {
    $("saved-count").textContent = saved.size;
    $("saved-button").setAttribute("aria-pressed", String(state.savedOnly));
    $("selection-panel").hidden = !state.savedOnly;
    const selected = Array.from(saved).map(function (id) { return byId.get(id); }).filter(Boolean);
    const bytesKnown = selected.every(function (asset) { return Number.isFinite(asset.source_bytes); });
    const size = bytesKnown && selected.length ? " · " + formatBytes(selected.reduce(function (sum, asset) { return sum + asset.source_bytes; }, 0)) + " of PNG sources" : "";
    $("selection-summary").textContent = saved.size + " texture" + (saved.size === 1 ? "" : "s") + size + (storageAvailable ? " · Saved in this browser" : " · Save JSON to keep this selection");
    $("export-selection").disabled = !saved.size;
    $("export-bundle").disabled = !saved.size || !bundleControls || bundleControls.busy;
    $("export-preview").disabled = !activeAsset || !bundleControls || bundleControls.busy;
    $("clear-selection").disabled = !saved.size;
    $("save-visible").disabled = !results.some(function (asset) { return !saved.has(asset.id); });
    if (activeAsset) {
      $("save-detail").setAttribute("aria-pressed", String(saved.has(activeAsset.id)));
      $("save-detail").textContent = saved.has(activeAsset.id) ? "In selection · remove" : "Add to selection";
    }
  }

  function toggleSaved(id) {
    const asset = byId.get(id);
    if (!asset) return;
    const wasSaved = saved.has(id);
    if (wasSaved) saved.delete(id); else saved.add(id);
    persistSelection();
    if (state.savedOnly) renderResults();
    else {
      const card = Array.from($("results").children).find(function (node) { return node.dataset.assetId === id; });
      if (card) {
        card.classList.toggle("saved", !wasSaved);
        const button = card.querySelector(".card-save");
        button.textContent = wasSaved ? "+" : "✓";
        button.setAttribute("aria-pressed", String(!wasSaved));
        button.setAttribute("aria-label", (wasSaved ? "Add " : "Remove ") + asset.title + (wasSaved ? " to selection" : " from selection"));
      }
      updateSelectionControls();
    }
    announce(asset.title + (wasSaved ? " removed from selection." : " added to selection.") + (!storageAvailable ? " Save a selection JSON to keep it." : ""));
  }

  function makeCard(asset, index) {
    const card = text("article", "", "material-card" + (saved.has(asset.id) ? " saved" : ""));
    card.dataset.assetId = asset.id;
    const inspect = text("button", "", "card-inspect");
    inspect.type = "button";
    inspect.setAttribute("aria-label", "Inspect " + asset.title);
    const picture = text("span", "", "card-image");
    const img = document.createElement("img");
    img.src = asset.preview || core.sourceUrl(asset.path);
    img.alt = "";
    img.loading = index < 8 ? "eager" : "lazy";
    img.decoding = "async";
    img.width = 320;
    img.height = 320;
    img.addEventListener("error", function () { img.remove(); picture.prepend(text("span", "Preview unavailable", "image-missing")); }, { once: true });
    picture.append(img);
    if (asset.has_alpha) picture.append(text("span", "Transparent ink", "card-type"));
    const info = text("span", "", "card-info");
    info.append(text("span", asset.title, "card-title"));
    const meta = text("span", "", "card-meta");
    meta.append(text("span", pretty(asset.category)), text("span", asset.dimensions.join(" × ")));
    info.append(meta);
    if (asset.color_match) {
      const color = core.colorHex(asset.base_rgb);
      const match = text("span", "", "card-colour");
      const swatch = text("span", "", "colour-swatch");
      swatch.style.backgroundColor = color; swatch.setAttribute("aria-hidden", "true");
      match.append(swatch, text("span", "Base " + color + (asset.base_rgb_basis === "approximate" ? " · approximate" : "")));
      info.append(match);
    }
    inspect.append(picture, info);
    inspect.addEventListener("click", function () { openAsset(asset.id, inspect); });
    const stage = text("span", core.STAGES[asset.stage] || pretty(asset.stage), "card-stage" + (asset.stage === "roughref" ? " rough" : ""));
    const save = text("button", saved.has(asset.id) ? "✓" : "+", "card-save");
    save.type = "button";
    save.setAttribute("aria-pressed", String(saved.has(asset.id)));
    save.setAttribute("aria-label", (saved.has(asset.id) ? "Remove " : "Add ") + asset.title + (saved.has(asset.id) ? " from selection" : " to selection"));
    save.addEventListener("click", function () { toggleSaved(asset.id); });
    card.append(inspect, stage, save);
    return card;
  }

  function renderResults() {
    const focusedControl = $("results").contains(document.activeElement) ? document.activeElement : null;
    const focusedCard = focusedControl && focusedControl.closest(".material-card");
    const focusedIndex = focusedCard ? Array.from($("results").children).indexOf(focusedCard) : -1;
    const focusedId = focusedCard && focusedCard.dataset.assetId;
    const focusedSelector = focusedControl && focusedControl.classList.contains("card-save") ? ".card-save" : ".card-inspect";
    const palette = palettesById.get(state.palette);
    const filters = Object.assign({}, state, { paletteIds: palette ? new Set(palette.asset_ids) : null });
    results = core.filterAssets(assets, filters, saved);
    const fragment = document.createDocumentFragment();
    results.forEach(function (asset, index) { fragment.append(makeCard(asset, index)); });
    $("results").replaceChildren(fragment);
    $("result-count").textContent = results.length;
    $("result-noun").textContent = results.length === 1 ? "texture" : "textures";
    const filtered = state.query || state.pack || state.category || state.stage || state.kind || state.savedOnly || state.palette;
    $("result-detail").textContent = state.color ? "Nearest catalogued base colours to " + state.color + " · " + results.length + " matching sources" : filtered ? "Showing " + results.length + " of " + assets.length + " source textures" : "Original PNG sources, with maturity and provenance retained.";
    $("empty-results").hidden = results.length !== 0;
    $("empty-message").textContent = state.savedOnly && !saved.size ? "Your selection is empty. Add textures with the + button as you browse." : state.color ? "No catalogued base colours match these filters. Clear colour matching or broaden the search; ink without a base colour is omitted while matching." : "Try a broader phrase or clear a filter.";
    syncColorSort();
    if (focusedCard) {
      const nextCard = Array.from($("results").children).find(function (card) { return card.dataset.assetId === focusedId; }) || $("results").children[Math.min(focusedIndex, results.length - 1)];
      if (nextCard) nextCard.querySelector(focusedSelector).focus({ preventScroll: true });
      else $("empty-reset").focus({ preventScroll: true });
    }
    updateSelectionControls();
    renderPalettes();
    updateNavigation();
    updateHash();
  }

  function resetFilters() {
    state = Object.assign(core.readHash(""), { asset: activeAsset ? activeAsset.id : "" });
    syncControls();
    renderResults();
    controls.query.focus();
  }

  Object.keys(controls).forEach(function (name) {
    controls[name].addEventListener(name === "query" ? "input" : "change", function () {
      state[name] = controls[name].value;
      renderResults();
    });
  });
  $("match-color").addEventListener("change", function () {
    state.color = this.checked ? lastTargetColor : "";
    syncColorControls(); renderResults();
  });
  $("target-color").addEventListener("input", function () { applyTargetColor(this.value, true); });
  $("target-color-hex").addEventListener("input", function () {
    colorError(""); applyTargetColor(this.value, false);
  });
  function commitTargetColor() {
    if (!$("match-color").checked) return;
    if (!applyTargetColor($("target-color-hex").value, true)) {
      colorError("Use #RGB or #RRGGBB. Results still use " + state.color + ".");
    }
  }
  $("target-color-hex").addEventListener("blur", commitTargetColor);
  $("target-color-hex").addEventListener("keydown", function (event) {
    if (event.key === "Enter") { event.preventDefault(); commitTargetColor(); }
  });
  $("reset-filters").addEventListener("click", resetFilters);
  $("empty-reset").addEventListener("click", resetFilters);
  $("clear-palette").addEventListener("click", function () { state.palette = ""; renderResults(); });
  $("add-palette").addEventListener("click", function () {
    const palette = palettesById.get(state.palette); if (!palette) return;
    palette.asset_ids.forEach(function (id) { saved.add(id); });
    persistSelection(); renderResults(); announce(palette.title + " added to your selection.");
  });
  $("download-palette").addEventListener("click", function (event) {
    const palette = palettesById.get(state.palette); if (!palette) return;
    event.preventDefault();
    const recipe = {};
    ["schema_version", "id", "title", "description", "asset_ids", "roles", "notes", "production_approved"].forEach(function (key) { recipe[key] = palette[key]; });
    downloadJson(recipe, palette.id + ".json");
    announce(palette.title + " palette recipe saved.");
  });
  $("download-palette-gpl").addEventListener("click", function (event) {
    const palette = palettesById.get(state.palette);
    if (!palette || !palette.gpl || typeof palette.gpl.text !== "string") return;
    event.preventDefault();
    // The builder embeds the exact small GPL beside its downloadable copy.
    // Blob downloads also work where file:// links ignore `download`.
    downloadBlob(new Blob([palette.gpl.text], { type: "application/octet-stream" }), palette.id + ".gpl");
    announce(palette.title + " GIMP colour palette saved.");
  });
  $("saved-button").addEventListener("click", function () {
    state.savedOnly = !state.savedOnly;
    renderResults();
    if (state.savedOnly) $("selection-heading").scrollIntoView({ block: "nearest" });
  });
  $("save-visible").addEventListener("click", function () {
    results.forEach(function (asset) { saved.add(asset.id); });
    persistSelection(); renderResults(); announce("Visible textures added to your selection.");
  });
  $("clear-selection").addEventListener("click", function () {
    if (!saved.size) return;
    saved.clear(); persistSelection(); renderResults(); announce("Selection cleared. Source textures are unchanged.");
  });
  $("export-selection").addEventListener("click", function () {
    downloadJson(core.selectionDocument(saved), "slopaterial-selection.json");
    announce("Selection JSON saved. Download PNG ZIP collects its source files.");
  });
  function chooseRecipeFile() {
    const parent = $("detail-dialog").open ? $("detail-dialog") : document.body;
    // Each explicit request gets its own native picker. A previous cancelled
    // chooser must not leave a reused file input unable to open again.
    const previous = $("selection-file");
    const input = document.createElement("input");
    input.id = "selection-file"; input.type = "file";
    input.accept = ".json,application/json"; input.hidden = true;
    input.addEventListener("change", readRecipeFile);
    previous.remove(); parent.append(input); input.click();
  }
  $("import-selection").addEventListener("click", chooseRecipeFile);
  $("open-recipe").addEventListener("click", chooseRecipeFile);
  $("open-preview").addEventListener("click", chooseRecipeFile);
  async function readRecipeFile() {
    if (this !== $("selection-file")) return;
    const file = this.files[0]; this.value = ""; if (!file) return;
    const request = ++importRequest;
    if (file.size > 1024 * 1024) { announce("Selection files must be smaller than 1 MB."); return; }
    let incoming;
    try {
      incoming = core.parseRecipe(await file.text(), assets);
    } catch (error) {
      if (request === importRequest && this === $("selection-file")) announce(error.message || "Could not read this selection or recipe file.");
      return;
    }
    if (request !== importRequest || this !== $("selection-file")) return;
    // All untrusted data is checked before changing the selection or view.
    const merged = new Set(saved);
    incoming.ids.forEach(function (id) { merged.add(id); });
    saved = merged; persistSelection();
    if (incoming.preview) {
      restorePreview(incoming.preview);
      announce("Preview recipe restored. Its textures were added to your selection.");
    } else {
      if ($("detail-dialog").open) closeInspector();
      state = Object.assign(core.readHash(""), { savedOnly: true });
      syncControls(); renderResults();
      announce("Opened " + incoming.ids.size + " texture IDs. Your existing selection was kept.");
    }
  }
  $("selection-file").addEventListener("change", readRecipeFile);

  function updateNavigation() {
    const current = activeAsset ? results.findIndex(function (asset) { return asset.id === activeAsset.id; }) : -1;
    $("previous-asset").disabled = current <= 0;
    $("next-asset").disabled = current < 0 || current >= results.length - 1;
  }

  function navigateAsset(delta) {
    if (!activeAsset) return;
    const current = results.findIndex(function (asset) { return asset.id === activeAsset.id; });
    if (current < 0 || !results[current + delta]) return;
    openAsset(results[current + delta].id);
  }

  function metricRow(name, value) {
    const row = document.createElement("div");
    row.append(text("dt", name), text("dd", value));
    return row;
  }

  function closeInspector() {
    if (bundleControls) bundleControls.restoreLocation({ cancelPending: true });
    state.asset = "";
    updateHash();
    $("detail-dialog").close();
  }

  function restorePreview(preview) {
    state = core.readHash("");
    syncControls(); renderResults();
    opener = null;
    openAsset(preview.primary_id);
    companionId = preview.companion_id || "";
    $("companion-layer").value = companionId;
    repeats = preview.repeats;
    document.querySelectorAll("[data-repeats]").forEach(function (control) { control.setAttribute("aria-pressed", String(Number(control.dataset.repeats) === repeats)); });
    $("preview-zoom").value = preview.scale_percent;
    isFitted = preview.fit_to_viewport;
    $("background").value = preview.background;
    $("ink-opacity").value = preview.ink_opacity_percent;
    $("ink-scale").value = preview.ink_scale_percent === undefined ? 100 : preview.ink_scale_percent;
    setInkColour(preview.ink_color || null);
    $("show-guides").checked = preview.seam_guides;
    updatePreview();
  }

  function openAsset(id, trigger) {
    const asset = byId.get(id);
    if (!asset) return;
    const wasAlpha = activeAsset && activeAsset.has_alpha;
    activeAsset = asset;
    state.asset = id;
    if (trigger) opener = trigger;
    $("detail-title").textContent = asset.title;
    $("detail-eyebrow").textContent = pretty(asset.category) + " / " + (asset.has_alpha ? "Transparent ink" : "Material fill");
    $("detail-description").textContent = asset.description;
    const palette = palettesById.get(state.palette);
    const role = palette && Array.isArray(palette.roles) ? palette.roles.find(function (item) { return item.asset_id === asset.id; }) : null;
    $("palette-role").hidden = !role;
    $("palette-role").textContent = role ? palette.title + " · " + role.role + ": " + role.usage : "";
    $("detail-dimensions").textContent = asset.dimensions.join(" × ") + " px";
    $("detail-format").textContent = "PNG · " + asset.mode + (asset.has_alpha ? " · alpha" : "");
    $("detail-pack").textContent = asset.pack_title;
    $("detail-badges").replaceChildren(text("span", core.STAGES[asset.stage] || pretty(asset.stage), "badge" + (asset.stage === "roughref" ? " rough" : "")), text("span", "Not production-approved", "badge"));
    $("download-source").href = core.sourceUrl(asset.path);
    $("download-source").download = asset.path.split("/").pop();
    $("source-integrity-note").textContent = location.protocol === "file:" ? "Original stored PNG. If your browser opens it in a new tab, use Save image as. Preview settings do not change the source." : "Downloads are the original stored source files. Preview settings do not change them.";
    $("detail-provenance").textContent = asset.provenance || "See the source collection README for provenance.";
    $("generation-details").hidden = !asset.generation_metadata_path;
    if (asset.generation_metadata_path) {
      $("generation-source").href = core.sourceUrl(asset.generation_metadata_path);
      $("generation-tool").textContent = [asset.generator, asset.generated_at].filter(Boolean).join(" · ");
      $("generation-prompt-sha").textContent = asset.prompt_sha256 ? "Prompt SHA-256: " + asset.prompt_sha256 : "";
    }
    $("detail-path").value = asset.path;
    $("detail-sha").value = asset.sha256;
    const reencoded = asset.source_sha256 && asset.source_sha256 !== asset.sha256;
    $("reencode-note").hidden = !reencoded;
    $("reencode-note").textContent = reencoded ? "This source PNG was losslessly re-encoded during import. Its stored byte checksum above differs from the original container checksum; decoded pixels are preserved. Original SHA-256: " + asset.source_sha256 + (asset.decoded_rgb_sha256 ? ". Decoded RGB SHA-256: " + asset.decoded_rgb_sha256 : "") : "";
    $("pat-note").textContent = asset.pat ? "A byte-exact GIMP PAT can be rebuilt with the collection’s generate_gimp_pat.py tool. Pattern name: " + asset.pat.display_name + "." : "This collection provides PNG sources; there is no original GIMP PAT identity for this texture.";
    const review = asset.review;
    $("visual-review").hidden = !review;
    if (review) {
      $("review-context").textContent = review.review_date + " · exact stored source · no production approval";
      $("review-repeat").textContent = review.repeat_caveat;
      $("review-scale").textContent = review.scale_caveat;
      $("review-method").textContent = review.method;
      $("review-limitations").textContent = review.limitations;
      $("review-source").href = core.sourceUrl(review.source_path);
    }
    const seam = asset.seam || {};
    $("seam-assessment").textContent = seam.assessment === "periodic-candidate" ? "Periodically generated candidate with numerical edge checks. Inspect the repeat at your working scale; a low ratio alone does not prove visual seamlessness." : "Unverified reference. Its name may contain “seamless”, but tiling has not been accepted. Look for repeated motifs and visible joins.";
    const metrics = [];
    if (Number.isFinite(seam.left_right_ratio)) metrics.push(metricRow("Left / right edge ratio", seam.left_right_ratio.toFixed(3) + "×"));
    if (Number.isFinite(seam.top_bottom_ratio)) metrics.push(metricRow("Top / bottom edge ratio", seam.top_bottom_ratio.toFixed(3) + "×"));
    $("seam-metrics").replaceChildren.apply($("seam-metrics"), metrics);
    $("detail-tags").replaceChildren();
    (asset.tags || []).forEach(function (tag) {
      const button = text("button", tag); button.type = "button";
      button.addEventListener("click", function () {
        state.query = tag; controls.query.value = tag;
        closeInspector(); renderResults(); controls.query.focus();
      });
      $("detail-tags").append(button);
    });
    const companion = $("companion-layer");
    $("companion-title").textContent = asset.has_alpha ? "Base material" : "Ink overlay";
    companion.replaceChildren();
    const blank = text("option", asset.has_alpha ? "Paper / backdrop only" : "No overlay"); blank.value = ""; companion.append(blank);
    core.filterAssets(assets, { kind: asset.has_alpha ? "material" : "overlay", sort: "name" }).forEach(function (item) {
      const option = text("option", item.title); option.value = item.id; companion.append(option);
    });
    if (wasAlpha !== asset.has_alpha || !Array.from(companion.options).some(function (option) { return option.value === companionId; })) companionId = "";
    companion.value = companionId;
    updateSelectionControls(); updateNavigation(); updateHash();
    if (!$("detail-dialog").open) {
      $("detail-dialog").showModal();
      $("detail-title").focus({ preventScroll: true });
    }
    requestAnimationFrame(function () { updatePreview(); });
  }

  function fitPreview() {
    if (!activeAsset) return;
    const scroll = $("preview-scroll");
    const width = Math.max(80, scroll.clientWidth - 44);
    const height = Math.max(80, scroll.clientHeight - 44);
    const inkFactor = activeAsset.has_alpha ? Number($("ink-scale").value) / 100 : 1;
    const naturalWidth = activeAsset.dimensions[0] * repeats * inkFactor;
    const naturalHeight = activeAsset.dimensions[1] * repeats * inkFactor;
    // Fit may need less than the manual slider's 5% on small screens when the
    // primary ink is large. Recipes recompute this automatic fit on reopening.
    fittedScale = Math.max(0.0001, Math.min(1.5, width / naturalWidth, height / naturalHeight));
    $("preview-zoom").value = Math.max(5, Math.min(150, Math.floor(fittedScale * 100)));
    applyPreviewScale();
    scroll.scrollTop = 0; scroll.scrollLeft = 0;
  }

  function applyPreviewScale() {
    if (!activeAsset) return;
    const fitted = isFitted && fittedScale !== null;
    const scalePercent = Number($("preview-zoom").value);
    const inkPercent = Number($("ink-scale").value);
    const scale = fitted ? fittedScale : scalePercent / 100;
    function tileSize(asset) {
      if (!asset) return [1, 1];
      const relativePercent = asset.has_alpha ? inkPercent : 100;
      if (!fitted) return core.sourceTileSize(asset.dimensions, scalePercent, relativePercent);
      return asset.dimensions.map(function (dimension) { return Math.max(1, Math.round(dimension * scale * relativePercent / 100)); });
    }
    const primarySize = tileSize(activeAsset);
    const tileWidth = primarySize[0], tileHeight = primarySize[1];
    const stage = $("preview-stage");
    stage.style.width = (tileWidth * repeats) + "px";
    stage.style.height = (tileHeight * repeats) + "px";
    stage.style.minWidth = (tileWidth * repeats) + "px";
    stage.style.minHeight = (tileHeight * repeats) + "px";
    stage.style.setProperty("--tile-size", tileWidth + "px");
    const companion = byId.get(companionId);
    const base = activeAsset.has_alpha ? companion : activeAsset;
    const ink = activeAsset.has_alpha ? activeAsset : companion;
    [[base, $("base-layer")], [ink, $("ink-layer")]].forEach(function (pair) {
      if (pair[0]) { const size = tileSize(pair[0]); pair[1].style.backgroundSize = size[0] + "px " + size[1] + "px"; }
    });
    const inkSize = tileSize(ink);
    inkPreview.update({ asset: ink, color: inkColour(),
      tileWidth: inkSize[0], tileHeight: inkSize[1] });
    $("seam-guides").style.backgroundSize = tileWidth + "px " + tileHeight + "px";
    const displayPercent = Math.round(scale * 1000) / 10;
    $("zoom-value").textContent = displayPercent + "%" + (isFitted ? " · fit" : "");
    $("preview-zoom").setAttribute("aria-valuetext", displayPercent + " percent" + (isFitted ? ", fitted to viewport" : ""));
    $("preview-caption").textContent = repeats + " × " + repeats + " primary repeat · " + tileWidth + " × " + tileHeight + " CSS px per tile. " + (companion ? "Ink size is " + $("ink-scale").value + "% of the material’s source display scale. " : "") + "Use Scale 100% and Ink size 100% to inspect source pixels. Download keeps the source unchanged.";
  }

  function inkColour() {
    const mode = $("ink-colour-mode").value;
    return mode === "source" ? null : mode === "custom" ? $("ink-colour").value.toLowerCase() : mode;
  }

  function setInkColour(color) {
    if (!color) $("ink-colour-mode").value = "source";
    else if (["#ffffff", "#29312e"].includes(color)) $("ink-colour-mode").value = color;
    else { $("ink-colour-mode").value = "custom"; $("ink-colour").value = color; }
  }

  function updatePreview() {
    if (!activeAsset) return;
    const companion = byId.get(companionId);
    const base = activeAsset.has_alpha ? companion : activeAsset;
    const ink = activeAsset.has_alpha ? activeAsset : companion;
    const request = ++previewRequest;
    $("preview-error").textContent = "Preview could not load. Check that the source PNGs are still beside this gallery.";
    $("preview-error").hidden = true;
    [[base, $("base-layer")], [ink, $("ink-layer")]].forEach(function (pair) {
      const asset = pair[0]; const layer = pair[1];
      layer.style.backgroundImage = asset && !(asset.has_alpha && inkColour()) ? 'url("' + core.sourceUrl(asset.path) + '")' : "none";
      if (asset) {
        const probe = new Image();
        probe.onerror = function () { if (request === previewRequest) $("preview-error").hidden = false; };
        probe.src = core.sourceUrl(asset.path);
      }
    });
    $("ink-opacity").disabled = !ink;
    $("ink-scale").disabled = !(ink && base);
    $("ink-scale-value").textContent = $("ink-scale").value + "%";
    $("ink-scale").setAttribute("aria-valuetext", $("ink-scale").value + " percent of material scale");
    $("ink-colour-mode").disabled = !ink;
    $("ink-colour").disabled = !ink;
    $("ink-custom-label").hidden = $("ink-colour-mode").value !== "custom";
    $("ink-colour-value").textContent = $("ink-colour").value;
    $("reset-ink").disabled = !ink;
    $("ink-layer").style.opacity = Number($("ink-opacity").value) / 100;
    $("ink-opacity-value").textContent = $("ink-opacity").value + "%";
    const background = $("background").value;
    $("preview-stage").classList.toggle("checker", background === "checker");
    $("preview-stage").style.backgroundColor = { paper: "#eee8da", white: "#ffffff", dark: "#29312e", checker: "#f2f2ec" }[background] || "#eee8da";
    $("seam-guides").hidden = !$("show-guides").checked;
    if (isFitted) fitPreview(); else applyPreviewScale();
  }

  $("companion-layer").addEventListener("change", function () { companionId = this.value; updatePreview(); });
  $("background").addEventListener("change", updatePreview);
  $("ink-scale").addEventListener("input", updatePreview);
  $("ink-colour-mode").addEventListener("change", updatePreview);
  $("ink-colour").addEventListener("input", updatePreview);
  $("reset-ink").addEventListener("click", function () {
    $("ink-scale").value = 100; $("ink-opacity").value = 100; setInkColour(null); updatePreview();
  });
  $("ink-opacity").addEventListener("input", function () {
    $("ink-layer").style.opacity = Number(this.value) / 100;
    $("ink-opacity-value").textContent = this.value + "%";
  });
  $("show-guides").addEventListener("change", function () { $("seam-guides").hidden = !this.checked; });
  $("preview-zoom").addEventListener("input", function () { isFitted = false; applyPreviewScale(); });
  $("fit-preview").addEventListener("click", function () { isFitted = true; fitPreview(); });
  $("actual-preview").addEventListener("click", function () { isFitted = false; $("preview-zoom").value = 100; applyPreviewScale(); });
  document.querySelectorAll("[data-repeats]").forEach(function (button) {
    button.addEventListener("click", function () {
      repeats = Number(button.dataset.repeats);
      document.querySelectorAll("[data-repeats]").forEach(function (control) { control.setAttribute("aria-pressed", String(Number(control.dataset.repeats) === repeats)); });
      updatePreview();
    });
  });
  $("previous-asset").addEventListener("click", function () { navigateAsset(-1); });
  $("next-asset").addEventListener("click", function () { navigateAsset(1); });
  $("save-detail").addEventListener("click", function () { if (activeAsset) toggleSaved(activeAsset.id); });
  function currentPreviewDocument() {
    if (!activeAsset) return null;
    return core.previewDocument(activeAsset, byId.get(companionId) || null, {
      repeats: repeats, scale_percent: Number($("preview-zoom").value), fit_to_viewport: isFitted,
      background: $("background").value, ink_opacity_percent: Number($("ink-opacity").value), seam_guides: $("show-guides").checked,
      ink_scale_percent: Number($("ink-scale").value), ink_color: inkColour(),
    });
  }
  $("save-preview").addEventListener("click", function () {
    const recipe = currentPreviewDocument();
    if (!recipe) return;
    downloadJson(recipe, "slopaterial-preview-" + activeAsset.source_id + ".json");
    announce("Preview recipe saved with its source identities and view settings.");
  });
  $("export-preview").addEventListener("click", function () {
    const recipe = currentPreviewDocument();
    if (recipe && bundleControls) bundleControls.start(recipe, $("preview-bundle-host"));
  });
  $("close-detail").addEventListener("click", closeInspector);
  $("detail-dialog").addEventListener("cancel", function (event) {
    // A file chooser's cancel event also bubbles. Only the dialog's own
    // cancel request (for example Escape) should close the inspector.
    if (event.target !== this) return;
    event.preventDefault(); closeInspector();
  });
  $("detail-dialog").addEventListener("close", function () {
    if ($("detail-dialog").open) return;
    if (bundleControls) bundleControls.restoreLocation({ cancelPending: true });
    const lastId = activeAsset && activeAsset.id;
    activeAsset = null;
    if ($("toast").parentNode === $("detail-dialog")) { $("toast").hidden = true; document.body.append($("toast")); }
    if (opener && opener.isConnected) opener.focus({ preventScroll: true });
    else {
      const card = Array.from($("results").children).find(function (node) { return node.dataset.assetId === lastId; });
      if (card) card.querySelector(".card-inspect").focus({ preventScroll: true });
      else if (document.activeElement === document.body) $("results").focus({ preventScroll: true });
    }
  });
  $("copy-path").addEventListener("click", async function () {
    const path = $("detail-path");
    try {
      if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(path.value);
      announce("Source path copied.");
    } catch (_) {
      path.focus(); path.select();
      announce("Source path selected. Press Ctrl+C or Command+C to copy.");
    }
  });
  $("guide-button").addEventListener("click", function () { $("guide-dialog").showModal(); });
  $("close-guide").addEventListener("click", function () { $("guide-dialog").close(); });
  $("guide-dialog").addEventListener("close", function () {
    if ($("toast").parentNode === $("guide-dialog")) { $("toast").hidden = true; document.body.append($("toast")); }
  });

  [$("detail-dialog"), $("guide-dialog")].forEach(function (dialog) {
    dialog.addEventListener("click", function (event) {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
        if (dialog === $("detail-dialog")) closeInspector(); else dialog.close();
      }
    });
  });

  document.addEventListener("keydown", function (event) {
    const editing = /INPUT|SELECT|TEXTAREA/.test(event.target.tagName) || event.target.isContentEditable;
    const modal = $("detail-dialog").open ? $("detail-dialog") : $("guide-dialog").open ? $("guide-dialog") : null;
    if (event.key === "Tab" && modal) {
      const controls = Array.from(modal.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex]"))
        .filter(function (element) { return !element.disabled && element.tabIndex >= 0 && element.getClientRects().length; });
      const first = controls[0]; const last = controls[controls.length - 1];
      if (first && event.shiftKey && (document.activeElement === first || !modal.contains(document.activeElement))) {
        event.preventDefault(); last.focus();
      } else if (last && !event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    }
    if (event.key === "/" && !editing && !$("detail-dialog").open && !$("guide-dialog").open && !event.ctrlKey && !event.metaKey) { event.preventDefault(); controls.query.focus(); }
    if ($("detail-dialog").open && !editing && !event.altKey && !event.ctrlKey && !event.metaKey) {
      if (event.key === "ArrowLeft") { event.preventDefault(); navigateAsset(-1); }
      if (event.key === "ArrowRight") { event.preventDefault(); navigateAsset(1); }
    }
  });
  window.addEventListener("hashchange", function () {
    state = core.readHash(location.hash); syncControls(); renderResults();
    if (state.asset && byId.has(state.asset)) openAsset(state.asset);
    else if ($("detail-dialog").open) closeInspector();
  });
  window.addEventListener("resize", function () { if ($("detail-dialog").open && isFitted) fitPreview(); });

  $("collection-total").textContent = assets.length;
  $("collection-subtitle").textContent = unique("pack").length + " collections. One workbench.";
  if (window.SlopaterialBundleUI && window.SlopaterialBundle) {
    bundleControls = window.SlopaterialBundleUI.bind({ catalog: catalog,
      getSelection: function () { return core.selectionDocument(saved); }, onStateChange: updateSelectionControls });
  } else {
    $("bundle-status").textContent = "The ZIP exporter did not load. Keep bundle.js and bundle-ui.js beside this page.";
  }
  syncControls(); renderResults();
  if (state.asset && byId.has(state.asset)) openAsset(state.asset);
})();
