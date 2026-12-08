(function (root) {
  "use strict";

  // A tint is a display operation only. This renderer never exports pixels or
  // reads them back, so local file images work without weakening browser CORS.
  // Only the native ink tile and the visible viewport receive canvas buffers;
  // a large repeat never allocates a full-scene bitmap.
  function create(options) {
    const canvas = options.canvas;
    const stage = options.stage;
    const viewport = options.viewport;
    const tile = document.createElement("canvas");
    let settings = {};
    let source = null;
    let sourceId = "";
    let tileColor = null;
    let loadVersion = 0;
    let frame = 0;

    function prepareTile() {
      if (!source || !settings.color || tileColor === settings.color) return;
      tile.width = source.naturalWidth;
      tile.height = source.naturalHeight;
      const context = tile.getContext("2d");
      context.drawImage(source, 0, 0);
      context.globalCompositeOperation = "source-in";
      context.fillStyle = settings.color;
      context.fillRect(0, 0, tile.width, tile.height);
      tileColor = settings.color;
    }

    function draw() {
      frame = 0;
      if (!source || !settings.asset || !settings.color || !stage.getClientRects().length) {
        canvas.hidden = true;
        return;
      }
      try {
        prepareTile();
        const view = viewport.getBoundingClientRect();
        const bounds = stage.getBoundingClientRect();
        const edgeLeft = view.left + viewport.clientLeft;
        const edgeTop = view.top + viewport.clientTop;
        const left = Math.max(0, edgeLeft - bounds.left);
        const top = Math.max(0, edgeTop - bounds.top);
        const width = Math.min(bounds.width, edgeLeft + viewport.clientWidth - bounds.left) - left;
        const height = Math.min(bounds.height, edgeTop + viewport.clientHeight - bounds.top) - top;
        if (width <= 0 || height <= 0) { canvas.hidden = true; return; }
        const ratio = Math.min(2, root.devicePixelRatio || 1);
        canvas.width = Math.ceil(width * ratio);
        canvas.height = Math.ceil(height * ratio);
        canvas.style.width = width + "px";
        canvas.style.height = height + "px";
        canvas.style.left = left + "px";
        canvas.style.top = top + "px";
        const context = canvas.getContext("2d");
        const pattern = context.createPattern(tile, "repeat");
        pattern.setTransform(new DOMMatrix().scale(settings.tileWidth / tile.width, settings.tileHeight / tile.height));
        context.setTransform(ratio, 0, 0, ratio, -left * ratio, -top * ratio);
        context.fillStyle = pattern;
        context.fillRect(left, top, width, height);
        canvas.dataset.color = settings.color;
        canvas.dataset.assetId = settings.asset.id;
        canvas.hidden = false;
      } catch (_) {
        canvas.hidden = true;
        options.onError();
      }
    }

    function refresh() {
      if (!frame) frame = requestAnimationFrame(draw);
    }

    function update(next) {
      settings = next;
      if (!settings.asset || !settings.color) {
        canvas.hidden = true;
        return;
      }
      if (sourceId !== settings.asset.id) {
        sourceId = settings.asset.id;
        source = null;
        tileColor = null;
        canvas.hidden = true;
        const version = ++loadVersion;
        const probe = new Image();
        probe.onload = function () {
          if (version !== loadVersion) return;
          source = probe;
          refresh();
        };
        probe.onerror = function () { if (version === loadVersion && settings.color) options.onError(); };
        probe.src = options.sourceUrl(settings.asset.path);
      }
      refresh();
    }

    viewport.addEventListener("scroll", refresh, { passive: true });
    root.addEventListener("resize", refresh);
    if (root.ResizeObserver) new ResizeObserver(refresh).observe(viewport);
    return Object.freeze({ update: update, refresh: refresh });
  }

  root.SlopaterialInkPreview = Object.freeze({ create: create });
})(window);
