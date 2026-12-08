/* Folder permissions, progress and downloads for the verified PNG exporter. */
(function () {
  "use strict";
  window.SlopaterialBundleUI = Object.freeze({ bind: function (configuration) {
    const $ = function (id) { return document.getElementById(id); };
    const api = window.SlopaterialBundle, core = window.SlopaterialCore;
    let sourceReader = null, pendingSelection = null, controller = null, downloadUrl = null;

    function status(message, error) {
      $("bundle-status").textContent = message;
      $("bundle-status").classList.toggle("bundle-error", Boolean(error));
    }

    async function readHttpSource(expected, signal) {
      const url = new URL(core.sourceUrl(expected.path), location.href);
      if (url.origin !== location.origin || !["http:", "https:"].includes(url.protocol)) throw new Error("Source files must come from this gallery's repository.");
      const response = await fetch(url.href, { signal: signal, credentials: "same-origin" });
      if (!response.ok) throw new Error("Could not read " + expected.path + ". Choose the complete extracted repository folder instead.");
      if (!response.body || !response.body.getReader) {
        throw new Error("This browser cannot read the hosted files with a bounded download. Choose the extracted repository folder instead.");
      }
      const reader = response.body.getReader(), parts = [];
      let count = 0;
      try {
        while (true) {
          const result = await reader.read();
          if (result.done) break;
          count += result.value.length;
          if (count > expected.bytes) {
            await reader.cancel();
            throw new Error("Source size differs from this gallery: " + expected.path);
          }
          parts.push(result.value);
        }
      } finally { reader.releaseLock(); }
      const data = new Uint8Array(count);
      let offset = 0;
      parts.forEach(function (part) { data.set(part, offset); offset += part.length; });
      return data;
    }

    function chooseFolder() {
      if (controller) return;
      if (!("webkitdirectory" in $("source-folder"))) {
        pendingSelection = null;
        status("This browser cannot choose a folder. Use a current desktop browser, or save selection JSON for the Python exporter.", true);
        return;
      }
      $("source-folder").value = "";
      $("source-folder").click();
    }

    async function start(selection) {
      if (controller) return;
      try { api.plan(configuration.catalog, selection); }
      catch (error) { status(error.message, true); return; }
      const reader = sourceReader || (["http:", "https:"].includes(location.protocol) ? readHttpSource : null);
      if (!reader) {
        pendingSelection = selection;
        status("Choose the extracted Slopaterial folder containing gallery, roughref and mediumqual. Files are read locally and stay on your computer.");
        chooseFolder(); return;
      }
      const current = new AbortController(); controller = current;
      if (downloadUrl) { URL.revokeObjectURL(downloadUrl); downloadUrl = null; }
      $("cancel-bundle").hidden = false; $("bundle-progress").hidden = false;
      $("bundle-progress").value = 0; $("choose-source-folder").disabled = true;
      $("bundle-download").hidden = true; configuration.onStateChange();
      try {
        const result = await api.build(configuration.catalog, selection, reader, { signal: current.signal,
          onProgress: function (progress) {
            $("bundle-progress").max = progress.total; $("bundle-progress").value = progress.completed;
            status("Verifying " + progress.completed + " / " + progress.total + " files · " + progress.path);
          } });
        if (current.signal.aborted) throw new DOMException("Export cancelled.", "AbortError");
        downloadUrl = URL.createObjectURL(result.blob);
        $("bundle-download").href = downloadUrl; $("bundle-download").hidden = false;
        $("bundle-download").click();
        const size = (result.bytes / (1024 * 1024)).toFixed(1) + " MB";
        status("Ready: " + result.asset_count + " unchanged PNGs with provenance and checksums · " + size + ". Your ZIP download has started.");
      } catch (error) {
        status(error.name === "AbortError" ? "Export cancelled. Your selection is unchanged." : (error.message || "Could not create the bundle."), error.name !== "AbortError");
      } finally {
        controller = null; $("cancel-bundle").hidden = true; $("bundle-progress").hidden = true;
        $("choose-source-folder").disabled = false; configuration.onStateChange();
      }
    }

    $("export-bundle").addEventListener("click", function () { start(configuration.getSelection()); });
    $("choose-source-folder").addEventListener("click", function () { pendingSelection = null; chooseFolder(); });
    $("cancel-bundle").addEventListener("click", function () { if (controller) controller.abort(); });
    $("source-folder").addEventListener("cancel", function () {
      if (pendingSelection) status("No folder was chosen. Your selection is unchanged.");
      pendingSelection = null;
    });
    $("source-folder").addEventListener("change", function () {
      if (!this.files.length) { pendingSelection = null; return; }
      try {
        const reader = api.folderReader(this.files);
        sourceReader = reader;
        $("bundle-folder").textContent = "Source folder: " + reader.folderName;
        status("Folder selected. Only files required by your export will be read; each is checked against this gallery's recorded checksum.");
        const pending = pendingSelection; pendingSelection = null;
        if (pending) start(pending);
      } catch (error) { pendingSelection = null; status(error.message, true); }
    });
    if (location.protocol === "file:") {
      $("bundle-guidance").textContent = "Download unchanged PNGs with source notes and checksums. Choose the extracted repository folder once so this browser can read the files locally.";
    }
    return Object.freeze({ get busy() { return Boolean(controller); } });
  } });
})();
