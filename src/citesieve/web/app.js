"use strict";

/* ==========================================================================
   CiteSieve Web Workbench — Interactive Controller
   Zero external dependencies · Loads i18n.js, review.js, helpers.js before app.js
   Dual Browser / Node CommonJS export for backward-compatible unit tests
   ========================================================================== */

const i18nTools = typeof module !== "undefined" && module.exports
  ? require("./i18n.js") : globalThis.CiteSieveI18n;
const helperTools = typeof module !== "undefined" && module.exports
  ? require("./helpers.js") : globalThis.CiteSieveHelpers;
const reviewTools = typeof module !== "undefined" && module.exports
  ? require("./review.js")
  : (typeof CiteSieveReview !== "undefined" ? CiteSieveReview : globalThis.CiteSieveReview);

const {
  I18N,
  normalizeLang,
  getLang,
  saveLang: persistLang,
  getText,
  translate,
  fieldLabel,
} = i18nTools;

const {
  RISK_SORT_ORDER,
  SAMPLE_BIBTEX,
  PREVIEW_PAGE_SIZE,
  normalizeSourceFailures,
  affectedKeys,
  isRetractedReference,
  normalizeRiskLevel,
  sortReferencesByRisk,
  formatSimilarity,
  sanitizeDisplayText,
  formatFieldValue,
  locatorLabel,
  matchesSearch,
  isBenignPreprintYearDrift,
  filterReferences,
  fieldDifference,
  buildFieldDiffRows,
  safeHttpUrl,
  deduplicateReleases,
  buildRequestHeaders,
  buildScholarUrl,
  computeStepStates,
  previewGroup,
  previewWindow,
  mergePreviewRows,
  formatBibtexEntry,
  isReferenceAcknowledged,
  normalizeHealthItems,
  parseQuickFetchSpec,
  sourceKindInfo,
  formatDuplicateGroups,
  normalizeClaimItems,
  formatConvergenceSummary,
  buildJobPayload,
  getTexLocation,
  parseContentDispositionFilename,
  computeReferenceCardSignature,
  planCardReconciliation,
  reconcileCardNodes,
} = helperTools;

/* ==========================================================================
   Browser Controller
   ========================================================================== */

function initWorkbench() {
  const $ = (id) => document.getElementById(id);

  const state = {
    token: "",
    lang: loadSavedLang(),
    currentStep: 1,
    inputMode: "file",
    file: null,
    filePayload: null,
    activeQuickFetch: null,
    sourceKind: "",
    citationContexts: {},
    preview: null,
    entries: [],
    diagnostics: [],
    rawBib: null,
    texFiles: [],
    selectedMain: "",
    checkedEntries: new WeakSet(),
    editedEntries: new WeakSet(),
    previewGroup: "all",
    previewPage: 0,
    previewIndices: [],
    recentJobs: [],
    jobId: null,
    job: null,
    acknowledgements: {},
    savingAcks: new Set(),
    reviewKey: null,
    reviewScope: "all",
    jobGeneration: 0,
    riskFilter: "all",
    statusFilter: "ALL",
    searchQuery: "",
    collapsePreprintDrift: false,
    expandedKeys: new Set(),
    investigations: new Map(),
    claimChecks: new Map(),
    manualClaimTexts: new Map(),
    compareCache: new Map(),
    enrichOpen: false,
    lastEnrichedBib: "",
    lastEnrichedDiff: "",
    revisionOpen: false,
    lastPatchBib: "",
    lastPatchDiff: "",
    pollTimer: null,
    busy: false,
    settingsBefore: null,
    lastHealth: null,
    toastTimer: null,
  };

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "className") node.className = v;
      else if (k === "textContent") node.textContent = v;
      else if (k === "dataset") {
        for (const [dk, dv] of Object.entries(v)) node.dataset[dk] = String(dv);
      } else if (k.startsWith("on") && typeof v === "function") {
        node.addEventListener(k.slice(2).toLowerCase(), v);
      } else if (v === true) {
        node.setAttribute(k, "");
      } else {
        node.setAttribute(k, String(v));
      }
    }
    const list = Array.isArray(children) ? children : [children];
    for (const child of list) {
      if (child === null || child === undefined || child === false) continue;
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function loadSavedLang() {
    return getLang();
  }

  function saveLang(lang) {
    persistLang(lang);
  }

  function loadRememberedSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem("citesieve-settings") || "{}");
      if (saved.email && !$("setting-email").value) $("setting-email").value = saved.email;
      if (saved.grobidUrl && !$("setting-grobid-url").value) $("setting-grobid-url").value = saved.grobidUrl;
      if (saved.apiBase && !$("setting-api-base").value) $("setting-api-base").value = saved.apiBase;
      if (saved.apiModel && !$("setting-api-model").value) $("setting-api-model").value = saved.apiModel;
      if (typeof saved.cacheEnabled === "boolean") $("setting-cache-enabled").checked = saved.cacheEnabled;
      if (typeof saved.assistEnabled === "boolean") $("setting-assist-enabled").checked = saved.assistEnabled;
    } catch {
      /* ignore */
    }
  }

  function saveRememberedSettings() {
    try {
      // Never persist secret API keys to localStorage
      localStorage.setItem(
        "citesieve-settings",
        JSON.stringify({
          email: $("setting-email").value.trim(),
          grobidUrl: $("setting-grobid-url").value.trim(),
          apiBase: $("setting-api-base").value.trim(),
          apiModel: $("setting-api-model").value.trim(),
          cacheEnabled: $("setting-cache-enabled").checked,
          assistEnabled: $("setting-assist-enabled").checked,
        })
      );
    } catch {
      /* ignore */
    }
  }

  function t(key, vars = null) {
    return getText(key, state.lang, vars);
  }

  function toast(message) {
    const box = $("toast");
    box.textContent = message;
    box.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      box.hidden = true;
    }, 3400);
  }

  function showError(message, { showSettings = true, retryFn = null } = {}) {
    $("error-text").textContent = sanitizeDisplayText(message);
    const actions = $("error-actions");
    actions.replaceChildren();
    if (retryFn) {
      actions.append(
        el("button", {
          type: "button",
          className: "btn btn-sm btn-secondary",
          textContent: t("action.retry"),
          onClick: () => {
            clearError();
            retryFn();
          },
        })
      );
    }
    if (showSettings) {
      actions.append(
        el("button", {
          type: "button",
          className: "btn btn-sm btn-secondary",
          id: "error-open-settings",
          textContent: t("action.openSettings"),
          onClick: () => {
            clearError();
            openSettingsModal();
          },
        })
      );
    }
    actions.append(
      el("button", {
        type: "button",
        className: "btn-icon-close",
        id: "error-close",
        "aria-label": t("action.cancelBtn"),
        textContent: "×",
        onClick: clearError,
      })
    );
    $("error-banner").hidden = false;
  }

  function clearError() {
    $("error-banner").hidden = true;
  }

  async function apiJson(path, { method = "GET", body = null, allowNotModified = false } = {}) {
    const hasBody = body !== null && body !== undefined;
    const needsToken = method !== "GET" || path.startsWith("/api/jobs");
    // A fast click after reload can precede the bootstrap response.
    if (needsToken && !state.token) {
      await bootstrapReady;
      if (!state.token) throw new Error(t("err.connect"));
    }
    const headers = buildRequestHeaders(needsToken ? state.token : "", { json: hasBody });
    const response = await fetch(path, {
      method,
      headers,
      body: hasBody ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
    if (allowNotModified && response.status === 304) {
      return null;
    }
    const text = await response.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { error: text || `HTTP ${response.status}` };
    }
    if (!response.ok) {
      const err = new Error(data.error || data.message || `HTTP ${response.status}`);
      err.status = response.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function currentSettingsPayload() {
    const assistEnabled = $("setting-assist-enabled").checked;
    const provider = assistEnabled
      ? {
          enabled: true,
          base_url: $("setting-api-base").value.trim(),
          model: $("setting-api-model").value.trim(),
          api_key: $("setting-api-key").value.trim(),
        }
      : { enabled: false };

    const cacheChecked = $("setting-cache-enabled").checked;
    const grobidUrl = $("setting-grobid-url").value.trim();
    return {
      lang: state.lang,
      openalex_key: $("setting-openalex-key").value.trim(),
      semantic_scholar_key: $("setting-s2-key").value.trim(),
      github_token: $("setting-github-token").value.trim(),
      email: $("setting-email").value.trim(),
      grobid_url: grobidUrl,
      cache: cacheChecked,
      cache_enabled: cacheChecked,
      provider,
    };
  }

  /* ---------- Language & Stepper Sync ---------- */

  function applyLanguage() {
    document.documentElement.lang = state.lang === "en" ? "en" : "zh-CN";
    document.title = t("page.title");
    for (const node of document.querySelectorAll("[data-i18n]")) {
      const key = node.getAttribute("data-i18n");
      if (key) node.textContent = t(key);
    }
    for (const node of document.querySelectorAll("[data-i18n-aria]")) {
      const key = node.getAttribute("data-i18n-aria");
      if (key) node.setAttribute("aria-label", t(key));
    }
    for (const node of document.querySelectorAll("[data-i18n-placeholder]")) {
      const key = node.getAttribute("data-i18n-placeholder");
      if (key) node.placeholder = t(key);
    }
    $("result-search").placeholder = t("input.searchPlaceholder");
    $("arxiv-id-input").placeholder = t("arxiv.placeholder");
    $("lang-toggle").textContent = state.lang === "zh" ? "中 / EN" : "EN / 中";

    updateHealthPill();
    if (state.preview) renderPreviewStep();
    if (state.job) renderTriageStep();
    renderRecentJobs();
    $("history-search").placeholder = t("tasks.search");
    pdfViewer.refresh();
    if (state.lastHealth) renderSourceHealthGrid(state.lastHealth);
  }

  function syncStepper() {
    const jobCompleted = state.job?.status === "completed";
    const states = computeStepStates({
      currentStep: state.currentStep,
      hasPreview: Boolean(state.preview),
      hasJob: Boolean(state.jobId && state.job),
      jobCompleted,
    });

    for (const num of [1, 2, 3]) {
      const btn = $(`stepper-${num}`);
      const st = states[num];
      btn.classList.toggle("active", st.active);
      btn.classList.toggle("completed", st.completed);
      btn.disabled = st.disabled;
      if (st.active) btn.setAttribute("aria-current", "step");
      else btn.removeAttribute("aria-current");
    }

    $("step-1-panel").hidden = state.currentStep !== 1;
    $("step-2-panel").hidden = state.currentStep !== 2;
    $("step-3-panel").hidden = state.currentStep !== 3;
  }

  function goToStep(step) {
    if (step === 2 && !state.preview) return;
    if (step === 3 && !state.job) return;
    state.currentStep = step;
    syncStepper();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ---------- Step 1: Import & Preview ---------- */

  function setInputMode(mode) {
    state.inputMode = mode === "paste" ? "paste" : "file";
    $("tab-file").classList.toggle("active", state.inputMode === "file");
    $("tab-file").setAttribute("aria-selected", String(state.inputMode === "file"));
    $("tab-paste").classList.toggle("active", state.inputMode === "paste");
    $("tab-paste").setAttribute("aria-selected", String(state.inputMode === "paste"));
    $("pane-file").hidden = state.inputMode !== "file";
    $("pane-paste").hidden = state.inputMode !== "paste";
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function selectFile(file) {
    if (!file) return;
    state.file = file;
    state.filePayload = null;
    $("selected-file-name").textContent = file.name;
    $("selected-file-size").textContent = formatBytes(file.size);
    $("file-selected").hidden = false;
    $("main-tex-picker").hidden = true;
    clearError();
  }

  function readFilePayload(file) {
    return new Promise((resolve, reject) => {
      const lower = (file.name || "").toLowerCase();
      const isBinary = lower.endsWith(".zip") || lower.endsWith(".pdf");
      if (isBinary && file.size > 50 * 1024 * 1024) {
        reject(new Error(t("input.tooLarge")));
        return;
      }
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Failed to read file"));
      if (isBinary) {
        reader.onload = () => resolve({
          filename: file.name,
          content_base64: reader.result.slice(reader.result.indexOf(",") + 1),
          format: lower.endsWith(".zip") ? "zip" : "pdf",
        });
        reader.readAsDataURL(file);
      } else {
        reader.onload = () => {
          const ext = lower.endsWith(".bib")
            ? "bib"
            : lower.endsWith(".bbl")
              ? "bbl"
              : lower.endsWith(".tex")
                ? "tex"
                : "txt";
          resolve({
            filename: file.name,
            content: String(reader.result || ""),
            format: ext,
          });
        };
        reader.readAsText(file, "utf-8");
      }
    });
  }

  function populateMainTexSelect(selectEl, texFiles, selectedMain) {
    selectEl.replaceChildren();
    for (const file of texFiles) {
      const opt = el("option", { value: file, textContent: file });
      if (file === selectedMain) opt.selected = true;
      selectEl.append(opt);
    }
  }

  function applyPreviewResponse(data, overrideMainTex = "", pdfFile = null) {
    state.previewJobId = null;
    state.previewPdf = pdfFile;
    state.preview = data;
    state.entries = Array.isArray(data.entries) ? data.entries.map((e) => ({ ...e })) : [];
    state.diagnostics = Array.isArray(data.diagnostics) ? data.diagnostics : [];
    state.rawBib = data.raw_bib ?? null;
    state.sourceKind = String(data.source_kind || "");
    state.citationContexts =
      data.citation_contexts && typeof data.citation_contexts === "object" ? data.citation_contexts : {};
    state.texFiles = Array.isArray(data.tex_files) ? data.tex_files : [];
    state.selectedMain = data.selected_main || "";
    state.previewGroup = "all";
    state.previewPage = 0;
    state.checkedEntries = new WeakSet();
    state.editedEntries = new WeakSet();
    if (data.extraction_review_required && !state.entries.some(e => e._extraction_review)) {
      for (const entry of state.entries) entry._extraction_review = true;
    }

    if (state.texFiles.length > 1) {
      populateMainTexSelect($("main-tex-select"), state.texFiles, state.selectedMain);
      $("main-tex-picker").hidden = false;
    } else {
      $("main-tex-picker").hidden = true;
    }

    if (!state.entries.length && state.texFiles.length > 1 && !overrideMainTex) {
      showError(state.diagnostics[0]?.message || t("zip.multiMainTitle"), { showSettings: false });
      return;
    }

    renderPreviewStep();
    goToStep(2);
  }

  async function runArxivPreview(overrideMainTex = "") {
    clearError();
    const rawValue = ($("arxiv-id-input").value || state.activeQuickFetch?.value || "").trim();
    const spec = parseQuickFetchSpec(rawValue);
    if (!spec) {
      showError(t("arxiv.empty"), { showSettings: false });
      return;
    }
    state.activeQuickFetch = spec;
    const requestBody = { [spec.field]: spec.value };
    if (overrideMainTex) requestBody.main_tex = overrideMainTex;
    const settings = currentSettingsPayload();
    if (settings.grobid_url) requestBody.grobid_url = settings.grobid_url;
    if (settings.provider?.enabled) {
      requestBody.provider = settings.provider;
    }

    const btn = $("arxiv-fetch-btn");
    btn.disabled = true;
    btn.textContent = t("arxiv.fetching");
    try {
      const data = await apiJson("/api/preview", { method: "POST", body: requestBody });
      applyPreviewResponse(data, overrideMainTex);
    } catch (err) {
      if (Array.isArray(err.payload?.tex_files) && err.payload.tex_files.length > 0) {
        state.texFiles = err.payload.tex_files;
        populateMainTexSelect($("main-tex-select"), state.texFiles, err.payload.selected_main || "");
        $("main-tex-picker").hidden = false;
      }
      showError(err.message, {
        showSettings: /api|key|provider|grobid|http|429/i.test(err.message),
        retryFn: () => runArxivPreview(overrideMainTex),
      });
    } finally {
      btn.disabled = false;
      btn.textContent = t("arxiv.fetch");
    }
  }

  async function runPreview(overrideMainTex = "") {
    if (overrideMainTex && state.activeQuickFetch && (state.preview?.arxiv_id || state.preview?.source_kind)) {
      await runArxivPreview(overrideMainTex);
      return;
    }
    clearError();
    state.activeQuickFetch = null;
    const file = state.inputMode === "file" ? state.file : null;
    let payload = null;
    if (state.inputMode === "file") {
      if (!state.file && !state.filePayload) {
        showError(t("err.noInput"), { showSettings: false });
        return;
      }
      try {
        payload = state.filePayload || (await readFilePayload(state.file));
      } catch (err) {
        showError(err.message, { showSettings: false });
        return;
      }
      if (state.file !== file) return;
      state.filePayload = payload;
    } else {
      const text = $("paste-input").value.trim();
      if (!text) {
        showError(t("err.noInput"), { showSettings: false });
        return;
      }
      const fmt = $("paste-format").value;
      const inferredExt =
        fmt !== "auto"
          ? fmt
          : /@\w+\s*\{/.test(text)
            ? "bib"
            : /\\(?:bibitem|entry\s*\{)/.test(text)
              ? "bbl"
              : /\\(?:cite|documentclass|begin\{document\})/.test(text)
                ? "tex"
                : "txt";
      payload = {
        filename: `pasted.${inferredExt}`,
        content: text,
        format: inferredExt,
      };
    }

    const requestBody = { ...payload };
    if (overrideMainTex) requestBody.main_tex = overrideMainTex;
    const settings = currentSettingsPayload();
    if (settings.grobid_url) requestBody.grobid_url = settings.grobid_url;
    if (settings.provider?.enabled) {
      requestBody.provider = settings.provider;
    }

    const btn = $("preview-btn");
    btn.disabled = true;
    btn.textContent = t("action.extracting");
    try {
      const data = await apiJson("/api/preview", { method: "POST", body: requestBody });
      if (file && state.file !== file) return;
      applyPreviewResponse(data, overrideMainTex, payload.format === "pdf" ? file : null);
    } catch (err) {
      if (Array.isArray(err.payload?.tex_files) && err.payload.tex_files.length > 0) {
        state.texFiles = err.payload.tex_files;
        populateMainTexSelect($("main-tex-select"), state.texFiles, err.payload.selected_main || "");
        $("main-tex-picker").hidden = false;
      }
      showError(err.message, {
        showSettings: /api|key|provider|http|429/i.test(err.message),
        retryFn: () => runPreview(overrideMainTex),
      });
    } finally {
      btn.disabled = false;
      btn.textContent = t("action.extract");
    }
  }

  /* ---------- Step 2: Editable Preview Table ---------- */

  function syncExtractionConfirmation(checked) {
    const flagged = state.entries.filter(entry => entry._extraction_review);
    const visible = state.previewIndices.map(i => state.entries[i]).filter(entry => entry._extraction_review);
    if (typeof checked === "boolean") {
      for (const entry of visible) {
        if (checked) state.checkedEntries.add(entry);
        else state.checkedEntries.delete(entry);
      }
    }
    const count = visible.filter(e => state.checkedEntries.has(e)).length;
    for (const position of ["top", "bottom"]) {
      const box = $("confirm-extraction-" + position);
      box.parentElement.hidden = !visible.length;
      box.checked = count > 0 && count === visible.length;
      box.indeterminate = count > 0 && count < visible.length;
      box.nextElementSibling.textContent = t("preview.confirmPage", { n: visible.length });
    }
    $("preview-progress").textContent = flagged.length ? t("preview.progress", {
      n: flagged.filter(e => state.checkedEntries.has(e)).length, total: flagged.length,
    }) : "";
    for (const row of $("preview-tbody").rows) {
      const entry = state.entries[row.dataset.rowIndex];
      const checkbox = row.querySelector(".check-extraction");
      if (checkbox) {
        checkbox.checked = state.checkedEntries.has(entry);
        checkbox.setAttribute("aria-label", t("preview.checkOne", { key: entry.ID }));
      }
      const badge = row.querySelector(".extract-flag");
      if (!badge) continue;
      const done = state.checkedEntries.has(entry);
      badge.classList.toggle("is-checked", done);
      badge.textContent = t(done ? "preview.checked" : state.previewGroup === "locators" ? "preview.verifyRow" :
        previewGroup(entry) === "partial" ? "preview.partial" :
        previewGroup(entry) === "locators" ? "preview.untitled" : "preview.check");
    }
  }

  function extractionBadge(entry) {
    return el("label", { className: "entry-confirm" }, [
      el("input", {
        type: "checkbox", className: "check-extraction",
        onChange: (ev) => {
          if (ev.target.checked) state.checkedEntries.add(entry);
          else state.checkedEntries.delete(entry);
          syncExtractionConfirmation();
        },
      }),
      el("span", { className: "extract-flag" }),
    ]);
  }

  function showPreviewPage(page, group = state.previewGroup) {
    state.previewGroup = group;
    state.previewPage = page;
    renderPreviewStep();
    const anchor = $("preview-scope").hidden ? $("step-2-heading") : $("preview-scope");
    anchor.scrollIntoView({ block: "start" });
  }

  function renderPreviewNavigation(view) {
    const { groups, group, page, pages } = view;
    $("preview-scope").hidden = !groups.locators.length && !groups.partial.length &&
      (!groups.flagged.length || groups.flagged.length === groups.all.length) && pages === 1;
    for (const [key, label] of [["all", "all"], ["flagged", "priority"], ["partial", "partial"], ["locators", "locators"]]) {
      const button = $("preview-" + key);
      button.hidden = !groups[key].length || (key === "flagged" && groups[key].length === groups.all.length);
      button.setAttribute("aria-pressed", String(key === group));
      button.textContent = t("preview." + label) + " · " + groups[key].length;
    }
    const hint = $("preview-hint");
    hint.hidden = group === "all" && !groups.locators.length;
    hint.textContent = t(group === "partial" ? "preview.partialHint" : group === "flagged" ? "preview.priorityHint" : "preview.locatorHint");
    for (const position of ["top", "bottom"]) {
      const nav = $("preview-pages-" + position);
      nav.hidden = pages === 1;
      const button = (label, delta, disabled) => el("button", {
        type: "button", className: "btn btn-secondary btn-xs", disabled,
        textContent: t("preview." + label), onClick: () => showPreviewPage(page + delta),
      });
      nav.replaceChildren(button("prev", -1, page === 0),
        el("span", { textContent: t("preview.page", { p: page + 1, n: pages }) }),
        button("next", 1, page === pages - 1));
      $("start-audit-" + position).textContent = auditButtonLabel();
    }
  }

  function updateRequiredStyle(input) {
    const empty = !String(input.value || "").trim();
    input.classList.toggle("field-missing-required", empty);
  }

  function auditButtonLabel() {
    return state.previewGroup !== "all" || state.entries.length > PREVIEW_PAGE_SIZE ? t("preview.auditAll", { n: state.entries.length }) : t("action.startAudit");
  }

  function renderPreviewStep() {
    const filename = state.preview?.filename || "references.bib";
    $("preview-summary-pill").textContent = `${filename} · ${t("preview.count", {
      count: state.entries.length,
    })}`;

    const kindBadge = $("preview-source-kind");
    const kindInfo = sourceKindInfo(state.sourceKind || state.preview?.source_kind, state.lang);
    if (kindInfo) {
      kindBadge.textContent = kindInfo.label;
      kindBadge.className = `source-kind-badge is-${kindInfo.tone}`;
      kindBadge.hidden = false;
    } else {
      kindBadge.hidden = true;
    }

    if (state.texFiles.length > 1) {
      populateMainTexSelect($("step2-tex-select"), state.texFiles, state.selectedMain);
      $("step2-tex-switcher").hidden = false;
    } else {
      $("step2-tex-switcher").hidden = true;
    }

    const diagBox = $("preview-diagnostics");
    const duplicates = state.diagnostics.filter(d => d.code === "DUPLICATE_BBL_KEY");
    const other = state.diagnostics.filter(d => d.code !== "DUPLICATE_BBL_KEY");
    diagBox.hidden = !state.diagnostics.length;
    const expanded = diagBox.querySelector("details")?.open;
    diagBox.replaceChildren();
    if (duplicates.length) {
      diagBox.append(el("details", { open: expanded }, [
        el("summary", { textContent: t("preview.duplicate", { n: duplicates.length }) }),
        el("ul", {}, duplicates.map(d => el("li", { textContent: sanitizeDisplayText(d.message) }))),
      ]));
    }
    if (other.length) {
      if (!duplicates.length) diagBox.append(el("strong", { textContent: t("details.diagnostics") }));
      diagBox.append(el("ul", {}, other.map(d => el("li", {
        textContent: d.code === "UNUSED_ENTRIES" && d.count ? t("preview.unused", { n: d.count }) :
          sanitizeDisplayText(typeof d === "string" ? d : d.message || d.code || ""),
      }))));
    }

    const tbody = $("preview-tbody");
    tbody.replaceChildren();
    const view = previewWindow(state.entries, state.previewGroup, state.previewPage);
    state.previewGroup = view.group;
    state.previewPage = view.page;
    state.previewIndices = view.indices;
    renderPreviewNavigation(view);
    const compact = view.group === "locators" || view.group === "partial";
    $("preview-table").classList.toggle("compact-locators", compact);

    for (const idx of view.indices) {
      const entry = state.entries[idx];
      const byPage = entry._locator_ready || (!entry.title && entry.journal && entry.volume && entry.pages);
      const makeFieldInput = (field, labelKey, required = false, placeholder = "") => {
        const val = entry[field] ?? "";
        const multiline = field === "author" || field === "title";
        const input = el(multiline ? "textarea" : "input", {
          ...(multiline ? { rows: 2 } : { type: "text", value: String(val) }),
          className: `preview-input${required && !String(val).trim() ? " field-missing-required" : ""}`,
          placeholder,
          "aria-label": `${t(labelKey)} #${idx + 1}`,
          onInput: (ev) => {
            state.entries[idx][field] = ev.target.value;
            state.editedEntries.add(entry);
            const wasChecked = state.checkedEntries.delete(entry);
            if (wasChecked || field === "ID") syncExtractionConfirmation();
            if (entry._declared_fields) {
              entry._declared_fields = { ...entry._declared_fields, [field]: ev.target.value };
            }
            if (required) updateRequiredStyle(ev.target);
          },
        });
        if (multiline) {
          input.value = String(val);
          const resize = () => {
            input.style.height = "auto";
            input.style.height = input.scrollHeight + 2 + "px";
          };
          input.addEventListener("focus", resize);
          input.addEventListener("input", resize);
          input.addEventListener("blur", () => input.style.removeProperty("height"));
        }
        return el("div", { className: "cell-input-group" }, [
          el("label", { className: "field-micro-label", textContent: t(labelKey) }),
          input,
        ]);
      };

      const mergeBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("preview.mergePrev"),
        disabled: !view.indices.includes(idx - 1),
        onClick: () => {
          const merged = mergePreviewRows(state.entries, idx)[idx - 1];
          state.entries.splice(idx - 1, 2, merged);
          renderPreviewStep();
        },
      });

      const deleteBtn = el("button", {
        type: "button",
        className: "btn btn-danger-outline btn-xs",
        textContent: t("preview.deleteRow"),
        onClick: () => {
          state.entries.splice(idx, 1);
          renderPreviewStep();
        },
      });

      const tr = el("tr", { dataset: { rowIndex: idx } }, [
        el("td", {}, [
          makeFieldInput("ID", "field.key", false, `ref_${idx + 1}`),
          entry._extraction_review && !compact ? extractionBadge(entry) : null,
        ]),
        el("td", {}, [
          makeFieldInput("title", "field.title", !byPage, t(byPage ? "locator.optional" : "field.title")),
          byPage ? el("div", { className: "locator-inputs" }, [
            makeFieldInput("journal", "field.journal"),
            makeFieldInput("volume", "field.volume"),
            makeFieldInput("pages", "locator.page"),
          ]) : null,
          entry._raw_reference ? el("details", { className: "extract-original", open: view.group === "flagged" }, [
            el("summary", { textContent: t("preview.original") }),
            el("p", { textContent: entry._raw_reference }),
          ]) : null,
        ]),
        el("td", {}, [makeFieldInput("author", "field.author", true, t("field.author"))]),
        el("td", {}, [makeFieldInput("year", "field.year", true, t("field.year"))]),
        el("td", {}, [
          makeFieldInput("doi", "field.doi", false, "10.xxxx/..."),
          makeFieldInput("eprint", "field.arxiv", false, "2301.00001"),
          makeFieldInput("url", "field.url", false, "https://..."),
        ]),
        el("td", {}, [el("div", { className: "row-action-stack" }, [mergeBtn, deleteBtn])]),
      ]);
      if (compact) {
        const toggle = el("button", {
          type: "button", className: "btn btn-secondary btn-xs", "aria-expanded": "false",
          textContent: t("preview.edit"),
          onClick: () => {
            tr.hidden = !tr.hidden;
            toggle.setAttribute("aria-expanded", String(!tr.hidden));
            toggle.textContent = t(tr.hidden ? "preview.edit" : "preview.close");
            if (tr.hidden) {
              key.textContent = entry.ID;
              refresh();
            }
          },
        });
        const key = el("code", { textContent: entry.ID });
        const values = el("div", { className: "locator-preview-values" });
        const refresh = () => values.replaceChildren(
          el("strong", { textContent: [entry.journal, entry.volume, entry.pages, entry.year].join(" · ") }),
          el("span", { textContent: entry.author }),
          ...[entry.title, entry.doi, entry.eprint, entry.url].filter(Boolean).map(textContent => el("span", { textContent })),
        );
        refresh();
        tr.hidden = true;
        tbody.append(el("tr", { className: "locator-preview", dataset: { rowIndex: idx } }, [
          el("td", { colspan: "6" }, [
            el("div", { className: "locator-summary" }, [
              el("div", {}, [key, extractionBadge(entry)]),
              values,
              el("div", { className: "locator-original" }, [
                el("b", { textContent: t("preview.original") }),
                el("span", { textContent: entry._raw_reference }),
              ]),
              toggle,
            ]),
          ]),
        ]));
      }
      tbody.append(tr);
    }
    syncExtractionConfirmation();
  }

  function addPreviewRow() {
    state.previewGroup = "all";
    state.previewPage = Math.floor(state.entries.length / PREVIEW_PAGE_SIZE);
    const nextIndex = state.entries.length + 1;
    state.entries.push({
      ID: `ref_${nextIndex}`,
      ENTRYTYPE: "article",
      title: "",
      author: "",
      year: "",
      doi: "",
      eprint: "",
      url: "",
    });
    renderPreviewStep();
  }

  /* ---------- Step 3: Start Audit, Poll, Render Triage ---------- */

  async function startAudit() {
    if (state.busy) return;
    if (!state.entries.length) {
      showError(t("preview.emptyWarning"), { showSettings: false });
      return;
    }
    clearError();
    state.busy = true;
    const topBtn = $("start-audit-top");
    const bottomBtn = $("start-audit-bottom");
    topBtn.disabled = true;
    bottomBtn.disabled = true;
    topBtn.textContent = t("action.starting");
    bottomBtn.textContent = t("action.starting");

    const entries = state.entries.map((entry, idx) => {
      const copy = { ...entry };
      if (!String(copy.ID || "").trim()) copy.ID = `ref_${idx + 1}`;
      if (!String(copy.ENTRYTYPE || "").trim()) copy.ENTRYTYPE = "article";
      if (state.checkedEntries.has(entry)) copy._extraction_review = false;
      if (state.editedEntries.has(entry)) {
        delete copy._locator_ready;
        if (!/\band\s+others\s*$/i.test(copy.author || "")) delete copy._authors_truncated;
      }
      return copy;
    });

    const pdfFile = state.previewPdf;
    const payload = buildJobPayload({
      filename: state.preview?.filename || "references.bib",
      entries,
      diagnostics: state.diagnostics,
      rawBib: state.rawBib,
      citationContexts: state.citationContexts,
      sourceKind: state.sourceKind,
      settings: currentSettingsPayload(),
    });

    try {
      const resp = await apiJson("/api/jobs", { method: "POST", body: payload });
      const snapshot = resp.job || {
        id: resp.id,
        status: resp.status || "running",
        filename: payload.filename,
        progress: { checked: 0, total: entries.length, phase: "initial" },
        report: null,
        acknowledgements: {},
      };
      state.previewJobId = snapshot.id;
      if (pdfFile) jobPdfs.set(snapshot.id, pdfFile);
      displayJob(snapshot);
      pollJob(state.jobId);
    } catch (err) {
      state.busy = false;
      showError(err.message, { showSettings: true, retryFn: startAudit });
    } finally {
      topBtn.disabled = false;
      bottomBtn.disabled = false;
      topBtn.textContent = auditButtonLabel();
      bottomBtn.textContent = auditButtonLabel();
    }
  }

  async function pollJob(jobId, failures = 0) {
    clearTimeout(state.pollTimer);
    if (!jobId || state.jobId !== jobId) return;
    try {
      const knownVersion =
        state.job && state.job.id === jobId && Number.isInteger(state.job.version) && state.job.version > 0
          ? state.job.version
          : null;
      const pollUrl = knownVersion !== null
        ? `/api/jobs/${encodeURIComponent(jobId)}?since_version=${knownVersion}`
        : `/api/jobs/${encodeURIComponent(jobId)}`;
      const snapshot = await apiJson(pollUrl, { allowNotModified: true });
      if (state.jobId !== jobId) return;
      if (snapshot === null) {
        if (state.job?.status === "queued" || state.job?.status === "running") {
          state.busy = true;
          state.pollTimer = setTimeout(() => pollJob(jobId, 0), 900);
        }
        return;
      }
      const changed = Object.keys(state.acknowledgements).filter((key) =>
        state.acknowledgements[key]?.acknowledged && snapshot.acknowledgements?.[key]?.acknowledged === false);
      if (changed.length) toast(t("review.reset", { n: changed.length }));
      state.job = snapshot;
      state.acknowledgements = { ...(snapshot.acknowledgements || {}) };
      renderTriageStep();

      if (snapshot.status === "queued" || snapshot.status === "running") {
        state.busy = true;
        state.pollTimer = setTimeout(() => pollJob(jobId, 0), 900);
      } else {
        state.busy = false;
        syncStepper();
        refreshBootstrapRecentJobs();
        if (snapshot.status === "failed" && snapshot.error) {
          showError(snapshot.error, { showSettings: true });
        }
      }
    } catch (err) {
      if (state.jobId !== jobId) return;
      if ((!err.status || err.status >= 500) && failures < 5) {
        const delay = Math.min(8000, 1000 * 2 ** failures);
        state.pollTimer = setTimeout(() => pollJob(jobId, failures + 1), delay);
        return;
      }
      state.busy = false;
      showError(err.message, {
        showSettings: true,
        retryFn: () => pollJob(jobId, 0),
      });
    }
  }

  function displayJob(snapshot) {
    state.reviewKey = null;
    state.reviewScope = "all";
    state.jobGeneration++;
    state.savingAcks = new Set();
    pdfViewer.close();
    clearTimeout(state.pollTimer);
    state.compareCache.clear();
    state.jobId = snapshot.id;
    state.job = snapshot;
    state.collapsePreprintDrift = false;
    $("collapse-preprint-drift").checked = false;
    $("unreviewed-only").checked = false;
    $("run-details-drawer").open = false;
    $("export-menu").open = false;
    $("rerun-menu").open = false;
    state.acknowledgements = { ...(snapshot.acknowledgements || {}) };
    state.riskFilter = "all";
    state.statusFilter = "ALL";
    state.searchQuery = "";
    $("result-search").value = "";
    $("status-filter").value = "ALL";
    state.expandedKeys.clear();
    state.investigations.clear();
    state.claimChecks.clear();
    state.manualClaimTexts.clear();
    state.enrichOpen = false;
    state.lastEnrichedBib = "";
    state.lastEnrichedDiff = "";
    $("enrich-drawer").hidden = true;
    $("enrich-diff-box").hidden = true;
    state.revisionOpen = false;
    $("revision-drawer").hidden = true;
    $("patch-diff-box").hidden = true;

    renderTriageStep();
    goToStep(3);
  }

  async function openRecentJob(jobId, demo = false, focusKey = null) {
    clearError();
    try {
      const snapshot = await apiJson(demo ? "/demo.json" : `/api/jobs/${encodeURIComponent(jobId)}`);
      if (!snapshot.id || !snapshot.status) throw new Error(t("err.connect"));
      if (demo) snapshot.isDemo = true;
      displayJob(snapshot);
      if (focusKey) {
        state.expandedKeys.add(focusKey);
        renderReferencesList(snapshot.report.references);
        const target = Array.from($("references-list").children).find((card) => card.dataset.key === focusKey);
        target?.scrollIntoView({ block: "start", behavior: "instant" });
        target?.querySelector(".ref-card-actions button")?.focus({ preventScroll: true });
      }
      if (snapshot.status === "queued" || snapshot.status === "running") {
        state.busy = true;
        pollJob(state.jobId);
      } else {
        state.busy = false;
      }
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  function renderTriageStep() {
    const job = state.job;
    if (!job) return;

    const report = job.report || {};
    const refs = Array.isArray(report.references) ? report.references : [];
    const progress = job.progress || { checked: refs.length, total: refs.length, phase: "" };
    const isRunning = job.status === "queued" || job.status === "running";

    $("job-filename").textContent = job.filename || report.run?.selected_input || "references.bib";
    const statusPill = $("job-status-pill");
    statusPill.className = `status-pill${isRunning ? " is-running" : job.status === "failed" ? " is-failed" : ""}`;
    const hasFollowUpCounts =
      progress.phase === "follow_up" &&
      Number.isInteger(progress.follow_up_total) &&
      progress.follow_up_total > 0;
    if (job.status === "running") {
      statusPill.textContent = hasFollowUpCounts
        ? t("job.followProgress", {
            done: progress.follow_up_done ?? 0,
            total: progress.follow_up_total,
          })
        : t("job.running", {
            checked: progress.checked ?? refs.length,
            total: progress.total ?? refs.length,
          });
    } else {
      statusPill.textContent = t(`job.${job.status}`) || job.status;
    }
    $("cancel-job-btn").hidden = !isRunning;
    const demo = Boolean(job.isDemo);
    const complete = job.status === "completed";
    const canExport = complete && !demo;
    if (demo) statusPill.textContent = t("demo.status");
    $("demo-back").hidden = !demo;
    $("rerun-continue-btn").hidden = !refs.length;
    for (const id of ["export-html-btn", "export-md-btn", "export-menu", "toggle-enrich-btn", "toggle-revision-btn", "rerun-revise-btn"]) {
      $(id).hidden = !canExport;
    }
    $("rerun-edit-btn").hidden = !state.preview || state.previewJobId !== job.id;
    $("ack-progress").hidden = demo || !refs.length;
    $("unreviewed-control").hidden = demo;
    const groups = pendingGroups(refs);
    if (!complete || !groups[state.reviewScope].some((ref) => ref.key === state.reviewKey)) {
      state.reviewKey = null;
      state.reviewScope = "all";
    }
    const queue = groups[state.reviewScope];
    const reviewing = Boolean(state.reviewKey);
    $("job-actions").hidden = reviewing || demo || isRunning || (!complete && !refs.length && state.previewJobId !== job.id);
    $("review-start").hidden = !complete || !queue.length || reviewing;
    $("review-start").textContent = t("review.start", { n: queue.length });
    $("review-start").disabled = state.savingAcks.size > 0;
    $("audit-summary").hidden = reviewing;
    $("review-exit").disabled = state.savingAcks.size > 0;
    $("review-controls").hidden = !reviewing;
    $("step-3-panel").classList.toggle("is-reviewing", reviewing);
    $("review-queue").hidden = !reviewing;
    $("queue-items").replaceChildren();
    $("run-details-drawer").hidden = reviewing;
    $("triage-grid").hidden = !refs.length || reviewing;
    $("result-toolbar").hidden = !refs.length || reviewing;
    if (reviewing) {
      const i = queue.findIndex((ref) => ref.key === state.reviewKey);
      const busy = state.savingAcks.size > 0;
      const selector = $("review-groups");
      selector.setAttribute("aria-label", t("review.scope"));
      selector.hidden = Object.values(groups).filter((items) => items.length).length <= 2
        && state.reviewScope === "all";
      selector.replaceChildren(...Object.entries(groups).filter(([, items]) => items.length)
        .map(([name, items]) => el("button", {
          type: "button", dataset: { scope: name }, disabled: busy,
          "aria-pressed": String(name === state.reviewScope),
          onClick: () => {
            const keep = items.find((item) => item.key === state.reviewKey);
            state.reviewScope = name;
            setReviewKey((keep || items[0]).key);
          },
        }, [t("review." + name), el("span", { textContent: items.length })])));
      for (const ref of queue) {
        const level = normalizeRiskLevel(ref);
        const title = ref.bib_title || ref.original_fields?.title || locatorLabel(ref) || ref.key;
        const active = ref.key === state.reviewKey;
        const button = el("button", {
          type: "button", title, className: "queue-item", disabled: busy,
          "aria-current": active ? "step" : "false",
          onClick: () => setReviewKey(ref.key),
        }, [
          el("span", { className: "queue-meta" }, [
            el("span", { className: "risk-badge risk-" + level, textContent: t("risk." + level) }),
            el("code", { textContent: ref.key }),
          ]),
          el("span", { className: "queue-title", textContent: title }),
        ]);
        $("queue-items").append(button);
      }
      const nav = $("queue-items");
      const current = nav.children[i];
      if (current) nav.scrollTop = current.offsetTop - nav.clientHeight / 2 + current.offsetHeight / 2;
      $("review-position").textContent = t("review.position", { i: i + 1, n: queue.length });
      $("review-prev").disabled = busy || i <= 0;
      $("review-next").disabled = busy || i === queue.length - 1;
      $("review-confirm").hidden = demo;
      $("review-confirm").disabled = busy;
      $("review-confirm").textContent = t(busy ? "review.saving" : queue.length > 1 ? "review.confirm" : "review.last");
    }
    $("coverage-summary").textContent = t("job.coverage", {
      checked: progress.checked ?? refs.length,
      total: progress.total ?? refs.length,
    });
    $("audit-note").textContent = demo ? t("demo.note")
      : isRunning
        ? hasFollowUpCounts
          ? t("job.followProgress", {
              done: progress.follow_up_done ?? 0,
              total: progress.follow_up_total,
            })
          : t(progress.phase === "follow_up" ? "job.follow" : "job.wait")
      : complete ? "" : t("job.partial");
    $("audit-progress").hidden = !isRunning;
    if (isRunning && hasFollowUpCounts) {
      $("audit-progress").value = 100 * (progress.follow_up_done || 0) / progress.follow_up_total;
    } else if (isRunning && progress.total && progress.phase !== "follow_up") {
      $("audit-progress").value = 100 * (progress.checked || 0) / progress.total;
    } else {
      $("audit-progress").removeAttribute("value");
    }
    const affected = affectedKeys(report);
    const retryable = affectedKeys(report, { retryable: true });
    const unverified = refs.filter((r) => r.status === "UNVERIFIED" && affected.includes(r.key)).length;
    $("source-warning").hidden = !normalizeSourceFailures(report.source_failures).some((f) => f.unresolved !== false);
    $("source-summary").textContent = affected.length ? t("job.failures", { count: affected.length }) : t("job.otherFailures");
    if (unverified) $("source-summary").textContent += " · " + t("review.unverified", { n: unverified });
    $("retry-affected").hidden = !canExport || !retryable.length;
    $("retry-affected").textContent = t("review.retryKeys", { n: retryable.length });
    if (!canExport) {
      state.revisionOpen = state.enrichOpen = false;
      $("revision-drawer").hidden = $("enrich-drawer").hidden = true;
    }

    // Risk counts
    const counts = { high: 0, medium: 0, low: 0, unknown: 0, none: 0 };
    for (const ref of refs) {
      counts[normalizeRiskLevel(ref)] += 1;
    }
    for (const level of Object.keys(counts)) {
      const countEl = $(`count-risk-${level}`);
      if (countEl) countEl.textContent = String(counts[level]);
    }
    for (const card of document.querySelectorAll(".triage-card")) {
      const lvl = card.dataset.risk;
      const selected = state.riskFilter === lvl;
      card.classList.toggle("is-selected", selected);
      card.setAttribute("aria-pressed", String(selected));
    }
    $("clear-risk-filter").hidden = state.riskFilter === "all";

    // Ack progress counter
    const totalRefs = refs.length;
    const ackedCount = refs.filter((r) => isReferenceAcknowledged(r, state.acknowledgements)).length;
    $("ack-progress").textContent = t("triage.ackProgress", { checked: ackedCount, total: totalRefs });

    // Duplicate Citations Collapsible Pill (0px extra height when collapsed)
    const dupGroups = formatDuplicateGroups(report.duplicates, state.lang);
    const dupDrawer = $("duplicates-drawer");
    if (dupGroups.length) {
      $("duplicates-summary").textContent = t("dup.summary", { count: dupGroups.length });
      const dupList = $("duplicates-list");
      dupList.replaceChildren(
        ...dupGroups.map((g) =>
          el("div", { className: "dup-group" }, [
            el("div", { className: "dup-group-head" }, [
              el("span", { className: "dup-basis-badge", textContent: g.basisLabel }),
              ...g.keys.map((k) => el("code", { className: "key-chip", textContent: k })),
            ]),
            g.title ? el("div", { textContent: g.title }) : null,
            el("div", {
              className: "meta-muted",
              textContent: `${t("dup.canonical")}: ${g.canonicalKey}${g.reason ? ` · ${g.reason}` : ""}`,
            }),
          ])
        )
      );
      dupDrawer.hidden = false;
    } else {
      dupDrawer.open = false;
      dupDrawer.hidden = true;
    }

    // Revision Convergence Comparison (v1 -> v2) inside Run Details
    const parentId = job.parent_job_id || job.parent_id || report.revision?.parent_id || "";
    const convKey = parentId && job.id ? `${parentId}->${job.id}` : "";
    const convBanner = $("run-convergence-badge");
    let convShort = "";
    if (convKey && complete) {
      const cachedComp = state.compareCache.get(convKey);
      if (cachedComp) {
        convShort = formatConvergenceSummary(cachedComp, state.lang);
        if (convShort) {
          $("compare-head").textContent = convShort;
          const rows = $("compare-rows");
          rows.replaceChildren();
          for (const change of cachedComp.changes || []) {
            const badge = (level, fallback) => el("span", {
              className: "risk-badge risk-" + (level || "unknown"),
              textContent: t(level ? "risk." + level : fallback),
            });
            rows.append(el("div", { className: "compare-row" }, [
              el("code", { textContent: change.key }),
              badge(change.before, "compare.add"), el("span", { textContent: "→" }),
              badge(change.after, "compare.remove"),
            ]));
          }
          if (!rows.childElementCount) rows.textContent = t("compare.same");
          convBanner.hidden = false;
        } else {
          convBanner.hidden = true;
        }
      } else {
        convBanner.hidden = true;
        if (job.status === "completed") {
          fetchJobComparison(parentId, job.id);
        }
      }
    } else {
      convBanner.hidden = true;
    }

    // Hydrate any report-level claim_checks
    if (report.claim_checks) {
      for (const ref of refs) {
        if (!state.claimChecks.has(ref.key)) {
          const items = normalizeClaimItems(report.claim_checks, ref.key, state.lang);
          if (items.length) state.claimChecks.set(ref.key, { raw: report.claim_checks, items });
        }
      }
    }

    // Run details & diagnostics drawer (single collapsible summary)
    const pct = hasFollowUpCounts
      ? Math.min(100, Math.round(((progress.follow_up_done || 0) / progress.follow_up_total) * 100))
      : progress.total
        ? Math.min(100, Math.round(((progress.checked || 0) / progress.total) * 100))
        : isRunning ? 10 : 100;
    $("run-phase-label").textContent = progress.phase || job.status || "";
    $("run-progress-count").textContent = hasFollowUpCounts
      ? `${progress.follow_up_done ?? 0} / ${progress.follow_up_total}`
      : `${progress.checked ?? refs.length} / ${progress.total ?? refs.length}`;
    $("run-progress-fill").value = pct;

    const diagnosticsList = Array.isArray(report.diagnostics) ? report.diagnostics : [];
    const sourceFailuresList = normalizeSourceFailures(report.source_failures);
    const diagCount = diagnosticsList.length;
    const failCount = sourceFailuresList.length;
    $("run-details-meta").textContent = [
      `${progress.checked ?? refs.length}/${progress.total ?? refs.length}`,
      `${t("details.diagnostics")}: ${diagCount}`,
      `${t("details.failures")}: ${failCount}`,

    ]
      .filter(Boolean)
      .join(" · ");

    const cov = report.coverage || {};
    const covList = $("run-coverage-list");
    covList.replaceChildren(
      el("dt", { textContent: t("details.checked") }),
      el("dd", { textContent: String(cov.checked_entries ?? refs.length) }),
      el("dt", { textContent: t("details.total") }),
      el("dd", { textContent: String(cov.bibliography_entries ?? progress.total ?? refs.length) }),
      el("dt", { textContent: t("details.unverified") }),
      el("dd", { textContent: String(cov.unverified_entries ?? 0) }),
      el("dt", { textContent: t("details.cacheHits") }),
      el("dd", { textContent: String(report.run?.cache_hits ?? 0) }),
      el("dt", { textContent: t("details.unused") }),
      el("dd", { textContent: String(cov.unused_entries ?? 0) })
    );

    const diagList = $("run-diagnostics-list");
    diagList.replaceChildren();
    if (diagCount) {
      for (const d of diagnosticsList) {
        diagList.append(
          el("li", { textContent: sanitizeDisplayText(typeof d === "string" ? d : d.message || d.code || "") })
        );
      }
    } else {
      diagList.append(el("li", { className: "meta-muted", textContent: t("details.none") }));
    }

    const failList = $("run-failures-list");
    failList.replaceChildren();
    if (failCount) {
      for (const group of reviewTools.groupFailures(sourceFailuresList)) {
        const key = "review.failure." + group.kind;
        const action = t(key) === key ? t("review.failure.source_failure") : t(key);
        failList.append(el("li", {}, [
          el("strong", { textContent: [group.source, group.affected.size
            ? t("review.affectedCount", { n: group.affected.size }) : t("review.recovered")].filter(Boolean).join(" · ") }),
          el("div", { textContent: action }),
          el("details", { className: "failure-reasons" }, [
            el("summary", { textContent: t("review.issues") }),
            el("div", { className: "meta-muted", textContent: [...group.keys].join(" · ") }),
            ...[...group.reasons].map((reason) => el("div", { textContent: sanitizeDisplayText(reason) })),
          ]),
        ]));
      }
    } else {
      failList.append(el("li", { className: "meta-muted", textContent: t("details.none") }));
    }

    // Revision drawer badge
    const planItems = getReviewPlanItems(job.review_plan);
    const chip = $("revision-count-chip");
    if (planItems.length > 0) {
      chip.textContent = String(planItems.length);
      chip.hidden = false;
    } else {
      chip.hidden = true;
    }
    if (state.revisionOpen) {
      renderRevisionControls();
    }

    renderReferencesList(refs);
    syncStepper();
  }

  function pendingGroups(refs) {
    const all = reviewTools.reviewQueue(sortReferencesByRisk(refs), normalizeRiskLevel,
      (ref) => isReferenceAcknowledged(ref, state.acknowledgements));
    return { all, ...reviewTools.reviewGroups(all, normalizeRiskLevel) };
  }

  function reviewItems(refs) {
    return pendingGroups(refs)[state.reviewScope];
  }

  function setReviewKey(key) {
    state.reviewKey = key || null;
    state.enrichOpen = state.revisionOpen = false;
    $("revision-drawer").hidden = $("enrich-drawer").hidden = true;
    $("export-menu").open = $("rerun-menu").open = false;
    renderTriageStep();
    window.scrollTo({ top: 0, behavior: "instant" });
    const focused = state.reviewKey ? $("references-list").querySelector("h3")
      : !$("review-start").hidden ? $("review-start") : $("job-filename");
    if (focused && focused.tagName !== "BUTTON") focused.setAttribute("tabindex", "-1");
    focused?.focus({ preventScroll: true });
  }

  function cardSignature(ref, refFailures = null) {
    const failures =
      refFailures !== null
        ? refFailures
        : normalizeSourceFailures(state.job?.report?.source_failures).filter((f) => f && f.key === ref.key);
    return computeReferenceCardSignature(ref, {
      lang: state.lang,
      jobId: state.jobId || "",
      isAcked: isReferenceAcknowledged(ref, state.acknowledgements),
      savingAck: state.savingAcks.has(ref.key),
      isExpanded: state.reviewKey === ref.key || state.expandedKeys.has(ref.key),
      inReviewMode: Boolean(state.reviewKey),
      isDemo: Boolean(state.job?.isDemo),
      isPdfJob: /\.pdf$/i.test(state.job?.filename || ""),
      contextCount: getCitationContextCount(ref.key),
      refFailures: failures,
      claimRaw: state.claimChecks.get(ref.key)?.raw ?? null,
      investigation: state.investigations.get(ref.key) ?? null,
    });
  }

  function renderReferencesList(refs) {
    const unreviewed = $("unreviewed-only").checked;
    const candidates = unreviewed
      ? refs.filter((ref) => !isReferenceAcknowledged(ref, state.acknowledgements))
      : refs;
    $("references-empty-text").textContent = t(unreviewed && refs.length && !candidates.length
      ? "triage.allReviewed" : "triage.empty");
    const filtered = state.reviewKey ? refs.filter((r) => r.key === state.reviewKey) : filterReferences(candidates, {
      riskFilter: state.riskFilter,
      statusFilter: state.statusFilter,
      search: state.searchQuery,
      collapsePreprintDrift: state.collapsePreprintDrift,
    });

    const container = $("references-list");

    if (!$("pdf-panel").hidden && !filtered.some((ref) => pdfViewer.selected(ref.key))) pdfViewer.close();
    if (!filtered.length) {
      container.replaceChildren();
      $("references-empty").hidden = !refs.length && state.job?.status !== "completed";
      return;
    }
    $("references-empty").hidden = true;

    const allFailures = normalizeSourceFailures(state.job?.report?.source_failures);
    const failuresByKey = new Map();
    for (const f of allFailures) {
      if (!f || !f.key) continue;
      if (!failuresByKey.has(f.key)) failuresByKey.set(f.key, []);
      failuresByKey.get(f.key).push(f);
    }

    const nextEntries = filtered.map((ref) => ({
      key: ref.key,
      ref,
      sig: cardSignature(ref, failuresByKey.get(ref.key) || []),
    }));

    reconcileCardNodes(container, nextEntries, {
      buildCard: (ref, sig) => buildReferenceCard(ref, sig),
      onReuse: (node, ref) => {
        node.classList.toggle("source-selected", pdfViewer.selected(ref.key));
      },
    });
  }

  function buildReferenceCard(ref, renderSig = null) {
    const level = normalizeRiskLevel(ref);
    const isRetracted = isRetractedReference(ref);
    const isAcked = isReferenceAcknowledged(ref, state.acknowledgements);
    const isExpanded = state.reviewKey === ref.key || state.expandedKeys.has(ref.key);
    const evidence = reviewTools.evidenceFor(ref, normalizeSourceFailures(state.job.report.source_failures));

    const matches = Array.isArray(ref.corroborating_records) && ref.corroborating_records.length > 1;
    const headLeft = el("div", { className: "ref-head-left" }, [
      el("span", { className: `risk-badge risk-${level}`, textContent: t(`risk.${level}`) }),
      isRetracted
        ? el("span", { className: "retracted-badge", textContent: t("triage.retracted") })
        : null,
      el("span", {
        className: "status-chip",
        textContent: ref.locator_lookup?.records?.length ? t("locator.pending") :
          t(`status.short.${ref.status}`) || ref.status || "",
      }),
      matches ? el("span", { className: "record-agreement", textContent: t("review.matches"),
        title: t("review.matchesWhy") }) : null,
      el("code", { className: "key-chip", textContent: ref.key || "—" }),
    ]);

    if ((ref.source_page || ref.raw_reference) && /\.pdf$/i.test(state.job.filename)) {
      headLeft.append(el("button", {
        type: "button", className: "btn btn-xs btn-secondary pdf-location",
        textContent: ref.source_page ? "PDF · " + t("pdf.page", { n: ref.source_page }) : t("pdf.view"),
        onClick: () => pdfViewer.open(jobPdfs.get(state.jobId), ref),
      }));
    }
    const texLoc = getTexLocation(ref);
    if (texLoc) {
      headLeft.append(el("span", { className: "loc-chip", textContent: texLoc }));
    }
    if (ref.match_score !== null && ref.match_score !== undefined && Number(ref.match_score) > 0) {
      headLeft.append(
        el("span", {
          className: "score-chip",
          textContent: t("triage.matchScore", { score: formatSimilarity(ref.match_score) }),
        })
      );
    }

    // Quick external links: DOI, Source URL, Google Scholar
    const extLinks = el("div", { className: "ext-links" });
    const doiRaw = ref.api_data?.doi || ref.bib_doi || ref.original_fields?.doi || "";
    const cleanDoi = String(doiRaw).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").trim();
    if (cleanDoi) {
      const doiUrl = safeHttpUrl(`https://doi.org/${cleanDoi}`);
      if (doiUrl) {
        extLinks.append(
          el("a", {
            className: "ext-link",
            href: doiUrl,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: t("link.doi"),
          })
        );
      }
    }
    const sourceUrl = safeHttpUrl(ref.api_data?.url || ref.evidence_url || ref.original_fields?.url || "");
    if (sourceUrl) {
      extLinks.append(
        el("a", {
          className: "ext-link",
          href: sourceUrl,
          target: "_blank",
          rel: "noopener noreferrer",
          textContent: t("link.source"),
        })
      );
    }
    extLinks.append(
      el("a", {
        className: "ext-link",
        href: buildScholarUrl(ref),
        target: "_blank",
        rel: "noopener noreferrer",
        textContent: t("link.scholar"),
      })
    );

    const ackCheckbox = el("input", {
      type: "checkbox",
      checked: isAcked,
      disabled: state.savingAcks.has(ref.key),
      onChange: (ev) => toggleAck(ref.key, ev.target.checked),
    });
    const ackLabel = el("label", { className: `ack-label${isAcked ? " is-checked" : ""}` }, [
      ackCheckbox,
      el("span", { textContent: t("triage.reviewed") }),
    ]);

    const headRight = el("div", { className: "ref-head-right" }, [extLinks, state.job.isDemo || state.reviewKey ? null : ackLabel]);

    const titleText = sanitizeDisplayText(
      ref.bib_title || ref.original_fields?.title || ref.api_data?.title || locatorLabel(ref) || t("triage.noTitle"),
      { repairHyphen: true }
    );
    const metaParts = [
      formatFieldValue(ref.bib_authors || ref.original_fields?.author, state.lang),
      ref.locator_lookup ? "" : formatFieldValue(ref.bib_year || ref.original_fields?.year, state.lang),
      ref.locator_lookup ? "" : ref.original_fields?.journal || ref.original_fields?.booktitle || ref.api_data?.venue || "",
    ].filter((part) => part && part !== t("field.empty"));

    const expandBtn = el("button", {
      type: "button",
      className: "btn btn-secondary btn-xs",
      "aria-expanded": String(isExpanded),
      hidden: !!state.reviewKey,
      textContent: isExpanded ? t("action.collapseEvidence") : t("action.expandEvidence"),
      onClick: () => {
        if (state.expandedKeys.has(ref.key)) state.expandedKeys.delete(ref.key);
        else state.expandedKeys.add(ref.key);
        const card = expandBtn.closest("article");
        const open = state.expandedKeys.has(ref.key);
        expandBtn.setAttribute("aria-expanded", String(open));
        expandBtn.textContent = t(open ? "action.collapseEvidence" : "action.expandEvidence");
        if (open) actionRow.after(buildEvidencePanel(ref));
        else card?.querySelector(".evidence-panel")?.remove();
        if (card) card.dataset.renderSig = cardSignature(ref);
      },
    });

    const copyBibBtn = el("button", {
      type: "button",
      className: "btn btn-ghost btn-xs",
      textContent: t("action.copyBib"),
      onClick: async () => {
        try {
          await navigator.clipboard.writeText(formatBibtexEntry(ref));
          toast(t("toast.copied"));
        } catch {
          toast(formatBibtexEntry(ref));
        }
      },
    });

    const actionRow = el("div", { className: "ref-card-actions" }, [expandBtn, copyBibBtn]);

    const contextCount = getCitationContextCount(ref.key);
    const claimBtnChildren = [t("claim.action")];
    if (contextCount > 0) {
      claimBtnChildren.push(
        el("span", { className: "claim-context-badge", textContent: String(contextCount) })
      );
    }
    const claimBtn = el(
      "button",
      {
        type: "button",
        className: "btn btn-secondary btn-xs btn-claim-check",
        title: contextCount > 0
          ? t("claim.contextHint", { count: contextCount })
          : t("claim.noContextHint"),
        onClick: () => runClaimCheck(ref, claimBtn),
      },
      claimBtnChildren
    );
    if (!state.job.isDemo) actionRow.append(claimBtn);

    if (level === "high" || level === "medium" || level === "unknown") {
      const invBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("action.investigate"),
        onClick: () => runInvestigate(ref, invBtn),
      });
      if (!state.job.isDemo) actionRow.append(invBtn);
    }

    let lead = sanitizeDisplayText(ref.hallucination_risk?.reasons?.[0] || ref.issues?.[0]);
    if (ref.locator_lookup && !isRetracted) lead = t("locator." + ref.locator_lookup.state);
    if (evidence.doiMiss && !isRetracted) lead = t("review.doiMiss");
    if (level === "low" && /\b[A-Z]+(?:_[A-Z]+)+\b/.test(lead)) lead = t("review.biblio");
    if (level === "unknown" && !lead) lead = t("review.incomplete");
    const card = el(
      "article",
      {
        className: `ref-card risk-${level}${isAcked ? " is-acknowledged" : ""}`,
        dataset: { key: ref.key, risk: level, renderSig: renderSig || cardSignature(ref) },
      },
      [
        el("div", { className: "ref-card-head" }, [headLeft, headRight]),
        lead && level !== "none"
          ? el("p", { className: "ref-lead", textContent: lead })
          : null,
        el("h3", { className: "ref-title", textContent: titleText }),
        metaParts.length ? el("p", { className: "ref-meta", textContent: metaParts.join(" · ") }) : null,
        level !== "none" || ref.extraction_review_required ? el("div", { className: "ref-advice" }, [
          el("span", { className: "source-basis", textContent: ref.locator_lookup?.records?.length
            ? t("locator.source") : evidence.source
            ? t("review.source", { source: evidence.source }) : t("review.noSource") }),
          el("span", { textContent: t("review." + evidence.action) }),
        ]) : null,
        actionRow,
      ]
    );

    if (pdfViewer.selected(ref.key)) card.classList.add("source-selected");
    if (isExpanded) {
      card.append(buildEvidencePanel(ref));
    }

    const claimState = state.claimChecks.get(ref.key);
    if (claimState) {
      const claimItems = normalizeClaimItems(claimState.raw, ref.key, state.lang);
      card.append(buildClaimCheckBox(claimItems, ref));
    }

    const investigation = state.investigations.get(ref.key);
    if (investigation) {
      card.append(buildInvestigationBox(investigation));
    }

    return card;
  }

  function evidenceCell(row, index, before, changed, after) {
    if (row.field === "retraction" && index === 1) {
      const records = row.sourceValue.split(/;\s+/).map((part) =>
        /^Retraction \(DOI: (10\.\d{4,9}\/[^\s<>]+)\)$/i.exec(part));
      if (records.every(Boolean)) {
        return [el("strong", { textContent: t("retraction.true") }),
          ...records.map(([, doi]) => el("a", {
            className: "notice-doi", href: "https://doi.org/" + doi, target: "_blank",
            rel: "noopener noreferrer", textContent: doi,
          }))];
      }
    }
    return [before, changed ? el("mark", { textContent: changed }) : null, after];
  }

  function comparisonRecords(records, matched = false) {
    if (!Array.isArray(records) || records.length < 2) return null;
    // A shared title is a display shortcut only. Keep every distinct source link.
    const shared = records[0].title && records.every((item) => item.title === records[0].title);
    return el("section", { className: matched ? "tied-records matched-records" : "tied-records" }, [
      el("strong", { textContent: t(matched ? "review.matches" : "review.ties") + " · " + records.length }),
      matched ? el("span", { className: "match-reason", textContent: t("review.matchesWhy") }) : null,
      shared && !matched ? el("div", { className: "tie-title", textContent: records[0].title }) : null,
      el("ol", {}, records.map((record) => {
        const doi = String(record.doi || "").replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "");
        const arxiv = record.arxiv_id;
        const recordUrl = safeHttpUrl(record.url);
        const forum = recordUrl && new URL(recordUrl).hostname === "openreview.net"
          ? new URL(recordUrl).searchParams.get("id") : "";
        const href = forum ? recordUrl : safeHttpUrl(doi ? "https://doi.org/" + doi :
          arxiv ? "https://arxiv.org/abs/" + arxiv : recordUrl);
        const label = forum ? "OpenReview · " + forum : doi || (arxiv ? "arXiv:" + arxiv : href);
        const source = record.metadata_route === "dblp_via_openreview"
          ? t("review.via") : reviewTools.sourceName(record.source);
        return el("li", {}, [
          shared ? null : el("div", { className: "tie-title", textContent: record.title }),
          el("div", { className: "tie-info" }, [
            el("b", { textContent: [source, record.year].filter(Boolean).join(" · ") }),
            el("span", { textContent: record.venue }),
            href ? el("a", { href, target: "_blank", rel: "noopener noreferrer", textContent: label }) : null,
          ]),
        ]);
      })),
    ]);
  }

  function locatorEvidence(ref) {
    const submitted = ref.resolved_fields || ref.original_fields || {};
    const lookup = ref.locator_lookup;
    return el("div", { className: "locator-list" }, [
      lookup.state === "failed" ? el("p", { textContent: t("locator.retained") }) : null,
      ...lookup.records.map((record) => {
        const href = safeHttpUrl(record.url);
        const conflicts = record.conflicts || [];
        const fields = [
          ["pages", "locator.page", record.first_page || record.article_number || record.pages],
          ["author", "field.author", (record.authors || []).join(", ")],
          ["year", "field.year", record.year],
        ];
        return el("section", { className: "locator-record" }, [
          el("strong", { textContent: record.title }),
          el("div", { className: "locator-meta", textContent: [
            record.venue, record.volume, record.pages || record.article_number || record.first_page, record.year,
          ].filter(Boolean).join(" · ") }),
          el("div", { textContent: (record.authors || []).join(", ") }),
          ...fields.filter(([field]) => conflicts.includes(field)).map(([field, label, value]) =>
            el("div", { className: "locator-diff" }, [
              el("b", { textContent: t(label) }),
              el("span", { textContent: t("diff.submitted") + " · " + submitted[field] }),
              el("span", { textContent: "Crossref · " + (value || "—") }),
            ])),
          conflicts.includes("retracted") ? el("b", { className: "locator-diff", textContent: t("locator.retracted") }) : null,
          href ? el("a", { href, rel: "noopener noreferrer", target: "_blank", textContent: record.doi }) : null,
        ]);
      }),
    ]);
  }

  function buildEvidencePanel(ref) {
    const diffRows = buildFieldDiffRows(ref, state.lang);
    if (state.reviewKey) {
      const priority = (row) => {
        if (row.field === "retraction" && isRetractedReference(ref)) return 0;
        if (["mismatch", "invalid_input"].includes(row.state)) return 1;
        if (row.state === "needs_review") return 2;
        return 3;
      };
      diffRows.sort((a, b) => priority(a) - priority(b));
    }
    const table = el("table", { className: "diff-table" }, [
      el("thead", {}, [
        el("tr", {}, [
          el("th", { textContent: t("diff.field") }),
          el("th", { textContent: t("diff.submitted") }),
          el("th", { textContent: t("diff.source") }),
          el("th", { textContent: t("diff.state") }),
        ]),
      ]),
      el(
        "tbody",
        {},
        diffRows.map((row) =>
          el("tr", { className: `state-${row.state}` }, [
            el("td", {
              className: "diff-field-col",
              dataset: { label: t("diff.field") },
              textContent: row.label,
            }),
            ...fieldDifference(row).map(([before, changed, after], i) =>
              el("td", {
                className: "diff-val-col",
                dataset: { label: t(i === 0 ? "diff.submitted" : "diff.source") },
              }, evidenceCell(row, i, before, changed, after))
            ),
            el("td", { className: "diff-state-col", dataset: { label: t("diff.state") } }, [
              el("span", { className: `check-pill state-${row.state}`, textContent: row.stateLabel }),
            ]),
          ])
        )
      ),
    ]);

    const panel = el("div", { className: "evidence-panel" }, [
      ref.locator_lookup && /\band\s+others\s*$/i.test(ref.original_fields?.author || "")
        ? el("p", { className: "lookup-note", textContent: t("preview.partialHint") }) : null,
      (ref.manual_only || ref.extraction_review_required || ref.locator_lookup) && ref.raw_reference
        ? el("details", { className: "extract-original", open: true }, [
          el("summary", { textContent: t("preview.original") }),
          el("p", { textContent: ref.raw_reference }),
        ]) : null,
      comparisonRecords(ref.tied_candidates),
      comparisonRecords(ref.corroborating_records, true),
      ref.locator_lookup?.records?.length ? locatorEvidence(ref) :
        el("div", { className: "diff-table-wrap" }, [table]),
    ]);

    const evidence = reviewTools.evidenceFor(ref, normalizeSourceFailures(state.job.report.source_failures));
    if (evidence.affected.length) {
      panel.append(el("p", { className: "lookup-note", textContent: t("review.affected", {
        names: evidence.affected.join(" · "),
      }) }));
    }
    const links = reviewTools.submittedLinks(ref).map(({ field, url, resource }) => {
      const href = safeHttpUrl(url);
      const host = new URL(href).host;
      const known = ["github_repository", "huggingface_model", "huggingface_dataset", "nvd_cve"]
        .includes(resource?.kind);
      const versions = known ? [
        resource.kind !== "nvd_cve" && !resource.declared_version && !resource.revision && t("review.noVersion"),
        resource.declared_version && t("review.declaredVersion", { value: resource.declared_version }),
        resource.revision && t("review.revision", { value: resource.revision }),
      ].filter(Boolean) : [];
      return el("div", { className: "submitted-record" }, [
        el("a", {
          href, target: "_blank", rel: "noopener noreferrer", title: href,
          textContent: (known ? resource.identifier : host + new URL(href).pathname) + " ↗",
        }),
        el("span", { textContent: [known && host, field, ...versions].filter(Boolean).join(" · ") }),
        known ? el("p", { textContent: t("review." + resource.kind) }) : null,
      ]);
    });
    if (links.length) panel.prepend(el("div", { className: "submitted-links" }, [
      el("strong", { textContent: t("review.submittedLinks") }), ...links,
    ]));
    const rejected = reviewTools.rejectedCandidates(ref);
    if (rejected.length) {
      panel.append(el("details", { className: "raw-trace-drawer", open: evidence.action === "nearTitle" }, [
        el("summary", { textContent: t("review.candidates") }),
        ...rejected.map((item) => el("p", {}, [
          el("span", { textContent: [reviewTools.sourceName(item.source), item.title,
            item.year, (item.authors || []).join(", ")].filter(Boolean).join(" · ") }),
          item.doi ? el("a", { className: "ext-link", href: "https://doi.org/" + item.doi,
            target: "_blank", rel: "noopener noreferrer", textContent: item.doi }) : null,
        ])),
      ]));
    }
    const reasons = ref.hallucination_risk?.reasons || [];
    const includeFirst = normalizeRiskLevel(ref) === "low" && /\b[A-Z]+(?:_[A-Z]+)+\b/.test(reasons[0]);
    const details = [...new Set([...reasons.slice(includeFirst ? 0 : 1), ...(ref.issues || [])])];
    if (details.length) panel.append(el("details", { className: "raw-trace-drawer" }, [
      el("summary", { textContent: t("review.issues") }),
      el("ul", { className: "ref-reasons" }, details.map((msg) => el("li", { textContent: sanitizeDisplayText(msg) }))),
    ]));

    // Deduplicated release/publication date records (never rendered twice)
    const releases = deduplicateReleases(ref);
    if (releases.length) {
      panel.append(el("details", { className: "raw-trace-drawer" }, [
        el("summary", { textContent: t("triage.releases") }),
        el("ul", { className: "trace-list" }, releases.map((r) =>
          el("li", { textContent: [r.tag, r.date].filter(Boolean).join(" · ") }))),
      ]));
    }

    // Secondary collapsible Raw Trace & Evidence ID drawer
    const trace = Array.isArray(ref.source_trace) ? ref.source_trace : [];
    const followUp = ref.follow_up || null;
    if (ref.evidence_id || trace.length || followUp) {
      const body = el("div", { className: "raw-trace-body" });
      if (ref.evidence_id) {
        body.append(
          el("div", {}, [
            el("strong", { textContent: `${t("triage.evidenceId")}: ` }),
            el("code", { textContent: ref.evidence_id }),
          ])
        );
      }
      if (followUp && followUp.outcome) {
        const followDetail = followUp.explanation || followUp.summary || "";
        body.append(
          el("div", {
            textContent: `${t("triage.followUp")}: ${followUp.outcome}${followDetail ? ` — ${sanitizeDisplayText(followDetail)}` : ""}`,
          })
        );
      }
      if (trace.length) {
        body.append(
          el(
            "ul",
            { className: "trace-list" },
            trace.map((item) => {
              const parts = [
                item.source || "",
                item.outcome || "",
                item.cached || item.cache_used ? "cached" : "",
                item.elapsed_ms ? `${item.elapsed_ms}ms` : "",
                item.reason ? sanitizeDisplayText(item.reason) : "",
              ].filter(Boolean);
              return el("li", { textContent: parts.join(" · ") });
            })
          )
        );
      }
      panel.append(
        el("details", { className: "raw-trace-drawer" }, [
          el("summary", { textContent: t("triage.rawTrace") }),
          body,
        ])
      );
    }

    return panel;
  }

  function buildInvestigationBox(data) {
    const modeLabel = data.mode === "llm" ? t("investigate.llm") : t("investigate.deterministic");
    const box = el("div", { className: "investigate-box" }, [
      el("div", { className: "investigate-head" }, [
        el("strong", { textContent: modeLabel }),
      ]),
      el("p", { textContent: sanitizeDisplayText(data.summary || "") }),
    ]);

    if (Array.isArray(data.next_steps) && data.next_steps.length) {
      box.append(
        el("div", { className: "field-micro-label", textContent: t("investigate.nextSteps") }),
        el(
          "ul",
          {},
          data.next_steps.map((step) => el("li", { textContent: sanitizeDisplayText(step) }))
        )
      );
    }
    if (Array.isArray(data.suggested_queries) && data.suggested_queries.length) {
      box.append(
        el("div", { className: "field-micro-label", textContent: t("investigate.queries") }),
        el(
          "ul",
          {},
          data.suggested_queries.map((q) => el("li", {}, [el("code", { textContent: String(q) })]))
        )
      );
    }
    if (Array.isArray(data.evidence_links) && data.evidence_links.length) {
      const linksRow = el("div", { className: "investigate-links" });
      for (const link of data.evidence_links) {
        const url = safeHttpUrl(typeof link === "string" ? link : link?.url);
        if (!url) continue;
        const label = typeof link === "string" ? url : link.label || link.title || url;
        linksRow.append(
          el("a", {
            className: "ext-link",
            href: url,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: `${label} ↗`,
          })
        );
      }
      if (linksRow.childNodes.length) box.append(linksRow);
    }
    return box;
  }

  function getCitationContextCount(key) {
    const jobCounts = state.job?.citation_context_counts;
    if (jobCounts && typeof jobCounts[key] === "number") return jobCounts[key];
    const localCtxs = state.citationContexts?.[key];
    if (Array.isArray(localCtxs)) return localCtxs.length;
    return 0;
  }

  function buildClaimCheckBox(items, ref = null) {
    const box = el("div", { className: "claim-check-box" });
    if (!items.length) {
      box.append(el("p", { className: "meta-muted", textContent: t("claim.noResult") }));
    }

    for (const item of items) {
      const locText = item.file ? (item.line ? `${item.file}:${item.line}` : item.file) : "";
      const headChildren = [
        el("span", {
          className: `claim-verdict-pill is-${item.verdictTone}`,
          textContent: item.verdictLabel,
        }),
        el("span", {
          className: "status-chip",
          textContent: item.mode === "llm" ? t("claim.llm") : t("claim.deterministic"),
        }),
      ];
      if (item.groundingFailed) {
        headChildren.push(
          el("span", { className: "claim-grounding-pill is-ungrounded", textContent: t("claim.ungrounded") })
        );
      } else if (item.grounded) {
        headChildren.push(
          el("span", { className: "claim-grounding-pill is-grounded", textContent: t("claim.grounded") })
        );
      }
      if (locText) headChildren.push(el("span", { className: "loc-chip", textContent: locText }));
      if (item.section) headChildren.push(el("span", { className: "meta-muted", textContent: item.section }));

      const entryNode = el("div", { className: "claim-item" }, [
        el("div", { className: "claim-head" }, headChildren),
        el("div", { className: "claim-compare-grid" }, [
          el("div", { className: "claim-col" }, [
            el("span", { className: "field-micro-label", textContent: t("claim.manuscript") }),
            el("blockquote", { textContent: item.claimQuote || t("field.empty") }),
          ]),
          el("div", { className: "claim-col" }, [
            el("span", {
              className: "field-micro-label",
              textContent: item.abstractSource ? `${t("claim.abstract")} (${item.abstractSource})` : t("claim.abstract"),
            }),
            el("blockquote", { textContent: item.abstractQuote || t("field.empty") }),
          ]),
        ]),
        item.rationale ? el("p", { className: "claim-rationale", textContent: item.rationale }) : null,
      ]);
      box.append(entryNode);
    }

    const refKey = ref?.key || items[0]?.key || "";
    const needsManualContext =
      ref &&
      !state.job?.isDemo &&
      (getCitationContextCount(refKey) === 0 ||
        items.some((it) => !it.claimQuote || it.verdict === "NO_CONTEXT"));
    if (needsManualContext) {
      const textarea = el("textarea", {
        className: "claim-manual-input",
        rows: "2",
        placeholder: t("claim.manualPlaceholder"),
        "aria-label": t("claim.manualLabel"),
      });
      textarea.value = state.manualClaimTexts.get(refKey) || "";
      textarea.addEventListener("input", () => {
        state.manualClaimTexts.set(refKey, textarea.value);
      });
      const submitBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("claim.manualRun"),
        onClick: () => {
          const text = textarea.value.trim();
          if (!text) {
            textarea.focus();
            return;
          }
          state.manualClaimTexts.set(refKey, text);
          runClaimCheck(ref, submitBtn, text);
        },
      });
      box.append(
        el("div", { className: "claim-manual-form" }, [
          el("label", { className: "field-micro-label", textContent: t("claim.manualLabel") }),
          textarea,
          el("div", { className: "claim-manual-actions" }, [submitBtn]),
        ])
      );
    }

    box.append(el("p", { className: "claim-disclaimer", textContent: items[0]?.disclaimer || t("claim.disclaimer") }));
    return box;
  }

  async function runClaimCheck(ref, button, manualSentence = "") {
    if (!state.jobId) return;
    const origLabel = button.textContent;
    button.disabled = true;
    button.textContent = t("claim.checking");
    const generation = state.jobGeneration;
    try {
      const settings = currentSettingsPayload();
      const body = {
        keys: [ref.key],
        lang: state.lang,
      };
      const pasted = String(manualSentence || state.manualClaimTexts.get(ref.key) || "").trim();
      if (pasted && (manualSentence || getCitationContextCount(ref.key) === 0)) {
        body.contexts = {
          [ref.key]: [
            {
              file: "manual",
              line: 0,
              section: "",
              sentence: pasted,
              context: pasted,
            },
          ],
        };
      }
      if (settings.provider?.enabled) body.provider = settings.provider;
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/claims`, {
        method: "POST",
        body,
      });
      if (generation !== state.jobGeneration) return;
      const items = normalizeClaimItems(resp, ref.key, state.lang);
      state.claimChecks.set(ref.key, { raw: resp, items });
      renderReferencesList(state.job?.report?.references || []);
    } catch (err) {
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: /api|key|provider/i.test(err.message) });
    } finally {
      button.disabled = false;
      button.textContent = origLabel || t("claim.action");
    }
  }

  async function fetchJobComparison(parentId, childId) {
    const convKey = `${parentId}->${childId}`;
    if (state.compareCache.has(convKey)) return;
    state.compareCache.set(convKey, {}); // prevent duplicate in-flight polls
    try {
      const data = await apiJson(
        `/api/jobs/${encodeURIComponent(parentId)}/compare/${encodeURIComponent(childId)}`
      );
      if (state.jobId !== childId || state.job?.status !== "completed") return;
      state.compareCache.set(convKey, data);
      if (state.jobId === childId) renderTriageStep();
    } catch {
      state.compareCache.set(convKey, {});
    }
  }

  function renderDiffLinesInto(codeEl, diffText, emptyMessage) {
    codeEl.replaceChildren();
    const lines = String(diffText || "").split("\n");
    if (!diffText || !lines.filter(Boolean).length) {
      codeEl.append(el("span", { className: "meta-muted", textContent: emptyMessage }));
      return;
    }
    for (const line of lines) {
      let cls = "diff-line";
      if (line.startsWith("+") && !line.startsWith("+++")) cls += " is-add";
      else if (line.startsWith("-") && !line.startsWith("---")) cls += " is-del";
      else if (line.startsWith("@@")) cls += " is-hunk";
      codeEl.append(el("span", { className: cls, textContent: line }));
    }
  }

  async function runEnrich() {
    if (!state.jobId) return;
    clearError();
    const btn = $("run-enrich-btn");
    btn.disabled = true;
    btn.textContent = t("enrich.generating");
    const generation = state.jobGeneration;
    try {
      const venueStyle = $("enrich-venue-style").value || "preserve";
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/enrich`, {
        method: "POST",
        body: { venue_style: venueStyle, lang: state.lang },
      });
      if (generation !== state.jobGeneration) return;
      const changes = Array.isArray(resp.changes) ? resp.changes : [];
      const patch = resp.bib_patch || {};
      state.lastEnrichedBib = patch.patched_bib || "";
      state.lastEnrichedDiff = patch.unified_diff || "";
      $("enrich-summary-text").textContent = changes.length
        ? t("enrich.summaryCount", { count: changes.length })
        : t("enrich.noChanges");
      renderDiffLinesInto($("enrich-diff-code"), state.lastEnrichedDiff, t("enrich.noChanges"));
      $("enrich-diff-box").hidden = false;
    } catch (err) {
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: false });
    } finally {
      btn.disabled = false;
      btn.textContent = t("enrich.generate");
    }
  }

  async function runInvestigate(ref, button) {
    button.disabled = true;
    button.textContent = t("action.investigating");
    const generation = state.jobGeneration;
    try {
      const settings = currentSettingsPayload();
      const resp = await apiJson("/api/assist/investigate", {
        method: "POST",
        body: {
          job_id: state.jobId,
          key: ref.key,
          entry: ref.original_fields || {},
          result: ref,
          lang: state.lang,
          provider: settings.provider?.enabled ? settings.provider : undefined,
        },
      });
      if (generation !== state.jobGeneration) return;
      state.investigations.set(ref.key, resp);
      renderReferencesList(state.job?.report?.references || []);
    } catch (err) {
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: true });
    } finally {
      button.disabled = false;
      button.textContent = t("action.investigate");
    }
  }

  async function toggleAck(key, acknowledged, advance = false) {
    if (!state.jobId || state.job?.isDemo || state.savingAcks.has(key)) return;
    const jobId = state.jobId;
    const generation = state.jobGeneration;
    const active = () => state.jobId === jobId && state.jobGeneration === generation;
    const refs = state.job.report.references;
    const queue = advance ? reviewItems(refs) : [];
    const index = queue.findIndex((item) => item.key === key);
    state.savingAcks.add(key);
    clearError();
    renderTriageStep();
    try {
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/ack`, {
        method: "POST",
        body: { key, acknowledged },
      });
      if (!active()) return;
      // The server returns a full map, but concurrent saves may finish out of order.
      // Apply only this key and never overwrite a more recent save for another row.
      const saved = resp.acknowledgements;
      const item = saved && Object.hasOwn(saved, key) ? saved[key] : { acknowledged };
      state.acknowledgements = { ...state.acknowledgements, [key]: item };
      state.savingAcks.delete(key);
      if (advance && state.reviewKey === key) {
        const groups = pendingGroups(refs);
        const pending = groups[state.reviewScope];
        setReviewKey((pending[index] || pending[0])?.key);
        if (!pending.length) {
          toast(groups.all.length ? t("review.groupDone", { n: groups.all.length }) : t("review.done"));
        }
      } else {
        renderTriageStep();
      }
    } catch (err) {
      if (!active()) return;
      state.savingAcks.delete(key);
      renderTriageStep();
      showError(err.message, { showSettings: false });
    }
  }

  /* ---------- Revision & Patch Drawer ---------- */

  function getReviewPlanItems(plan) {
    if (!plan || typeof plan !== "object") return [];
    const primary = Array.isArray(plan.items) ? plan.items : [];
    const partial = Array.isArray(plan.partial_appendix) ? plan.partial_appendix : [];
    return [...primary, ...partial];
  }

  function renderRevisionControls() {
    const container = $("revision-controls");
    container.replaceChildren();
    const items = getReviewPlanItems(state.job?.review_plan);
    const actionable = items.filter(
      (item) =>
        (Array.isArray(item.recommendations) && item.recommendations.length > 0) ||
        (Array.isArray(item.options) && item.options.length > 0) ||
        (item.suggested_fields && Object.keys(item.suggested_fields).length > 0)
    );

    if (!actionable.length) {
      container.append(el("p", { className: "meta-muted", textContent: t("revision.empty") }));
      return;
    }

    for (const item of actionable) {
      const card = el("div", { className: "revision-item", dataset: { key: item.key } }, [
        el("div", { className: "revision-item-head" }, [
          el("code", { className: "key-chip", textContent: item.key }),
          el("span", {
            className: "meta-muted",
            textContent: sanitizeDisplayText(item.summary || item.category_label || item.category || ""),
          }),
        ]),
      ]);

      // Field recommendations checkboxes
      if (Array.isArray(item.recommendations) && item.recommendations.length) {
        item.recommendations.forEach((rec, recIdx) => {
          const cb = el("input", {
            type: "checkbox",
            className: "rev-rec-checkbox",
            dataset: { key: item.key, recIndex: recIdx, field: rec.field || "", to: rec.to ?? "" },
          });
          const labelText = `${fieldLabel(rec.field, state.lang)}: ${formatFieldValue(rec.from, state.lang)} → ${formatFieldValue(rec.to, state.lang)}`;
          card.append(
            el("label", { className: "revision-check-row" }, [cb, el("span", { textContent: labelText })])
          );
        });
      } else if (item.suggested_fields && typeof item.suggested_fields === "object") {
        for (const [field, toVal] of Object.entries(item.suggested_fields)) {
          if (toVal === null || toVal === undefined || toVal === "") continue;
          const cb = el("input", {
            type: "checkbox",
            className: "rev-field-checkbox",
            dataset: { key: item.key, field, to: String(toVal) },
          });
          card.append(
            el("label", { className: "revision-check-row" }, [
              cb,
              el("span", { textContent: `${fieldLabel(field, state.lang)} → ${formatFieldValue(toVal, state.lang)}` }),
            ])
          );
        }
      }

      // Vertically stacked .revision-choice edition select (never squashed!)
      if (Array.isArray(item.options) && item.options.length) {
        const selectId = `rev-opt-${item.key.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
        const select = el("select", {
          id: selectId,
          className: "rev-option-select",
          dataset: { key: item.key },
        });
        select.append(el("option", { value: "", textContent: t("revision.keepOriginal") }));
        for (const opt of item.options) {
          const blocked = Array.isArray(opt.blocked_reasons) && opt.blocked_reasons.length > 0;
          const optLabel = [
            opt.label || opt.source || opt.option_id || "Edition",
            opt.fields?.year || "",
            opt.fields?.venue || "",
            blocked ? `(${opt.blocked_reasons[0]})` : "",
          ]
            .filter(Boolean)
            .join(" · ");
          select.append(
            el("option", {
              value: opt.option_id || "",
              textContent: optLabel,
              disabled: blocked || Boolean(opt.revision_blocked_reason),
            })
          );
        }
        card.append(
          el("div", { className: "revision-choice" }, [
            el("label", {
              className: "revision-choice-label",
              for: selectId,
              textContent: t("revision.selectEdition"),
            }),
            select,
          ])
        );
      }

      container.append(card);
    }
  }

  function collectRevisionSelections() {
    const selections = [];
    for (const cb of document.querySelectorAll(".rev-rec-checkbox:checked")) {
      selections.push({
        key: cb.dataset.key,
        recommendation: Number(cb.dataset.recIndex),
      });
    }
    for (const cb of document.querySelectorAll(".rev-field-checkbox:checked")) {
      selections.push({
        key: cb.dataset.key,
        field: cb.dataset.field,
        to: cb.dataset.to,
      });
    }
    for (const sel of document.querySelectorAll(".rev-option-select")) {
      if (sel.value) {
        selections.push({
          key: sel.dataset.key,
          option_id: sel.value,
        });
      }
    }
    return selections;
  }

  function renderUnifiedDiff(diffText, skipped = []) {
    renderDiffLinesInto($("patch-diff-code"), diffText, t("revision.noDiff"));

    const skipBox = $("patch-skipped");
    if (Array.isArray(skipped) && skipped.length) {
      skipBox.textContent = skipped
        .map((s) => (typeof s === "string" ? s : `${s.key || ""}: ${s.reason || ""}`))
        .join(" · ");
      skipBox.hidden = false;
    } else {
      skipBox.hidden = true;
    }
    $("patch-diff-box").hidden = false;
  }

  async function runRevise({ mode = "preview", rerun = false } = {}) {
    if (!state.jobId) return;
    const selections = collectRevisionSelections();
    if (!selections.length) {
      showError(t("revision.noSelections"), { showSettings: false });
      return;
    }
    clearError();
    const generation = state.jobGeneration;
    try {
      const reviseBody = { mode, selections, rerun };
      if (state.job?.base_fingerprint) {
        reviseBody.base_fingerprint = state.job.base_fingerprint;
      }
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/revise`, {
        method: "POST",
        body: reviseBody,
      });
      if (generation !== state.jobGeneration) return;
      const patch = resp.bib_patch || {};
      state.lastPatchBib = patch.patched_bib || "";
      state.lastPatchDiff = patch.unified_diff || "";
      renderUnifiedDiff(state.lastPatchDiff, patch.skipped || []);

      if (mode === "apply" && !rerun && state.lastPatchBib) {
        downloadTextBlob(state.lastPatchBib, "references.revised.bib", "text/plain;charset=utf-8");
        toast(t("toast.exported"));
      }
      if (resp.child_job_id) {
        if (jobPdfs.has(state.jobId)) jobPdfs.set(resp.child_job_id, jobPdfs.get(state.jobId));
        state.busy = true;
        displayJob({
          id: resp.child_job_id,
          status: "queued",
          filename: state.job.filename,
          progress: { checked: 0, total: state.job.progress?.total ?? 0 },
        });
        pollJob(state.jobId);
      }
    } catch (err) {
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: false });
    }
  }

  /* ---------- Exports & Re-run ---------- */

  function downloadTextBlob(content, filename, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function downloadExport(fmt) {
    if (state.job?.status !== "completed" || state.job.isDemo) return;
    if (!state.jobId) {
      showError(t("err.noJob"), { showSettings: false });
      return;
    }
    clearError();
    $("export-menu").open = false;
    try {
      const url = `/api/jobs/${encodeURIComponent(state.jobId)}/export/${encodeURIComponent(fmt)}?lang=${encodeURIComponent(state.lang)}`;
      const response = await fetch(url, {
        method: "GET",
        headers: buildRequestHeaders(state.token),
        cache: "no-store",
      });
      if (!response.ok) {
        const text = await response.text();
        let msg = `Export failed (${response.status})`;
        try {
          msg = JSON.parse(text).error || msg;
        } catch {
          /* ignore */
        }
        throw new Error(msg);
      }
      const blob = await response.blob();
      const disp = response.headers.get("Content-Disposition") || "";
      const fallbackNames = {
        html: "citesieve-report.html",
        md: "citesieve-report.md",
        bib: "references.revised.bib",
        patch: "references.patch",
        csv: "citesieve-review-plan.csv",
        json: "citesieve-report.json",
      };
      const filename = parseContentDispositionFilename(disp, fallbackNames[fmt] || `citesieve.${fmt}`);
      const dlUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = dlUrl;
      a.download = filename;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(dlUrl), 1000);
      toast(t("toast.exported"));
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  async function cancelActiveJob() {
    if (!state.jobId) return;
    try {
      await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/cancel`, {
        method: "POST",
        body: {},
      });
      toast(t("toast.cancelled"));
      pollJob(state.jobId);
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  async function continueUnverified(keys = null) {
    if (!state.jobId || state.job.isDemo || state.busy) return;
    const jobId = state.jobId;
    state.busy = true;
    $("rerun-menu").open = false;
    try {
      const response = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/continue`, {
        method: "POST",
        body: keys ? { keys } : {},
      });
      if (state.jobId !== jobId) return;
      if (response.status === "running") {
        state.compareCache.clear();
        state.job.status = "running";
        state.job.progress = { ...state.job.progress, phase: "follow_up" };
        renderTriageStep();
        toast(t("toast.followupStarted"));
      }
      pollJob(jobId);
    } catch (err) {
      if (state.jobId !== jobId) return;
      state.busy = false;
      showError(err.message, { showSettings: true });
    }
  }

  /* ---------- Source Health & Settings Modal ---------- */

  function updateHealthPill() {
    const dot = $("health-dot");
    const label = $("health-pill-text");
    if (!state.lastHealth) {
      dot.className = "health-dot";
      label.textContent = t("health.ready");
      return;
    }
    const items = normalizeHealthItems(state.lastHealth, state.lang).filter((i) => !i.isConfig);
    if (!items.length) {
      dot.className = "health-dot";
      label.textContent = t("health.ready");
      return;
    }
    const ok = items.filter((i) => i.ok).length;
    if (ok === items.length) {
      dot.className = "health-dot";
      label.textContent = t("health.ok", { ok, total: items.length });
    } else if (ok > 0) {
      dot.className = "health-dot is-warn";
      label.textContent = t("health.warn", { ok, total: items.length });
    } else {
      dot.className = "health-dot is-error";
      label.textContent = t("health.error");
    }
  }

  function renderSourceHealthGrid(healthData) {
    const grid = $("source-health-grid");
    grid.replaceChildren();
    const items = normalizeHealthItems(healthData, state.lang);
    if (!items.length) {
      grid.append(el("span", { className: "meta-muted", textContent: t("settings.healthIdle") }));
      return;
    }
    for (const item of items) {
      const cls = item.ok ? "is-ok" : item.isConfig ? "is-warn" : "is-fail";
      grid.append(
        el("div", { className: "health-item" }, [
          el("span", { textContent: item.name }),
          el("span", {
            className: `health-status-tag ${cls}`,
            textContent: item.detail || (item.ok ? "OK" : "Unavailable"),
          }),
        ])
      );
    }
  }

  async function runHealthCheck() {
    const btn = $("check-health-btn");
    btn.disabled = true;
    $("health-dot").className = "health-dot is-checking";
    $("health-pill-text").textContent = t("health.checking");
    try {
      const settings = currentSettingsPayload();
      const body = { timeout: 5.0, settings };
      if (settings.grobid_url) body.grobid_url = settings.grobid_url;
      const data = await apiJson("/api/sources/health", {
        method: "POST",
        body,
      });
      state.lastHealth = data;
      renderSourceHealthGrid(data);
      updateHealthPill();
    } catch (err) {
      $("health-dot").className = "health-dot is-error";
      $("health-pill-text").textContent = t("health.error");
      showError(err.message, { showSettings: false });
    } finally {
      btn.disabled = false;
    }
  }

  const settingInputIds = [
    "setting-openalex-key",
    "setting-email",
    "setting-s2-key",
    "setting-github-token",
    "setting-grobid-url",
    "setting-cache-enabled",
    "setting-assist-enabled",
    "setting-api-base",
    "setting-api-model",
    "setting-api-key",
  ];

  function snapshotSettings() {
    return Object.fromEntries(
      settingInputIds.map((id) => {
        const node = $(id);
        return [id, node.type === "checkbox" ? node.checked : node.value];
      })
    );
  }

  function restoreSettings(snap) {
    for (const [id, val] of Object.entries(snap || {})) {
      const node = $(id);
      if (!node) continue;
      if (typeof val === "boolean") node.checked = val;
      else node.value = val;
    }
  }

  function openSettingsModal(triggerHealth = false) {
    state.settingsBefore = snapshotSettings();
    const dlg = $("settings-dialog");
    dlg.returnValue = "";
    dlg.showModal();
    if (triggerHealth) runHealthCheck();
  }

  /* ---------- Recent Jobs Rendering ---------- */

  function renderRecentJobs() {
    const strip = $("recent-jobs-strip");
    const stripList = $("recent-jobs-list");
    const drawerList = $("run-recent-jobs");
    stripList.replaceChildren();
    drawerList.replaceChildren();

    if (!state.recentJobs.length) {
      strip.hidden = true;
      drawerList.append(el("span", { className: "meta-muted", textContent: t("details.none") }));
      return;
    }
    strip.hidden = false;

    for (const job of state.recentJobs.slice(0, 3)) {
      const label = `${job.filename || job.id} · ${t(`job.${job.status}`) || job.status}`;
      const makeBtn = () =>
        el("button", {
          type: "button",
          className: "recent-job-chip",
          textContent: label,
          onClick: () => openRecentJob(job.id),
        });
      stripList.append(makeBtn());
      drawerList.append(makeBtn());
    }
  }

  async function refreshBootstrapRecentJobs() {
    try {
      const data = await apiJson("/api/bootstrap");
      if (data.token) state.token = data.token;
      if (Array.isArray(data.recent_jobs)) {
        state.recentJobs = data.recent_jobs;
        renderRecentJobs();
      }
    } catch {
      /* ignore background refresh failure */
    }
  }

  /* ---------- Local history and batch queue ---------- */

  let history = [];
  let batchFiles = [];
  const jobPdfs = new Map();
  const pdfViewer = window.CiteSievePDF.createViewer({ $, t });
  const deletedJobs = new Set();
  const tasks = $("tasks-dialog");
  const activeJob = (status) => status === "queued" || status === "running";

  function taskError(err) {
    $("tasks-error").hidden = !err;
    $("tasks-error").textContent = err?.message || "";
  }

  function taskRow(row, index = null) {
    const id = row.jobId || row.id;
    const active = activeJob(row.status);
    const deleted = deletedJobs.has(id);
    const { checked = 0, total = 0 } = row.progress || {};
    const label = deleted ? t("tasks.deleted")
      : t(["pending", "previewing", "skipped"].includes(row.status) ? "tasks." + row.status : "job." + row.status, { checked, total });
    const detail = el("div", { className: "task-detail" }, [
      el("strong", { textContent: row.filename }),
      el("div", { className: "task-meta", textContent: [
        row.created_at && new Date(row.created_at).toLocaleString(state.lang === "zh" ? "zh-CN" : "en"),
        label, !deleted && total && row.status !== "running" ? checked + "/" + total : "",
      ].filter(Boolean).join(" · ") }),
    ]);
    const counts = row.riskCounts || row.risk_counts;
    if (counts && row.status === "completed" && !deleted) {
      const strip = el("div", { className: "task-risks" });
      for (const level of ["high", "medium", "low", "unknown", "none"]) {
        if (counts[level]) strip.append(el("span", {
          className: "risk-badge risk-" + level,
          textContent: t("risk." + level) + " " + counts[level],
        }));
      }
      detail.append(strip);
    }
    const note = row.reason === "no_entries" ? t("tasks.noEntries") : row.error;
    if (note) detail.append(el("div", { className: "task-error", textContent: note }));
    if (row.diagnostics?.length) {
      detail.append(el("details", { className: "task-meta" }, [
        el("summary", { textContent: t("details.diagnostics") + " (" + row.diagnostics.length + ")" }),
        ...row.diagnostics.map((item) => el("p", { textContent: item.message || item.code })),
      ]));
    }
    const actions = el("div", { className: "task-actions" });
    if (id && !deleted) {
      actions.append(el("button", {
        type: "button", className: "btn btn-sm btn-secondary task-open", textContent: t("tasks.open"),
        onClick: () => { tasks.close(); openRecentJob(id); },
      }));
      if (index === null && !active) {
        actions.append(el("button", {
          type: "button", className: "btn btn-sm btn-ghost task-delete", textContent: t("tasks.delete"),
          onClick: async () => {
            if (!window.confirm(t("tasks.confirm", { file: row.filename }))) return;
            try {
              await apiJson(`/api/jobs/${encodeURIComponent(id)}/delete`, { method: "POST", body: {} });
              deletedJobs.add(id);
              jobPdfs.delete(id);
              if (state.jobId === id) {
                pdfViewer.close();
                state.jobId = state.job = null;
                $("references-list").replaceChildren();
                goToStep(1);
              }
              await Promise.all([loadHistory(), refreshBootstrapRecentJobs()]);
            } catch (err) { taskError(err); }
          },
        }));
      }
    } else if (row.status === "skipped" && batchFiles[index]) {
      actions.append(el("button", {
        type: "button", className: "btn btn-sm btn-secondary", textContent: t("tasks.review"),
        onClick: () => {
          tasks.close();
          goToStep(1);
          setInputMode("file");
          selectFile(batchFiles[index]);
          runPreview();
        },
      }));
    }
    return el("div", { className: "task-row" }, [detail, actions]);
  }

  function renderHistory() {
    const query = $("history-search").value.toLowerCase().trim();
    const status = $("history-filter").value;
    const rows = history.filter((row) => row.filename.toLowerCase().includes(query)
      && (status === "all" || (status === "active" ? activeJob(row.status) : status === row.status)));
    $("history-rows").replaceChildren(...rows.map((row) => taskRow(row)));
    if (!rows.length) $("history-rows").textContent = t("tasks.empty");
  }

  async function loadHistory() {
    taskError(null);
    $("history-rows").textContent = t("tasks.wait");
    try {
      const data = await apiJson("/api/jobs");
      history = data.jobs;
      renderHistory();
    } catch (err) {
      $("history-rows").replaceChildren();
      taskError(err);
    }
  }

  function renderBatch({ rows, running, stopping }) {
    const finished = rows.filter((r) => ["failed", "skipped", "cancelled", "completed"].includes(r.status)).length;
    $("batch-count").textContent = rows.length
      ? t("tasks.done", { n: finished, total: rows.length }) : t("tasks.selected", { n: batchFiles.length });
    const done = !running && rows.length > 0;
    if (done) {
      const ok = rows.filter((r) => r.status === "completed").length;
      const review = rows.filter((r) => r.status === "skipped").length;
      $("batch-count").textContent = t("tasks.summary", { ok, review, failed: rows.length - ok - review });
    }
    $("batch-start").textContent = t(done ? "tasks.again" : "tasks.start");
    $("batch-badge").textContent = running ? finished + "/" + rows.length : "";
    $("batch-choose").disabled = running;
    $("batch-start").hidden = running;
    $("batch-start").disabled = !batchFiles.length;
    $("batch-stop").hidden = !running;
    $("batch-stop").disabled = stopping;
    const visible = rows.length ? rows : batchFiles.map((file) => ({ filename: file.name, status: "pending" }));
    $("batch-rows").replaceChildren(...visible.map((row, i) => {
      if (row.jobId && !deletedJobs.has(row.jobId) && /\.pdf$/i.test(row.filename)) {
        jobPdfs.set(row.jobId, batchFiles[i]);
      }
      return taskRow(row, i);
    }));
  }

  const batch = window.CiteSieveBatch.createBatchRunner({
    apiJson, readFilePayload, settings: currentSettingsPayload, onChange: renderBatch,
  });
  let batchSelected = false;
  function showTasks(mode) {
    taskError(null);
    $("tasks-title").textContent = t("tasks." + mode);
    $("batch-view").hidden = mode !== "batch";
    $("history-view").hidden = mode !== "history";
    if (mode === "history") loadHistory();
    else renderBatch(batchSelected ? { rows: [], running: false } : batch.getState());
    tasks.showModal();
  }
  $("batch-open").onclick = () => showTasks("batch");
  $("history-open").onclick = () => showTasks("history");
  $("tasks-close").onclick = () => tasks.close();
  $("history-search").oninput = renderHistory;
  $("history-filter").onchange = renderHistory;
  $("history-refresh").onclick = loadHistory;
  $("batch-choose").onclick = () => $("batch-files").click();
  $("batch-files").onchange = () => {
    if (batch.getState().running || !$("batch-files").files.length) return;
    batchFiles = Array.from($("batch-files").files);
    $("batch-files").value = "";
    batchSelected = true;
    renderBatch({ rows: [], running: false });
  };
  $("batch-start").onclick = async () => {
    batchSelected = false;
    taskError(null);
    try { await batch.start(batchFiles); }
    catch (err) { taskError(err); }
    await refreshBootstrapRecentJobs();
  };
  $("batch-stop").onclick = () => batch.stop();

  /* ---------- Wire DOM Events ---------- */

  $("brand-home").addEventListener("click", (ev) => {
    ev.preventDefault();
    goToStep(1);
  });

  $("stepper-1").addEventListener("click", () => goToStep(1));
  $("stepper-2").addEventListener("click", () => goToStep(2));
  $("stepper-3").addEventListener("click", () => goToStep(3));

  $("health-pill").addEventListener("click", () => openSettingsModal(true));
  $("settings-open").addEventListener("click", () => openSettingsModal(false));
  $("guide-open").addEventListener("click", () => $("guide-dialog").showModal());

  $("lang-toggle").addEventListener("click", () => {
    state.lang = state.lang === "zh" ? "en" : "zh";
    saveLang(state.lang);
    applyLanguage();
  });

  $("settings-dialog").addEventListener("close", () => {
    const dlg = $("settings-dialog");
    if (dlg.returnValue !== "save") {
      restoreSettings(state.settingsBefore);
      state.settingsBefore = null;
      return;
    }
    state.settingsBefore = null;
    saveRememberedSettings();
    toast(t("toast.settingsSaved"));
  });

  $("check-health-btn").addEventListener("click", runHealthCheck);

  // Input tabs & dropzone
  $("arxiv-quick-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    runArxivPreview();
  });
  $("tab-file").addEventListener("click", () => setInputMode("file"));
  $("tab-paste").addEventListener("click", () => setInputMode("paste"));

  const dropzone = $("dropzone");
  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      $("file-input").click();
    }
  });
  dropzone.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    dropzone.classList.add("is-dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("is-dragover"));
  dropzone.addEventListener("drop", (ev) => {
    ev.preventDefault();
    dropzone.classList.remove("is-dragover");
    const files = ev.dataTransfer?.files;
    if (files?.length > 1) {
      if (!batch.getState().running) {
        batchFiles = Array.from(files);
        batchSelected = true;
      }
      showTasks("batch");
    } else if (files?.length) selectFile(files[0]);
  });

  $("file-input").addEventListener("change", (ev) => {
    const file = ev.target.files?.[0];
    if (file) selectFile(file);
  });

  $("clear-file-btn").addEventListener("click", () => {
    state.file = null;
    state.filePayload = null;
    $("file-input").value = "";
    $("file-selected").hidden = true;
    $("main-tex-picker").hidden = true;
  });

  $("repreview-main-tex").addEventListener("click", () => {
    const mainTex = $("main-tex-select").value;
    if (mainTex) runPreview(mainTex);
  });

  $("step2-tex-select").addEventListener("change", (ev) => {
    const mainTex = ev.target.value;
    if (mainTex) runPreview(mainTex);
  });

  $("preview-btn").addEventListener("click", () => runPreview());

  for (const button of document.querySelectorAll("[data-demo-key]")) {
    button.onclick = () => openRecentJob(null, true, button.dataset.demoKey);
  }
  $("demo-open").addEventListener("click", () => openRecentJob(null, true));
  $("demo-back").addEventListener("click", () => goToStep(1));
  $("show-failures").addEventListener("click", () => {
    $("run-details-drawer").open = true;
    $("run-failures-list").scrollIntoView({ block: "start" });
  });
  $("retry-affected").addEventListener("click", () => continueUnverified(affectedKeys(state.job.report, { retryable: true })));
  $("try-sample-btn").addEventListener("click", async () => {
    setInputMode("paste");
    $("paste-format").value = "bib";
    $("paste-input").value = SAMPLE_BIBTEX;
    toast(t("toast.sampleLoaded"));
    await runPreview();
  });

  // Step 2 actions
  $("back-to-step1").addEventListener("click", () => goToStep(1));
  $("add-row-top").addEventListener("click", addPreviewRow);
  $("add-row-bottom").addEventListener("click", addPreviewRow);
  for (const key of ["all", "flagged", "partial", "locators"]) {
    $("preview-" + key).addEventListener("click", () =>
      showPreviewPage(0, state.previewGroup === key ? "all" : key));
  }
  $("confirm-extraction-top").addEventListener("change", (ev) =>
    syncExtractionConfirmation(ev.target.checked)
  );
  $("confirm-extraction-bottom").addEventListener("change", (ev) =>
    syncExtractionConfirmation(ev.target.checked)
  );
  $("start-audit-top").addEventListener("click", startAudit);
  $("start-audit-bottom").addEventListener("click", startAudit);

  // Review one flagged reference at a time, independently of list filters.
  $("review-start").addEventListener("click", () => {
    setReviewKey(reviewItems(state.job.report.references)[0]?.key);
  });
  $("review-exit").addEventListener("click", () => setReviewKey(null));
  $("review-confirm").addEventListener("click", () => {
    if (state.reviewKey) toggleAck(state.reviewKey, true, true);
  });
  for (const [id, delta] of [["review-prev", -1], ["review-next", 1]]) {
    $(id).addEventListener("click", () => {
      const queue = reviewItems(state.job.report.references);
      const target = queue[queue.findIndex((ref) => ref.key === state.reviewKey) + delta];
      if (target) setReviewKey(target.key);
    });
  }

  // Step 3 Triage, Filters & Actions
  for (const card of document.querySelectorAll(".triage-card")) {
    card.addEventListener("click", () => {
      const risk = card.dataset.risk;
      state.riskFilter = state.riskFilter === risk ? "all" : risk;
      renderTriageStep();
    });
  }

  $("clear-risk-filter").addEventListener("click", () => {
    state.riskFilter = "all";
    renderTriageStep();
  });

  $("result-search").addEventListener("input", (ev) => {
    state.searchQuery = ev.target.value;
    renderReferencesList(state.job?.report?.references || []);
  });

  $("status-filter").addEventListener("change", (ev) => {
    state.statusFilter = ev.target.value;
    renderReferencesList(state.job?.report?.references || []);
  });

  $("unreviewed-only").addEventListener("change", () => {
    renderReferencesList(state.job?.report?.references || []);
  });

  $("collapse-preprint-drift").addEventListener("change", (ev) => {
    state.collapsePreprintDrift = ev.target.checked;
    renderReferencesList(state.job?.report?.references || []);
  });

  $("reset-filters-btn").addEventListener("click", () => {
    state.riskFilter = "all";
    state.statusFilter = "ALL";
    state.searchQuery = "";
    state.collapsePreprintDrift = false;
    $("result-search").value = "";
    $("status-filter").value = "ALL";
    $("collapse-preprint-drift").checked = false;
    $("unreviewed-only").checked = false;
    renderTriageStep();
  });

  $("cancel-job-btn").addEventListener("click", cancelActiveJob);
  $("rerun-continue-btn").addEventListener("click", () => continueUnverified());
  $("rerun-revise-btn").addEventListener("click", () => {
    $("rerun-menu").open = false;
    state.revisionOpen = true;
    $("revision-drawer").hidden = false;
    renderRevisionControls();
    $("revision-drawer").scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  $("rerun-edit-btn").addEventListener("click", () => {
    $("rerun-menu").open = false;
    goToStep(2);
  });

  $("toggle-enrich-btn").addEventListener("click", () => {
    state.enrichOpen = !state.enrichOpen;
    $("enrich-drawer").hidden = !state.enrichOpen;
    if (state.enrichOpen) {
      state.revisionOpen = false;
      $("revision-drawer").hidden = true;
    }
  });

  $("close-enrich-btn").addEventListener("click", () => {
    state.enrichOpen = false;
    $("enrich-drawer").hidden = true;
  });

  $("run-enrich-btn").addEventListener("click", runEnrich);

  $("copy-enriched-diff-btn").addEventListener("click", async () => {
    if (!state.lastEnrichedDiff) return;
    try {
      await navigator.clipboard.writeText(state.lastEnrichedDiff);
      toast(t("toast.copied"));
    } catch {
      /* ignore */
    }
  });

  $("download-enriched-patch-btn").addEventListener("click", () => {
    if (!state.lastEnrichedDiff) return;
    downloadTextBlob(state.lastEnrichedDiff, "references.enriched.patch", "text/plain;charset=utf-8");
    toast(t("toast.exported"));
  });

  $("download-enriched-bib-btn").addEventListener("click", () => {
    if (!state.lastEnrichedBib) return;
    downloadTextBlob(state.lastEnrichedBib, "references.enriched.bib", "text/plain;charset=utf-8");
    toast(t("toast.exported"));
  });

  $("toggle-revision-btn").addEventListener("click", () => {
    state.revisionOpen = !state.revisionOpen;
    $("revision-drawer").hidden = !state.revisionOpen;
    if (state.revisionOpen) {
      state.enrichOpen = false;
      $("enrich-drawer").hidden = true;
      renderRevisionControls();
    }
  });

  $("close-revision-btn").addEventListener("click", () => {
    state.revisionOpen = false;
    $("revision-drawer").hidden = true;
  });

  $("preview-patch-btn").addEventListener("click", () => runRevise({ mode: "preview", rerun: false }));
  $("apply-patch-btn").addEventListener("click", () => runRevise({ mode: "apply", rerun: false }));
  $("apply-rerun-btn").addEventListener("click", () => runRevise({ mode: "apply", rerun: true }));

  $("copy-diff-btn").addEventListener("click", async () => {
    if (!state.lastPatchDiff) return;
    try {
      await navigator.clipboard.writeText(state.lastPatchDiff);
      toast(t("toast.copied"));
    } catch {
      /* ignore */
    }
  });

  $("download-patched-bib-btn").addEventListener("click", () => {
    if (!state.lastPatchBib) return;
    downloadTextBlob(state.lastPatchBib, "references.revised.bib", "text/plain;charset=utf-8");
    toast(t("toast.exported"));
  });

  // Exports
  $("export-html-btn").addEventListener("click", () => downloadExport("html"));
  $("export-md-btn").addEventListener("click", () => downloadExport("md"));
  $("export-bib-btn").addEventListener("click", () => downloadExport("bib"));
  $("export-patch-btn").addEventListener("click", () => downloadExport("patch"));
  $("export-csv-btn").addEventListener("click", () => downloadExport("csv"));
  $("export-json-btn").addEventListener("click", () => downloadExport("json"));

  // Close open dropdowns on outside click or Escape
  document.addEventListener("click", (ev) => {
    for (const id of ["export-menu", "rerun-menu", "duplicates-drawer"]) {
      const menu = $(id);
      if (menu && menu.open && !menu.contains(ev.target)) menu.open = false;
    }
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    for (const id of ["export-menu", "rerun-menu", "duplicates-drawer"]) {
      const menu = $(id);
      if (menu && menu.open) menu.open = false;
    }
  });

  /* ---------- Bootstrap ---------- */

  loadRememberedSettings();
  applyLanguage();
  syncStepper();

  const bootstrapReady = apiJson("/api/bootstrap")
    .then((data) => {
      state.token = data.token || "";
      $("app-version").textContent = data.version ? `v${data.version}` : "";
      // A late language default must not rebuild a focused demo or edited preview.
      if (!state.preview && !state.job && data.lang !== state.lang &&
          !localStorage.getItem("citesieve-lang") && (data.lang === "zh" || data.lang === "en")) {
        state.lang = data.lang;
        applyLanguage();
      }
      if (Array.isArray(data.recent_jobs)) {
        state.recentJobs = data.recent_jobs;
        renderRecentJobs();
      }
      if (data.sources_configured || data.health) {
        state.lastHealth = data.health || { env_configured: data.sources_configured };
        renderSourceHealthGrid(state.lastHealth);
        updateHealthPill();
      }
    })
    .catch(() => {
      showError(t("err.connect"), { showSettings: false, retryFn: () => window.location.reload() });
    });
}

/* ==========================================================================
   Dual Export (Browser + Node CommonJS)
   ========================================================================== */

const CiteSieveUI = {
  RISK_SORT_ORDER,
  SAMPLE_BIBTEX,
  I18N,
  normalizeLang,
  getLang,
  getText,
  translate,
  fieldLabel,
  normalizeSourceFailures,
  affectedKeys,
  isRetractedReference,
  normalizeRiskLevel,
  sortReferencesByRisk,
  formatSimilarity,
  sanitizeDisplayText,
  formatFieldValue,
  matchesSearch,
  isBenignPreprintYearDrift,
  filterReferences,
  buildFieldDiffRows,
  fieldDifference,
  deduplicateReleases,
  buildRequestHeaders,
  safeHttpUrl,
  buildScholarUrl,
  computeStepStates,
  mergePreviewRows,
  previewWindow,
  formatBibtexEntry,
  isReferenceAcknowledged,
  normalizeHealthItems,
  parseQuickFetchSpec,
  sourceKindInfo,
  formatDuplicateGroups,
  normalizeClaimItems,
  formatConvergenceSummary,
  buildJobPayload,
  getTexLocation,
  parseContentDispositionFilename,
  computeReferenceCardSignature,
  planCardReconciliation,
  reconcileCardNodes,
};

if (typeof module !== "undefined" && module.exports) {
  module.exports = CiteSieveUI;
} else if (typeof window !== "undefined") {
  window.CiteSieveUI = CiteSieveUI;
}

if (typeof document !== "undefined" && document.getElementById("step-1-panel")) {
  initWorkbench();
}
