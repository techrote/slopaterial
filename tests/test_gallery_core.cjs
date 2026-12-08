"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const core = require("../gallery/core.js");

const assets = [
  {id:"p2:brass", title:"Satin Brass", pack:"p2", pack_title:"Pack 02", stage:"mediumqual", category:"metals", kind:"metal", has_alpha:false, description:"warm brushed surface", tags:["gimp"], base_rgb:[150,130,90]},
  {id:"p2:grid", title:"Technical Square Grid", pack:"p2", pack_title:"Pack 02", stage:"mediumqual", category:"fill_patterns", has_alpha:true, description:"ink pattern", tags:["gimp"]},
  {id:"p1:steel", title:"Blue Grey Steel", pack:"p1", pack_title:"Pack 01", stage:"roughref", category:"metals", has_alpha:false, description:"cool brushed surface", tags:[], base_rgb:[80,90,100]},
];

test("search uses all terms, quoted phrases and exclusions without regex evaluation", () => {
  assert.deepEqual(core.filterAssets(assets,{query:'"brushed surface" -cool'}).map(a=>a.id),["p2:brass"]);
  assert.equal(core.filterAssets(assets,{query:"brass grid"}).length,0);
  assert.equal(core.filterAssets(assets,{query:".*"}).length,0);
  assert.equal(core.filterAssets(assets,{query:"SÁTIN_BRASS"})[0].id,"p2:brass");
  assert.equal(core.filterAssets(assets,{query:"transparent alpha"})[0].id,"p2:grid");
});

test("filters combine and selection stays independent of visible subset", () => {
  const saved = new Set(["p2:brass","p1:steel"]);
  assert.deepEqual(core.filterAssets(assets,{category:"metals",stage:"roughref",savedOnly:true},saved).map(a=>a.id),["p1:steel"]);
  assert.equal(core.filterAssets(assets,{kind:"overlay",savedOnly:true},saved).length,0);
  assert.equal(saved.size,2);
  assert.equal(core.filterAssets(assets,{kind:"overlay"})[0].id,"p2:grid");
  assert.deepEqual(core.filterAssets(assets,{paletteIds:new Set(["p2:brass","p2:grid"]),kind:"material"}).map(a=>a.id),["p2:brass"]);
});

test("common spelling and material aliases also work in phrases and exclusions", () => {
  assert.equal(core.filterAssets(assets,{query:'"blue gray"'})[0].id,"p1:steel");
  assert.equal(core.filterAssets(assets,{query:"metal -gray"})[0].id,"p2:brass");
  assert.equal(core.filterAssets(assets,{query:"overlay"})[0].id,"p2:grid");
});

test("sorting is deterministic and does not mutate source data", () => {
  const before = assets.map(a=>a.id);
  assert.deepEqual(core.filterAssets(assets,{sort:"brightness"}).map(a=>a.id),["p2:brass","p1:steel","p2:grid"]);
  assert.deepEqual(assets.map(a=>a.id),before);
});

test("only local traversal-free source paths become links", () => {
  for (const value of ["../secret","/etc/passwd","https://example.test/x","C:/x","x\\y","x/../y","x//y","x/./y","x\n.png"]) {
    assert.equal(core.safeAssetPath(value),false,value);
    assert.throws(()=>core.sourceUrl(value),/Unsafe/);
  }
  assert.equal(core.sourceUrl("pack/a b#c?.png"),"../pack/a%20b%23c%3F.png");
});

test("selection import rejects malformed and unknown IDs rather than silently losing them", () => {
  assert.deepEqual([...core.parseSelection('{"schema_version":1,"asset_ids":["p2:brass","p2:brass"]}',assets)],["p2:brass"]);
  assert.throws(()=>core.parseSelection({schema_version:1,asset_ids:["missing"]},assets),/unknown/);
  assert.throws(()=>core.parseSelection({schema_version:2,asset_ids:[]},assets),/schema_version/);
  assert.throws(()=>core.parseSelection({schema_version:1,asset_ids:[null]},assets),/schema_version/);
  assert.deepEqual(core.selectionDocument(["b","a","b"]),{schema_version:1,asset_ids:["a","b"]});
});

test("deep links round-trip punctuation, unicode, filters and selected asset", () => {
  const state={query:'brass & "fine grain" café',category:"metals",pack:"p2",palette:"warm-workstation",stage:"mediumqual",kind:"material",savedOnly:true,sort:"brightness",asset:"p2:brass"};
  assert.deepEqual(core.readHash(core.writeHash(state)),state);
  assert.equal(core.readHash("#sort=evil&kind=evil").sort,"relevance");
  assert.equal(core.readHash("#q="+"x".repeat(3000)).query.length,2000);
});
