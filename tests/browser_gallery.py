#!/usr/bin/env python3
"""Optional real-browser regressions for Slopaterial's static material gallery.

Install separately from the core tools:
    python -m pip install -r requirements-browser.txt
    python -m playwright install chromium firefox
    python tests/browser_gallery.py --browser chromium --browser firefox

Runs fresh isolated browser contexts against both file:// (offline from the
start) and a temporary localhost HTTP server. It never controls a user's
existing browser session, publishes a site, or modifies source assets.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import functools
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import importlib.metadata
import io
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.catalog import build_index
from tools.color_match import rank_by_color
from tools.export_bundle import verify_bundle
from PIL import Image


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@contextmanager
def local_server(root: Path):
    handler = functools.partial(QuietHandler, directory=str(root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class GalleryBrowserSuite:
    def __init__(self, root: Path, browser, browser_name: str, base_url: str, output: Path, timeout: int):
        self.root = root
        self.browser = browser
        self.browser_name = browser_name
        self.base_url = base_url
        self.output = output
        self.timeout = timeout
        self.index = build_index(root)
        self.assets = self.index["assets"]
        self.by_id = {asset["id"]: asset for asset in self.assets}
        self.material = self.find_asset("01_Satin_Brass")
        self.ink = self.find_asset("07_Technical_Square_Grid")
        self.rough = next(asset for asset in self.assets if asset["stage"] == "roughref" and asset["dimensions"][0] != self.ink["dimensions"][0])
        self.results = []
        self.mode = ""
        self.page = None
        self.expect = None

    def find_asset(self, source_id: str):
        matches = [asset for asset in self.assets if asset["source_id"] == source_id]
        if len(matches) != 1:
            raise ValueError(f"Regression fixture asset is missing or ambiguous: {source_id}")
        return matches[0]

    def entry_url(self):
        if self.mode == "file":
            return (self.root / "gallery/index.html").as_uri()
        return self.base_url + "/gallery/index.html"

    def screenshot(self, name: str):
        path = self.output / f"{self.browser_name}-{self.mode}-{name}.png"
        self.page.screenshot(path=str(path), animations="disabled")
        return str(path)

    def instrument_file_pickers(self):
        # DOM observers do not intercept native file choosers. In particular,
        # do not add a permanent Playwright filechooser listener here: that
        # would change the native path this diagnostic is meant to observe.
        self.page.add_init_script("""(() => {
          const events = [], identities = new WeakMap();
          let nextIdentity = 1;
          const watched = new Set(['selection-file','source-folder','open-recipe','open-preview',
            'import-selection','export-bundle','export-preview','choose-source-folder']);
          const identity = element => {
            if (!identities.has(element)) identities.set(element,nextIdentity++);
            return identities.get(element);
          };
          const activation = () => navigator.userActivation ? {
            active:navigator.userActivation.isActive,everActive:navigator.userActivation.hasBeenActive
          } : null;
          const describe = element => element ? {
            id:element.id,identity:identity(element),connected:element.isConnected,
            parent:element.parentElement && (element.parentElement.id || element.parentElement.tagName),
            disabled:Boolean(element.disabled),files:element.files ? element.files.length : null
          } : null;
          for (const phase of ['capture','bubble']) {
            for (const name of ['pointerdown','click','cancel','input','change']) {
              document.addEventListener(name,event => {
                const target=event.target;
                if (!target || !watched.has(target.id)) return;
                events.push({type:event.type,phase,trusted:event.isTrusted,prevented:event.defaultPrevented,
                  at_ms:Math.round(performance.now()),target:describe(target),activation:activation(),
                  dialog_open:Boolean(document.getElementById('detail-dialog')?.open),
                  focused:document.activeElement && document.activeElement.id});
                if (events.length>100) events.splice(0,events.length-100);
              },phase==='capture');
            }
          }
          window.__slopaterialPickerSnapshot=() => ({events:events.slice(),activation:activation(),
            recipe:describe(document.getElementById('selection-file')),
            folder:describe(document.getElementById('source-folder')),
            dialog_open:Boolean(document.getElementById('detail-dialog')?.open),
            focused:document.activeElement && document.activeElement.id});
        })()""")

    def reset(self):
        self.page.goto(self.entry_url(), wait_until="load")
        self.page.wait_for_function("window.SLOPATERIAL_CATALOG && document.querySelectorAll('.material-card').length > 0")
        self.expect(self.page.locator("#result-count")).to_have_text(str(len(self.assets)))

    def inspect(self, asset):
        self.page.get_by_role("button", name="Inspect " + asset["title"], exact=True).click()
        self.expect(self.page.locator("#detail-dialog")).to_be_visible()
        self.expect(self.page.locator("#detail-title")).to_have_text(asset["title"])

    def source_image_loaded(self):
        self.expect(self.page.locator("#preview-error")).to_be_hidden()
        self.page.wait_for_function("""() => {
          const background = getComputedStyle(document.getElementById('base-layer')).backgroundImage;
          const ink = getComputedStyle(document.getElementById('ink-layer')).backgroundImage;
          const tint = document.getElementById('ink-tint');
          return background !== 'none' || ink !== 'none' || (tint && !tint.hidden && tint.dataset.color);
        }""")
        self.page.evaluate("""async () => {
          const layers = ['base-layer', 'ink-layer'];
          await Promise.all(layers.map(id => {
            const background = getComputedStyle(document.getElementById(id)).backgroundImage;
            if (background === 'none') return Promise.resolve();
            const source = background.slice(4, -1).replace(/^["']|["']$/g, '');
            return new Promise((resolve, reject) => {
              const image = new Image();
              image.onload = () => image.naturalWidth ? resolve() : reject(new Error('Empty image'));
              image.onerror = () => reject(new Error('Source layer could not decode: ' + source));
              image.src = source;
            });
          }));
        }""")

    def no_page_overflow(self):
        dimensions = self.page.evaluate("({width: innerWidth, scroll: document.documentElement.scrollWidth})")
        assert dimensions["scroll"] <= dimensions["width"] + 1, dimensions

    def test_initial_library(self):
        self.expect(self.page.locator(".material-card")).to_have_count(len(self.assets))
        self.expect(self.page.locator("#collection-total")).to_have_text(str(len(self.assets)))
        first = self.page.locator(".card-image img").first
        self.expect(first).to_be_visible()
        self.page.wait_for_function("document.querySelector('.card-image img').complete && document.querySelector('.card-image img').naturalWidth > 0")
        self.no_page_overflow()
        self.screenshot("library")

    def test_search_filters_and_empty_state(self):
        search = self.page.get_by_role("searchbox", name="Search materials")
        search.fill("brass")
        assert 0 < int(self.page.locator("#result-count").inner_text()) < len(self.assets)
        self.expect(self.page.get_by_role("button", name="Inspect " + self.material["title"], exact=True)).to_be_visible()
        search.fill("aluminum")
        assert 0 < int(self.page.locator("#result-count").inner_text()) < len(self.assets)
        aluminium = self.find_asset("seamless_brushed_aluminium_texture")
        self.expect(self.page.get_by_role("button", name="Inspect " + aluminium["title"], exact=True)).to_be_visible()
        search.fill("no-such-surface-93742")
        self.expect(self.page.locator("#result-count")).to_have_text("0")
        self.expect(self.page.locator("#empty-results")).to_be_visible()
        self.page.get_by_role("button", name="Show all textures", exact=True).click()
        self.page.get_by_role("combobox", name="Type", exact=True).select_option("overlay")
        self.expect(self.page.locator("#result-count")).to_have_text(str(sum(asset["has_alpha"] for asset in self.assets)))
        self.page.get_by_role("button", name="Reset filters", exact=True).click()
        self.page.get_by_role("combobox", name="Collection", exact=True).select_option(self.material["pack"])
        self.page.get_by_role("combobox", name="Family", exact=True).select_option("metals")
        expected = [asset for asset in self.assets if asset["pack"] == self.material["pack"] and asset["category"] == "metals"]
        self.expect(self.page.locator("#result-count")).to_have_text(str(len(expected)))
        self.page.get_by_role("combobox", name="Maturity", exact=True).select_option("roughref")
        self.expect(self.page.locator("#result-count")).to_have_text("0")

    def test_repeat_scale_layers_and_source_download(self):
        self.inspect(self.material)
        self.page.get_by_role("combobox", name="Ink overlay", exact=True).select_option(self.ink["id"])
        self.page.get_by_role("button", name="100%", exact=True).click()
        expected = self.material["dimensions"][0] * 2
        self.expect(self.page.locator("#preview-stage")).to_have_css("width", f"{expected}px")
        self.page.get_by_role("button", name="3 × 3", exact=True).click()
        self.expect(self.page.locator("#preview-stage")).to_have_css("width", f"{self.material['dimensions'][0] * 3}px")
        self.page.get_by_label("Seam guides", exact=True).check()
        self.expect(self.page.locator("#seam-guides")).to_be_visible()
        strength = self.page.locator("#ink-opacity")
        strength.focus()
        strength.press("Home")
        self.expect(self.page.locator("#ink-layer")).to_have_css("opacity", "0")
        strength.press("End")
        self.expect(self.page.locator("#ink-layer")).to_have_css("opacity", "1")
        self.page.get_by_role("button", name="Fit", exact=True).click()
        self.source_image_loaded()
        self.screenshot("repeat-inspector")
        return self.download_original_source(self.material)

    def test_colour_retrieval_preserves_filters_sort_and_source_identity(self):
        self.page.get_by_role("button", name="Add " + self.material["title"] + " to selection", exact=True).click()
        self.page.get_by_role("button", name="Add " + self.ink["title"] + " to selection", exact=True).click()
        selection = self.page.evaluate("localStorage.getItem('slopaterial.selection.v1')")
        original_catalog = self.page.evaluate("JSON.stringify(window.SLOPATERIAL_CATALOG.assets)")
        search = self.page.get_by_role("searchbox", name="Search materials")
        search.fill("brass")
        self.page.get_by_role("combobox", name="Collection", exact=True).select_option(self.material["pack"])
        self.page.get_by_role("combobox", name="Family", exact=True).select_option("metals")
        self.page.get_by_role("combobox", name="Sort by", exact=True).select_option("brightness")
        normal_ids = self.page.locator(".material-card").evaluate_all("nodes => nodes.map(node => node.dataset.assetId)")
        toggle = self.page.get_by_label("Match base colour", exact=True)
        target = self.page.get_by_role("textbox", name="Target colour hex", exact=True)
        toggle.check()
        target.fill("#648a6a")
        target.press("Enter")
        self.expect(search).to_have_value("brass")
        self.expect(self.page.locator("#filter-pack")).to_have_value(self.material["pack"])
        self.expect(self.page.locator("#filter-category")).to_have_value("metals")
        self.expect(self.page.locator("#sort")).to_be_disabled()
        self.expect(self.page.locator("#sort")).to_have_value("color")
        assert self.page.locator(".material-card").evaluate_all("nodes => nodes.map(node => node.dataset.assetId)") == normal_ids
        toggle.uncheck()
        self.expect(self.page.locator("#sort")).to_be_enabled()
        self.expect(self.page.locator("#sort")).to_have_value("brightness")
        assert self.page.locator(".material-card").evaluate_all("nodes => nodes.map(node => node.dataset.assetId)") == normal_ids
        self.expect(search).to_have_value("brass")
        self.page.get_by_role("button", name="Reset filters", exact=True).click()
        self.page.get_by_role("combobox", name="Sort by", exact=True).select_option("name")
        toggle.check()
        target.fill("#648a6a")
        target.press("Enter")
        expected = [asset["id"] for asset in rank_by_color(self.assets, "#648a6a")]
        actual = self.page.locator(".material-card").evaluate_all("nodes => nodes.map(node => node.dataset.assetId)")
        assert actual == expected, {"actual": actual, "expected": expected}
        self.expect(self.page.locator(".card-colour")).to_have_count(len(expected))
        self.expect(self.page.locator("#result-detail")).to_contain_text("Nearest catalogued base colours to #648a6a")
        before_invalid = self.page.url
        target.fill("#11223344")
        target.press("Enter")
        self.expect(target).to_have_attribute("aria-invalid", "true")
        self.expect(self.page.locator("#target-color-error")).to_contain_text("Results still use #648a6a")
        assert self.page.url == before_invalid
        assert self.page.locator(".material-card").evaluate_all("nodes => nodes.map(node => node.dataset.assetId)") == expected
        target.fill("#AbC")
        target.press("Enter")
        self.expect(target).to_have_value("#aabbcc")
        self.expect(target).to_have_attribute("aria-invalid", "false")
        self.expect(self.page.locator("#target-color-error")).to_be_hidden()
        assert "color=%23aabbcc" in self.page.url and "sort=name" in self.page.url
        self.page.reload(wait_until="load")
        self.expect(toggle).to_be_checked()
        self.expect(target).to_have_value("#aabbcc")
        self.expect(self.page.locator("#sort")).to_have_value("color")
        expected_reload = [asset["id"] for asset in rank_by_color(self.assets, "#aabbcc")]
        assert self.page.locator(".material-card").evaluate_all("nodes => nodes.map(node => node.dataset.assetId)") == expected_reload
        self.page.get_by_role("combobox", name="Type", exact=True).select_option("overlay")
        self.expect(self.page.locator("#result-count")).to_have_text("0")
        self.expect(self.page.locator("#empty-message")).to_contain_text("ink without a base colour")
        toggle.uncheck()
        self.expect(self.page.locator("#result-count")).to_have_text(str(sum(asset["has_alpha"] for asset in self.assets)))
        self.expect(self.page.locator("#sort")).to_have_value("name")
        self.expect(self.page.locator("#sort")).to_be_enabled()
        assert self.page.evaluate("localStorage.getItem('slopaterial.selection.v1')") == selection
        assert self.page.evaluate("JSON.stringify(window.SLOPATERIAL_CATALOG.assets)") == original_catalog
        self.page.get_by_role("combobox", name="Type", exact=True).select_option("")
        toggle.check()
        self.page.set_viewport_size({"width": 360, "height": 800})
        self.no_page_overflow()
        self.page.locator(".color-match-row").scroll_into_view_if_needed()
        self.screenshot("mobile-colour-retrieval")
        self.page.set_viewport_size({"width": 1440, "height": 1080})
        self.page.locator("#page-title").scroll_into_view_if_needed()
        self.screenshot("colour-retrieval")
        return {"method": "oklab-euclidean-v1", "ranked_sources": len(expected), "python_rank_parity": True,
                "ordinary_sort_restored": True, "canonical_catalog_unchanged": True}

    def download_original_source(self, asset):
        downloads, popups = [], []
        self.page.on("download", lambda download: downloads.append(download))
        self.page.on("popup", lambda popup: popups.append(popup))
        self.page.get_by_role("link", name=re.compile("Download source PNG")).click()
        deadline = time.monotonic() + self.timeout / 1000
        while not downloads and not popups and time.monotonic() < deadline:
            self.page.wait_for_timeout(50)
        if downloads:
            download = downloads[0]
            raw = Path(download.path()).read_bytes()
            assert download.suggested_filename == Path(asset["path"]).name
            access = "download"
        elif popups and self.mode == "file":
            popup = popups[0]
            popup.wait_for_load_state("load")
            assert popup.url == (self.root / asset["path"]).as_uri(), popup.url
            response = popup.reload(wait_until="load")
            assert response, "The source image tab did not return its file response"
            raw = response.body()
            popup.close()
            access = "original source opened in a separate image tab; local browser ignores forced download"
        else:
            raise AssertionError("The source link produced neither a PNG download nor a local image tab")
        assert hashlib.sha256(raw).hexdigest() == asset["sha256"], "Browser source PNG bytes differ from the canonical stored source"
        self.expect(self.page.locator("#detail-sha")).to_have_value(asset["sha256"])
        return {"source_access": access, "source_sha256": asset["sha256"]}

    def test_different_tile_sizes_preserve_source_pixel_scale(self):
        self.inspect(self.rough)
        self.page.get_by_role("combobox", name="Ink overlay", exact=True).select_option(self.ink["id"])
        self.page.get_by_role("button", name="100%", exact=True).click()
        self.expect(self.page.locator("#base-layer")).to_have_css("background-size", f"{self.rough['dimensions'][0]}px {self.rough['dimensions'][1]}px")
        self.expect(self.page.locator("#ink-layer")).to_have_css("background-size", f"{self.ink['dimensions'][0]}px {self.ink['dimensions'][1]}px")
        self.expect(self.page.locator("#seam-assessment")).to_contain_text("Unverified reference")
        self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
        self.inspect(self.ink)
        self.page.get_by_role("combobox", name="Base material", exact=True).select_option(self.material["id"])
        self.page.get_by_role("combobox", name="Paper / backdrop", exact=True).select_option("checker")
        self.expect(self.page.locator("#preview-stage")).to_have_class(re.compile("checker"))
        self.source_image_loaded()

    def test_selection_export_reimport_and_reload(self):
        self.page.get_by_role("button", name="Add " + self.material["title"] + " to selection", exact=True).click()
        self.page.get_by_role("button", name="Add " + self.ink["title"] + " to selection", exact=True).click()
        self.expect(self.page.locator("#saved-count")).to_have_text("2")
        self.page.get_by_role("searchbox", name="Search materials").fill("graphite")
        self.expect(self.page.locator("#saved-count")).to_have_text("2")
        self.page.get_by_role("button", name="Reset filters", exact=True).click()
        self.page.get_by_role("button", name=re.compile(r"^Selection 2$")).click()
        self.expect(self.page.locator("#result-count")).to_have_text("2")
        with self.page.expect_download() as downloaded:
            self.page.get_by_role("button", name="Save selection JSON", exact=True).click()
        download = downloaded.value
        expected_ids = sorted([self.material["id"], self.ink["id"]])
        data = json.loads(Path(download.path()).read_text(encoding="utf-8"))
        assert data == {"schema_version": 1, "asset_ids": expected_ids}, data
        assert download.suggested_filename == "slopaterial-selection.json"
        with tempfile.TemporaryDirectory() as temporary:
            selection = Path(temporary) / "selection.json"
            selection.write_text(json.dumps(data), encoding="utf-8")
            self.page.get_by_role("button", name="Clear selection", exact=True).click()
            self.expect(self.page.locator("#saved-count")).to_have_text("0")
            self.page.locator("#selection-file").set_input_files(selection)
            self.expect(self.page.locator("#saved-count")).to_have_text("2")
            bad = Path(temporary) / "unknown.json"
            bad.write_text(json.dumps({"schema_version": 1, "asset_ids": ["missing:asset"]}), encoding="utf-8")
            self.page.locator("#selection-file").set_input_files(bad)
            self.expect(self.page.locator("#toast")).to_contain_text("unknown asset")
            self.expect(self.page.locator("#saved-count")).to_have_text("2")
        self.page.reload(wait_until="load")
        self.expect(self.page.locator("#saved-count")).to_have_text("2")
        self.expect(self.page.locator("#result-count")).to_have_text("2")

    def test_independent_ink_size_tint_and_portable_recipe(self):
        self.inspect(self.rough)
        self.expect(self.page.locator("#ink-scale")).to_be_disabled()
        self.page.get_by_role("combobox", name="Ink overlay", exact=True).select_option(self.ink["id"])
        self.page.get_by_role("button", name="100%", exact=True).click()
        size = self.page.locator("#ink-scale")
        size.press("Home")
        for _ in range(25):
            size.press("ArrowRight")
        self.expect(size).to_have_value("50")
        self.expect(self.page.locator("#base-layer")).to_have_css("background-size", f"{self.rough['dimensions'][0]}px {self.rough['dimensions'][1]}px")
        self.expect(self.page.locator("#ink-layer")).to_have_css("background-size", f"{self.ink['dimensions'][0] // 2}px {self.ink['dimensions'][1] // 2}px")
        self.page.get_by_role("combobox", name="Ink colour", exact=True).select_option("custom")
        self.page.locator("#ink-colour").fill("#ff00ff")
        tint = self.page.locator("#ink-tint")
        self.expect(tint).to_be_visible()
        self.expect(tint).to_have_attribute("data-color", "#ff00ff")
        self.expect(self.page.locator("#ink-layer")).to_have_css("background-image", "none")
        self.source_image_loaded()
        pixels = Image.open(io.BytesIO(self.page.locator("#preview-scroll").screenshot())).convert("RGB")
        values = pixels.get_flattened_data() if hasattr(pixels, "get_flattened_data") else pixels.getdata()
        coloured = sum(red > green + 45 and blue > green + 45 and red > 100 and blue > 100 for red, green, blue in values)
        assert coloured > 100, f"Tint did not produce visible magenta ink pixels: {coloured}"
        self.screenshot("independent-ink-tint")
        with self.page.expect_download() as downloaded:
            self.page.get_by_role("button", name="Save preview recipe", exact=True).click()
        recipe = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
        assert recipe["preview"]["ink_scale_percent"] == 50
        assert recipe["preview"]["ink_color"] == "#ff00ff"
        self.page.get_by_role("button", name="Reset ink", exact=True).click()
        self.expect(size).to_have_value("100")
        self.expect(tint).to_be_hidden()
        self.expect(self.page.locator("#ink-colour-mode")).to_have_value("source")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tinted-preview.json"
            path.write_text(json.dumps(recipe), encoding="utf-8")
            with self.page.expect_file_chooser() as chosen:
                self.page.locator("#open-preview").click()
            chosen.value.set_files(path)
            self.expect(size).to_have_value("50")
            self.expect(self.page.locator("#ink-colour-mode")).to_have_value("custom")
            self.expect(self.page.locator("#ink-colour")).to_have_value("#ff00ff")
            self.expect(tint).to_be_visible()
        self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
        self.inspect(self.ink)
        self.page.get_by_role("combobox", name="Base material", exact=True).select_option(self.rough["id"])
        self.page.get_by_role("button", name="100%", exact=True).click()
        self.expect(self.page.locator("#preview-stage")).to_have_css("width", f"{self.ink['dimensions'][0]}px")
        self.expect(self.page.locator("#base-layer")).to_have_css("background-size", f"{self.rough['dimensions'][0]}px {self.rough['dimensions'][1]}px")
        size.press("End")
        self.page.get_by_role("button", name="3 × 3", exact=True).click()
        self.expect(self.page.locator("#preview-stage")).to_have_css("width", f"{self.ink['dimensions'][0] * 12}px")
        bounds = self.page.evaluate("""() => {
          const canvas = document.getElementById('ink-tint'), view = document.getElementById('preview-scroll');
          return {width:canvas.width,height:canvas.height,maxWidth:view.clientWidth*2+2,maxHeight:view.clientHeight*2+2};
        }""")
        assert bounds["width"] <= bounds["maxWidth"] and bounds["height"] <= bounds["maxHeight"], bounds
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.get_by_role("button", name="Fit", exact=True).click()
        self.page.wait_for_function("""() => {
          const stage = document.getElementById('preview-stage'), view = document.getElementById('preview-scroll');
          return stage.clientWidth <= view.clientWidth && stage.clientHeight <= view.clientHeight;
        }""")
        self.expect(self.page.locator("#preview-zoom")).to_have_attribute("aria-valuetext", re.compile("fitted to viewport"))
        self.no_page_overflow()
        self.page.locator("#detail-title").scroll_into_view_if_needed()
        self.screenshot("mobile-ink-tint-fit")
        source = self.download_original_source(self.ink)
        return {"magenta_pixels": coloured, "bounded_tint_canvas": bounds, **source}

    def test_keyboard_dialog_focus_and_deep_link(self):
        self.page.locator("body").click(position={"x": 2, "y": 2})
        self.page.keyboard.press("/")
        self.expect(self.page.get_by_role("searchbox", name="Search materials")).to_be_focused()
        self.page.get_by_role("searchbox", name="Search materials").fill("brass")
        self.inspect(self.material)
        for _ in range(34):
            self.page.keyboard.press("Tab")
            assert self.page.evaluate("document.getElementById('detail-dialog').contains(document.activeElement)"), "Keyboard focus escaped the modal inspector"
        view_url = self.page.url
        assert "asset=" in view_url and "q=brass" in view_url, view_url
        self.page.keyboard.press("Escape")
        self.expect(self.page.locator("#detail-dialog")).to_be_hidden()
        self.expect(self.page.get_by_role("button", name="Inspect " + self.material["title"], exact=True)).to_be_focused()
        self.page.goto(view_url, wait_until="load")
        self.expect(self.page.locator("#detail-dialog")).to_be_visible()
        self.expect(self.page.locator("#detail-title")).to_have_text(self.material["title"])

    def test_palette_roles_and_complete_selection(self):
        palettes = self.index.get("collections", [])
        if not palettes:
            return {"skip": "No curated palettes in this checkout"}
        palette = palettes[0]
        self.page.get_by_role("button", name=f"Browse {palette['title']} palette, {len(palette['asset_ids'])} textures", exact=True).click()
        self.expect(self.page.locator("#result-count")).to_have_text(str(len(palette["asset_ids"])))
        self.expect(self.page.locator("#palette-description")).to_have_text(palette["description"])
        first = self.by_id[palette["asset_ids"][0]]
        self.inspect(first)
        self.expect(self.page.locator("#palette-role")).to_contain_text(palette["title"])
        self.page.keyboard.press("Escape")
        self.page.get_by_role("searchbox", name="Search materials").fill(first["title"])
        self.page.get_by_role("button", name="Add palette to selection", exact=True).click()
        self.expect(self.page.locator("#saved-count")).to_have_text(str(len(palette["asset_ids"])))
        with self.page.expect_download() as downloaded:
            self.page.get_by_role("link", name="Save palette JSON ↓", exact=True).click()
        recipe = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
        assert recipe["asset_ids"] == palette["asset_ids"]

    def test_palette_colour_downloads_keep_exact_verified_bytes(self):
        checked = []
        # GPL metadata describes derived gallery artifacts; the generic Python
        # catalogue intentionally does not contain those download paths.
        palettes = self.page.evaluate("window.SLOPATERIAL_CATALOG.collections")
        assert [palette["id"] for palette in palettes] == [palette["id"] for palette in self.index.get("collections", [])]
        for index, palette in enumerate(palettes):
            self.page.get_by_role("button", name=f"Browse {palette['title']} palette, {len(palette['asset_ids'])} textures", exact=True).click()
            link = self.page.get_by_role("link", name="Download GIMP colours ↓", exact=True)
            gpl = palette.get("gpl")
            if gpl is None:
                self.expect(self.page.locator("#download-palette-gpl")).to_be_hidden()
                continue
            self.expect(link).to_be_visible()
            self.expect(self.page.locator("#palette-colour-note")).to_contain_text(str(gpl["swatch_count"]) + " catalogued base colours")
            with self.page.expect_download() as downloaded:
                link.click()
            download = downloaded.value
            assert download.suggested_filename == palette["id"] + ".gpl"
            data = Path(download.path()).read_bytes()
            assert len(data) == gpl["bytes"]
            assert hashlib.sha256(data).hexdigest() == gpl["sha256"]
            assert data == (self.root / "gallery" / gpl["path"]).read_bytes()
            assert data.startswith(b"GIMP Palette\n") and b"\r" not in data
            checked.append(palette["id"])
            if index == 0:
                self.page.set_viewport_size({"width": 390, "height": 844})
                self.page.locator("#palette-detail").scroll_into_view_if_needed()
                self.screenshot("mobile-palette-colours")
            self.no_page_overflow()
            self.expect(self.page.locator("#saved-count")).to_have_text("0")
        return {"palette_downloads_checked": checked}

    def test_preview_recipe_roundtrip_and_failed_import_preserves_work(self):
        self.page.get_by_role("button", name="Add " + self.rough["title"] + " to selection", exact=True).click()
        self.inspect(self.material)
        self.page.get_by_role("combobox", name="Ink overlay", exact=True).select_option(self.ink["id"])
        self.page.get_by_role("button", name="3 × 3", exact=True).click()
        self.page.get_by_role("button", name="100%", exact=True).click()
        self.page.get_by_role("combobox", name="Paper / backdrop", exact=True).select_option("dark")
        strength = self.page.locator("#ink-opacity")
        strength.press("Home")
        for _ in range(40):
            strength.press("ArrowRight")
        self.page.get_by_label("Seam guides", exact=True).check()
        with self.page.expect_download() as downloaded:
            self.page.get_by_role("button", name="Save preview recipe", exact=True).click()
        recipe = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
        assert sorted(recipe["asset_ids"]) == sorted([self.material["id"], self.ink["id"]])
        assert recipe["preview"] == {
            "schema_version": 1, "primary_id": self.material["id"], "companion_id": self.ink["id"],
            "stored_sha256": {self.material["id"]: self.material["sha256"], self.ink["id"]: self.ink["sha256"]},
            "repeats": 3, "scale_percent": 100, "fit_to_viewport": False,
            "background": "dark", "ink_opacity_percent": 40, "seam_guides": True,
        }, recipe
        self.page.keyboard.press("Escape")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "preview.json"
            path.write_text(json.dumps(recipe), encoding="utf-8")
            with self.page.expect_file_chooser() as chosen:
                self.page.locator("#open-recipe").click()
            chosen.value.set_files(path)
            self.expect(self.page.locator("#detail-dialog")).to_be_visible()
            self.expect(self.page.locator("#detail-title")).to_have_text(self.material["title"])
            self.expect(self.page.locator("#companion-layer")).to_have_value(self.ink["id"])
            self.expect(self.page.locator("#preview-zoom")).to_have_value("100")
            self.expect(self.page.locator("#ink-opacity")).to_have_value("40")
            self.expect(self.page.locator("#background")).to_have_value("dark")
            self.expect(self.page.locator("#show-guides")).to_be_checked()
            self.expect(self.page.locator("#saved-count")).to_have_text("3")
            self.expect(self.page.get_by_role("button", name="3 × 3", exact=True)).to_have_attribute("aria-pressed", "true")
            snapshot_script = """() => ({
              hash: location.hash, selection: localStorage.getItem('slopaterial.selection.v1'),
              title: document.getElementById('detail-title').textContent,
              companion: document.getElementById('companion-layer').value,
              scale: document.getElementById('preview-zoom').value,
              opacity: document.getElementById('ink-opacity').value,
              background: document.getElementById('background').value,
              guides: document.getElementById('show-guides').checked,
              width: document.getElementById('preview-stage').style.width,
              open: document.getElementById('detail-dialog').open
            })"""
            before = self.page.evaluate(snapshot_script)
            # File inputs dispatch a bubbling cancel event when their picker
            # is dismissed. It must not be mistaken for Escape on the dialog.
            self.page.locator("#selection-file").evaluate("element => { document.getElementById('detail-dialog').append(element); element.dispatchEvent(new Event('cancel', { bubbles: true })); }")
            after = self.page.evaluate(snapshot_script)
            assert after == before, "Cancelling the recipe picker changed the current preview or selection: " + json.dumps({key: {"before": before[key], "after": after[key]} for key in before if before[key] != after[key]}, sort_keys=True)
            invalid = json.loads(json.dumps(recipe))
            invalid["preview"]["stored_sha256"][self.material["id"]] = "f" * 64
            path.write_text(json.dumps(invalid), encoding="utf-8")
            with self.page.expect_file_chooser() as chosen:
                self.page.locator("#open-preview").click()
            chosen.value.set_files(path)
            self.expect(self.page.locator("#toast")).to_contain_text("source SHA-256 identities do not match")
            after = self.page.evaluate(snapshot_script)
            assert after == before, "Rejected source identity changed the current preview or selection: " + json.dumps({key: {"before": before[key], "after": after[key]} for key in before if before[key] != after[key]}, sort_keys=True)
            invalid = json.loads(json.dumps(recipe))
            invalid["preview"]["scale_percent"] = 100000000
            path.write_text(json.dumps(invalid), encoding="utf-8")
            self.page.locator("#selection-file").set_input_files(path)
            self.expect(self.page.locator("#toast")).to_contain_text("supported finite scales")
            after = self.page.evaluate(snapshot_script)
            assert after == before, "Rejected settings changed the current preview or selection: " + json.dumps({key: {"before": before[key], "after": after[key]} for key in before if before[key] != after[key]}, sort_keys=True)
        self.source_image_loaded()
        self.screenshot("preview-recipe")

    def test_preview_recipe_zip_keeps_selection_and_original_sources(self):
        self.page.get_by_role("button", name="Add " + self.rough["title"] + " to selection", exact=True).click()
        self.page.get_by_role("searchbox", name="Search materials").fill("brass")
        self.inspect(self.material)
        self.page.get_by_role("combobox", name="Ink overlay", exact=True).select_option(self.ink["id"])
        self.page.get_by_role("button", name="100%", exact=True).click()
        self.page.get_by_role("combobox", name="Ink colour", exact=True).select_option("#ffffff")
        before = self.page.evaluate("({selection:localStorage.getItem('slopaterial.selection.v1'),hash:location.hash})")
        with self.page.expect_download() as saved:
            self.page.get_by_role("button", name="Save preview recipe", exact=True).click()
        recipe = json.loads(Path(saved.value.path()).read_text(encoding="utf-8"))
        with self.page.expect_download(timeout=60000) as downloaded:
            if self.mode == "file":
                with self.page.expect_file_chooser() as chosen:
                    self.page.get_by_role("button", name="Download recipe PNG ZIP", exact=True).click()
                assert self.page.locator("#source-folder").evaluate("element => document.getElementById('detail-dialog').contains(element)")
                # Current Firefox can send cancel before the selected folder's
                # change event. A real nonempty selection still fulfils the
                # explicit export intent without another click or a timer.
                self.page.locator("#source-folder").dispatch_event("cancel", {"bubbles": True})
                self.expect(self.page.locator("#detail-dialog")).to_be_visible()
                chosen.value.set_files(str(self.root))
            else:
                self.page.get_by_role("button", name="Download recipe PNG ZIP", exact=True).click()
        download = downloaded.value
        assert download.suggested_filename == "slopaterial-preview-sources.zip"
        path = Path(download.path())
        verified = verify_bundle(path)
        assert verified["verified"] and verified["preview_preserved"] and verified["asset_count"] == 2, verified
        raw = path.read_bytes()
        with zipfile.ZipFile(path) as archive:
            assert json.loads(archive.read("selection.json")) == recipe
            catalog = json.loads(archive.read("catalog.json"))
            assert {asset["id"] for asset in catalog["assets"]} == {self.material["id"], self.ink["id"]}
            for asset in catalog["assets"]:
                assert archive.read(asset["archive_path"]) == (self.root / asset["path"]).read_bytes(), asset["id"]
        self.expect(self.page.locator("#detail-dialog")).to_be_visible()
        self.expect(self.page.locator("#preview-bundle-host")).to_be_visible()
        self.expect(self.page.locator("#bundle-status")).to_contain_text("Ready: 2 unchanged PNGs")
        assert self.page.evaluate("({selection:localStorage.getItem('slopaterial.selection.v1'),hash:location.hash})") == before
        self.expect(self.page.locator("#saved-count")).to_have_text("1")
        self.page.locator("#preview-bundle-host").scroll_into_view_if_needed()
        self.screenshot("preview-recipe-zip")
        self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
        self.expect(self.page.locator("#preview-bundle-host")).to_be_hidden()
        assert self.page.locator(".bundle-controls").evaluate("element => element.parentElement.id") == "selection-panel"
        self.page.locator("#saved-button").click()
        with self.page.expect_download() as again:
            self.page.get_by_role("link", name="Download ZIP again ↓", exact=True).click()
        assert Path(again.value.path()).read_bytes() == raw
        return {**verified, "selection_preserved": True, "completed_download_survives_inspector_close": True,
                "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    def test_recipe_zip_cancellation_is_scoped_to_its_inspector(self):
        self.page.get_by_role("button", name="Add " + self.rough["title"] + " to selection", exact=True).click()
        before = self.page.evaluate("localStorage.getItem('slopaterial.selection.v1')")
        self.inspect(self.material)
        self.page.get_by_role("combobox", name="Ink overlay", exact=True).select_option(self.ink["id"])
        downloads = []
        self.page.on("download", lambda item: downloads.append(item.suggested_filename))
        if self.mode == "file":
            with self.page.expect_file_chooser() as dismissed:
                self.page.locator("#export-preview").click()
            # Settle Playwright's intercepted native chooser before modeling
            # its bubbling cancel notification. Dispatching a DOM event alone
            # does not dismiss the native chooser in Firefox, so a subsequent
            # real click can remain blocked by this test's unfinished request.
            # Playwright rejects [] for webkitdirectory, and an empty folder
            # emits cancel rather than its awaited change in Chromium. Clear
            # through the public file-input API with only that chooser flag
            # temporarily removed; restore it before testing the next picker.
            directory_input = dismissed.value.element
            directory_input.evaluate("element => element.removeAttribute('webkitdirectory')")
            try:
                dismissed.value.set_files([])
            finally:
                directory_input.evaluate("element => element.setAttribute('webkitdirectory', '')")
            self.page.locator("#source-folder").dispatch_event("cancel", {"bubbles": True})
            self.expect(self.page.locator("#detail-dialog")).to_be_visible()
            self.expect(self.page.locator("#bundle-status")).to_have_text("No folder was chosen. Your selection is unchanged.")
            self.expect(self.page.locator("#export-preview")).to_be_enabled()
            with self.page.expect_file_chooser() as late:
                self.page.locator("#export-preview").click()
            self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
            late.value.set_files(str(self.root))
            self.expect(self.page.locator("#bundle-status")).to_contain_text("Folder selected.")
            assert not downloads, downloads
            assert self.page.evaluate("localStorage.getItem('slopaterial.selection.v1')") == before
            return {"intercepted_chooser_settled_before_cancel": True,
                    "cancelled_folder_picker_preserves_inspector": True, "late_folder_selection_does_not_export": True}

        held = []
        route_pattern = "**/mediumqual/material_texture_pack_02/README.md"
        self.page.route(route_pattern, lambda route: held.append(route))
        self.page.locator("#export-preview").click()
        deadline = time.monotonic() + self.timeout / 1000
        while not held and time.monotonic() < deadline:
            self.page.wait_for_timeout(20)
        assert held, "The recipe export did not reach the held source request"
        self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
        self.expect(self.page.locator("#bundle-status")).to_have_text("Export cancelled. Your selection is unchanged.")
        self.expect(self.page.locator("#cancel-bundle")).to_be_hidden()
        assert not downloads, downloads
        for route in held:
            route.abort()
        self.page.unroute(route_pattern)
        self.page.locator("#saved-button").click()
        held = []
        route_pattern = "**/" + self.rough["pack_path"] + "/README.md"
        self.page.route(route_pattern, lambda route: held.append(route))
        self.page.locator("#export-bundle").click()
        deadline = time.monotonic() + self.timeout / 1000
        while not held and time.monotonic() < deadline:
            self.page.wait_for_timeout(20)
        assert held, "The bulk export did not reach the held source request"
        self.inspect(self.rough)
        self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
        self.expect(self.page.locator("#cancel-bundle")).to_be_visible()
        self.inspect(self.rough)
        with self.page.expect_download(timeout=60000) as completed:
            for route in held:
                route.continue_()
        verified = verify_bundle(Path(completed.value.path()))
        assert verified["verified"] and verified["asset_count"] == 1 and not verified["preview_preserved"]
        self.expect(self.page.locator("#detail-dialog")).to_be_visible()
        assert self.page.evaluate("localStorage.getItem('slopaterial.selection.v1')") == before
        self.page.unroute(route_pattern)
        return {"inspector_export_cancelled": True, "bulk_export_survives_unrelated_inspector": True,
                "bulk_download_works_inside_active_dialog": True}

    def test_mobile_layout_and_provenance(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.no_page_overflow()
        self.screenshot("mobile-library")
        exception = next(asset for asset in self.assets if asset["source_sha256"] != asset["sha256"])
        self.inspect(exception)
        self.page.get_by_text("Provenance & source identity", exact=True).click()
        self.expect(self.page.locator("#reencode-note")).to_be_visible()
        self.expect(self.page.locator("#reencode-note")).to_contain_text(exception["source_sha256"])
        dialog_size = self.page.locator("#detail-dialog").evaluate("element => ({client: element.clientWidth,scroll:element.scrollWidth})")
        assert dialog_size["scroll"] <= dialog_size["client"] + 1, dialog_size
        self.no_page_overflow()
        self.page.locator("#detail-title").scroll_into_view_if_needed()
        self.screenshot("mobile-inspector")
        reviewed = self.page.evaluate("window.SLOPATERIAL_CATALOG.assets.find(asset => asset.review) || null")
        if reviewed:
            self.page.get_by_role("button", name="Close texture inspector", exact=True).click()
            self.inspect(reviewed)
            self.expect(self.page.locator("#visual-review")).to_be_visible()
            self.expect(self.page.locator("#review-repeat")).to_have_text(reviewed["review"]["repeat_caveat"])
            self.expect(self.page.locator("#review-scale")).to_have_text(reviewed["review"]["scale_caveat"])
            self.expect(self.page.locator("#review-context")).to_contain_text("no production approval")
            assert reviewed["review"]["stored_sha256"] == reviewed["sha256"]
            self.page.get_by_text("Review method & limits", exact=True).click()
            self.expect(self.page.locator("#review-method")).to_have_text(reviewed["review"]["method"])
            self.expect(self.page.locator("#review-source")).to_have_attribute("href", "../" + reviewed["review"]["source_path"])
        return {"review_records_checked": 1 if reviewed else 0}

    def run(self, expect, test_names=None):
        self.expect = expect
        tests = [
            self.test_initial_library, self.test_search_filters_and_empty_state,
            self.test_colour_retrieval_preserves_filters_sort_and_source_identity,
            self.test_repeat_scale_layers_and_source_download,
            self.test_different_tile_sizes_preserve_source_pixel_scale,
            self.test_independent_ink_size_tint_and_portable_recipe,
            self.test_selection_export_reimport_and_reload,
            self.test_keyboard_dialog_focus_and_deep_link,
            self.test_palette_roles_and_complete_selection,
            self.test_palette_colour_downloads_keep_exact_verified_bytes,
            self.test_preview_recipe_roundtrip_and_failed_import_preserves_work,
            self.test_preview_recipe_zip_keeps_selection_and_original_sources,
            self.test_recipe_zip_cancellation_is_scoped_to_its_inspector,
            self.test_mobile_layout_and_provenance,
        ]
        if test_names:
            selected = set(test_names)
            tests = [method for method in tests if method.__name__.removeprefix("test_") in selected]
            if len(tests) != len(selected):
                raise ValueError("Requested browser test is not in the qualification suite")
        for mode in ("file", "http"):
            self.mode = mode
            for method in tests:
                name = method.__name__.removeprefix("test_")
                start = time.perf_counter()
                context = None
                errors = []
                external = []
                console_messages = []
                result = {"browser": self.browser_name, "mode": mode, "offline": mode == "file", "test": name}
                try:
                    context = self.browser.new_context(viewport={"width": 1440, "height": 1080}, accept_downloads=True, device_scale_factor=1, reduced_motion="reduce")
                    if mode == "file":
                        context.set_offline(True)
                    self.page = context.new_page()
                    self.instrument_file_pickers()
                    self.page.set_default_timeout(self.timeout)
                    self.page.set_default_navigation_timeout(self.timeout)
                    self.page.on("pageerror", lambda error: errors.append(str(error)))
                    self.page.on("console", lambda message: console_messages.append({"type": message.type, "text": message.text}) if message.type in ("warning", "error") and len(console_messages) < 20 else None)
                    self.page.on("request", lambda request: external.append(request.url) if not request.url.startswith(("file:", "data:", "blob:", self.base_url + "/")) else None)
                    self.reset()
                    outcome = method()
                    if errors:
                        raise AssertionError("Browser JavaScript errors: " + " | ".join(errors))
                    if external:
                        raise AssertionError("Unexpected external network requests: " + ", ".join(external))
                    result.update({"status": "skipped", "reason": outcome["skip"]} if outcome and outcome.get("skip") else {"status": "passed"})
                    if outcome and not outcome.get("skip"):
                        result["details"] = outcome
                except Exception as exc:
                    result.update(status="failed", error=str(exc), traceback=traceback.format_exc())
                    result["browser_errors"] = list(errors)
                    result["browser_console"] = list(console_messages)
                    result["external_requests"] = list(external)
                    try:
                        result["picker_state"] = self.page.evaluate("window.__slopaterialPickerSnapshot ? window.__slopaterialPickerSnapshot() : null")
                    except Exception as diagnostic_error:
                        result["picker_diagnostic_error"] = str(diagnostic_error)
                    try:
                        result["screenshot"] = self.screenshot("failed-" + name)
                    except Exception:
                        pass
                finally:
                    result["seconds"] = round(time.perf_counter() - start, 3)
                    if context:
                        context.close()
                self.results.append(result)
                print(f"{result['status'].upper():7} {self.browser_name:8} {mode:4} {name} ({result['seconds']:.2f}s)", flush=True)
                if result["status"] == "failed":
                    print(result["error"], flush=True)
                    if context is None:
                        return self.results
        return self.results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--browser", choices=("chromium", "firefox"), action="append", help="repeat to test both; defaults to chromium")
    parser.add_argument("--test", choices=sorted(name.removeprefix("test_") for name in vars(GalleryBrowserSuite) if name.startswith("test_")),
                        action="append", help="run a named workflow; repeat to select several (default: complete suite)")
    parser.add_argument("--output", type=Path, default=ROOT / "build/browser-check", help="JSON report and screenshots directory")
    parser.add_argument("--timeout", type=int, default=10000, help="per-action timeout in milliseconds")
    parser.add_argument("--chromium-executable", type=Path, help="use an installed Chromium instead of Playwright's bundled browser")
    parser.add_argument("--firefox-executable", type=Path, help="use a Playwright-compatible Firefox executable instead of the default bundle")
    parser.add_argument("--allow-missing-browsers", action="store_true", help="record unavailable engines as skipped; default is a failure")
    arguments = parser.parse_args(argv)
    try:
        from playwright.sync_api import sync_playwright, expect
    except ImportError:
        parser.exit(2, "Optional browser tests require playwright: python -m pip install playwright\nThen install engines with: python -m playwright install chromium firefox\n")
    root = arguments.root.resolve()
    output = arguments.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    browsers = list(dict.fromkeys(arguments.browser or ["chromium"]))
    source_paths = [root / "gallery" / name for name in ("index.html", "app.js", "core.js", "ink.js", "bundle.js", "bundle-ui.js", "styles.css", "catalog.js")]
    source_hashes = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths}
    harness_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report = {"schema_version": 1, "suite": "Slopaterial static gallery", "playwright_version": importlib.metadata.version("playwright"),
              "source_sha256": source_hashes, "harness_sha256": harness_hash, "selected_tests": arguments.test or "all",
              "results": [], "browsers": {}}
    with local_server(root) as base_url, sync_playwright() as playwright:
        for name in browsers:
            engine = getattr(playwright, name)
            launch_options = {"headless": True}
            if name == "chromium":
                explicit = arguments.chromium_executable
                if explicit:
                    launch_options["executable_path"] = str(explicit)
                elif not Path(engine.executable_path).is_file() and shutil.which("chromium"):
                    launch_options["executable_path"] = shutil.which("chromium")
            elif name == "firefox" and arguments.firefox_executable:
                launch_options["executable_path"] = str(arguments.firefox_executable)
            try:
                browser = engine.launch(**launch_options)
            except Exception as exc:
                status = "skipped" if arguments.allow_missing_browsers else "failed"
                report["results"].append({"browser": name, "test": "launch", "status": status, "error": str(exc)})
                print(f"{status.upper()} {name} unavailable: {exc}", flush=True)
                continue
            try:
                report["browsers"][name] = browser.version
                suite = GalleryBrowserSuite(root, browser, name, base_url, output, arguments.timeout)
                report["results"].extend(suite.run(expect, arguments.test))
            finally:
                browser.close()
    if any(hashlib.sha256(path.read_bytes()).hexdigest() != source_hashes[path.relative_to(root).as_posix()] for path in source_paths):
        report["results"].append({"test": "stable_source_identity", "status": "failed", "error": "Gallery files changed during browser qualification; rerun against one source state"})
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != harness_hash:
        report["results"].append({"test": "stable_harness_identity", "status": "failed", "error": "Browser test harness changed during qualification; rerun against one test state"})
    report["passed"] = sum(result["status"] == "passed" for result in report["results"])
    report["failed"] = sum(result["status"] == "failed" for result in report["results"])
    report["skipped"] = sum(result["status"] == "skipped" for result in report["results"])
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Browser regressions: {report['passed']} passed, {report['failed']} failed, {report['skipped']} skipped. Report: {output / 'report.json'}")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
