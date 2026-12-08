#!/usr/bin/env python3
"""Exercise verified PNG downloads in isolated Chromium and Firefox contexts.

The suite uses a temporary copy in a directory containing spaces and Unicode.
Folder input is exercised through the browser's real file chooser. Offline
contexts disable networking; ZIP bytes are checked by the independent Python
bundle verifier. No owner browser, settings, or source files are modified.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import traceback
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.export_bundle import verify_bundle
from browser_gallery import local_server

IDS = ["material_texture_pack_01:seamless_pale_concrete_stone_texture",
       "material_texture_pack_02:07_Technical_Square_Grid",
       "material_texture_pack_03:celadon_crazed_ceramic"]


def read_index(root):
    text = (root / "gallery/catalog.js").read_text(encoding="utf-8")
    return json.loads(text.split("window.SLOPATERIAL_CATALOG = ", 1)[1].strip().removesuffix(";"))


def validate_download(download, output, root, expected_ids, keep_downloads=False):
    if keep_downloads:
        download.save_as(output)
        archive_path = output
    else:
        archive_path = Path(download.path())
    report = verify_bundle(archive_path)
    assert report["asset_count"] == len(expected_ids) and report["pat_count"] == 0, report
    with zipfile.ZipFile(archive_path) as archive:
        selection = json.loads(archive.read("selection.json"))
        assert set(selection["asset_ids"]) == set(expected_ids)
        catalog = json.loads(archive.read("catalog.json"))
        for asset in catalog["assets"]:
            assert archive.read(asset["archive_path"]) == (root / asset["path"]).read_bytes(), asset["id"]
    return {**report, "bytes": archive_path.stat().st_size, "archive_retained": keep_downloads,
            "sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest()}


def scenario(page, expect, root, mode, name, output, all_assets, keep_downloads=False):
    index = read_index(root)
    by_id = {asset["id"]: asset for asset in index["assets"]}
    chosen_ids = list(by_id) if all_assets and name == "verified_download" else IDS
    if all_assets and name == "verified_download":
        page.locator("#save-visible").click()
    else:
        for identifier in chosen_ids:
            page.get_by_role("button", name="Add " + by_id[identifier]["title"] + " to selection", exact=True).click()
    page.locator("#saved-button").click()
    expect(page.locator("#saved-count")).to_have_text(str(len(chosen_ids)))
    before = page.evaluate("localStorage.getItem('slopaterial.selection.v1')")

    if name in ("verified_download", "picker_cancel_before_change"):
        with page.expect_download(timeout=60000) as downloaded:
            if mode == "file":
                with page.expect_file_chooser() as chooser:
                    page.locator("#export-bundle").click()
                if name == "picker_cancel_before_change":
                    # Some native picker sequences report cancel before the
                    # eventual nonempty change. That notification must not
                    # discard the requested export or start a download itself.
                    page.locator("#source-folder").evaluate("element => element.dispatchEvent(new Event('cancel', {bubbles:true}))")
                    expect(page.locator("#bundle-download")).to_be_hidden()
                    expect(page.locator("#cancel-bundle")).to_be_hidden()
                chooser.value.set_files(str(root))
            else:
                page.locator("#export-bundle").click()
        path = output.with_suffix(".zip")
        report = validate_download(downloaded.value, path, root, chosen_ids, keep_downloads)
        expect(page.locator("#bundle-status")).to_contain_text(f"Ready: {len(chosen_ids)} unchanged PNGs")
        expect(page.locator("#export-bundle")).to_be_enabled()
        expect(page.locator("#cancel-bundle")).to_be_hidden()
        expect(page.locator("#bundle-download")).to_be_visible()
        assert page.evaluate("localStorage.getItem('slopaterial.selection.v1')") == before
        page.screenshot(path=str(output.with_suffix(".png")), animations="disabled")
        # A cached folder permission can serve another export without asking for
        # access again; its resulting bytes are independent of download names.
        if not all_assets:
            with page.expect_download(timeout=60000) as again:
                page.locator("#export-bundle").click()
            second = Path(again.value.path()).read_bytes()
            assert hashlib.sha256(second).hexdigest() == report["sha256"]
        return report

    if name in ("wrong_folder", "corrupt_source"):
        original = None
        target = root / by_id[IDS[0]]["path"]
        folder = root
        temporary = tempfile.TemporaryDirectory(prefix="slopaterial-wrong-folder-") if name == "wrong_folder" else None
        try:
            if temporary:
                folder = Path(temporary.name)
                (folder / "unrelated.txt").write_text("Not a material repository\n", encoding="utf-8")
            else:
                original = target.read_bytes()
                damaged = bytearray(original); damaged[-1] ^= 1
                target.write_bytes(damaged)
            with page.expect_file_chooser() as chooser:
                page.locator("#choose-source-folder").click()
            chooser.value.set_files(str(folder))
            downloads = []
            page.on("download", lambda item: downloads.append(item.suggested_filename))
            page.locator("#export-bundle").click()
            expect(page.locator("#bundle-status")).to_contain_text("Missing or changed source" if temporary else "Source verification failed")
            expect(page.locator("#export-bundle")).to_be_enabled()
            expect(page.locator("#bundle-download")).to_be_hidden()
            assert not downloads, downloads
            assert page.evaluate("localStorage.getItem('slopaterial.selection.v1')") == before
            # Long path errors must remain readable in a narrow window.
            page.set_viewport_size({"width": 360, "height": 800})
            page.locator("#selection-panel").scroll_into_view_if_needed()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            page.screenshot(path=str(output.with_suffix(".png")), animations="disabled")
            return {"download_created": False, "selection_preserved": True, "mobile_width": 360}
        finally:
            if original is not None:
                target.write_bytes(original)
            if temporary:
                temporary.cleanup()

    if name == "cancel_export":
        held = []
        # Keep one real source request pending. Cancellation should immediately
        # abort the export; it must not require the server to finish responding.
        page.route("**/mediumqual/material_texture_pack_02/README.md", lambda route: held.append(route))
        downloads = []
        page.on("download", lambda item: downloads.append(item.suggested_filename))
        page.locator("#export-bundle").click()
        expect(page.locator("#cancel-bundle")).to_be_visible()
        page.locator("#cancel-bundle").click()
        expect(page.locator("#bundle-status")).to_have_text("Export cancelled. Your selection is unchanged.")
        expect(page.locator("#export-bundle")).to_be_enabled()
        expect(page.locator("#bundle-download")).to_be_hidden()
        assert not downloads
        assert page.evaluate("localStorage.getItem('slopaterial.selection.v1')") == before
        for route in held:
            route.abort()
        page.unroute_all(behavior="wait")
        return {"download_created": False, "selection_preserved": True, "cancelled_pending_request": True}
    raise ValueError(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "build/browser-bundles")
    parser.add_argument("--browser", choices=("chromium", "firefox"), action="append")
    parser.add_argument("--chromium-executable", type=Path)
    parser.add_argument("--firefox-executable", type=Path)
    parser.add_argument("--all-assets", action="store_true", help="make the successful export cover the complete library")
    parser.add_argument("--keep-downloads", action="store_true", help="retain ZIP witnesses beside reports; otherwise browser temporary copies are checked then removed")
    arguments = parser.parse_args(argv)
    from playwright.sync_api import sync_playwright, expect
    root, output = arguments.root.resolve(), arguments.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    source_paths = [root / "gallery" / name for name in
                    ("index.html", "app.js", "core.js", "styles.css", "catalog.js", "ink.js", "bundle.js", "bundle-ui.js")]
    hashes = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths}
    report = {"schema_version": 1, "suite": "Slopaterial browser PNG bundles",
              "playwright_version": importlib.metadata.version("playwright"), "source_sha256": hashes,
              "all_assets": arguments.all_assets, "browsers": {}, "results": []}
    with tempfile.TemporaryDirectory(prefix="slopaterial-browser-export-") as temporary:
        fixture = Path(temporary) / "Material library \u00e9"
        # This is an actual copy, never hardlinks: corruption checks cannot
        # modify any original. Exclude generated delivery/test outputs and Git.
        shutil.copytree(root, fixture, ignore=shutil.ignore_patterns(".git", "build", "dist", "__pycache__", "*.pyc"))
        with local_server(fixture) as base_url, sync_playwright() as playwright:
            for name in dict.fromkeys(arguments.browser or ["chromium"]):
                executable = getattr(arguments, name + "_executable")
                options = {"headless": True}
                if executable:
                    options["executable_path"] = str(executable)
                try:
                    browser = getattr(playwright, name).launch(**options)
                except Exception as error:
                    report["results"].append({"browser": name, "test": "launch", "status": "failed", "error": str(error)})
                    continue
                try:
                    report["browsers"][name] = browser.version
                    for mode in ("file", "http"):
                        for test_name in ("verified_download", "picker_cancel_before_change", "wrong_folder", "corrupt_source", "cancel_export"):
                            if mode == "file" and test_name == "cancel_export":
                                continue
                            if mode == "http" and test_name == "picker_cancel_before_change":
                                continue
                            start = time.perf_counter()
                            entry = {"browser": name, "mode": mode, "offline": mode == "file", "test": test_name}
                            context = browser.new_context(accept_downloads=True, viewport={"width": 1280, "height": 920}, reduced_motion="reduce")
                            if mode == "file":
                                context.set_offline(True)
                            page = context.new_page()
                            page.set_default_timeout(15000)
                            errors, external = [], []
                            page.on("pageerror", lambda error: errors.append(str(error)))
                            page.on("request", lambda request: external.append(request.url) if not request.url.startswith(("file:", "data:", "blob:", base_url + "/")) else None)
                            try:
                                url = (fixture / "gallery/index.html").as_uri() if mode == "file" else base_url + "/gallery/index.html"
                                page.goto(url, wait_until="load")
                                expect(page.locator(".material-card")).to_have_count(len(read_index(fixture)["assets"]))
                                page.evaluate("""() => {
                                  window.bundlePickerEvents = [];
                                  ['click', 'input', 'change', 'cancel'].forEach(type => {
                                    document.getElementById('source-folder').addEventListener(type, event => {
                                      window.bundlePickerEvents.push({type, trusted:event.isTrusted,
                                        files:event.target.files.length,
                                        status:document.getElementById('bundle-status').textContent});
                                    }, true);
                                  });
                                }""")
                                entry["details"] = scenario(page, expect, fixture, mode, test_name,
                                                            output / f"{name}-{mode}-{test_name}", arguments.all_assets, arguments.keep_downloads)
                                if errors or external:
                                    raise AssertionError({"page_errors": errors, "external_requests": external})
                                entry["status"] = "passed"
                            except Exception as error:
                                entry.update(status="failed", error=str(error), traceback=traceback.format_exc())
                                try:
                                    entry["browser_state"] = page.evaluate("""() => ({
                                      status:document.getElementById('bundle-status').textContent,
                                      folder:document.getElementById('bundle-folder').textContent,
                                      progress:document.getElementById('bundle-progress').value,
                                      downloadVisible:!document.getElementById('bundle-download').hidden,
                                      downloadUrl:document.getElementById('bundle-download').getAttribute('href'),
                                      exportDisabled:document.getElementById('export-bundle').disabled,
                                      cancelVisible:!document.getElementById('cancel-bundle').hidden,
                                      pickerEvents:window.bundlePickerEvents || []
                                    })""")
                                    page.screenshot(path=str(output / f"failed-{name}-{mode}-{test_name}.png"), full_page=True)
                                except Exception:
                                    pass
                            finally:
                                context.close()
                            entry["seconds"] = round(time.perf_counter() - start, 3)
                            report["results"].append(entry)
                            print(f"{entry['status'].upper()} {name} {mode} {test_name} ({entry['seconds']}s)", flush=True)
                            if entry["status"] == "failed":
                                print(entry["error"], flush=True)
                                print(json.dumps(entry.get("browser_state", {}), ensure_ascii=False), flush=True)
                finally:
                    browser.close()
    if any(hashlib.sha256(path.read_bytes()).hexdigest() != hashes[path.relative_to(root).as_posix()] for path in source_paths):
        report["results"].append({"test": "stable_source_identity", "status": "failed", "error": "Gallery source changed during qualification"})
    report["passed"] = sum(item["status"] == "passed" for item in report["results"])
    report["failed"] = sum(item["status"] == "failed" for item in report["results"])
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Browser bundles: {report['passed']} passed, {report['failed']} failed. Report: {output / 'report.json'}")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
