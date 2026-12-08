/* Folder permissions, progress and downloads for the verified PNG exporter. */
(function () {
  "use strict";
  window.SlopaterialBundleUI = Object.freeze({ bind: function (configuration) {
    const $ = function (id) { return document.getElementById(id); };
    const api = window.SlopaterialBundle, core = window.SlopaterialCore;
    const controls = document.querySelector(".bundle-controls");
    const home = controls.parentNode, homeNext = controls.nextSibling;
    let sourceReader = null, pendingSelection = null, controller = null, downloadUrl = null;
    let currentHost = null, pendingHost = null, awaitingFolder = false;

    function moveControls(host) {
      if (currentHost && currentHost !== host) currentHost.hidden = true;
      currentHost = host || null;
      if (currentHost) { currentHost.hidden = false; currentHost.append(controls); }
      else home.insertBefore(controls, homeNext && homeNext.parentNode === home ? homeNext : null);
    }

    function restoreLocation(options) {
      // Closing an unrelated inspector must not stop a bulk-selection export.
      if (!currentHost) return;
      if (options && options.cancelPending) {
        if (controller) controller.abort();
        if (pendingSelection) status("Export cancelled. Your selection is unchanged.");
        pendingSelection = null; pendingHost = null; awaitingFolder = false;
        if (!controller) $("cancel-bundle").hidden = true;
      }
      moveControls(null);
      configuration.onStateChange();
    }

    function triggerDownload() {
      // A bulk export may finish while the user is inspecting a texture. Its
      // download anchor must be inside the active dialog rather than inert.
      const link = document.createElement("a");
      link.href = $("bundle-download").href;
      link.download = $("bundle-download").download;
      (document.querySelector("dialog[open]") || document.body).append(link);
      link.click(); link.remove();
    }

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
        pendingSelection = null; pendingHost = null; awaitingFolder = false;
        status("This browser cannot choose a folder. Use a current desktop browser, or save selection JSON for the Python exporter.", true);
        configuration.onStateChange();
        return;
      }
      $("source-folder").value = "";
      $("source-folder").click();
    }

    async function start(selection, host) {
      if (controller) return;
      moveControls(host);
      pendingSelection = null; pendingHost = null; awaitingFolder = false;
      try { selection = api.plan(configuration.catalog, selection).selection; }
      catch (error) { status(error.message, true); configuration.onStateChange(); return; }
      const reader = sourceReader || (["http:", "https:"].includes(location.protocol) ? readHttpSource : null);
      if (!reader) {
        pendingSelection = selection; pendingHost = host || null; awaitingFolder = true;
        status("Choose the extracted Slopaterial folder containing gallery, roughref and mediumqual. Files are read locally and stay on your computer.");
        configuration.onStateChange();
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
        $("bundle-download").download = selection.preview ? "slopaterial-preview-sources.zip" : "slopaterial-selection.zip";
        $("bundle-download").href = downloadUrl; $("bundle-download").hidden = false;
        triggerDownload();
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
    $("choose-source-folder").addEventListener("click", function () {
      pendingSelection = null; pendingHost = null; awaitingFolder = false; configuration.onStateChange(); chooseFolder();
    });
    $("cancel-bundle").addEventListener("click", function () { if (controller) controller.abort(); });
    $("source-folder").addEventListener("cancel", function () {
      if (pendingSelection) status("No folder was chosen. Your selection is unchanged.");
      // Some file pickers notify cancel before delivering a nonempty change.
      // Keep this explicit export snapshot until that change or a new user
      // intent. Cancel alone never reads a file or starts an export.
      awaitingFolder = false; configuration.onStateChange();
    });
    $("source-folder").addEventListener("change", function () {
      awaitingFolder = false;
      if (!this.files.length) {
        if (pendingSelection) status("No folder was chosen. Your selection is unchanged.");
        configuration.onStateChange(); return;
      }
      try {
        const reader = api.folderReader(this.files);
        sourceReader = reader;
        $("bundle-folder").textContent = "Source folder: " + reader.folderName;
        status("Folder selected. Only files required by your export will be read; each is checked against this gallery's recorded checksum.");
        const pending = pendingSelection, host = pendingHost; pendingSelection = null; pendingHost = null;
        if (pending) start(pending, host);
        else configuration.onStateChange();
      } catch (error) { pendingSelection = null; pendingHost = null; status(error.message, true); configuration.onStateChange(); }
    });
    if (location.protocol === "file:") {
      $("bundle-guidance").textContent = "Download unchanged PNGs with source notes and checksums. Choose the extracted repository folder once so this browser can read the files locally.";
    }
    return Object.freeze({ start: start, restoreLocation: restoreLocation,
      get busy() { return Boolean(controller || awaitingFolder); } });
  } });
})();
