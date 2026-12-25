"use strict";

const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const WEB_DIR = path.resolve(__dirname, "../../src/citesieve/web");
const HTML_PATH = path.join(WEB_DIR, "index.html");
const CSS_PATH = path.join(WEB_DIR, "style.css");
const JS_PATH = path.join(WEB_DIR, "app.js");

const ui = require(JS_PATH);

describe("CiteSieve Web Workbench — Pure Logic", () => {
  it("only retries known references with unresolved failures, once per key", () => {
    const report = {
      references: [{ key: "a" }, { key: "b" }],
      source_failures: { items: [
        { key: "a" }, { key: "a", unresolved: true }, { key: "b", unresolved: false },
        { key: "unknown" }, "global outage",
      ] },
    };
    assert.deepEqual(ui.affectedKeys(report), ["a"]);
    assert.deepEqual(ui.affectedKeys({}), []);
  });

  it("sorts references in strict risk-descending order (retracted first, then high -> medium -> unknown -> low -> none, then key)", () => {
    const refs = [
      { key: "clean_b", status: "OK", hallucination_risk: { level: "none" } },
      { key: "low_z", status: "WARNING", hallucination_risk: { level: "low" } },
      { key: "unknown_a", status: "UNVERIFIED", hallucination_risk: { level: "unknown" } },
      { key: "med_a", status: "ERROR", hallucination_risk: { level: "medium" } },
      { key: "high_a", status: "NOT_FOUND", hallucination_risk: { level: "high" } },
      { key: "z_retracted", status: "ERROR", hallucination_risk: { level: "low" }, retracted: true },
      { key: "clean_a", status: "OK", hallucination_risk: { level: "none" } },
    ];

    const sorted = ui.sortReferencesByRisk(refs);
    assert.deepEqual(
      sorted.map((r) => r.key),
      ["z_retracted", "high_a", "med_a", "unknown_a", "low_z", "clean_a", "clean_b"]
    );
  });

  it("searches across title, key, authors, DOI, arXiv, and year (case-insensitive multi-token)", () => {
    const ref = {
      key: "vaswani2017attention",
      status: "OK",
      bib_title: "Attention Is All You Need",
      bib_authors: "Ashish Vaswani and Noam Shazeer and Niki Parmar",
      bib_year: "2017",
      bib_doi: "10.48550/arXiv.1706.03762",
      original_fields: { eprint: "1706.03762", journal: "NeurIPS" },
      api_data: { arxiv_id: "1706.03762v7", year: "2017" },
    };

    assert.equal(ui.matchesSearch(ref, "vaswani2017"), true);
    assert.equal(ui.matchesSearch(ref, "attention need"), true);
    assert.equal(ui.matchesSearch(ref, "shazeer"), true);
    assert.equal(ui.matchesSearch(ref, "10.48550/arxiv.1706"), true);
    assert.equal(ui.matchesSearch(ref, "1706.03762v7"), true);
    assert.equal(ui.matchesSearch(ref, "2017 parmar"), true);
    assert.equal(ui.matchesSearch(ref, "2024"), false);
    assert.equal(ui.matchesSearch(ref, "nonexistent_author"), false);
  });

  it("collapses benign +-1 year preprint drift when enabled, while keeping high/medium/retracted or >=2yr drift visible", () => {
    const benignExplicit = {
      key: "explicit_preprint",
      status: "WARNING",
      hallucination_risk: { level: "low" },
      bib_year: "2023",
      checks: {
        title: { state: "matched" },
        authors: { state: "matched" },
        year: { state: "needs_review", input_value: "2023", source_value: "2024", benign_preprint_year_drift: true },
      },
      issue_details: [{ code: "YEAR_DIFFERENCE", benign_preprint_year_drift: true }],
    };

    const benignInferred = {
      key: "arxiv_preprint",
      status: "WARNING",
      hallucination_risk: { level: "low" },
      bib_year: "2019",
      original_fields: { eprint: "1910.10683", archiveprefix: "arXiv" },
      api_data: { year: "2020", venue: "JMLR" },
      checks: {
        title: { state: "matched" },
        authors: { state: "matched" },
        year: { state: "needs_review", input_value: "2019", source_value: "2020" },
      },
      issue_details: [{ code: "YEAR_DIFFERENCE" }],
    };

    const twoYearDrift = {
      key: "two_year_drift",
      status: "WARNING",
      hallucination_risk: { level: "low" },
      bib_year: "2019",
      original_fields: { eprint: "1910.10683" },
      api_data: { year: "2021" },
      checks: {
        title: { state: "matched" },
        authors: { state: "matched" },
        year: { state: "needs_review", input_value: "2019", source_value: "2021" },
      },
      issue_details: [{ code: "YEAR_DIFFERENCE" }],
    };

    const retractedPreprint = {
      key: "retracted_one",
      status: "ERROR",
      retracted: true,
      hallucination_risk: { level: "high" },
      checks: { year: { state: "needs_review", benign_preprint_year_drift: true } },
    };

    assert.equal(ui.isBenignPreprintYearDrift(benignExplicit), true);
    assert.equal(ui.isBenignPreprintYearDrift(benignInferred), true);
    assert.equal(ui.isBenignPreprintYearDrift(twoYearDrift), false);
    assert.equal(ui.isBenignPreprintYearDrift(retractedPreprint), false);

    const all = [benignExplicit, benignInferred, twoYearDrift, retractedPreprint];
    const filtered = ui.filterReferences(all, { collapsePreprintDrift: true });
    assert.deepEqual(
      filtered.map((r) => r.key),
      ["retracted_one", "two_year_drift"]
    );
  });

  it("builds 4-column structured field diff rows with safe empty-value fallbacks in zh and en", () => {
    const ref = {
      key: "lecun2015",
      status: "WARNING",
      bib_title: "Deep learning",
      bib_authors: "Yann LeCun",
      bib_year: "2014",
      bib_doi: "",
      original_fields: { title: "Deep learning", author: "Yann LeCun", year: "2014", journal: "Nature" },
      api_data: { title: "Deep learning", authors: ["Yann LeCun", "Yoshua Bengio"], year: "2015", venue: "Nature", doi: "10.1038/nature14539" },
      checks: {
        title: { state: "matched", input_value: "Deep learning", source_value: "Deep learning" },
        authors: { state: "needs_review", input_value: "Yann LeCun", source_value: ["Yann LeCun", "Yoshua Bengio"] },
        year: { state: "mismatch", input_value: "2014", source_value: "2015" },
        doi: { state: "not_provided", input_value: "", source_value: "10.1038/nature14539" },
      },
    };

    const zhRows = ui.buildFieldDiffRows(ref, "zh");
    const doiRowZh = zhRows.find((r) => r.field === "doi");
    const yearRowZh = zhRows.find((r) => r.field === "year");
    assert.equal(doiRowZh.inputValue, "未提供");
    assert.equal(doiRowZh.sourceValue, "10.1038/nature14539");
    assert.equal(doiRowZh.stateLabel, "未提供");
    assert.equal(yearRowZh.state, "mismatch");
    assert.equal(yearRowZh.stateLabel, "不一致");

    const enRows = ui.buildFieldDiffRows(ref, "en");
    const doiRowEn = enRows.find((r) => r.field === "doi");
    assert.equal(doiRowEn.inputValue, "—");
    assert.equal(doiRowEn.stateLabel, "Not Provided");

    assert.equal(ui.formatFieldValue("", "zh"), "未提供");
    assert.equal(ui.formatFieldValue(null, "zh"), "未提供");
    assert.equal(ui.formatFieldValue([], "zh"), "未提供");
    assert.equal(ui.formatFieldValue({}, "en"), "—");
  });

  it("formats similarity percentages cleanly to 1 decimal place and sanitizes raw float percentages", () => {
    assert.equal(ui.formatSimilarity(93.33333333333333), "93.3%");
    assert.equal(ui.formatSimilarity("31.11111111111111%"), "31.1%");
    assert.equal(ui.formatSimilarity(100), "100.0%");
    assert.equal(
      ui.sanitizeDisplayText("标题不一致（相似度 15.384615384615385%）。"),
      "标题不一致（相似度 15.4%）。"
    );
    assert.equal(
      ui.sanitizeDisplayText("Adaptive Mem- ory Mod- ule", { repairHyphen: true }),
      "Adaptive Memory Module"
    );
  });

  it("deduplicates release/publication dates across api_data and follow_up evidence", () => {
    const ref = {
      api_data: {
        publication_dates: { released: "2024-03-01" },
        releases: [
          { tag: "v1.2.0", date: "2024-03-01" },
          { tag: "v1.2.0", date: "2024-03-01" },
        ],
      },
      follow_up: {
        evidence: [
          {
            record: {
              releases: [{ tag: "v1.2.0", date: "2024-03-01" }, { tag: "v1.1.0", date: "2023-11-10" }],
            },
          },
        ],
      },
    };
    const releases = ui.deduplicateReleases(ref);
    assert.equal(releases.length, 3);
    assert.deepEqual(
      releases.map((r) => `${r.tag}:${r.date}`),
      ["released:2024-03-01", "v1.2.0:2024-03-01", "v1.1.0:2023-11-10"]
    );
  });

  it("injects X-CiteSieve-Token header accurately and blocks unsafe URL schemes", () => {
    const postHeaders = ui.buildRequestHeaders("tok-secret-123", { json: true });
    assert.equal(postHeaders["X-CiteSieve-Token"], "tok-secret-123");
    assert.equal(postHeaders["Content-Type"], "application/json; charset=utf-8");

    const getHeaders = ui.buildRequestHeaders("tok-secret-123");
    assert.equal(getHeaders["X-CiteSieve-Token"], "tok-secret-123");
    assert.equal(getHeaders["Content-Type"], undefined);

    const anonHeaders = ui.buildRequestHeaders("");
    assert.equal(anonHeaders["X-CiteSieve-Token"], undefined);

    assert.equal(ui.safeHttpUrl("https://doi.org/10.1038/nature14539"), "https://doi.org/10.1038/nature14539");
    assert.equal(ui.safeHttpUrl("javascript:alert(1)"), "");
    assert.equal(ui.safeHttpUrl("data:text/html,<h1>x</h1>"), "");
    assert.equal(ui.safeHttpUrl("file:///etc/passwd"), "");
  });

  it("syncs stepper active/completed states accurately in both forward and backward directions", () => {
    const s1 = ui.computeStepStates({ currentStep: 1, hasPreview: false, hasJob: false });
    assert.equal(s1[1].active, true);
    assert.equal(s1[2].disabled, true);
    assert.equal(s1[3].disabled, true);

    const s3 = ui.computeStepStates({ currentStep: 3, hasPreview: true, hasJob: true, jobCompleted: true });
    assert.equal(s3[1].active, false);
    assert.equal(s3[1].completed, true);
    assert.equal(s3[2].active, false);
    assert.equal(s3[2].completed, true);
    assert.equal(s3[3].active, true);
    assert.equal(s3[3].completed, true);

    // Navigate back to Step 1 after Step 3: Step 3 must NOT stay active!
    const backTo1 = ui.computeStepStates({ currentStep: 1, hasPreview: true, hasJob: true, jobCompleted: true });
    assert.equal(backTo1[1].active, true);
    assert.equal(backTo1[2].active, false);
    assert.equal(backTo1[2].disabled, false);
    assert.equal(backTo1[3].active, false);
    assert.equal(backTo1[3].disabled, false);
  });

  it("merges broken preview rows cleanly and tracks acknowledgement objects accurately", () => {
    const entries = [
      { ID: "ref1", title: "Deep Residual Learning", author: "Kaiming He", year: "", doi: "" },
      { ID: "ref2", title: "for Image Recognition", author: "Xiangyu Zhang", year: "2016", doi: "10.1109/CVPR.2016.90" },
    ];
    const merged = ui.mergePreviewRows(entries, 1);
    assert.equal(merged.length, 1);
    assert.equal(merged[0].title, "Deep Residual Learning for Image Recognition");
    assert.equal(merged[0].author, "Kaiming He and Xiangyu Zhang");
    assert.equal(merged[0].year, "2016");
    assert.equal(merged[0].doi, "10.1109/CVPR.2016.90");

    assert.equal(ui.isReferenceAcknowledged({ key: "k1", acknowledged: false }, { k1: { acknowledged: false } }), false);
    assert.equal(ui.isReferenceAcknowledged({ key: "k1", acknowledged: false }, { k1: { acknowledged: true } }), true);
    assert.equal(ui.isReferenceAcknowledged({ key: "k2", acknowledged: true }, {}), true);
  });

  it("renders bilingual zh/en text and builds valid Scholar links", () => {
    assert.equal(ui.getText("risk.high", "zh"), "高优先级复核");
    assert.equal(ui.getText("risk.high", "en"), "High priority");
    assert.equal(ui.getText("triage.ackProgress", "zh", { checked: 2, total: 5 }), "已人工确认 2 / 5");
    assert.equal(ui.getText("triage.ackProgress", "en", { checked: 2, total: 5 }), "Reviewed 2 / 5");

    const scholarUrl = ui.buildScholarUrl({
      key: "lecun2015",
      bib_title: "Deep learning",
      bib_authors: "LeCun, Yann and Bengio, Yoshua",
    });
    assert.match(scholarUrl, /^https:\/\/scholar\.google\.com\/scholar\?q=/);
    assert.ok(scholarUrl.includes("Deep%20learning"));
  });

  it("normalizes /api/sources/health payloads including latencies and server env-var readiness", () => {
    const health = {
      openalex_key_configured: true,
      semantic_scholar_key_configured: false,
      github_token_configured: true,
      acl_index_ready: false,
      sources: {
        crossref: { reachable: true, status: "ok", latency_ms: 118, error: "" },
        openalex: { reachable: false, status: "rate_limited", latency_ms: 240, error: "HTTP 429" },
        europe_pmc: { reachable: true, status: "ok", latency_ms: 95, error: "" },
        openlibrary: { reachable: true, status: "ok", latency_ms: 150, error: "" },
        grobid: { reachable: true, status: "ok", latency_ms: 22, error: "" },
      },
    };
    const items = ui.normalizeHealthItems(health, "en");
    const cr = items.find((i) => i.name === "Crossref");
    const oa = items.find((i) => i.name === "OpenAlex");
    const epmc = items.find((i) => i.name === "Europe PMC (BioMed)");
    const ol = items.find((i) => i.name === "Open Library (Books)");
    const grobid = items.find((i) => i.name === "GROBID PDF");
    const oaKey = items.find((i) => i.name === "OpenAlex Key");
    assert.equal(cr.ok, true);
    assert.ok(cr.detail.includes("118ms"));
    assert.equal(oa.ok, false);
    assert.ok(oa.detail.includes("HTTP 429"));
    assert.equal(epmc.ok, true);
    assert.equal(ol.ok, true);
    assert.equal(grobid.ok, true);
    assert.equal(oaKey.ok, true);
    assert.equal(oaKey.detail, "Server env var ready");
  });

  it("normalizes source_failures (array or {items} dict), resolves manuscript_locations, and formats field labels safely", () => {
    assert.deepEqual(ui.normalizeSourceFailures([{ source: "openalex", reason: "429" }]), [
      { source: "openalex", reason: "429" },
    ]);
    assert.deepEqual(ui.normalizeSourceFailures({ counts: {}, items: [{ source: "s2", error: "timeout" }] }), [
      { source: "s2", error: "timeout" },
    ]);
    assert.deepEqual(ui.normalizeSourceFailures({ counts: {}, items: [] }), []);
    assert.deepEqual(ui.normalizeSourceFailures(null), []);

    assert.equal(ui.getTexLocation({ manuscript_locations: ["sections/intro.tex:42"] }), "sections/intro.tex:42");
    assert.equal(ui.getTexLocation({ manuscript_locations: [{ file: "src/main.tex", line: 17 }] }), "main.tex:17");

    assert.equal(ui.fieldLabel("journal", "zh"), "期刊");
    assert.equal(ui.fieldLabel("booktitle", "en"), "Booktitle");
    assert.equal(ui.fieldLabel("ENTRYTYPE", "zh"), "条目类型");
    assert.equal(ui.fieldLabel("retraction", "zh"), "撤稿状态");
    assert.equal(ui.fieldLabel("retraction", "en"), "Retraction");
    assert.equal(ui.fieldLabel("custom_field", "zh"), "custom_field");
    assert.doesNotMatch(ui.fieldLabel("custom_field", "en"), /^field\./);
  });

  it("localizes retraction field label and boolean values in 4-column Field Diff rows (zh and en)", () => {
    const retractedRef = {
      key: "retracted2023",
      status: "ERROR",
      retracted: true,
      bib_title: "Retracted Study",
      checks: {
        title: { state: "matched", input_value: "Retracted Study", source_value: "Retracted Study" },
        retraction: {
          state: "mismatch",
          input_value: false,
          source_value: "Retraction Note: Data integrity issues",
        },
      },
    };

    const zhRow = ui.buildFieldDiffRows(retractedRef, "zh").find((r) => r.field === "retraction");
    assert.equal(zhRow.label, "撤稿状态");
    assert.equal(zhRow.inputValue, "未提供");
    assert.equal(zhRow.sourceValue, "Retraction Note: Data integrity issues");
    assert.equal(zhRow.stateLabel, "不一致");

    const enRow = ui.buildFieldDiffRows(retractedRef, "en").find((r) => r.field === "retraction");
    assert.equal(enRow.label, "Retraction");
    assert.equal(enRow.inputValue, ui.getText("field.empty", "en"));
    assert.equal(enRow.sourceValue, "Retraction Note: Data integrity issues");
    assert.equal(enRow.stateLabel, "Mismatch");

    const boolTrueRef = {
      key: "ret_true",
      checks: { retraction: { state: "mismatch", input_value: false, source_value: true } },
    };
    const zhTrue = ui.buildFieldDiffRows(boolTrueRef, "zh").find((r) => r.field === "retraction");
    const enTrue = ui.buildFieldDiffRows(boolTrueRef, "en").find((r) => r.field === "retraction");
    assert.equal(zhTrue.sourceValue, "已撤稿");
    assert.equal(enTrue.sourceValue, "Retracted");
  });

  it("routes unified quick-fetch specs across arXiv, OpenReview, and direct PDF URLs", () => {
    assert.deepEqual(ui.parseQuickFetchSpec("2612.13684"), {
      kind: "arxiv",
      field: "arxiv_id",
      value: "2612.13684",
    });
    assert.deepEqual(ui.parseQuickFetchSpec("https://arxiv.org/abs/2612.13684v1"), {
      kind: "arxiv",
      field: "arxiv_id",
      value: "https://arxiv.org/abs/2612.13684v1",
    });
    assert.deepEqual(ui.parseQuickFetchSpec("openreview:abc123_X"), {
      kind: "openreview",
      field: "openreview_id",
      value: "openreview:abc123_X",
    });
    assert.deepEqual(ui.parseQuickFetchSpec("https://openreview.net/forum?id=xyz987"), {
      kind: "openreview",
      field: "openreview_id",
      value: "https://openreview.net/forum?id=xyz987",
    });
    assert.deepEqual(ui.parseQuickFetchSpec("https://aclanthology.org/2024.acl-long.1.pdf"), {
      kind: "pdf_url",
      field: "pdf_url",
      value: "https://aclanthology.org/2024.acl-long.1.pdf",
    });
    assert.equal(ui.parseQuickFetchSpec("   "), null);
  });

  it("maps preview source_kind (arxiv_bib, arxiv_bbl, arxiv_pdf, openreview_pdf, remote_pdf, grobid) cleanly", () => {
    const bibZh = ui.sourceKindInfo("arxiv_bib", "zh");
    assert.deepEqual(bibZh, { kind: "arxiv_bib", label: "arXiv 源码 .bib", tone: "source" });
    const bblZh = ui.sourceKindInfo("arxiv_bbl", "zh");
    assert.deepEqual(bblZh, { kind: "arxiv_bbl", label: "arXiv 源码 .bbl", tone: "source" });
    const pdfZh = ui.sourceKindInfo("arxiv_pdf", "zh");
    assert.deepEqual(pdfZh, { kind: "arxiv_pdf", label: "arXiv PDF 回退", tone: "fallback" });
    const orZh = ui.sourceKindInfo("openreview_pdf", "zh");
    assert.deepEqual(orZh, { kind: "openreview_pdf", label: "OpenReview PDF", tone: "fallback" });
    const remZh = ui.sourceKindInfo("remote_pdf", "zh");
    assert.deepEqual(remZh, { kind: "remote_pdf", label: "远程 PDF", tone: "fallback" });
    const remEn = ui.sourceKindInfo("remote_pdf", "en");
    assert.deepEqual(remEn, { kind: "remote_pdf", label: "Remote PDF", tone: "fallback" });
    const grobidEn = ui.sourceKindInfo("grobid", "en");
    assert.deepEqual(grobidEn, { kind: "grobid", label: "GROBID Parsed", tone: "source" });

    assert.equal(ui.sourceKindInfo("", "zh"), null);
    assert.equal(ui.sourceKindInfo("unknown_kind", "en"), null);
    assert.equal(ui.getText("arxiv.fetch", "zh"), "拉取并预览");
    assert.equal(ui.getText("arxiv.fetch", "en"), "Fetch & Preview");
  });

  it("formats duplicate citation groups, claim consistency checks, and v1->v2 convergence summaries cleanly", () => {
    const dups = ui.formatDuplicateGroups(
      [
        { group_id: "d1", keys: ["vaswani2017", "attention2017"], canonical_key: "vaswani2017", match_basis: "arxiv", title: "Attention Is All You Need" },
        { group_id: "ignored", keys: ["solo"], canonical_key: "solo", match_basis: "doi" },
      ],
      "zh"
    );
    assert.equal(dups.length, 1);
    assert.equal(dups[0].basisLabel, "相同 arXiv");
    assert.equal(dups[0].canonicalKey, "vaswani2017");

    const claimItems = ui.normalizeClaimItems(
      {
        mode: "llm",
        items: [
          {
            key: "he2016",
            verdict: "SUPPORTED",
            claim_quote: "ResNet uses skip connections to ease training.",
            abstract_quote: "We present a residual learning framework to ease the training of networks.",
            grounding_verified: true,
            file: "main.tex",
            line: 51,
          },
          {
            key: "he2016",
            verdict: "UNVERIFIED",
            claim_quote: "Claims 99% accuracy on Mars.",
            abstract_quote: "Fabricated quote.",
            flags: ["GROUNDING_FAILED"],
          },
          {
            key: "he2016",
            verdict: "NO_CONTEXT",
            claim_quote: "",
            abstract_quote: "Abstract text present but no manuscript context.",
            grounding_verified: false,
          },
        ],
      },
      "he2016",
      "en"
    );
    assert.equal(claimItems.length, 3);
    assert.equal(claimItems[0].verdictTone, "supported");
    assert.equal(claimItems[0].grounded, true);
    assert.equal(claimItems[1].groundingFailed, true);
    assert.equal(claimItems[1].grounded, false);
    assert.equal(claimItems[2].verdictLabel, "No In-Text Context");
    assert.equal(claimItems[2].grounded, false);
    assert.equal(claimItems[2].groundingFailed, false);

    const jobPayload = ui.buildJobPayload({
      filename: "arxiv:2612.13684v1",
      entries: [{ ID: "he2016", title: "Deep Residual Learning" }],
      diagnostics: [],
      rawBib: "@article{he2016, title={Deep Residual Learning}}",
      citationContexts: { he2016: [{ file: "main.tex", line: 42, sentence: "We follow ResNet." }] },
      sourceKind: "arxiv_bbl",
      settings: { lang: "zh" },
    });
    assert.deepEqual(jobPayload.citation_contexts, {
      he2016: [{ file: "main.tex", line: 42, sentence: "We follow ResNet." }],
    });
    assert.equal(jobPayload.source_kind, "arxiv_bbl");

    const convZh = ui.formatConvergenceSummary(
      {
        before_risk_counts: { high: 2, medium: 1 },
        after_risk_counts: { high: 0, medium: 0 },
        resolved_keys: ["k1", "k2", "k3"],
      },
      "zh"
    );
    assert.equal(convZh, "较上一轮：高优先级复核 2→0 · 重点复核 1→0 · 已解决 3 条");

    const convEn = ui.formatConvergenceSummary(
      {
        before_risk_counts: { high: 2, medium: 1 },
        after_risk_counts: { high: 0, medium: 0 },
        resolved_keys: ["k1", "k2", "k3"],
      },
      "en"
    );
    assert.equal(convEn, "vs. previous: High priority 2→0 · Needs review 1→0 · 3 resolved");
  });
});

describe("CiteSieve Web Workbench — HTML & CSS Structural Audits", () => {
  const html = fs.readFileSync(HTML_PATH, "utf8");
  const css = fs.readFileSync(CSS_PATH, "utf8");
  const js = fs.readFileSync(JS_PATH, "utf8");

  it("has zero external CDN links, zero ad scripts, and zero inline style attributes (strict CSP)", () => {
    const combined = `${html}\n${css}`;
    assert.doesNotMatch(combined, /https?:\/\/(?:cdn\.|unpkg\.|cdnjs\.|fonts\.googleapis\.|pagead)/i);
    assert.doesNotMatch(html, /<script[^>]+src=["']https?:/i);
    assert.doesNotMatch(html, /<link[^>]+href=["']https?:/i);
    assert.doesNotMatch(html, /\sstyle=["']/i, "index.html must not contain inline style attributes under CSP style-src 'self'");
  });

  it("removes Pi mode default, 230px sidebar, and overlapping intro-stamp", () => {
    assert.doesNotMatch(html, /pi-runtime|execution-mode/i);
    assert.doesNotMatch(css, /\.sidebar\s*\{/);
    assert.doesNotMatch(html, /intro-stamp/);
    assert.doesNotMatch(css, /intro-stamp/);
  });

  it("includes updated format badge, unified quick import, duplicates pill, auto-enrich drawer, claim check, convergence badge, GROBID setting, and exports", () => {
    assert.ok(html.includes("ZIP · BIB · BBL · PDF · arXiv · OpenReview"), "Missing updated format badge");
    assert.match(html, /id="file-input"[^>]*accept="[^"]*\.bbl/, "file-input must accept .bbl");
    assert.ok(html.includes('id="arxiv-quick-form"'), "Missing unified quick import form");
    assert.ok(html.includes('id="arxiv-id-input"'), "Missing unified quick import input");
    assert.ok(html.includes('id="arxiv-fetch-btn"'), "Missing unified quick fetch button");
    assert.ok(html.includes('id="preview-source-kind"'), "Missing Step 2 source_kind badge");
    assert.ok(html.includes('id="duplicates-drawer"'), "Missing duplicates collapsible pill");
    assert.ok(html.includes('id="toggle-enrich-btn"'), "Missing Enrich .bib toggle button");
    assert.ok(html.includes('id="enrich-drawer"'), "Missing Enrich .bib drawer");
    assert.ok(html.includes('id="enrich-venue-style"'), "Missing venue style select");
    assert.ok(html.includes('id="run-enrich-btn"'), "Missing enrich preview button");
    assert.ok(html.includes('id="download-enriched-bib-btn"'), "Missing download enriched .bib button");
    assert.ok(html.includes('id="download-enriched-patch-btn"'), "Missing download enriched .patch button");
    assert.ok(html.includes('id="run-convergence-badge"'), "Missing v1->v2 convergence badge");
    assert.ok(html.includes('id="setting-grobid-url"'), "Missing GROBID URL setting input");
    assert.ok(js.includes("/enrich"), "Missing /api/jobs/<id>/enrich endpoint wiring");
    assert.ok(js.includes("/claims"), "Missing /api/jobs/<id>/claims endpoint wiring");
    assert.ok(js.includes("/compare/"), "Missing /api/jobs/<id>/compare/<other> endpoint wiring");
    for (const risk of ["high", "medium", "low", "unknown", "none"]) {
      assert.ok(html.includes(`data-risk="${risk}"`), `Missing triage card for risk=${risk}`);
    }
    const disclaimerMatches = html.match(/id="single-disclaimer"/g) || [];
    assert.equal(disclaimerMatches.length, 1, "Disclaimer must appear exactly once");
    const cardFnStart = js.indexOf("function buildReferenceCard");
    const cardFnEnd = js.indexOf("function buildInvestigationBox");
    assert.ok(cardFnStart > 0 && cardFnEnd > cardFnStart);
    assert.doesNotMatch(
      js.slice(cardFnStart, cardFnEnd),
      /triage\.disclaimer/,
      "Disclaimer must not be repeated inside cards"
    );

    for (const exportId of [
      "export-html-btn",
      "export-md-btn",
      "export-bib-btn",
      "export-patch-btn",
      "export-csv-btn",
      "export-json-btn",
    ]) {
      assert.ok(html.includes(`id="${exportId}"`), `Missing export control ${exportId}`);
    }
    assert.ok(html.includes('id="check-health-btn"'), "Missing source health check button");
    assert.ok(html.includes('id="main-tex-select"'), "Missing interactive main .tex dropdown");
    assert.ok(html.includes('id="collapse-preprint-drift"'), "Missing preprint +-1yr toggle");
    assert.ok(html.includes('id="lang-toggle"'), "Missing bilingual toggle");
  });

  it("enforces CJK sans-serif font stack, proper disabled cursor, nowrap buttons, stacked revision choices, and mobile vertical cards", () => {
    assert.ok(css.includes('"PingFang SC"'));
    assert.ok(css.includes('"Noto Sans CJK SC"'));
    assert.ok(css.includes('"Source Han Sans SC"'));
    assert.ok(css.includes('"Microsoft YaHei"'));

    assert.doesNotMatch(css, /button:disabled\s*\{[^}]*cursor:\s*wait/i);
    assert.match(css, /button:disabled\s*\{[^}]*cursor:\s*not-allowed/i);

    assert.match(css, /\.btn\s*\{[^}]*white-space:\s*nowrap/i);
    assert.match(css, /\.revision-choice\s*\{[^}]*flex-direction:\s*column/i);

    const mobileIdx = css.indexOf("@media (max-width: 760px)");
    assert.ok(mobileIdx > 0, "Missing 760px mobile media query");
    const mobileCss = css.slice(mobileIdx);
    assert.match(mobileCss, /\.preview-table[\s\S]*display:\s*block/);
    assert.match(mobileCss, /\.preview-table\s+thead\s*\{[^}]*display:\s*none/);
    assert.match(mobileCss, /\.triage-grid\s*\{[^}]*flex-wrap:\s*wrap/);
    assert.match(mobileCss, /\.toolbar-search-wrap\s*\{[^}]*flex:\s*1\s+1\s+100%/);
    assert.match(mobileCss, /\.arxiv-input\s*\{[^}]*flex:\s*0\s+0\s+auto/);
    assert.match(mobileCss, /\.claim-compare-grid\s*\{[^}]*grid-template-columns:\s*1fr/);
    assert.match(mobileCss, /\.dup-popover\s*\{[^}]*position:\s*static/);
    assert.match(css, /\.ref-title\s*\{[^}]*overflow-wrap:\s*anywhere/);
  });

  it("parses RFC 5987 UTF-8 Chinese and plain ASCII Content-Disposition filenames safely", () => {
    const encodedZh = encodeURIComponent("我的论文-report.md");
    const rfc5987 = `attachment; filename="citesieve-export.md"; filename*=UTF-8''${encodedZh}`;
    assert.equal(ui.parseContentDispositionFilename(rfc5987, "fallback.md"), "我的论文-report.md");

    const plain = 'attachment; filename="arxiv-2612.13684v1-report.html"';
    assert.equal(
      ui.parseContentDispositionFilename(plain, "fallback.html"),
      "arxiv-2612.13684v1-report.html",
    );

    assert.equal(ui.parseContentDispositionFilename("", "fallback.csv"), "fallback.csv");
  });
});

describe("Evidence highlights", () => {
  it("preserves exact text and highlights a changed Chinese negation", () => {
    const row = {
      inputValue: "方法有显著影响", sourceValue: "方法无显著影响",
      field: "title", state: "mismatch",
    };
    assert.deepEqual(ui.fieldDifference(row), [["方法", "有", "显著影响"], ["方法", "无", "显著影响"]]);
    assert.equal(ui.fieldDifference({ ...row, state: "match" })[0][1], "");
  });

  it("keeps added words, punctuation and author lists intact", () => {
    const diff = ui.fieldDifference({
      inputValue: "Deep residual learning without supervision for image recognition",
      sourceValue: "Deep residual learning for image recognition",
      field: "title", state: "mismatch",
    });
    assert.equal(diff[0][1], "without supervision");
    assert.equal(diff[1][1], "");
    const sample = JSON.parse(fs.readFileSync(path.join(WEB_DIR, "demo.json"), "utf8"));
    const ref = sample.report.references.find((item) => item.key === "devlin2019bert");
    const authors = ui.buildFieldDiffRows(ref).find((row) => row.field === "authors");
    const [input, source] = ui.fieldDifference(authors);
    assert.equal(input.join(""), authors.inputValue);
    assert.equal(source.join(""), authors.sourceValue);
    assert.equal(input[1], "Marcus Vance and Elena Rostova");
    assert.equal(source[1], "Ming-Wei Chang、Kenton Lee");
    assert.doesNotMatch(source[1], /Kristina Toutanova/);
  });
});

it("keeps extraction filters disjoint and clamps the last preview page after deletion", () => {
  const rows = Array.from({ length: 26 }, (_, i) => ({ ID: String(i), _extraction_review: true, _locator_ready: true }));
  rows.push({ ID: "ambiguous", _extraction_review: true }, { ID: "book" });
  rows.push({ ID: "partial", _extraction_review: true, _authors_truncated: true });
  assert.deepEqual(ui.previewWindow(rows, "partial", 0).indices, [28]);
  assert.deepEqual(ui.previewWindow(rows, "locators", 1).indices, [25]);
  assert.deepEqual(ui.previewWindow(rows, "flagged", 0).indices, [26]);
  const merged = ui.mergePreviewRows(rows, 1);
  assert.equal(merged[0]._locator_ready, undefined);
  assert.equal(ui.previewWindow(merged, "locators", 1).page, 0);
  assert.equal(ui.previewWindow(merged, "locators", 1).indices.length, 24);
  assert.equal(ui.previewWindow([], "locators", 2).group, "all");
});

describe("CiteSieve Web Workbench — Optimization Regressions", () => {
  const html = fs.readFileSync(HTML_PATH, "utf8");
  const css = fs.readFileSync(CSS_PATH, "utf8");
  const js = fs.readFileSync(JS_PATH, "utf8");

  it("renders NUMERIC_MISMATCH_HINT with partial/warning tone instead of red contradicted", () => {
    const items = ui.normalizeClaimItems(
      {
        mode: "lexical",
        items: [
          { key: "k1", verdict: "NUMERIC_MISMATCH_HINT", claim_quote: "95%", abstract_quote: "90%" },
          { key: "k1", verdict: "CONTRADICTED", claim_quote: "increases", abstract_quote: "decreases" },
        ],
      },
      "k1",
      "en"
    );
    assert.equal(items[0].verdictTone, "partial");
    assert.equal(items[1].verdictTone, "contradicted");
  });

  it("binds all data-i18n-aria and data-i18n-placeholder keys in both zh and en, adds reduced-motion CSS, and updates demo.json version", () => {
    const demo = JSON.parse(fs.readFileSync(path.join(WEB_DIR, "demo.json"), "utf8"));
    assert.equal(demo.report.run.tool_version, "0.3.0b1");

    const ariaKeys = [...html.matchAll(/data-i18n-aria="([^"]+)"/g)].map((m) => m[1]);
    const phKeys = [...html.matchAll(/data-i18n-placeholder="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(ariaKeys.length >= 18, `Expected >=18 data-i18n-aria bindings, got ${ariaKeys.length}`);
    assert.ok(phKeys.length >= 3, `Expected >=3 data-i18n-placeholder bindings, got ${phKeys.length}`);
    for (const key of [...ariaKeys, ...phKeys]) {
      assert.notEqual(ui.getText(key, "zh"), key, `Missing zh I18N key: ${key}`);
      assert.notEqual(ui.getText(key, "en"), key, `Missing en I18N key: ${key}`);
    }

    assert.match(css, /@media\s*\(\s*prefers-reduced-motion:\s*reduce\s*\)/);
    assert.ok(js.includes("since_version="), "pollJob should pass since_version");
    assert.ok(js.includes("follow_up_done"), "renderTriageStep should render follow_up_done");
    assert.ok(js.includes("base_fingerprint"), "runRevise should pass base_fingerprint");
    assert.ok(js.includes("claim-manual-input"), "claim panel should offer manual citing-sentence textarea fallback");
  });
});
