"use strict";

const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const WEB_DIR = path.resolve(__dirname, "../../src/citeguard/web");
const HTML_PATH = path.join(WEB_DIR, "index.html");
const CSS_PATH = path.join(WEB_DIR, "style.css");
const JS_PATH = path.join(WEB_DIR, "app.js");

const ui = require(JS_PATH);

describe("CiteGuard Web Workbench — Pure Logic", () => {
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

  it("injects X-CiteGuard-Token header accurately and blocks unsafe URL schemes", () => {
    const postHeaders = ui.buildRequestHeaders("tok-secret-123", { json: true });
    assert.equal(postHeaders["X-CiteGuard-Token"], "tok-secret-123");
    assert.equal(postHeaders["Content-Type"], "application/json; charset=utf-8");

    const getHeaders = ui.buildRequestHeaders("tok-secret-123");
    assert.equal(getHeaders["X-CiteGuard-Token"], "tok-secret-123");
    assert.equal(getHeaders["Content-Type"], undefined);

    const anonHeaders = ui.buildRequestHeaders("");
    assert.equal(anonHeaders["X-CiteGuard-Token"], undefined);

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
    assert.equal(ui.getText("risk.high", "zh"), "疑似捏造");
    assert.equal(ui.getText("risk.high", "en"), "Suspected Fabrication");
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
      },
    };
    const items = ui.normalizeHealthItems(health, "en");
    const cr = items.find((i) => i.name === "crossref");
    const oa = items.find((i) => i.name === "openalex");
    const oaKey = items.find((i) => i.name === "OpenAlex Key");
    assert.equal(cr.ok, true);
    assert.ok(cr.detail.includes("118ms"));
    assert.equal(oa.ok, false);
    assert.ok(oa.detail.includes("HTTP 429"));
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
    assert.equal(zhRow.inputValue, "未撤稿");
    assert.equal(zhRow.sourceValue, "Retraction Note: Data integrity issues");
    assert.equal(zhRow.stateLabel, "不一致");

    const enRow = ui.buildFieldDiffRows(retractedRef, "en").find((r) => r.field === "retraction");
    assert.equal(enRow.label, "Retraction");
    assert.equal(enRow.inputValue, "Not retracted");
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

  it("maps preview source_kind (arxiv_bib, arxiv_bbl, arxiv_pdf) and bilingual arXiv quick-import labels cleanly", () => {
    const bibZh = ui.sourceKindInfo("arxiv_bib", "zh");
    assert.deepEqual(bibZh, { kind: "arxiv_bib", label: "arXiv 源码 .bib", tone: "source" });
    const bblZh = ui.sourceKindInfo("arxiv_bbl", "zh");
    assert.deepEqual(bblZh, { kind: "arxiv_bbl", label: "arXiv 源码 .bbl", tone: "source" });
    const pdfZh = ui.sourceKindInfo("arxiv_pdf", "zh");
    assert.deepEqual(pdfZh, { kind: "arxiv_pdf", label: "arXiv PDF 回退", tone: "fallback" });

    const bibEn = ui.sourceKindInfo("arxiv_bib", "en");
    assert.deepEqual(bibEn, { kind: "arxiv_bib", label: "arXiv Source .bib", tone: "source" });
    const bblEn = ui.sourceKindInfo("arxiv_bbl", "en");
    assert.deepEqual(bblEn, { kind: "arxiv_bbl", label: "arXiv Source .bbl", tone: "source" });
    const pdfEn = ui.sourceKindInfo("arxiv_pdf", "en");
    assert.deepEqual(pdfEn, { kind: "arxiv_pdf", label: "arXiv PDF Fallback", tone: "fallback" });

    assert.equal(ui.sourceKindInfo("", "zh"), null);
    assert.equal(ui.sourceKindInfo("unknown_kind", "en"), null);
    assert.equal(ui.getText("arxiv.title", "zh"), "arXiv 论文直查");
    assert.equal(ui.getText("arxiv.title", "en"), "Fetch by arXiv ID");
    assert.equal(ui.getText("arxiv.fetch", "zh"), "拉取并预览");
    assert.equal(ui.getText("arxiv.fetch", "en"), "Fetch & Preview");
  });
});

describe("CiteGuard Web Workbench — HTML & CSS Structural Audits", () => {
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

  it("includes ZIP · BIB · BBL · PDF · TXT · arXiv badge, arXiv quick import, .bbl accept, 5 triage cards, single disclaimer, exports, and health check", () => {
    assert.ok(html.includes("ZIP · BIB · BBL · PDF · TXT · arXiv"), "Missing updated format badge");
    assert.match(html, /id="file-input"[^>]*accept="[^"]*\.bbl/, "file-input must accept .bbl");
    assert.ok(html.includes('id="arxiv-quick-form"'), "Missing arXiv quick import form");
    assert.ok(html.includes('id="arxiv-id-input"'), "Missing arXiv ID input");
    assert.ok(html.includes('id="arxiv-fetch-btn"'), "Missing arXiv fetch button");
    assert.ok(html.includes('id="preview-source-kind"'), "Missing Step 2 source_kind badge");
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
    assert.match(mobileCss, /\.triage-grid\s*\{[^}]*grid-template-columns:\s*1fr/);
    assert.match(mobileCss, /\.toolbar-search-wrap\s*\{[^}]*flex:\s*0\s+0\s+auto/);
    assert.match(mobileCss, /\.arxiv-input\s*\{[^}]*flex:\s*0\s+0\s+auto/);
    assert.match(css, /\.ref-title\s*\{[^}]*overflow-wrap:\s*anywhere/);
  });
});
