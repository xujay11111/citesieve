"use strict";

// Keep the PDF local to the tab. Only load the renderer on the first page request.
(() => {
  const normalize = (text) => String(text || "").normalize("NFKC")
    .toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

  function matchedItems(items, reference) {
    const fragments = items.map((item) => normalize(item.str));
    const pageText = fragments.join("");
    const target = normalize(reference);
    if (target.length < 12) return [];
    const first = pageText.indexOf(target);
    if (first < 0 || pageText.indexOf(target, first + 1) >= 0) return [];
    let offset = 0;
    return items.filter((item, i) => {
      const from = offset;
      offset += fragments[i].length;
      return from < first + target.length && offset > first && offset > from;
    });
  }

  function createViewer({ $, t }) {
    let version = 0;
    let task = null;
    let currentFile = null;
    let currentRef = null;
    let currentPage = 0;
    let painting = null;

    function close() {
      version++;
      painting?.cancel();
      task?.destroy().catch(() => {});
      task = painting = currentFile = currentRef = null;
      $("pdf-sheet").replaceChildren();
      $("pdf-excerpt").textContent = "";
      $("pdf-panel").hidden = true;
      $("review-layout").classList.remove("with-pdf");
      document.querySelectorAll(".ref-card.source-selected").forEach((card) => card.classList.remove("source-selected"));
    }

    async function show(file, ref, pageNumber = Number(ref.source_page)) {
      const request = ++version;
      currentRef = ref;
      currentPage = pageNumber;
      painting?.cancel();
      $("pdf-panel").hidden = false;
      $("review-layout").classList.add("with-pdf");
      $("pdf-sheet").replaceChildren();
      $("pdf-excerpt").textContent = ref.raw_reference || "";
      $("pdf-excerpt").hidden = !ref.raw_reference;
      $("pdf-key").textContent = ref.key;
      $("pdf-prev").disabled = $("pdf-next").disabled = true;
      $("pdf-number").textContent = pageNumber ? t("pdf.page", { n: pageNumber }) : "";
      const status = $("pdf-status");
      status.dataset.matched = "false";
      $("pdf-panel").scrollTop = 0;
      if (!file || !Number.isInteger(pageNumber) || pageNumber < 1) {
        status.textContent = t(file ? "pdf.miss" : "pdf.excerpt");
        return;
      }
      status.textContent = t("pdf.loading");
      try {
        const pdf = await import("/pdf.min.mjs");
        if (request !== version) return;
        pdf.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
        if (currentFile !== file) {
          const bytes = await file.arrayBuffer();
          if (request !== version) return;
          task?.destroy().catch(() => {});
          task = pdf.getDocument({ data: new Uint8Array(bytes), isEvalSupported: false,
            useWasm: false, useSystemFonts: true, maxImageSize: 24000000 });
          currentFile = file;
        }
        const doc = await task.promise;
        if (request !== version) return;
        const page = await doc.getPage(pageNumber);
        if (request !== version) return;
        $("pdf-number").textContent = pageNumber + " / " + doc.numPages;
        $("pdf-prev").disabled = pageNumber === 1;
        $("pdf-next").disabled = pageNumber === doc.numPages;
        const base = page.getViewport({ scale: 1 });
        const viewport = page.getViewport({ scale: Math.min(1500 / base.width, 2300 / base.height) });
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        const ctx = canvas.getContext("2d");
        painting = page.render({ canvasContext: ctx, viewport });
        await painting.promise;
        if (request !== version) return;
        painting = null;
        $("pdf-sheet").replaceChildren(canvas);
        const { items } = await page.getTextContent();
        if (request !== version) return;
        // Do not guess a page or highlight a coincidental match on an adjacent page.
        const matches = pageNumber === Number(ref.source_page)
          ? matchedItems(items, ref.raw_reference) : [];
        ctx.fillStyle = "rgba(255, 204, 44, .4)";
        ctx.globalCompositeOperation = "multiply";
        let top = canvas.height;
        for (const item of matches) {
          const [a, b, c, d, x, y] = pdf.Util.transform(viewport.transform, item.transform);
          const height = Math.hypot(c, d);
          top = Math.min(top, y - height);
          ctx.save();
          ctx.translate(x, y);
          ctx.rotate(Math.atan2(b, a));
          ctx.fillRect(0, -height, item.width * viewport.scale, height * 1.25);
          ctx.restore();
        }
        status.textContent = pageNumber === Number(ref.source_page)
          ? t(matches.length ? "pdf.match" : "pdf.miss") : "";
        status.dataset.matched = String(matches.length > 0);
        const panel = $("pdf-panel");
        if (matches.length) {
          panel.scrollTop = Math.max(0, top * canvas.clientHeight / canvas.height - panel.clientHeight * 0.28);
        }
      } catch {
        if (request === version) status.textContent = t("pdf.error");
      }
    }

    $("pdf-close").onclick = close;
    $("pdf-prev").onclick = () => show(currentFile, currentRef, currentPage - 1);
    $("pdf-next").onclick = () => show(currentFile, currentRef, currentPage + 1);
    return {
      close,
      selected: (key) => currentRef?.key === key,
      refresh: () => { if (currentRef) show(currentFile, currentRef, currentPage); },
      open(file, ref) {
        show(file, ref);
        document.querySelectorAll(".ref-card").forEach((card) =>
          card.classList.toggle("source-selected", card.dataset.key === ref.key));
        const mobile = window.matchMedia("(max-width: 900px)").matches;
        const target = mobile ? $("pdf-panel") : document.querySelector(".ref-card.source-selected");
        target?.scrollIntoView({ block: "start" });
      },
    };
  }

  if (typeof window !== "undefined") window.CiteSievePDF = { createViewer };
  if (typeof module !== "undefined") module.exports = { matchedItems };
})();
