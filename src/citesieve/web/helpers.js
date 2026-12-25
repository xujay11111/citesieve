"use strict";

/* ==========================================================================
   CiteSieve Web Workbench — Pure State, Triage, Formatting & Reconciliation Helpers
   Zero external dependencies · Dual Browser (globalThis.CiteSieveHelpers) /
   Node CommonJS export for tests
   ========================================================================== */

(() => {
  const i18nTools =
    typeof module !== "undefined" && module.exports
      ? require("./i18n.js")
      : globalThis.CiteSieveI18n;
  const reviewTools =
    typeof module !== "undefined" && module.exports
      ? require("./review.js")
      : typeof CiteSieveReview !== "undefined"
        ? CiteSieveReview
        : globalThis.CiteSieveReview;

  const { getText, fieldLabel } = i18nTools;

  const RISK_SORT_ORDER = Object.freeze({
    high: 0,
    medium: 1,
    unknown: 2,
    low: 3,
    none: 4,
  });

  const VALID_RISKS = new Set(Object.keys(RISK_SORT_ORDER));

  const SAMPLE_BIBTEX = `@article{lecun2015deep,
  title={Deep learning},
  author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal={Nature},
  year={2015},
  doi={10.1038/nature14539}
}

@article{fictional2025lunar,
  title={Fictional Lunar Cheese Factories in Multi-Agent Systems},
  author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal={Nature},
  year={2025},
  doi={10.1038/nature14539}
}

@inproceedings{he2016resnet_slip,
  title={Deep Residual Learning for Image Recognition},
  author={He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},
  booktitle={CVPR},
  year={2015}
}`;

  const PREVIEW_PAGE_SIZE = 25;

  const SOURCE_DISPLAY_NAMES = Object.freeze({
    crossref: "Crossref",
    datacite: "DataCite",
    openalex: "OpenAlex",
    arxiv: "arXiv",
    openreview: "OpenReview",
    dblp: "DBLP",
    semantic_scholar: "Semantic Scholar",
    github: "GitHub",
    europe_pmc: "Europe PMC (BioMed)",
    openlibrary: "Open Library (Books)",
    acl_anthology: "ACL Anthology FTS5",
    grobid: "GROBID PDF",
  });

  function normalizeSourceFailures(raw) {
    if (Array.isArray(raw)) return raw;
    if (raw && typeof raw === "object" && Array.isArray(raw.items)) return raw.items;
    return [];
  }

  function affectedKeys(report, { retryable = false } = {}) {
    const known = new Set((report?.references || []).map((ref) => ref.key));
    return [
      ...new Set(
        normalizeSourceFailures(report?.source_failures)
          .filter(
            (failure) =>
              failure &&
              failure.unresolved !== false &&
              known.has(failure.key) &&
              (!retryable || failure.potentially_retryable !== false)
          )
          .map((failure) => failure.key)
      ),
    ];
  }

  function isRetractedReference(ref) {
    return Boolean(
      ref &&
        (ref.retracted === true ||
          ref.api_data?.retracted === true ||
          ref.issue_details?.some((issue) => issue?.code === "RETRACTED"))
    );
  }

  function normalizeRiskLevel(ref) {
    if (!ref || typeof ref !== "object") return "unknown";
    if (isRetractedReference(ref)) return "high";
    const raw = ref.hallucination_risk?.level;
    if (typeof raw === "string" && VALID_RISKS.has(raw)) return raw;
    if (ref.status === "OK") return "none";
    return "unknown";
  }

  function sortReferencesByRisk(references) {
    if (!Array.isArray(references)) return [];
    return [...references].sort((a, b) => {
      const retA = isRetractedReference(a) ? 0 : 1;
      const retB = isRetractedReference(b) ? 0 : 1;
      if (retA !== retB) return retA - retB;
      const rankA = RISK_SORT_ORDER[normalizeRiskLevel(a)] ?? 99;
      const rankB = RISK_SORT_ORDER[normalizeRiskLevel(b)] ?? 99;
      if (rankA !== rankB) return rankA - rankB;
      return String(a?.key || "").localeCompare(String(b?.key || ""));
    });
  }

  function formatSimilarity(value) {
    if (value === null || value === undefined || value === "") return "";
    const cleaned = typeof value === "string" ? value.replace(/%\s*$/, "").trim() : value;
    const num = Number(cleaned);
    if (!Number.isFinite(num)) return String(value);
    return `${num.toFixed(1)}%`;
  }

  function sanitizeDisplayText(text, { repairHyphen = false } = {}) {
    if (text === null || text === undefined) return "";
    let out = String(text);
    // Round long raw Python float percentages like 31.11111111111111% -> 31.1%
    out = out.replace(/(\d+\.\d{2,})%/g, (_, digits) => {
      const parsed = Number(digits);
      return Number.isFinite(parsed) ? `${parsed.toFixed(1)}%` : `${digits}%`;
    });
    if (repairHyphen) {
      out = out.replace(/([a-z])- ([a-z])/g, "$1$2");
    }
    return out;
  }

  function formatFieldValue(value, lang = "zh") {
    const empty = getText("field.empty", lang);
    if (value === null || value === undefined) return empty;
    if (typeof value === "string") {
      const trimmed = value.trim();
      return trimmed ? sanitizeDisplayText(trimmed) : empty;
    }
    if (Array.isArray(value)) {
      const items = value
        .map((item) => formatFieldValue(item, lang))
        .filter((item) => item && item !== empty);
      if (!items.length) return empty;
      return items.join(lang === "en" ? ", " : "、");
    }
    if (typeof value === "object") {
      const pairs = Object.entries(value)
        .map(([k, v]) => {
          const formatted = formatFieldValue(v, lang);
          return formatted !== empty ? `${k}: ${formatted}` : "";
        })
        .filter(Boolean);
      return pairs.length ? pairs.join(lang === "en" ? "; " : "；") : empty;
    }
    return String(value);
  }

  function locatorLabel(ref) {
    if (!ref?.locator_lookup) return "";
    const fields = ref.resolved_fields || ref.original_fields || {};
    return [[fields.journal, fields.volume].filter(Boolean).join(" "), fields.pages, fields.year]
      .filter(Boolean)
      .join(" · ");
  }

  function extractSearchHaystack(ref) {
    if (!ref || typeof ref !== "object") return "";
    const orig = ref.original_fields || {};
    const api = ref.api_data || {};
    const checks = ref.checks || {};
    const authors = [
      ref.bib_authors,
      orig.author,
      Array.isArray(api.authors) ? api.authors.join(" ") : api.authors,
    ];
    const arxivParts = [
      orig.eprint,
      orig.arxiv,
      orig.arxiv_id,
      api.arxiv_id,
      checks.arxiv?.input_value,
      checks.arxiv?.source_value,
    ];
    const doiParts = [
      ref.bib_doi,
      orig.doi,
      api.doi,
      api.linked_registry_doi,
      checks.doi?.input_value,
      checks.doi?.source_value,
      checks.identifier?.input_value,
      checks.identifier?.source_value,
    ];
    const yearParts = [
      ref.bib_year,
      orig.year,
      api.year,
      checks.year?.input_value,
      checks.year?.source_value,
    ];
    const titleParts = [
      ref.bib_title,
      orig.title,
      api.title,
      locatorLabel(ref),
      ...(ref.locator_lookup?.records || []).flatMap((r) => [r.title, r.doi, r.first_page]),
    ];
    const leads = reviewTools
      .submittedLinks(ref)
      .flatMap(({ url, resource }) => [
        url,
        resource?.identifier,
        resource?.revision,
        resource?.declared_version,
      ]);
    const candidates = reviewTools
      .rejectedCandidates(ref)
      .flatMap((r) => [r.title, r.year, r.doi, r.authors]);
    return [
      ref.key,
      orig.url,
      ref.raw_reference,
      ...leads,
      ...candidates,
      ...titleParts,
      ...authors,
      ...doiParts,
      ...arxivParts,
      ...yearParts,
    ]
      .filter((part) => part !== null && part !== undefined && String(part).trim() !== "")
      .map((part) => String(part).toLowerCase())
      .join(" ");
  }

  function matchesSearch(ref, query) {
    const trimmed = String(query || "").trim().toLowerCase();
    if (!trimmed) return true;
    const tokens = trimmed.split(/\s+/).filter(Boolean);
    const haystack = extractSearchHaystack(ref);
    return tokens.every((token) => haystack.includes(token));
  }

  function isBenignPreprintYearDrift(ref) {
    if (!ref || typeof ref !== "object") return false;
    if (ref.retracted === true || ref.api_data?.retracted === true) return false;
    const level = normalizeRiskLevel(ref);
    if (level === "high" || level === "medium" || level === "unknown") return false;

    const checks = ref.checks || {};
    const details = Array.isArray(ref.issue_details) ? ref.issue_details : [];

    const explicitFlag =
      checks.year?.benign_preprint_year_drift === true ||
      details.some((item) => item && item.benign_preprint_year_drift === true);
    if (explicitFlag) {
      const hasSevereIssue = details.some(
        (item) =>
          item &&
          item.code &&
          !["YEAR_DIFFERENCE", "PREPRINT", "VENUE_DIFFERENCE"].includes(item.code) &&
          item.severity === "error"
      );
      return !hasSevereIssue;
    }

    if (level !== "low" || ref.status !== "WARNING") return false;
    const titleState = checks.title?.state;
    const authorState = checks.authors?.state;
    if (titleState && !["matched", "needs_review"].includes(titleState)) return false;
    if (authorState === "mismatch") return false;

    const yearGiven = parseInt(String(checks.year?.input_value ?? ref.bib_year ?? "").slice(0, 4), 10);
    const yearSource = parseInt(
      String(checks.year?.source_value ?? ref.api_data?.year ?? "").slice(0, 4),
      10
    );
    if (!Number.isFinite(yearGiven) || !Number.isFinite(yearSource)) return false;
    if (Math.abs(yearGiven - yearSource) !== 1) return false;

    const nonBenignIssues = details.filter(
      (item) => item && item.code && !["YEAR_DIFFERENCE", "PREPRINT"].includes(item.code)
    );
    if (nonBenignIssues.length > 0) return false;

    const orig = ref.original_fields || {};
    const api = ref.api_data || {};
    const preprintSignals = [
      orig.eprint,
      orig.archiveprefix,
      orig.journal,
      orig.booktitle,
      orig.url,
      orig.doi,
      api.arxiv_id,
      api.source,
      api.venue,
      api.url,
      api.doi,
      ref.source,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();

    return /arxiv|preprint|biorxiv|medrxiv|10\.48550/.test(preprintSignals);
  }

  function filterReferences(
    references,
    { riskFilter = "all", statusFilter = "ALL", search = "", collapsePreprintDrift = false } = {}
  ) {
    const sorted = sortReferencesByRisk(references);
    return sorted.filter((ref) => {
      if (riskFilter && riskFilter !== "all" && normalizeRiskLevel(ref) !== riskFilter) {
        return false;
      }
      if (statusFilter && statusFilter !== "ALL" && ref.status !== statusFilter) {
        return false;
      }
      if (collapsePreprintDrift && isBenignPreprintYearDrift(ref)) {
        return false;
      }
      if (search && !matchesSearch(ref, search)) {
        return false;
      }
      return true;
    });
  }

  function formatCheckValue(field, value, lang = "zh") {
    const normField = String(field || "").trim().toLowerCase();
    if (normField === "retraction" || normField === "retracted") {
      if (value === false || (typeof value === "string" && value.trim().toLowerCase() === "false")) {
        return getText("retraction.false", lang);
      }
      if (value === true || (typeof value === "string" && value.trim().toLowerCase() === "true")) {
        return getText("retraction.true", lang);
      }
    }
    return formatFieldValue(value, lang);
  }

  // Highlight changed text only. Verification and risk decisions remain server-side.
  function fieldDifference(row) {
    const values = [row.inputValue, row.sourceValue];
    const unchanged = values.map((value) => [value, "", ""]);
    if (
      !["mismatch", "needs_review"].includes(row.state) ||
      !["authors", "title", "doi", "year"].includes(row.field)
    ) {
      return unchanged;
    }
    // Keep the original whitespace and punctuation when slicing. Han characters
    // are separate tokens, so a single changed negation remains visible.
    const tokens = values.map((value) =>
      Array.from(value.matchAll(/\p{Script=Han}|(?:(?!\p{Script=Han})[\p{L}\p{M}\p{N}])+|\S/gu))
    );
    const [a, b] = tokens;
    if (!a.length || !b.length) return unchanged;
    const equal = (x, y) => x[0].toLowerCase() === y[0].toLowerCase();
    let start = 0;
    let end = 0;
    const limit = Math.min(a.length, b.length);
    while (start < limit && equal(a[start], b[start])) start++;
    while (end < limit - start && equal(a[a.length - 1 - end], b[b.length - 1 - end])) end++;
    if (!start && !end) return unchanged;
    return tokens.map((list, i) => {
      if (start + end === list.length) return unchanged[i];
      let left = start;
      let right = list.length - 1 - end;
      if (row.field === "authors") {
        const separator = /^(?:and|、|,|，|&|;|；)$/i;
        while (left < right && separator.test(list[left][0])) left++;
        while (right > left && separator.test(list[right][0])) right--;
      }
      const first = list[left].index;
      const last = list[right];
      const until = last.index + last[0].length;
      return [values[i].slice(0, first), values[i].slice(first, until), values[i].slice(until)];
    });
  }

  function buildFieldDiffRows(ref, lang = "zh") {
    const checks = ref?.checks || {};
    const orig = ref?.original_fields || {};
    const api = ref?.api_data || {};

    const coreSpecs = [
      {
        field: "title",
        checkKeys: ["title"],
        fallbackInput: ref?.bib_title || orig.title,
        fallbackSource: api.title,
        alwaysShow: true,
      },
      {
        field: "authors",
        checkKeys: ["authors", "author"],
        fallbackInput: ref?.bib_authors || orig.author,
        fallbackSource: api.authors,
        alwaysShow: true,
      },
      {
        field: "year",
        checkKeys: ["year"],
        fallbackInput: ref?.bib_year || orig.year,
        fallbackSource: api.year,
        alwaysShow: true,
      },
      {
        field: "venue",
        checkKeys: ["venue"],
        fallbackInput: orig.journal || orig.booktitle || orig.publisher || "",
        fallbackSource: api.venue || api.publisher || "",
        alwaysShow: true,
      },
      {
        field: "doi",
        checkKeys: ["doi", "identifier"],
        fallbackInput: ref?.bib_doi || orig.doi,
        fallbackSource: api.doi || api.linked_registry_doi,
        alwaysShow: true,
      },
      {
        field: "arxiv",
        checkKeys: ["arxiv"],
        fallbackInput: orig.eprint || orig.arxiv || "",
        fallbackSource: api.arxiv_id || "",
        alwaysShow: false,
      },
      {
        field: "url",
        checkKeys: ["url"],
        fallbackInput: orig.url || "",
        fallbackSource: api.url || "",
        alwaysShow: false,
      },
      {
        field: "software_version",
        checkKeys: ["software_version"],
        fallbackInput: orig.version || "",
        fallbackSource: api.software_version || "",
        alwaysShow: false,
      },
    ];

    const seenCheckKeys = new Set();
    const rows = [];
    const emptyMarker = getText("field.empty", lang);

    for (const spec of coreSpecs) {
      let matchedCheck = null;
      for (const ck of spec.checkKeys) {
        if (checks[ck] && typeof checks[ck] === "object") {
          matchedCheck = checks[ck];
          seenCheckKeys.add(ck);
          break;
        }
      }
      const rawInput =
        matchedCheck &&
        matchedCheck.input_value !== undefined &&
        matchedCheck.input_value !== null &&
        matchedCheck.input_value !== ""
          ? matchedCheck.input_value
          : spec.fallbackInput;
      const rawSource =
        matchedCheck &&
        matchedCheck.source_value !== undefined &&
        matchedCheck.source_value !== null &&
        matchedCheck.source_value !== ""
          ? matchedCheck.source_value
          : spec.fallbackSource;

      const inputValue = formatFieldValue(rawInput, lang);
      const sourceValue = formatFieldValue(rawSource, lang);

      if (!spec.alwaysShow && !matchedCheck && inputValue === emptyMarker && sourceValue === emptyMarker) {
        continue;
      }

      const state =
        matchedCheck?.state ||
        (inputValue === emptyMarker && sourceValue === emptyMarker
          ? "not_provided"
          : sourceValue === emptyMarker
            ? "source_missing"
            : inputValue === emptyMarker
              ? "not_provided"
              : "unverified");

      rows.push({
        field: spec.field,
        label: getText(`field.${spec.field}`, lang),
        inputValue,
        sourceValue,
        state,
        stateLabel: getText(`check.${state}`, lang),
      });
    }

    for (const [key, check] of Object.entries(checks)) {
      if (seenCheckKeys.has(key) || !check || typeof check !== "object") continue;
      const state = check.state || "unverified";
      rows.push({
        field: key,
        label: fieldLabel(key, lang),
        inputValue:
          key === "retraction" && check.input_value === false && !Object.hasOwn(orig, "retracted")
            ? emptyMarker
            : formatCheckValue(key, check.input_value, lang),
        sourceValue: formatCheckValue(key, check.source_value, lang),
        state,
        stateLabel: getText(`check.${state}`, lang),
      });
    }

    return rows;
  }

  function safeHttpUrl(raw) {
    if (!raw || typeof raw !== "string") return "";
    const trimmed = raw.trim();
    if (!trimmed) return "";
    try {
      const parsed = new URL(trimmed);
      if (parsed.username || parsed.password) return "";
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        return parsed.toString();
      }
    } catch {
      return "";
    }
    return "";
  }

  function deduplicateReleases(ref) {
    const seen = new Set();
    const items = [];

    const addRecord = (tag, date, url = "") => {
      const cleanTag = String(tag || "").trim();
      const cleanDate = String(date || "").trim();
      if (!cleanTag && !cleanDate) return;
      const dedupeKey = `${cleanTag.toLowerCase()}|${cleanDate.toLowerCase()}`;
      if (seen.has(dedupeKey)) return;
      seen.add(dedupeKey);
      items.push({ tag: cleanTag, date: cleanDate, url: safeHttpUrl(url) });
    };

    const inspectRecord = (record) => {
      if (!record || typeof record !== "object") return;
      if (record.publication_dates && typeof record.publication_dates === "object") {
        for (const [k, v] of Object.entries(record.publication_dates)) {
          if (v !== null && v !== undefined && String(v).trim()) {
            addRecord(k, String(v));
          }
        }
      }
      if (Array.isArray(record.releases)) {
        for (const rel of record.releases) {
          if (typeof rel === "string") {
            addRecord(rel, "");
          } else if (rel && typeof rel === "object") {
            addRecord(rel.tag || rel.version || rel.name, rel.date || rel.published_at || "", rel.url || "");
          }
        }
      }
      if (Array.isArray(record.recent_releases)) {
        for (const rel of record.recent_releases) {
          if (typeof rel === "string") {
            addRecord(rel, "");
          } else if (rel && typeof rel === "object") {
            addRecord(rel.tag || rel.version || rel.name, rel.date || rel.published_at || "", rel.url || "");
          }
        }
      }
    };

    inspectRecord(ref?.api_data);
    const followUpEvidence = ref?.follow_up?.evidence;
    if (Array.isArray(followUpEvidence)) {
      for (const ev of followUpEvidence) {
        inspectRecord(ev?.record);
        inspectRecord(ev);
      }
    }
    return items;
  }

  function buildRequestHeaders(token, { json = false } = {}) {
    const headers = { Accept: "application/json" };
    if (token) {
      headers["X-CiteSieve-Token"] = String(token);
    }
    if (json) {
      headers["Content-Type"] = "application/json; charset=utf-8";
    }
    return headers;
  }

  function buildScholarUrl(ref) {
    const title = String(
      ref?.bib_title || ref?.original_fields?.title || ref?.api_data?.title || locatorLabel(ref)
    ).trim();
    const authorsRaw = String(ref?.bib_authors || ref?.original_fields?.author || "").trim();
    const firstAuthor = authorsRaw
      .split(/\s+and\s+|,|;/i)
      .map((s) => s.trim())
      .find(Boolean);
    const query = [title, firstAuthor].filter(Boolean).join(" ") || String(ref?.key || "");
    return `https://scholar.google.com/scholar?q=${encodeURIComponent(query)}`;
  }

  function computeStepStates({
    currentStep = 1,
    hasPreview = false,
    hasJob = false,
    jobCompleted = false,
  } = {}) {
    const step = Number(currentStep) || 1;
    return {
      1: {
        active: step === 1,
        completed: step > 1 && hasPreview,
        disabled: false,
      },
      2: {
        active: step === 2,
        completed: step > 2 && hasJob,
        disabled: !hasPreview,
      },
      3: {
        active: step === 3,
        completed: step === 3 && jobCompleted,
        disabled: !hasJob,
      },
    };
  }

  function previewGroup(entry) {
    if (!entry._extraction_review) return "other";
    if (entry._authors_truncated === true) return "partial";
    return entry._locator_ready === true ? "locators" : "flagged";
  }

  function previewWindow(entries, group, page) {
    const groups = { all: [], flagged: [], partial: [], locators: [] };
    entries.forEach((entry, idx) => {
      groups.all.push(idx);
      groups[previewGroup(entry)]?.push(idx);
    });
    if (!groups[group]?.length) group = "all";
    const indices = groups[group];
    const pages = Math.max(1, Math.ceil(indices.length / PREVIEW_PAGE_SIZE));
    page = Math.max(0, Math.min(page, pages - 1));
    const start = page * PREVIEW_PAGE_SIZE;
    return { groups, group, page, pages, indices: indices.slice(start, start + PREVIEW_PAGE_SIZE) };
  }

  function mergePreviewRows(entries, index) {
    if (!Array.isArray(entries) || index <= 0 || index >= entries.length) {
      return Array.isArray(entries) ? entries.map((e) => ({ ...e })) : [];
    }
    const next = entries.map((e) => ({ ...e }));
    const prev = next[index - 1];
    const curr = next[index];

    const concatField = (a, b, sep = " ") => {
      const sa = String(a || "").trim();
      const sb = String(b || "").trim();
      if (!sa) return sb;
      if (!sb) return sa;
      return `${sa}${sep}${sb}`;
    };

    delete prev._locator_ready;
    prev.title = concatField(prev.title, curr.title, " ");
    prev.author = concatField(prev.author, curr.author, " and ");
    if (!String(prev.year || "").trim() && String(curr.year || "").trim()) prev.year = curr.year;
    if (!String(prev.doi || "").trim() && String(curr.doi || "").trim()) prev.doi = curr.doi;
    if (!String(prev.eprint || "").trim() && String(curr.eprint || "").trim()) prev.eprint = curr.eprint;
    if (!String(prev.url || "").trim() && String(curr.url || "").trim()) prev.url = curr.url;

    if (curr._raw_reference) prev._raw_reference = concatField(prev._raw_reference, curr._raw_reference, "\n");
    if (curr._extraction_review) prev._extraction_review = true;
    if (prev._declared_fields) {
      prev._declared_fields = { ...prev._declared_fields };
      for (const field of ["title", "author", "year", "doi", "eprint", "url"]) {
        if (prev[field] !== entries[index - 1][field]) prev._declared_fields[field] = prev[field];
      }
    }
    next.splice(index, 1);
    return next;
  }

  function formatBibtexEntry(ref) {
    const orig = ref?.original_fields || {};
    const entryType = String(orig.ENTRYTYPE || ref?.api_data?.entry_type || "article").replace(/^@/, "");
    const key = String(ref?.key || orig.ID || "citation");
    const fields = {
      title: orig.title || ref?.bib_title || "",
      author: orig.author || ref?.bib_authors || "",
      year: orig.year || ref?.bib_year || "",
      journal: orig.journal || "",
      volume: orig.volume || "",
      pages: orig.pages || "",
      booktitle: orig.booktitle || "",
      doi: orig.doi || ref?.bib_doi || "",
      eprint: orig.eprint || "",
      url: orig.url || "",
    };
    const lines = [`@${entryType}{${key},`];
    for (const [k, v] of Object.entries(fields)) {
      const val = String(v || "").trim();
      if (val) {
        lines.push(`  ${k} = {${val}},`);
      }
    }
    lines.push("}");
    return lines.join("\n");
  }

  function isReferenceAcknowledged(ref, acknowledgements = {}) {
    if (!ref || typeof ref !== "object") return false;
    const ackMap = acknowledgements && typeof acknowledgements === "object" ? acknowledgements : {};
    const entry = Object.hasOwn(ackMap, ref.key) ? ackMap[ref.key] : undefined;
    if (entry !== undefined && entry !== null) {
      if (typeof entry === "object") return Boolean(entry.acknowledged);
      return Boolean(entry);
    }
    return Boolean(ref.acknowledged);
  }

  function normalizeHealthItems(healthData, lang = "zh") {
    if (!healthData || typeof healthData !== "object") return [];
    const items = [];
    const labelFor = (raw) => SOURCE_DISPLAY_NAMES[String(raw || "").toLowerCase()] || String(raw || "source");
    if (Array.isArray(healthData.sources)) {
      for (const s of healthData.sources) {
        items.push({
          name: labelFor(s.name || s.source || "source"),
          ok: Boolean(s.ok ?? s.reachable ?? s.ready),
          detail: s.detail || s.message || s.error || s.status || "",
        });
      }
    } else if (healthData.sources && typeof healthData.sources === "object") {
      for (const [name, info] of Object.entries(healthData.sources)) {
        if (typeof info === "object" && info !== null) {
          const latency = info.latency_ms ?? info.elapsed_ms;
          const ok = Boolean(
            info.ok ?? info.reachable ?? info.ready ?? (info.status === "ok" || info.status === "ready")
          );
          const detailParts = [];
          if (info.status && info.status !== "ok") detailParts.push(info.status);
          else if (ok) detailParts.push("OK");
          if (latency !== null && latency !== undefined) detailParts.push(`${latency}ms`);
          if (info.error) detailParts.push(info.error);
          if (info.pause_reason) detailParts.push(info.pause_reason);
          items.push({
            name: labelFor(name),
            ok,
            detail: detailParts.join(" · ") || (ok ? "OK" : "Unavailable"),
          });
        } else {
          items.push({ name: labelFor(name), ok: Boolean(info), detail: String(info) });
        }
      }
    }

    const env = healthData.env_configured || {};
    const envFlags = [
      ["OpenAlex Key", healthData.openalex_key_configured ?? env.openalex_api_key ?? env.openalex],
      [
        "Semantic Scholar Key",
        healthData.semantic_scholar_key_configured ?? env.semantic_scholar_api_key ?? env.semantic_scholar,
      ],
      ["GitHub Token", healthData.github_token_configured ?? env.github_token ?? env.github],
      ["ACL Anthology FTS5", healthData.acl_index_ready ?? env.acl_index],
    ];
    for (const [label, configured] of envFlags) {
      if (configured !== undefined) {
        items.push({
          name: label,
          ok: Boolean(configured),
          isConfig: true,
          detail: configured ? getText("settings.envConfigured", lang) : getText("settings.envUnset", lang),
        });
      }
    }
    return items;
  }

  function parseQuickFetchSpec(raw) {
    const clean = String(raw || "").trim();
    if (!clean) return null;
    if (
      /^openreview:[A-Za-z0-9_-]+$/i.test(clean) ||
      /^https?:\/\/(?:www\.)?openreview\.net\/(?:forum|pdf)\?[^#]*\bid=[A-Za-z0-9_-]+/i.test(clean)
    ) {
      return { kind: "openreview", field: "openreview_id", value: clean };
    }
    if (
      /^(?:arxiv:)?(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?$/i.test(clean) ||
      /^https?:\/\/(?:www\.|export\.)?arxiv\.org\/(?:abs|pdf|src|e-print)\//i.test(clean)
    ) {
      return { kind: "arxiv", field: "arxiv_id", value: clean };
    }
    if (/^https?:\/\//i.test(clean)) {
      return { kind: "pdf_url", field: "pdf_url", value: clean };
    }
    return { kind: "arxiv", field: "arxiv_id", value: clean };
  }

  function sourceKindInfo(sourceKind, lang = "zh") {
    const clean = String(sourceKind || "").trim().toLowerCase();
    if (!clean) return null;
    const known = {
      arxiv_bib: "source",
      arxiv_bbl: "source",
      arxiv_pdf: "fallback",
      openreview_pdf: "fallback",
      remote_pdf: "fallback",
      grobid: "source",
      bbl: "source",
      bib: "source",
    };
    if (!known[clean]) return null;
    return {
      kind: clean,
      label: getText(`sourceKind.${clean}`, lang),
      tone: known[clean],
    };
  }

  function formatDuplicateGroups(duplicates, lang = "zh") {
    if (!Array.isArray(duplicates)) return [];
    return duplicates
      .filter((g) => g && typeof g === "object" && Array.isArray(g.keys) && g.keys.length >= 2)
      .map((g, idx) => {
        const basis = String(g.match_basis || "title_author");
        const basisKey = `dup.basis.${basis}`;
        const translatedBasis = getText(basisKey, lang);
        return {
          groupId: String(g.group_id || `dup-${idx + 1}`),
          keys: g.keys.map((k) => String(k)),
          canonicalKey: String(g.canonical_key || g.keys[0]),
          basis,
          basisLabel: translatedBasis !== basisKey ? translatedBasis : basis,
          title: sanitizeDisplayText(g.title || ""),
          reason: sanitizeDisplayText(g.reason || ""),
        };
      });
  }

  function normalizeClaimItems(payload, key = "", lang = "zh") {
    if (!payload || typeof payload !== "object") return [];
    let rawItems = [];
    if (Array.isArray(payload)) {
      rawItems = payload;
    } else if (Array.isArray(payload.items)) {
      rawItems = payload.items;
    } else if (Array.isArray(payload.claims)) {
      rawItems = payload.claims;
    } else if (Array.isArray(payload.results)) {
      rawItems = payload.results;
    } else if (payload.results && typeof payload.results === "object") {
      if (key && Array.isArray(payload.results[key])) {
        rawItems = payload.results[key];
      } else if (key && payload.results[key] && typeof payload.results[key] === "object") {
        rawItems = [payload.results[key]];
      } else {
        for (const [k, v] of Object.entries(payload.results)) {
          if (Array.isArray(v)) rawItems.push(...v.map((item) => ({ key: k, ...item })));
          else if (v && typeof v === "object") rawItems.push({ key: k, ...v });
        }
      }
    } else if (payload.verdict || payload.claim_quote || payload.sentence) {
      rawItems = [payload];
    }

    const toneForVerdict = (verdict) => {
      const v = String(verdict || "UNVERIFIED").toUpperCase();
      if (v === "SUPPORTED" || v === "LEXICAL_MATCH") return "supported";
      if (v === "PARTIALLY_SUPPORTED" || v === "LOW_OVERLAP" || v === "NUMERIC_MISMATCH_HINT") return "partial";
      if (v === "CONTRADICTED") return "contradicted";
      return "neutral";
    };

    return rawItems
      .filter((item) => item && typeof item === "object" && (!key || !item.key || item.key === key))
      .map((item) => {
        const verdict = String(item.verdict || "UNVERIFIED").toUpperCase();
        const verdictKey = `claim.verdict.${verdict}`;
        const translatedVerdict = getText(verdictKey, lang);
        const groundingFailed = Boolean(
          item.grounding_failed ||
            item.grounded === false ||
            (Array.isArray(item.flags) && item.flags.includes("GROUNDING_FAILED"))
        );
        const grounded =
          !groundingFailed &&
          (item.grounding_verified !== undefined
            ? Boolean(item.grounding_verified)
            : item.grounded !== undefined
              ? Boolean(item.grounded)
              : Boolean(item.abstract_quote));
        const mode = String(item.mode || payload.mode || "deterministic").toLowerCase();
        return {
          key: String(item.key || key || ""),
          verdict,
          verdictTone: toneForVerdict(verdict),
          verdictLabel: translatedVerdict !== verdictKey ? translatedVerdict : verdict,
          mode: mode === "llm" ? "llm" : "deterministic",
          claimQuote: sanitizeDisplayText(item.claim_quote || item.sentence || item.context || ""),
          abstractQuote: sanitizeDisplayText(item.abstract_quote || item.abstract_excerpt || item.abstract || ""),
          rationale: sanitizeDisplayText(item.rationale || item.explanation || ""),
          file: String(item.file || ""),
          line: item.line ? Number(item.line) : 0,
          section: String(item.section || ""),
          groundingFailed,
          grounded,
          abstractSource: String(item.abstract_source || item.source || ""),
          disclaimer: sanitizeDisplayText(item.disclaimer || getText("claim.disclaimer", lang)),
        };
      });
  }

  function formatConvergenceSummary(compareData, lang = "zh") {
    if (!compareData || typeof compareData !== "object") return "";
    const before =
      compareData.before_risk_counts ||
      compareData.parent_risk_counts ||
      compareData.before?.risk_counts ||
      compareData.before ||
      {};
    const after =
      compareData.after_risk_counts ||
      compareData.child_risk_counts ||
      compareData.after?.risk_counts ||
      compareData.after ||
      {};
    const h0 = before.high ?? compareData.risk_delta?.high?.before;
    const h1 = after.high ?? compareData.risk_delta?.high?.after;
    const m0 = before.medium ?? compareData.risk_delta?.medium?.before;
    const m1 = after.medium ?? compareData.risk_delta?.medium?.after;
    if (h0 === undefined && h1 === undefined && m0 === undefined && m1 === undefined) return "";
    const resolved = Array.isArray(compareData.resolved_keys)
      ? compareData.resolved_keys.length
      : Number(compareData.resolved_count ?? 0);
    return getText("compare.summary", lang, {
      h0: h0 ?? 0,
      h1: h1 ?? 0,
      m0: m0 ?? 0,
      m1: m1 ?? 0,
      resolved,
    });
  }

  function buildJobPayload({
    filename = "references.bib",
    entries = [],
    diagnostics = [],
    rawBib = null,
    citationContexts = null,
    sourceKind = "",
    settings = {},
  } = {}) {
    const payload = {
      filename: filename || "references.bib",
      entries: Array.isArray(entries) ? entries : [],
      diagnostics: Array.isArray(diagnostics) ? diagnostics : [],
      raw_bib: rawBib ?? null,
      settings: settings || {},
    };
    if (citationContexts && typeof citationContexts === "object" && Object.keys(citationContexts).length > 0) {
      payload.citation_contexts = citationContexts;
    }
    if (sourceKind && String(sourceKind).trim()) {
      payload.source_kind = String(sourceKind).trim();
    }
    return payload;
  }

  function getTexLocation(ref) {
    if (!ref || typeof ref !== "object") return "";
    if (typeof ref.tex_location === "string" && ref.tex_location.trim()) return ref.tex_location.trim();
    const formatLoc = (loc) => {
      if (!loc) return "";
      if (typeof loc === "string") return loc.trim();
      if (typeof loc === "object" && loc.file) {
        const base = String(loc.file).split("/").pop();
        return loc.line ? `${base}:${loc.line}` : base;
      }
      return "";
    };
    for (const list of [ref.manuscript_locations, ref.locations, ref.original_fields?._citation_locations]) {
      if (Array.isArray(list) && list.length) {
        const formatted = formatLoc(list[0]);
        if (formatted) return formatted;
      }
    }
    const orig = ref.original_fields || {};
    if (typeof orig._tex_location === "string" && orig._tex_location.trim()) return orig._tex_location.trim();
    if (orig._source_file) {
      const base = String(orig._source_file).split("/").pop();
      return orig._line_start ? `${base}:${orig._line_start}` : base;
    }
    return "";
  }

  function parseContentDispositionFilename(disp, fallback) {
    const header = String(disp || "");
    const extMatch = header.match(/filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i);
    if (extMatch && extMatch[1]) {
      try {
        const decoded = decodeURIComponent(extMatch[1].trim().replace(/^"|"$/g, ""));
        const cleaned = decoded.replace(/[/\\]/g, "_").trim();
        if (cleaned) return cleaned;
      } catch {
        /* fall through to plain filename */
      }
    }
    const plainMatch = header.match(/filename\s*=\s*"([^"]+)"/i) || header.match(/filename\s*=\s*([^;]+)/i);
    if (plainMatch && plainMatch[1]) {
      const cleaned = plainMatch[1].trim().replace(/^"|"$/g, "").replace(/[/\\]/g, "_").trim();
      if (cleaned) return cleaned;
    }
    return fallback;
  }

  /* ---------- Incremental Reference Card Reconciliation Helpers ---------- */

  function hashString64(input) {
    const str = String(input || "");
    let h1 = 0x811c9dc5;
    let h2 = 0x050c5d1f;
    for (let i = 0; i < str.length; i++) {
      const ch = str.charCodeAt(i);
      h1 ^= ch;
      h1 = Math.imul(h1, 0x01000193);
      h2 = Math.imul(h2 ^ ch, 0x27d4eb2d);
      h2 ^= h2 >>> 15;
    }
    return `${(h1 >>> 0).toString(16).padStart(8, "0")}${(h2 >>> 0).toString(16).padStart(8, "0")}`;
  }

  function stableJson(value) {
    if (value === null || value === undefined) return "null";
    const t = typeof value;
    if (t === "number" || t === "boolean") return String(value);
    if (t === "string") return JSON.stringify(value);
    if (Array.isArray(value)) {
      return `[${value.map((item) => stableJson(item)).join(",")}]`;
    }
    if (t === "object") {
      const keys = Object.keys(value).sort();
      return `{${keys
        .filter((k) => value[k] !== undefined)
        .map((k) => `${JSON.stringify(k)}:${stableJson(value[k])}`)
        .join(",")}}`;
    }
    return "null";
  }

  function computeReferenceCardSignature(ref, ctx = {}) {
    if (!ref || typeof ref !== "object") return "invalid";
    const lang = ctx.lang === "en" ? "en" : "zh";
    const jobId = String(ctx.jobId || "");
    const isAcked = Boolean(ctx.isAcked);
    const savingAck = Boolean(ctx.savingAck);
    const isExpanded = Boolean(ctx.isExpanded);
    const inReviewMode = Boolean(ctx.inReviewMode);
    const isDemo = Boolean(ctx.isDemo);
    const isPdfJob = Boolean(ctx.isPdfJob);
    const contextCount = Number(ctx.contextCount) || 0;
    const refFailures = Array.isArray(ctx.refFailures) ? ctx.refFailures : [];
    const claimRaw = ctx.claimRaw ?? null;
    const investigation = ctx.investigation ?? null;

    // Exclude raw ref.acknowledged because effective acknowledgement state is captured in isAcked
    const normalizedRef = Object.hasOwn(ref, "acknowledged") ? { ...ref, acknowledged: undefined } : ref;

    const flags = [
      lang,
      jobId,
      isAcked ? "1" : "0",
      savingAck ? "1" : "0",
      isExpanded ? "1" : "0",
      inReviewMode ? "1" : "0",
      isDemo ? "1" : "0",
      isPdfJob ? "1" : "0",
      String(contextCount),
    ].join("|");

    const payloadHash = hashString64(
      stableJson({
        ref: normalizedRef,
        refFailures,
        claimRaw,
        investigation,
      })
    );
    return `${flags}#${payloadHash}`;
  }

  function planCardReconciliation(prevEntries, nextEntries) {
    const prev = Array.isArray(prevEntries) ? prevEntries : [];
    const next = Array.isArray(nextEntries) ? nextEntries : [];

    const prevCounts = new Map();
    const prevMap = new Map();
    for (const item of prev) {
      const k = String(item?.key ?? "");
      const occ = prevCounts.get(k) || 0;
      prevCounts.set(k, occ + 1);
      prevMap.set(`${k}\u0000${occ}`, String(item?.sig ?? ""));
    }

    const nextCounts = new Map();
    const nextSlots = next.map((item) => {
      const k = String(item?.key ?? "");
      const occ = nextCounts.get(k) || 0;
      nextCounts.set(k, occ + 1);
      return { key: k, slot: `${k}\u0000${occ}`, sig: String(item?.sig ?? "") };
    });

    const nextSlotSet = new Set(nextSlots.map((s) => s.slot));
    const keyOrderUnchanged =
      prev.length === next.length &&
      prev.every((item, idx) => String(item?.key ?? "") === nextSlots[idx].key);

    const reuseKeys = [];
    const rebuildKeys = [];
    const ops = [];
    for (const slotInfo of nextSlots) {
      const prevSig = prevMap.get(slotInfo.slot);
      if (prevSig !== undefined && prevSig === slotInfo.sig) {
        reuseKeys.push(slotInfo.key);
        ops.push({ type: "reuse", key: slotInfo.key, slot: slotInfo.slot, sig: slotInfo.sig });
      } else if (prevSig !== undefined) {
        rebuildKeys.push(slotInfo.key);
        ops.push({ type: "replace", key: slotInfo.key, slot: slotInfo.slot, sig: slotInfo.sig });
      } else {
        rebuildKeys.push(slotInfo.key);
        ops.push({ type: "insert", key: slotInfo.key, slot: slotInfo.slot, sig: slotInfo.sig });
      }
    }

    const removeKeys = [];
    const seenPrev = new Map();
    for (const item of prev) {
      const k = String(item?.key ?? "");
      const occ = seenPrev.get(k) || 0;
      seenPrev.set(k, occ + 1);
      if (!nextSlotSet.has(`${k}\u0000${occ}`)) {
        removeKeys.push(k);
      }
    }

    return { keyOrderUnchanged, reuseKeys, rebuildKeys, removeKeys, ops };
  }

  function reconcileCardNodes(container, nextEntries, { buildCard, onReuse = null } = {}) {
    if (!container) return { reused: 0, rebuilt: 0, removed: 0 };
    const entries = Array.isArray(nextEntries) ? nextEntries : [];
    if (!entries.length) {
      const removed = container.children ? container.children.length : 0;
      container.replaceChildren();
      return { reused: 0, rebuilt: 0, removed };
    }

    const existingBySlot = new Map();
    const existingOcc = new Map();
    let removed = 0;
    for (const node of Array.from(container.children || [])) {
      const k = node.dataset?.key;
      if (!k) {
        node.remove();
        removed += 1;
        continue;
      }
      const occ = existingOcc.get(k) || 0;
      existingOcc.set(k, occ + 1);
      existingBySlot.set(`${k}\u0000${occ}`, node);
    }

    const nextOcc = new Map();
    const plan = entries.map((entry) => {
      const k = String(entry.key ?? "");
      const occ = nextOcc.get(k) || 0;
      nextOcc.set(k, occ + 1);
      return { ...entry, key: k, slot: `${k}\u0000${occ}` };
    });

    const keepSlots = new Set(plan.map((item) => item.slot));
    for (const [slot, node] of existingBySlot.entries()) {
      if (!keepSlots.has(slot)) {
        node.remove();
        existingBySlot.delete(slot);
        removed += 1;
      }
    }

    let reused = 0;
    let rebuilt = 0;
    for (let i = 0; i < plan.length; i++) {
      const item = plan[i];
      const existing = existingBySlot.get(item.slot);
      let node;
      if (existing && existing.dataset?.renderSig === item.sig) {
        node = existing;
        reused += 1;
        if (typeof onReuse === "function") onReuse(node, item.ref);
      } else {
        node = buildCard(item.ref, item.sig);
        if (node && node.dataset) node.dataset.renderSig = item.sig;
        rebuilt += 1;
        if (existing) {
          existing.replaceWith(node);
        }
      }
      const currentAtPos = container.children[i];
      if (currentAtPos !== node) {
        container.insertBefore(node, currentAtPos || null);
      }
    }
    return { reused, rebuilt, removed };
  }

  const api = {
    RISK_SORT_ORDER,
    VALID_RISKS,
    SAMPLE_BIBTEX,
    PREVIEW_PAGE_SIZE,
    SOURCE_DISPLAY_NAMES,
    normalizeSourceFailures,
    affectedKeys,
    isRetractedReference,
    normalizeRiskLevel,
    sortReferencesByRisk,
    formatSimilarity,
    sanitizeDisplayText,
    formatFieldValue,
    locatorLabel,
    extractSearchHaystack,
    matchesSearch,
    isBenignPreprintYearDrift,
    filterReferences,
    formatCheckValue,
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
  };

  if (typeof globalThis !== "undefined") globalThis.CiteSieveHelpers = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
