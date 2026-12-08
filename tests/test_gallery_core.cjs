"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const core = require("../gallery/core.js");

const assets = [
  {id:"p2:brass", title:"Satin Brass", pack:"p2", pack_title:"Pack 02", stage:"mediumqual", category:"metals", kind:"metal", has_alpha:false, description:"warm brushed surface", tags:["gimp"], base_rgb:[150,130,90]},
  {id:"p2:grid", title:"Technical Square Grid", pack:"p2", pack_title:"Pack 02", stage:"mediumqual", category:"fill_patterns", has_alpha:true, description:"ink pattern", tags:["gimp"]},
  {id:"p1:steel", title:"Blue Grey Steel", pack:"p1", pack_title:"Pack 01", stage:"roughref", category:"metals", has_alpha:false, description:"cool brushed surface", tags:[], base_rgb:[80,90,100]},
];
assets[0].sha256 = "a".repeat(64);
assets[0].source_sha256 = "f".repeat(64);
assets[1].sha256 = "b".repeat(64);
assets[2].sha256 = "c".repeat(64);

test("manual tile geometry uses exact half-up percentages shared by drawing exports", () => {
  assert.deepEqual(core.sourceTileSize([50,750],29),[15,218]);
  assert.deepEqual(core.sourceTileSize([3,2],50,150),[2,2]);
  assert.deepEqual(core.sourceTileSize([1254,1024],100),[1254,1024]);
  assert.deepEqual(core.sourceTileSize([1,2],5,25),[1,1]);
  assert.deepEqual(core.sourceTileSize([1024,1024],150,400),[6144,6144]);
  for (const args of [[[0,50],29],[[50,-1],29],[[50,50],29.5],[[50,50],100,0],[[50,50],100,Infinity],[[Number.MAX_SAFE_INTEGER,50],150,400]]) {
    assert.throws(()=>core.sourceTileSize(...args),/Source tile sizing/);
  }
});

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

test("deep links round-trip punctuation, unicode, filters, colour and selected asset", () => {
  const state={query:'brass & "fine grain" café',category:"metals",pack:"p2",palette:"warm-workstation",stage:"mediumqual",kind:"material",savedOnly:true,sort:"brightness",asset:"p2:brass",color:"#aabbcc"};
  assert.deepEqual(core.readHash(core.writeHash(state)),state);
  assert.equal(core.readHash("#sort=evil&kind=evil").sort,"relevance");
  assert.equal(core.readHash("#q="+"x".repeat(3000)).query.length,2000);
  assert.equal(core.readHash("#color=%23aBc&sort=brightness").color,"#aabbcc");
  assert.equal(core.readHash("#color=%23aBc&sort=brightness").sort,"brightness");
  assert.equal(core.readHash("#color=javascript:bad").color,"");
  assert.equal(core.readHash("#color=%23aabbcc%0a").color,"");
  assert.match(core.writeHash({sort:"name",color:"#AbC"}),/color=%23aabbcc/);
});

test("colour parsing uses the fixed strict byte and hex contract", () => {
  assert.deepEqual(core.parseColor("#aBc"),[170,187,204]);
  assert.deepEqual(core.parseColor("#00Ff7a"),[0,255,122]);
  assert.equal(core.colorHex([0,15,255]),"#000fff");
  for (const value of ["ffffff","#ffff","#ffffffff","red","#fff\n"," #fff","#aabbcc\n",[true,0,0],[0,1.2,0],[0,256,0],[0,-1,0],[0,0],null]) {
    assert.throws(()=>core.parseColor(value),/Colour must/,String(value));
  }
});

test("OKLab coordinates and complete material ranks agree with independent shared fixtures", () => {
  const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,"fixtures/color-matching-v1.json"),"utf8"));
  assert.equal(fixture.method,core.COLOR_METHOD);
  for (const vector of fixture.vectors) {
    const actual=core.srgbToOklab(vector.rgb);
    actual.forEach((value,index)=>{
      assert.ok(Math.abs(value-vector.oklab[index])<=fixture.vector_tolerance,JSON.stringify({rgb:vector.rgb,index,value,expected:vector.oklab[index]}));
      assert.ok(Math.abs(value-vector.xyz_reference_oklab[index])<=fixture.xyz_reference_tolerance);
    });
  }
  const before=JSON.stringify(fixture.library.assets);
  for (const ranking of fixture.library.rankings) {
    const actual=core.rankByColor(fixture.library.assets,ranking.target);
    assert.deepEqual(actual.map(asset=>({id:asset.id,distance_oklab:asset.color_match.distance_oklab})),ranking.matches);
    actual.forEach(asset=>assert.equal(asset.color_match.target_hex,core.colorHex(ranking.target)));
  }
  assert.equal(JSON.stringify(fixture.library.assets),before);
});

test("colour ranking composes filters, skips only missing base colours, and uses exact ASCII ties", () => {
  const tied=[{id:"p:a",base_rgb:[90,80,70],tags:["original"]},{id:"p:Z",base_rgb:[90,80,70]},{id:"p:null",base_rgb:null}];
  const result=core.rankByColor(tied,"#5a5046");
  assert.deepEqual(result.map(asset=>asset.id),["p:Z","p:a"]);
  assert.equal(result[0].color_match.distance_oklab,0);
  result[1].tags.push("changed");
  assert.deepEqual(tied[0].tags,["original"]);
  assert.equal(core.rankByColor(tied,"#000",0).length,0);
  assert.deepEqual(core.filterAssets(assets,{color:"#000",category:"metals",query:"brushed -warm"}).map(asset=>asset.id),["p1:steel"]);
  assert.equal(core.filterAssets(assets,{color:"#000",kind:"overlay"}).length,0);
  assert.equal(core.filterAssets(assets,{kind:"overlay"}).length,1);
  assert.deepEqual(core.filterAssets(assets,{color:"#000",savedOnly:true},new Set(["p2:brass","p2:grid"])).map(asset=>asset.id),["p2:brass"]);
  for (const invalid of [[{id:"p:A",base_rgb:null},{id:"p:a",base_rgb:null}],[{id:"p:line\n",base_rgb:[1,2,3]}],[{id:"p:bad",base_rgb:[false,0,0]}]]) {
    assert.throws(()=>core.rankByColor(invalid,"#000"));
  }
  assert.throws(()=>core.rankByColor(tied,"#000",true),/limit/);
});

const previewSettings = {
  repeats: 3, scale_percent: 75, fit_to_viewport: false,
  background: "dark", ink_opacity_percent: 40, seam_guides: true,
};

test("preview recipes retain source identities and round-trip a compatible pair", () => {
  const document = core.previewDocument(assets[0], assets[1], previewSettings);
  assert.deepEqual(document.asset_ids, ["p2:brass", "p2:grid"]);
  const parsed = core.parseRecipe(JSON.stringify(document), assets);
  assert.deepEqual([...parsed.ids], document.asset_ids);
  assert.equal(parsed.preview.primary_id, "p2:brass");
  assert.equal(parsed.preview.companion_id, "p2:grid");
  assert.equal(parsed.preview.stored_sha256["p2:brass"], "a".repeat(64));
  assert.equal(parsed.preview.scale_percent,75);
  document.preview.stored_sha256["p2:brass"] = "f".repeat(64);
  assert.equal(parsed.preview.stored_sha256["p2:brass"], "a".repeat(64));
  const solo = core.previewDocument(assets[1], null, previewSettings);
  assert.equal(core.parseRecipe(solo, assets).preview.companion_id,null);
  assert.equal(core.parseRecipe(core.selectionDocument(["p2:brass"]),assets).preview,null);
});

test("preview imports reject changed source bytes, absent IDs and incompatible alpha pairing", () => {
  const valid = core.previewDocument(assets[0], assets[1], previewSettings);
  let changed = structuredClone(valid);
  changed.preview.stored_sha256["p2:brass"] = "d".repeat(64);
  assert.throws(()=>core.parseRecipe(changed,assets),/SHA-256/);
  changed = structuredClone(valid); changed.asset_ids = ["p2:grid"];
  assert.throws(()=>core.parseRecipe(changed,assets),/primary/);
  changed = structuredClone(valid); changed.preview.companion_id = "missing:ink";
  assert.throws(()=>core.parseRecipe(changed,assets),/companion/);
  assert.throws(()=>core.previewDocument(assets[0],assets[2],previewSettings),/one opaque/);
  changed = structuredClone(valid); changed.preview.stored_sha256["extra"] = "a".repeat(64);
  assert.throws(()=>core.parseRecipe(changed,assets),/SHA-256/);
  changed = structuredClone(valid); changed.asset_ids.push("p2:brass");
  assert.throws(()=>core.parseRecipe(changed,assets),/duplicate/);
});

test("preview setting validation is strict about versions, unknown fields and finite integer bounds", () => {
  const invalid = [
    ["repeats",0], ["repeats",4], ["repeats",true], ["scale_percent",4],
    ["scale_percent",151], ["scale_percent",12.5], ["scale_percent",Infinity],
    ["ink_opacity_percent",NaN], ["ink_opacity_percent",-1], ["ink_opacity_percent",101],
    ["fit_to_viewport","false"], ["seam_guides",1], ["background","url(evil)"],
    ["schema_version",2], ["unknown_setting",1],
    ["ink_scale_percent",24], ["ink_scale_percent",401], ["ink_scale_percent",NaN],
    ["ink_scale_percent",50.5], ["ink_scale_percent",true], ["ink_scale_percent","50"],
    ["ink_color","#fff"], ["ink_color","red"], ["ink_color","#00ff0080"], ["ink_color","#aabbcc\n"], ["ink_color",42],
  ];
  for (const [key,value] of invalid) {
    const document=core.previewDocument(assets[0],assets[1],previewSettings);
    document.preview[key]=value;
    assert.throws(()=>core.parseRecipe(document,assets),/Preview recipe/,key+"="+String(value));
  }
  const document=core.previewDocument(assets[0],null,previewSettings);
  delete document.preview.seam_guides;
  assert.throws(()=>core.parseRecipe(document,assets),/complete supported/);
});

test("ink extensions keep old recipes stable and normalize explicit preview settings", () => {
  const original = core.previewDocument(assets[0], assets[1], previewSettings);
  const defaults = core.previewDocument(assets[0], assets[1], {...previewSettings, ink_scale_percent: 100, ink_color: null});
  assert.deepEqual(defaults, original);
  for (const scale of [25, 50, 100, 400]) {
    const recipe = core.previewDocument(assets[1], assets[0], {...previewSettings, ink_scale_percent: scale, ink_color: "#F100A2"});
    assert.equal(recipe.preview.ink_color, "#f100a2");
    assert.equal(recipe.preview.ink_scale_percent ?? 100, scale);
    assert.deepEqual(recipe.preview.stored_sha256, {"p2:grid": assets[1].sha256, "p2:brass": assets[0].sha256});
    assert.deepEqual(core.parseRecipe(JSON.stringify(recipe), assets).preview, recipe.preview);
  }
});

test("starter preview recipes are bound to the current embedded source catalog", () => {
  const sandbox = { window: {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../gallery/catalog.js"),"utf8"), sandbox);
  const realAssets = sandbox.window.SLOPATERIAL_CATALOG.assets;
  const folder = path.join(__dirname,"../examples/previews");
  const recipes = fs.readdirSync(folder).filter(name=>name.endsWith(".json"));
  assert.ok(recipes.length >= 3);
  for (const name of recipes) {
    const recipe = JSON.parse(fs.readFileSync(path.join(folder,name),"utf8"));
    const parsed = core.parseRecipe(recipe,realAssets);
    const used = [parsed.preview.primary_id, parsed.preview.companion_id].filter(Boolean);
    assert.deepEqual(Array.from(parsed.ids).sort(), used.sort(), name);
    assert.deepEqual(Object.keys(parsed.preview.stored_sha256).sort(), used, name);
  }
});
