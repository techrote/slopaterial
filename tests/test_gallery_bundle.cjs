/* Browser ZIP bytes are checked by Python's independent ZIP/bundle reader. */
"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const bundle = require("../gallery/bundle.js");
const root = path.resolve(__dirname, "..");
const script = fs.readFileSync(path.join(root, "gallery/catalog.js"), "utf8");
const index = JSON.parse(script.split("window.SLOPATERIAL_CATALOG = ")[1].trim().slice(0, -1));
const identifiers = ["material_texture_pack_01:seamless_pale_concrete_stone_texture",
  "material_texture_pack_02:07_Technical_Square_Grid", "material_texture_pack_03:celadon_crazed_ceramic"];
const selection = { schema_version: 1, title: "Portable source witness", asset_ids: identifiers };
const read = async function (entry) { return new Uint8Array(fs.readFileSync(path.join(root, entry.path))); };

function python(code, args) {
  const result = spawnSync(process.env.PYTHON || "python", ["-c", code].concat(args || []), { encoding: "utf8", cwd: root });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return result.stdout.trim();
}

test("ZIP CRC and SHA match independently published simple-vector digests", async function () {
  const data = new TextEncoder().encode("123456789");
  assert.equal(bundle.crc32(data), 0xcbf43926);
  assert.equal(await bundle.sha256(new TextEncoder().encode("abc")),
    "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
});

test("stored ZIP has native UTF-8 names, fixed timestamps, valid CRC and unchanged bytes", async function () {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "slopaterial-zip-"));
  try {
    const file = path.join(directory, "unicode.zip");
    const blob = bundle.storedZip([{ path: "notes/caf\u00e9.txt", data: new TextEncoder().encode("source bytes\n") },
      { path: "binary.bin", data: new Uint8Array([0, 255, 127, 128]) }]);
    fs.writeFileSync(file, new Uint8Array(await blob.arrayBuffer()));
    python("import sys,zipfile,stat\nwith zipfile.ZipFile(sys.argv[1]) as z:\n assert z.testzip() is None\n assert z.read('notes/caf\u00e9.txt') == b'source bytes\\n'\n assert z.read('binary.bin') == bytes([0,255,127,128])\n for i in z.infolist():\n  assert i.date_time == (1980,1,1,0,0,0)\n  assert i.compress_type == zipfile.ZIP_STORED\n  assert i.flag_bits & 0x800\n  assert stat.S_IFMT(i.external_attr >> 16) == stat.S_IFREG", [file]);
  } finally { fs.rmSync(directory, { recursive: true, force: true }); }
});

test("mixed browser PNG bundle passes independent Python provenance verification", async function () {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "slopaterial-bundle-"));
  try {
    const result = await bundle.build(index, selection, read);
    assert.equal(result.asset_count, 3);
    assert.equal(result.manifest.pat_count, 0);
    const file = path.join(directory, "sources.zip");
    const data = new Uint8Array(await result.blob.arrayBuffer());
    fs.writeFileSync(file, data);
    const output = python("import sys,json,zipfile,hashlib\nfrom pathlib import Path\nfrom tools.export_bundle import verify_bundle\np=Path(sys.argv[1]); report=verify_bundle(p)\nwith zipfile.ZipFile(p) as z:\n c=json.loads(z.read('catalog.json'))\n for a in c['assets']:\n  assert z.read(a['archive_path']) == Path(a['path']).read_bytes()\n  assert a['archive_pat_path'] is None\n  assert 'preview' not in a\n assert json.loads(z.read('selection.json'))['title'] == 'Portable source witness'\nprint(json.dumps(report))", [file]);
    assert.equal(JSON.parse(output).verified, true);
    assert.equal(JSON.parse(output).asset_count, 3);
    // Output filename, OS and source mtimes never enter the archive bytes.
    const again = await bundle.build(index, selection, read);
    assert.deepEqual(new Uint8Array(await again.blob.arrayBuffer()), data);
  } finally { fs.rmSync(directory, { recursive: true, force: true }); }
});

test("source and provenance changes stop a browser export", async function () {
  for (const role of ["source_png", "provenance"]) {
    await assert.rejects(bundle.build(index, selection, async function (entry) {
      const data = await read(entry);
      if (entry.role === role && data.length) data[0] ^= 1;
      return data;
    }), /Source verification failed/);
  }
  await assert.rejects(bundle.build(index, selection, async function () { return new Uint8Array(0); }), /Source verification failed/);
});

test("invalid recipes, missing provenance, path escapes and limits fail before reading", async function () {
  let reads = 0;
  const neverRead = async function () { reads += 1; throw new Error("Unexpected read"); };
  const variants = [
    [index, { schema_version: 1, asset_ids: [] }],
    [index, { schema_version: 1, asset_ids: [identifiers[0], identifiers[0]] }],
    [index, { schema_version: 1, asset_ids: ["missing:asset"] }],
    [index, { ...selection, preview: { schema_version: 999 } }],
    [{ ...index, bundle: { schema_version: 1, provenance: [] } }, selection],
  ];
  for (const [data, chosen] of variants) await assert.rejects(bundle.build(data, chosen, neverRead));
  const bad = JSON.parse(JSON.stringify(index));
  bad.assets.find(a => a.id === identifiers[0]).source_bytes = bundle.MAX_FILE_BYTES + 1;
  await assert.rejects(bundle.build(bad, selection, neverRead), /oversized/);
  assert.equal(reads, 0);
  for (const field of ["review", "generation", "catalog"]) {
    const inconsistent = JSON.parse(JSON.stringify(index));
    const asset = inconsistent.assets.find(a => a.id === identifiers[2]);
    if (field === "review") asset.review.sha256 = "0".repeat(64);
    if (field === "generation") asset.generation_metadata_sha256 = "0".repeat(64);
    if (field === "catalog") inconsistent.source_catalogs.find(source => source.pack === asset.pack).sha256 = "0".repeat(64);
    await assert.rejects(bundle.build(inconsistent, selection, neverRead), /provenance/);
  }
  assert.equal(reads, 0);
  for (const name of ["../escape.png", "/absolute", "C:/file", "a\\b", "a//b", "CON.txt", "dir/file.", "dir/NUL", "a\u0000b"]) {
    assert.throws(() => bundle.checkedPath(name), /unsafe/);
  }
  assert.throws(() => bundle.storedZip([{ path: "A", data: new Uint8Array() }, { path: "a", data: new Uint8Array() }]), /Duplicate/);
});

test("explicit folder reader reads only requested matching paths and preserves bytes", async function () {
  let readCount = 0;
  const file = { webkitRelativePath: "My materials/roughref/example.png", size: 3,
    arrayBuffer: async function () { readCount += 1; return new Uint8Array([0, 20, 255]).buffer; } };
  const unrelated = { webkitRelativePath: "My materials/unrelated.txt", size: 100,
    arrayBuffer: async function () { throw new Error("Unrelated file must not be read"); } };
  const reader = bundle.folderReader([file, unrelated]);
  assert.equal(reader.folderName, "My materials");
  assert.deepEqual(await reader({ path: "roughref/example.png", bytes: 3 }), new Uint8Array([0, 20, 255]));
  assert.equal(readCount, 1);
  await assert.rejects(reader({ path: "roughref/missing.png", bytes: 3 }), /Missing/);
  await assert.rejects(reader({ path: "roughref/example.png", bytes: 4 }), /changed/);
  assert.throws(() => bundle.folderReader([]), /No folder/);
  assert.throws(() => bundle.folderReader([{ webkitRelativePath: "example.png" }]), /repository folder/);
  assert.throws(() => bundle.folderReader([file, { ...unrelated, webkitRelativePath: "Other/unrelated.txt" }]), /one complete/);
});

test("cancellation stops before file reads and invalid JSON metadata is rejected", async function () {
  const controller = new AbortController(); controller.abort();
  await assert.rejects(bundle.build(index, selection, async function () { throw new Error("Read after cancellation"); }, { signal: controller.signal }), /cancelled/);
  assert.throws(() => bundle.plan(index, { ...selection, extra: NaN }), /finite JSON/);
});
