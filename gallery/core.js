/* Slopaterial browser data helpers. No network, framework, or DOM required. */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SlopaterialCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STAGES = Object.freeze({
    roughref: "Rough reference",
    somewhatrefined: "Further refined",
    "roughref/somewhatrefined": "Further refined",
    mediumqual: "Quality candidate",
    heavilyrefined: "Heavily refined",
  });
  const COLOR_METHOD = "oklab-euclidean-v1";

  function sourceTileSize(dimensions, scalePercent, relativePercent) {
    if (relativePercent === undefined) relativePercent = 100;
    if (!Array.isArray(dimensions) || dimensions.length !== 2 ||
      !Number.isInteger(scalePercent) || scalePercent < 5 || scalePercent > 150 ||
      !Number.isInteger(relativePercent) || relativePercent < 25 || relativePercent > 400 ||
      !dimensions.every(function (dimension) { return Number.isInteger(dimension) && dimension > 0 && Number.isSafeInteger(dimension * scalePercent * relativePercent + 5000); })) {
      throw new Error("Source tile sizing needs positive integer dimensions and valid integer scale percentages.");
    }
    // Use the same positive half-up rational calculation as tools/drawing.py.
    // Floating division first turns 50px at 29% into 14.499999999999998px.
    return dimensions.map(function (dimension) { return Math.max(1, Math.floor((dimension * scalePercent * relativePercent + 5000) / 10000)); });
  }

  function parseColor(value) {
    if (typeof value === "string" && [4, 7].includes(value.length) && /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(value)) {
      let digits = value.slice(1);
      if (digits.length === 3) digits = digits.split("").map(function (digit) { return digit + digit; }).join("");
      return [0, 2, 4].map(function (offset) { return parseInt(digits.slice(offset, offset + 2), 16); });
    }
    if (Array.isArray(value) && value.length === 3 && value.every(function (channel) { return Number.isInteger(channel) && channel >= 0 && channel <= 255; })) return value.slice();
    throw new Error("Colour must be #RGB, #RRGGBB, or three integer sRGB channels from 0 to 255.");
  }

  function colorHex(value) {
    return "#" + parseColor(value).map(function (channel) { return channel.toString(16).padStart(2, "0"); }).join("");
  }

  // Keep this operation order in parity with tools/color_match.py. The fixed
  // coefficients, source references and independent vectors are documented in
  // docs/color-matching.md and tests/fixtures/color-matching-v1.json.
  function srgbToOklab(value) {
    const rgb = parseColor(value).map(function (channel) {
      const normalized = channel / 255;
      return normalized <= 0.04045 ? normalized / 12.92 : Math.pow((normalized + 0.055) / 1.055, 2.4);
    });
    const red = rgb[0], green = rgb[1], blue = rgb[2];
    const long = 0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue;
    const medium = 0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue;
    const short = 0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue;
    const longRoot = Math.pow(long, 1 / 3), mediumRoot = Math.pow(medium, 1 / 3), shortRoot = Math.pow(short, 1 / 3);
    return [
      0.2104542553 * longRoot + 0.7936177850 * mediumRoot - 0.0040720468 * shortRoot,
      1.9779984951 * longRoot - 2.4285922050 * mediumRoot + 0.4505937099 * shortRoot,
      0.0259040371 * longRoot + 0.7827717662 * mediumRoot - 0.8086757660 * shortRoot,
    ];
  }

  function rankByColor(assets, target, limit) {
    if (!Array.isArray(assets)) throw new Error("Colour ranking requires normalized asset records.");
    if (limit != null && (!Number.isInteger(limit) || limit < 0)) throw new Error("Colour ranking limit must be a non-negative integer.");
    const targetRgb = parseColor(target), targetLab = srgbToOklab(targetRgb), targetHex = colorHex(targetRgb);
    const seen = new Set(), ranked = [];
    assets.forEach(function (asset) {
      if (!asset || Array.isArray(asset) || typeof asset.id !== "string" || /[\r\n]/.test(asset.id) || !/^[A-Za-z0-9][A-Za-z0-9_.-]*:[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(asset.id)) throw new Error("Colour ranking requires ASCII namespaced asset IDs.");
      const key = asset.id.toLowerCase();
      if (seen.has(key)) throw new Error("Duplicate asset ID for colour ranking: " + asset.id);
      seen.add(key);
      if (asset.base_rgb == null) return;
      const lab = srgbToOklab(asset.base_rgb);
      const deltaL = lab[0] - targetLab[0], deltaA = lab[1] - targetLab[1], deltaB = lab[2] - targetLab[2];
      const distance = Math.sqrt(deltaL * deltaL + deltaA * deltaA + deltaB * deltaB);
      ranked.push({ units: Math.floor(distance * 1e9 + 0.5), asset: asset });
    });
    ranked.sort(function (a, b) { return a.units - b.units || (a.asset.id < b.asset.id ? -1 : a.asset.id > b.asset.id ? 1 : 0); });
    return ranked.slice(0, limit == null ? ranked.length : limit).map(function (entry) {
      const copy = JSON.parse(JSON.stringify(entry.asset));
      copy.color_match = { method: COLOR_METHOD, target_rgb: targetRgb.slice(), target_hex: targetHex, distance_oklab: entry.units / 1e9 };
      return copy;
    });
  }

  const ALIASES = {};
  [
    ["aluminium", "aluminum"], ["grey", "gray"], ["fibre", "fiber"],
    ["fibreboard", "fiberboard"], ["colour", "color"], ["anodised", "anodized"],
    ["plastic", "plastics", "polymer", "poly"], ["metal", "metals"],
    ["fabric", "textile", "cloth"], ["transparent", "alpha", "overlay"],
    ["crosshatch", "crosshatching"],
  ].forEach(function (group) { group.forEach(function (word) { ALIASES[word] = group[0]; }); });

  function normalize(value) {
    return String(value == null ? "" : value)
      .normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
      .toLowerCase().replace(/[_\-/]+/g, " ").replace(/\s+/g, " ").trim();
  }

  function equivalent(value) {
    return normalize(value).replace(/\b[a-z]+\b/g, function (word) { return ALIASES[word] || word; });
  }

  function terms(query) {
    const tokens = String(query || "").match(/-?"[^"]+"|\S+/g) || [];
    return tokens.map(function (token) {
      const exclude = token[0] === "-";
      const raw = (exclude ? token.slice(1) : token).replace(/^"|"$/g, "");
      return { value: equivalent(raw), exclude: exclude };
    }).filter(function (token) { return token.value; });
  }

  function searchable(asset) {
    return equivalent([asset.title, asset.source_id, asset.description, asset.category,
      asset.kind, asset.stage, asset.pack_title, asset.path, (asset.tags || []).join(" "),
      asset.has_alpha ? "transparent alpha ink overlay" : "opaque material surface fill",
      STAGES[asset.stage] || ""].join(" "));
  }

  function relevance(asset, tokens) {
    const title = equivalent(asset.title);
    const category = equivalent(asset.category);
    return tokens.reduce(function (score, term) {
      if (term.exclude) return score;
      return score + (title === term.value ? 12 : title.includes(term.value) ? 6 : 1) +
        (category === term.value ? 3 : 0);
    }, 0);
  }

  function filterAssets(assets, state, saved) {
    state = state || {};
    saved = saved instanceof Set ? saved : new Set(saved || []);
    const tokens = terms(state.query);
    const result = assets.filter(function (asset) {
      if (state.pack && asset.pack !== state.pack) return false;
      if (state.category && asset.category !== state.category) return false;
      if (state.stage && asset.stage !== state.stage) return false;
      if (state.kind === "overlay" && !asset.has_alpha) return false;
      if (state.kind === "material" && asset.has_alpha) return false;
      if (state.savedOnly && !saved.has(asset.id)) return false;
      if (state.paletteIds && !state.paletteIds.has(asset.id)) return false;
      const haystack = searchable(asset);
      return tokens.every(function (term) {
        return term.exclude ? !haystack.includes(term.value) : haystack.includes(term.value);
      });
    });
    if (state.color) return rankByColor(result, state.color);
    const collator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });
    const order = state.sort || "relevance";
    const brightness = function (asset) {
      const rgb = asset.base_rgb;
      return Array.isArray(rgb) ? rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722 : -1;
    };
    result.sort(function (a, b) {
      let primary = 0;
      if (order === "relevance") primary = relevance(b, tokens) - relevance(a, tokens);
      if (order === "pack") primary = collator.compare(a.pack, b.pack);
      if (order === "category") primary = collator.compare(a.category, b.category);
      if (order === "brightness") primary = brightness(b) - brightness(a);
      return primary || collator.compare(a.title, b.title) || collator.compare(a.id, b.id);
    });
    return result;
  }

  function safeAssetPath(path) {
    if (typeof path !== "string" || !path || /[\\\u0000-\u001f\u007f]/.test(path) ||
      path.startsWith("/") || /^[A-Za-z][A-Za-z0-9+.-]*:/.test(path)) return false;
    return path.split("/").every(function (part) { return part && part !== "." && part !== ".."; });
  }

  function sourceUrl(path) {
    if (!safeAssetPath(path)) throw new Error("Unsafe asset path");
    return "../" + path.split("/").map(encodeURIComponent).join("/");
  }

  function selectionDocument(ids) {
    return { schema_version: 1, asset_ids: Array.from(new Set(ids)).sort() };
  }

  function parseSelection(input, assets) {
    const document = typeof input === "string" ? JSON.parse(input) : input;
    if (!document || Array.isArray(document) || document.schema_version !== 1 ||
      !Array.isArray(document.asset_ids) || document.asset_ids.length > 10000 ||
      document.asset_ids.some(function (id) { return typeof id !== "string"; })) {
      throw new Error("Choose a Slopaterial selection JSON with schema_version 1 and an asset_ids list.");
    }
    const known = new Set(assets.map(function (asset) { return asset.id; }));
    const unique = Array.from(new Set(document.asset_ids));
    const missing = unique.filter(function (id) { return !known.has(id); });
    if (missing.length) throw new Error("This selection includes " + missing.length + " unknown asset(s): " + missing.slice(0, 3).map(function (id) { return id.length > 100 ? id.slice(0, 97) + "…" : id; }).join(", "));
    return new Set(unique);
  }

  function parseRecipe(input, assets) {
    const document = typeof input === "string" ? JSON.parse(input) : input;
    const ids = parseSelection(document, assets);
    if (!Object.prototype.hasOwnProperty.call(document, "preview")) return { ids: ids, preview: null };
    if (document.asset_ids.length !== ids.size) throw new Error("Preview recipe selection must not contain duplicate asset IDs.");
    const preview = document.preview;
    const keys = ["schema_version", "primary_id", "companion_id", "stored_sha256", "repeats", "scale_percent", "fit_to_viewport", "background", "ink_opacity_percent", "seam_guides"];
    const optionalKeys = ["ink_scale_percent", "ink_color"];
    if (!preview || typeof preview !== "object" || Array.isArray(preview) || preview.schema_version !== 1 ||
      Object.keys(preview).some(function (key) { return !keys.includes(key) && !optionalKeys.includes(key); }) ||
      keys.some(function (key) { return !Object.prototype.hasOwnProperty.call(preview, key); })) {
      throw new Error("Preview recipe must use the complete supported preview schema_version 1.");
    }
    const byId = new Map(assets.map(function (asset) { return [asset.id, asset]; }));
    if (typeof preview.primary_id !== "string" || !ids.has(preview.primary_id) || !byId.has(preview.primary_id)) {
      throw new Error("Preview recipe primary texture must exist in its selection.");
    }
    if (preview.companion_id !== null && (typeof preview.companion_id !== "string" || !ids.has(preview.companion_id) || !byId.has(preview.companion_id))) {
      throw new Error("Preview recipe companion texture must exist in its selection or be null.");
    }
    const primary = byId.get(preview.primary_id);
    const companion = byId.get(preview.companion_id);
    if (companion && Boolean(primary.has_alpha) === Boolean(companion.has_alpha)) {
      throw new Error("A preview pair must contain one opaque material and one transparent ink texture.");
    }
    const sourceIds = [primary.id].concat(companion ? [companion.id] : []);
    const sourceHashes = preview.stored_sha256;
    if (!sourceHashes || typeof sourceHashes !== "object" || Array.isArray(sourceHashes) ||
      Object.keys(sourceHashes).length !== sourceIds.length || sourceIds.some(function (id) {
        return !Object.prototype.hasOwnProperty.call(sourceHashes, id) ||
          typeof sourceHashes[id] !== "string" || !/^[0-9a-f]{64}$/.test(sourceHashes[id]) || sourceHashes[id] !== byId.get(id).sha256;
      })) {
      throw new Error("Preview recipe source SHA-256 identities do not match this catalog. Keep the original source version with its recipe.");
    }
    if (![1, 2, 3].includes(preview.repeats) || !Number.isInteger(preview.scale_percent) || preview.scale_percent < 5 || preview.scale_percent > 150 ||
      !Number.isInteger(preview.ink_opacity_percent) || preview.ink_opacity_percent < 0 || preview.ink_opacity_percent > 100 ||
      typeof preview.fit_to_viewport !== "boolean" || typeof preview.seam_guides !== "boolean" ||
      !["paper", "white", "dark", "checker"].includes(preview.background)) {
      throw new Error("Preview recipe settings must use supported finite scales, repeats, ink strength and backdrop values.");
    }
    if (Object.prototype.hasOwnProperty.call(preview, "ink_scale_percent") &&
      (!Number.isInteger(preview.ink_scale_percent) || preview.ink_scale_percent < 25 || preview.ink_scale_percent > 400)) {
      throw new Error("Preview recipe ink scale must be a finite integer from 25 through 400 percent.");
    }
    if (Object.prototype.hasOwnProperty.call(preview, "ink_color") && preview.ink_color !== null &&
      (typeof preview.ink_color !== "string" || preview.ink_color.length !== 7 || !/^#[0-9a-f]{6}$/i.test(preview.ink_color))) {
      throw new Error("Preview recipe ink colour must be null for the source colour or a six-digit #RRGGBB value.");
    }
    // Return fresh objects so the caller cannot later mutate validated input.
    const normalized = {};
    keys.forEach(function (key) { normalized[key] = key === "stored_sha256" ? Object.assign({}, sourceHashes) : preview[key]; });
    optionalKeys.forEach(function (key) {
      if (Object.prototype.hasOwnProperty.call(preview, key)) normalized[key] = key === "ink_color" && preview[key] !== null ? preview[key].toLowerCase() : preview[key];
    });
    return { ids: ids, preview: normalized };
  }

  function previewDocument(primary, companion, settings) {
    const assets = [primary].concat(companion ? [companion] : []);
    const document = selectionDocument(assets.map(function (asset) { return asset.id; }));
    document.title = primary.title + (companion ? " + " + companion.title : "") + " preview";
    const hashes = {};
    assets.forEach(function (asset) { hashes[asset.id] = asset.sha256; });
    document.preview = Object.assign({ schema_version: 1, primary_id: primary.id,
      companion_id: companion ? companion.id : null, stored_sha256: hashes }, settings);
    document.preview = parseRecipe(document, assets).preview;
    // Default extensions are omitted so original version-1 recipes stay stable.
    if (document.preview.ink_scale_percent === 100) delete document.preview.ink_scale_percent;
    if (document.preview.ink_color === null) delete document.preview.ink_color;
    return document;
  }

  function readHash(hash) {
    const params = new URLSearchParams(String(hash || "").replace(/^#/, ""));
    let color = "";
    if (params.has("color")) { try { color = colorHex(params.get("color")); } catch (_) { /* Ignore unsupported URL colours. */ } }
    return {
      query: (params.get("q") || "").slice(0, 2000),
      category: params.get("category") || "",
      pack: params.get("pack") || "",
      palette: params.get("palette") || "",
      stage: params.get("stage") || "",
      kind: ["material", "overlay"].includes(params.get("kind")) ? params.get("kind") : "",
      savedOnly: params.get("saved") === "1",
      sort: ["relevance", "name", "pack", "category", "brightness"].includes(params.get("sort")) ? params.get("sort") : "relevance",
      asset: params.get("asset") || "",
      color: color,
    };
  }

  function writeHash(state) {
    const params = new URLSearchParams();
    [["q", state.query], ["category", state.category], ["pack", state.pack], ["palette", state.palette],
      ["stage", state.stage], ["kind", state.kind], ["saved", state.savedOnly ? "1" : ""],
      ["sort", state.sort !== "relevance" ? state.sort : ""], ["asset", state.asset], ["color", state.color ? colorHex(state.color) : ""]]
      .forEach(function (pair) { if (pair[1]) params.set(pair[0], pair[1]); });
    return params.toString() ? "#" + params.toString() : "";
  }

  return Object.freeze({ STAGES, COLOR_METHOD, sourceTileSize, parseColor, colorHex, srgbToOklab, rankByColor, normalize, terms, searchable, filterAssets, safeAssetPath,
    sourceUrl, selectionDocument, parseSelection, parseRecipe, previewDocument, readHash, writeHash });
});
