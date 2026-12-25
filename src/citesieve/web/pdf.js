"use strict";

// Keep the PDF local to the tab. Only load the renderer on the first page request.
(() => {
  const normalize = (text) => String(text || "").normalize("NFKC")
    .toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

  const ANCHOR_STOPWORDS = new Set([
    "about", "after", "among", "based", "between", "from", "into", "over", "that",
    "their", "there", "these", "this", "through", "under", "using", "with", "without",
  ]);

  function spanItems(items, fragments, startOffset, endOffset) {
    let offset = 0;
    return items.filter((item, i) => {
      const from = offset;
      offset += fragments[i].length;
      return from < endOffset && offset > startOffset && offset > from;
    });
  }

  function extractFirstAuthorSurname(authorStr) {
    const raw = String(authorStr || "").trim();
    if (!raw) return "";
    const first = raw.split(/\s+and\s+|,|;/i)[0].trim();
    const parts = first.split(/\s+/).filter(Boolean);
    if (!parts.length) return "";
    const andIdx = raw.search(/\s+and\s+/i);
    const commaIdx = raw.indexOf(",");
    const candidate = commaIdx >= 0 && (andIdx < 0 || commaIdx < andIdx)
      ? parts[0]
      : parts[parts.length - 1];
    const norm = normalize(candidate);
    return norm.length >= 2 ? norm : "";
  }

  function extractTitleAnchors(titleStr) {
    const normTitle = normalize(titleStr);
    const prefix = normTitle.length >= 12 ? normTitle.slice(0, Math.min(20, normTitle.length)) : "";
    const tokens = String(titleStr || "").normalize("NFKC").toLowerCase()
      .split(/[^\p{L}\p{N}]+/u)
      .filter((tok) => tok.length >= 4 && !ANCHOR_STOPWORDS.has(tok));
    return { prefix, tokens: tokens.slice(0, 6) };
  }

  function findAllOccurrences(haystack, needle) {
    if (!needle) return [];
    const positions = [];
    let idx = haystack.indexOf(needle);
    while (idx >= 0) {
      positions.push(idx);
      idx = haystack.indexOf(needle, idx + 1);
    }
    return positions;
  }

  function matchedItemsByAnchors(items, fragments, pageText, reference, refMeta) {
    if (!refMeta || typeof refMeta !== "object") return [];
    const orig = refMeta.original_fields || {};
    const title = String(refMeta.bib_title || orig.title || "").trim();
    const authors = String(refMeta.bib_authors || orig.author || "").trim();
    const yearMatch = String(refMeta.bib_year || orig.year || reference || "").match(/\b(?:19|20)\d{2}\b/);
    const year = yearMatch ? yearMatch[0] : "";
    const surname = extractFirstAuthorSurname(authors);
    const { prefix, tokens } = extractTitleAnchors(title);

    if (!prefix && tokens.length < 2) return [];

    // Prefer verbatim normalized title prefix; if split by column/line noise, fall back to longest leading token.
    let primaryNeedle = prefix;
    let primaryHits = primaryNeedle ? findAllOccurrences(pageText, primaryNeedle) : [];
    let usedPrefix = primaryHits.length > 0;
    if (!primaryHits.length && tokens.length >= 2) {
      primaryNeedle = [...tokens.slice(0, 3)].sort((a, b) => b.length - a.length)[0];
      primaryHits = findAllOccurrences(pageText, primaryNeedle);
    }
    if (!primaryHits.length) return [];

    const windowMatches = [];
    const maxSpan = 480;

    for (const hit of primaryHits) {
      const winStart = Math.max(0, hit - 180);
      const winEnd = Math.min(pageText.length, hit + primaryNeedle.length + 300);
      const slice = pageText.slice(winStart, winEnd);

      const yearIdx = year ? slice.indexOf(year) : -1;
      if (year && yearIdx < 0) continue;

      const authorIdx = surname ? slice.indexOf(surname) : -1;
      const matchedTokens = tokens.filter((tok) => slice.includes(tok));

      let anchorCount = usedPrefix ? 1 : 0;
      if (yearIdx >= 0) anchorCount += 1;
      if (authorIdx >= 0) anchorCount += 1;
      if (!usedPrefix && matchedTokens.length >= 2) anchorCount += 1;

      const strongEnough = (usedPrefix && (authorIdx >= 0 || yearIdx >= 0))
        || (authorIdx >= 0 && yearIdx >= 0 && matchedTokens.length >= 2);
      if (!strongEnough || anchorCount < 2) continue;

      let startOffset = hit;
      let endOffset = hit + primaryNeedle.length;
      if (authorIdx >= 0) {
        startOffset = Math.min(startOffset, winStart + authorIdx);
        endOffset = Math.max(endOffset, winStart + authorIdx + surname.length);
      }
      if (yearIdx >= 0) {
        startOffset = Math.min(startOffset, winStart + yearIdx);
        endOffset = Math.max(endOffset, winStart + yearIdx + year.length);
      }
      for (const tok of matchedTokens) {
        const tIdx = slice.indexOf(tok);
        if (tIdx >= 0) {
          startOffset = Math.min(startOffset, winStart + tIdx);
          endOffset = Math.max(endOffset, winStart + tIdx + tok.length);
        }
      }
      if (endOffset - startOffset <= maxSpan) {
        windowMatches.push({ startOffset, endOffset });
      }
    }

    // Only highlight when there is a single unambiguous anchor window on the page.
    if (windowMatches.length !== 1) return [];
    const { startOffset, endOffset } = windowMatches[0];
    return spanItems(items, fragments, startOffset, endOffset);
  }

  function matchedItems(items, reference, refMeta = null) {
    const fragments = items.map((item) => normalize(item.str));
    const pageText = fragments.join("");
    const target = normalize(reference);
    if (target.length >= 12) {
      const first = pageText.indexOf(target);
      if (first >= 0) {
        if (pageText.indexOf(target, first + 1) >= 0) return [];
        return spanItems(items, fragments, first, first + target.length);
      }
    }
    if (refMeta) {
      return matchedItemsByAnchors(items, fragments, pageText, reference, refMeta);
    }
    return [];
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
        // Allow highlighting on source_page ± 1 to handle cross-page reference splits.
        const srcPage = Number(ref.source_page);
        const nearSource = Number.isInteger(srcPage) && srcPage >= 1 && Math.abs(pageNumber - srcPage) <= 1;
        const matches = nearSource ? matchedItems(items, ref.raw_reference, ref) : [];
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
        status.textContent = nearSource ? t(matches.length ? "pdf.match" : "pdf.miss") : "";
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
