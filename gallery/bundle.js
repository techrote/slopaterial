/* Verified original-PNG bundles. No network, DOM, or compression dependency. */
(function (root, factory) {
  "use strict";
  if (typeof module === "object" && module.exports) module.exports = factory(require("./core.js"));
  else root.SlopaterialBundle = factory(root.SlopaterialCore);
})(typeof globalThis !== "undefined" ? globalThis : this, function (core) {
  "use strict";

  const MAX_FILE_BYTES = 64 * 1024 * 1024;
  const MAX_TOTAL_BYTES = 256 * 1024 * 1024;
  const MAX_METADATA_BYTES = 1024 * 1024;
  const encoder = new TextEncoder();
  const hex256 = /^[0-9a-f]{64}$/;
  const reserved = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i;
  const compare = function (a, b) { return a < b ? -1 : a > b ? 1 : 0; };

  function checkedPath(path) {
    if (typeof path !== "string" || !path || /[\\:<>"|?*\u0000-\u001f\u007f]/.test(path) ||
      path.split("/").some(function (part) { return !part || part === "." || part === ".." || /[ .]$/.test(part) || reserved.test(part); }) ||
      encoder.encode(path).length > 65535) {
      throw new Error("The bundle contains an unsafe or unsupported file path.");
    }
    return path;
  }

  function canonical(value) {
    if (value === null || typeof value === "string" || typeof value === "boolean") return value;
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (Array.isArray(value)) return value.map(canonical);
    if (value && typeof value === "object" && (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null)) {
      const result = Object.create(null);
      Object.keys(value).sort(compare).forEach(function (key) { result[key] = canonical(value[key]); });
      return result;
    }
    throw new Error("Bundle metadata must contain ordinary finite JSON values.");
  }

  function jsonBytes(value) {
    const result = encoder.encode(JSON.stringify(canonical(value), null, 2) + "\n");
    if (result.length > MAX_METADATA_BYTES) throw new Error("Bundle metadata exceeds the 1 MiB limit.");
    return result;
  }

  function bytes(value) {
    if (value instanceof Uint8Array) return value;
    if (value instanceof ArrayBuffer) return new Uint8Array(value);
    throw new Error("A source reader returned unsupported file data.");
  }

  async function sha256(data) {
    if (!globalThis.crypto || !globalThis.crypto.subtle) {
      throw new Error("This browser cannot verify files here. Open the extracted gallery locally or through HTTPS.");
    }
    const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes(data));
    return Array.from(new Uint8Array(digest), function (value) { return value.toString(16).padStart(2, "0"); }).join("");
  }

  function plan(index, selection) {
    if (!index || index.schema_version !== 1 || !Array.isArray(index.assets) ||
      !index.bundle || index.bundle.schema_version !== 1 || !Array.isArray(index.bundle.provenance)) {
      throw new Error("This gallery has no current bundle inventory. Rebuild or download the complete updated repository.");
    }
    if (!selection || selection.schema_version !== 1 || !Array.isArray(selection.asset_ids) ||
      !selection.asset_ids.length || selection.asset_ids.length > 10000 ||
      new Set(selection.asset_ids).size !== selection.asset_ids.length) {
      throw new Error("Choose at least one texture, with each asset selected once.");
    }
    // Validate optional recipes against exact source identities before reading.
    core.parseRecipe(selection, index.assets);
    const selectionCopy = JSON.parse(new TextDecoder().decode(jsonBytes(selection)));
    const selectedIds = new Set(selectionCopy.asset_ids);
    const assets = index.assets.filter(function (asset) { return selectedIds.has(asset.id); })
      .map(function (asset) { return JSON.parse(JSON.stringify(asset)); })
      .sort(function (a, b) { return compare(a.id, b.id); });
    if (assets.length !== selectedIds.size || new Set(assets.map(function (asset) { return asset.id; })).size !== assets.length) {
      throw new Error("The selection and catalog asset identities do not match.");
    }
    const packs = new Set(assets.map(function (asset) { return asset.pack; }));
    const files = assets.map(function (asset) {
      return { path: checkedPath(asset.path), archive_path: checkedPath(asset.path), sha256: asset.sha256,
        bytes: asset.source_bytes, role: "source_png", asset_id: asset.id };
    });
    index.bundle.provenance.forEach(function (entry) {
      if (!entry || !Array.isArray(entry.packs) || !entry.packs.some(function (pack) { return packs.has(pack); })) return;
      const path = checkedPath(entry.path);
      if (entry.archive_path !== "provenance/" + path) throw new Error("The gallery provenance inventory is inconsistent.");
      files.push({ path: path, archive_path: checkedPath(entry.archive_path), sha256: entry.sha256,
        bytes: entry.bytes, role: "provenance" });
    });
    const seen = new Set();
    files.forEach(function (file) {
      if (seen.has(file.archive_path.toLowerCase()) || !hex256.test(file.sha256) ||
        !Number.isSafeInteger(file.bytes) || file.bytes < 0 || file.bytes > MAX_FILE_BYTES) {
        throw new Error("The gallery contains a duplicate, oversized, or unverified bundle source.");
      }
      seen.add(file.archive_path.toLowerCase());
    });
    // A missing provenance inventory must fail before any source reads.
    assets.forEach(function (asset) {
      const catalogSources = (index.source_catalogs || []).filter(function (source) {
        return source.path === asset.catalog_path && source.pack === asset.pack;
      });
      if (catalogSources.length !== 1 || !hex256.test(catalogSources[0].sha256)) {
        throw new Error("The gallery's source-catalog identity is inconsistent.");
      }
      const required = [[asset.catalog_path, catalogSources[0].sha256],
        [asset.pack_path + "/README.md", null], [asset.stage + "/readme.md", null]];
      if (asset.generation_metadata_path) required.push([asset.generation_metadata_path, asset.generation_metadata_sha256]);
      if (asset.review) required.push([asset.review.source_path, asset.review.sha256]);
      required.forEach(function (requirement) {
        const path = requirement[0], hash = requirement[1];
        const matches = files.filter(function (file) { return file.role === "provenance" && file.path === path; });
        if (matches.length !== 1 || (hash !== null && (!hex256.test(hash) || matches[0].sha256 !== hash))) {
          throw new Error("The gallery lacks required provenance for " + asset.title + ". Rebuild or download an updated copy.");
        }
      });
    });
    const total = files.reduce(function (sum, file) { return sum + file.bytes; }, 0);
    if (total > MAX_TOTAL_BYTES) throw new Error("This selection exceeds the browser's 256 MiB export limit. Export a smaller set or use the Python exporter.");
    files.sort(function (a, b) { return compare(a.archive_path, b.archive_path); });
    return { assets: assets, selection: selectionCopy, files: files, source_bytes: total };
  }

  const crcTable = new Uint32Array(256);
  for (let index = 0; index < 256; index += 1) {
    let value = index;
    for (let bit = 0; bit < 8; bit += 1) value = (value & 1) ? (0xedb88320 ^ (value >>> 1)) : value >>> 1;
    crcTable[index] = value >>> 0;
  }

  function crc32(data) {
    let crc = 0xffffffff;
    for (let index = 0; index < data.length; index += 1) crc = crcTable[(crc ^ data[index]) & 255] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
  }

  function storedZip(entries) {
    // ZIP method 0 is deliberate: PNG bytes are already compressed. Fixed DOS
    // time/date, UTF-8 names, permissions and order make repeated exports stable.
    if (!Array.isArray(entries) || !entries.length || entries.length > 65535) throw new Error("Unsupported ZIP member count.");
    const ordered = entries.slice().sort(function (a, b) { return compare(a.path, b.path); });
    const local = [], central = [], seen = new Set();
    let offset = 0, centralSize = 0;
    ordered.forEach(function (entry) {
      const path = checkedPath(entry.path), name = encoder.encode(path), data = bytes(entry.data);
      if (seen.has(path.toLowerCase()) || data.length > MAX_FILE_BYTES) throw new Error("Duplicate or oversized ZIP member.");
      seen.add(path.toLowerCase());
      const checksum = crc32(data);
      const header = new Uint8Array(30 + name.length), view = new DataView(header.buffer);
      view.setUint32(0, 0x04034b50, true);
      view.setUint16(4, 20, true); // ZIP 2.0 compatibility.
      view.setUint16(6, 0x0800, true); // UTF-8 filenames.
      view.setUint16(8, 0, true); // Stored, no compression.
      view.setUint16(12, 33, true); // 1980-01-01, time 00:00.
      view.setUint32(14, checksum, true);
      view.setUint32(18, data.length, true); view.setUint32(22, data.length, true);
      view.setUint16(26, name.length, true); header.set(name, 30);
      local.push(header, data);
      const directory = new Uint8Array(46 + name.length), cv = new DataView(directory.buffer);
      cv.setUint32(0, 0x02014b50, true);
      cv.setUint16(4, 0x0314, true); cv.setUint16(6, 20, true);
      cv.setUint16(8, 0x0800, true); cv.setUint16(10, 0, true); cv.setUint16(14, 33, true);
      cv.setUint32(16, checksum, true); cv.setUint32(20, data.length, true); cv.setUint32(24, data.length, true);
      cv.setUint16(28, name.length, true); cv.setUint32(38, 0x81a40000, true); // regular file 0644.
      cv.setUint32(42, offset, true); directory.set(name, 46);
      central.push(directory); centralSize += directory.length; offset += header.length + data.length;
      if (offset + centralSize > MAX_TOTAL_BYTES + 4 * MAX_METADATA_BYTES) throw new Error("The ZIP exceeds the browser export limit.");
    });
    const end = new Uint8Array(22), view = new DataView(end.buffer);
    view.setUint32(0, 0x06054b50, true);
    view.setUint16(8, ordered.length, true); view.setUint16(10, ordered.length, true);
    view.setUint32(12, centralSize, true); view.setUint32(16, offset, true);
    return new Blob(local.concat(central, [end]), { type: "application/zip" });
  }

  function readme(count, preview) {
    return encoder.encode([
      "# Slopaterial material selection", "",
      "This bundle contains " + count + " original PNG textures. Their stored bytes and repository paths are unchanged.",
      "This browser export contains PNGs; use tools/export_bundle.py --include-pat for original Pack 02 GIMP PAT reconstruction.", "",
      "## Contents", "",
      "- catalog.json describes the selected assets, source identity, maturity and archive paths.",
      "- manifest.json records SHA-256 and byte size for every other member.",
      "- selection.json reopens in a matching full Slopaterial gallery or Python bundle exporter.",
      "- provenance/ retains complete source catalogs and pack/stage notes, including assets outside this selection.",
      preview ? "- selection.json also retains the source-bound preview recipe. Preview settings never change the PNG files." : "", "",
      "## Material status", "",
      "These are 2D illustration fills, not measured PBR maps. Maturity labels and source identity are retained.",
      "No production approval or new licensing terms are asserted. Inspect repeats at the intended drawing scale.", "",
      "## GIMP", "",
      "GIMP can use PNGs as patterns. Add the chosen PNG folder in Preferences > Folders > Patterns, then refresh Patterns.",
      "Keep opaque surface fills below linework and transparent ink on its own layer.",
      "https://docs.gimp.org/3.0/en/gimp-concepts-patterns.html", "",
      "## Independent verification", "",
      "From a full Slopaterial checkout run:", "",
      "```sh", "python tools/export_bundle.py --verify path/to/this-bundle.zip", "```", "",
      "The manifest checks internal consistency. Compare the asset or archive SHA-256 with a trusted source to establish origin.", "",
    ].join("\n"));
  }

  async function build(index, selection, readSource, options) {
    options = options || {};
    if (typeof readSource !== "function") throw new Error("Choose a source folder before exporting.");
    const pending = plan(index, selection), entries = [], members = [];
    const checkCancel = function () {
      if (options.signal && options.signal.aborted) throw new DOMException("Export cancelled.", "AbortError");
    };
    const add = async function (path, data, role, assetId, knownHash) {
      checkCancel();
      const record = { path: checkedPath(path), bytes: data.length, role: role, sha256: knownHash || await sha256(data) };
      if (assetId) record.asset_id = assetId;
      entries.push({ path: path, data: data }); members.push(record);
    };
    let loaded = 0;
    for (const source of pending.files) {
      checkCancel();
      if (options.onProgress) options.onProgress({ completed: loaded, total: pending.files.length, path: source.path });
      const data = bytes(await readSource(source, options.signal));
      if (data.length !== source.bytes || await sha256(data) !== source.sha256) {
        throw new Error("Source verification failed: " + source.path + ". Choose the complete repository version matching this gallery.");
      }
      await add(source.archive_path, data, source.role, source.asset_id, source.sha256); loaded += 1;
    }
    const normalized = pending.assets.map(function (asset) {
      const copy = Object.assign({}, asset, { archive_path: asset.path, archive_pat_path: null });
      ["preview", "preview_dimensions", "preview_pixels_sha256", "source_bytes"].forEach(function (key) { delete copy[key]; });
      return copy;
    });
    await add("README.md", readme(normalized.length, Boolean(pending.selection.preview)), "metadata");
    await add("catalog.json", jsonBytes({ schema_version: 1, assets: normalized }), "metadata");
    await add("selection.json", jsonBytes(pending.selection), "metadata");
    const manifest = { schema_version: 1, format: "slopaterial-selection", asset_count: normalized.length,
      pat_count: 0, pat_requested: false, pat_unavailable: [], production_approved: false,
      members: members.sort(function (a, b) { return compare(a.path, b.path); }) };
    entries.push({ path: "manifest.json", data: jsonBytes(manifest) });
    checkCancel();
    if (options.onProgress) options.onProgress({ completed: loaded, total: pending.files.length, path: "Preparing ZIP" });
    const blob = storedZip(entries);
    return { blob: blob, asset_count: normalized.length, member_count: entries.length, bytes: blob.size, manifest: manifest };
  }

  function folderReader(fileList) {
    const sources = new Map();
    let folder = null;
    for (const file of Array.from(fileList || [])) {
      if (typeof file.webkitRelativePath !== "string" || !file.webkitRelativePath.includes("/")) {
        throw new Error("Choose the extracted Slopaterial repository folder, containing gallery, roughref and mediumqual.");
      }
      const components = file.webkitRelativePath.split("/");
      const root = components.shift();
      if (folder !== null && root !== folder) throw new Error("Choose one complete repository folder.");
      folder = root;
      const path = components.join("/");
      // Ignore unrelated files until the verified export plan asks for them.
      if (sources.has(path)) throw new Error("The chosen folder contains duplicate file paths.");
      sources.set(path, file);
    }
    if (!sources.size) throw new Error("No folder was chosen. Your selection is unchanged.");
    const reader = async function (expected, signal) {
      if (signal && signal.aborted) throw new DOMException("Export cancelled.", "AbortError");
      const file = sources.get(checkedPath(expected.path));
      if (!file || file.size !== expected.bytes) throw new Error("Missing or changed source: " + expected.path + ". Choose the complete matching repository folder.");
      return new Uint8Array(await file.arrayBuffer());
    };
    reader.folderName = folder;
    return reader;
  }

  return Object.freeze({ plan: plan, build: build, folderReader: folderReader, storedZip: storedZip,
    checkedPath: checkedPath, sha256: sha256, crc32: crc32, MAX_FILE_BYTES: MAX_FILE_BYTES, MAX_TOTAL_BYTES: MAX_TOTAL_BYTES });
});
