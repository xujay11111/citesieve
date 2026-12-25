"use strict";

const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const WEB_DIR = path.resolve(__dirname, "../../src/citesieve/web");
const HTML_PATH = path.join(WEB_DIR, "index.html");
const i18n = require(path.join(WEB_DIR, "i18n.js"));
const helpers = require(path.join(WEB_DIR, "helpers.js"));
const ui = require(path.join(WEB_DIR, "app.js"));

function createMockContainer() {
  const children = [];
  const container = {
    children,
    replaceChildren(...nodes) {
      for (const child of children) child.parent = null;
      children.length = 0;
      for (const node of nodes) {
        if (node.parent) node.remove();
        node.parent = container;
        children.push(node);
      }
    },
    insertBefore(node, refNode) {
      if (node.parent) node.remove();
      node.parent = container;
      if (!refNode) {
        children.push(node);
        return node;
      }
      const idx = children.indexOf(refNode);
      if (idx === -1) children.push(node);
      else children.splice(idx, 0, node);
      return node;
    },
  };
  return container;
}

function createMockCardNode(key, sig) {
  const classes = new Set();
  const node = {
    parent: null,
    dataset: { key: String(key), renderSig: String(sig) },
    classList: {
      toggle(name, force) {
        if (force === undefined) {
          if (classes.has(name)) classes.delete(name);
          else classes.add(name);
        } else if (force) {
          classes.add(name);
        } else {
          classes.delete(name);
        }
      },
      contains(name) {
        return classes.has(name);
      },
    },
    // Simulate interactive child state that must survive incremental reconciliation
    detailsOpen: false,
    textareaDraft: "",
    remove() {
      if (!this.parent) return;
      const idx = this.parent.children.indexOf(this);
      if (idx >= 0) this.parent.children.splice(idx, 1);
      this.parent = null;
    },
    replaceWith(nextNode) {
      if (!this.parent) return;
      const parent = this.parent;
      const idx = parent.children.indexOf(this);
      if (idx >= 0) {
        if (nextNode.parent) nextNode.remove();
        nextNode.parent = parent;
        parent.children.splice(idx, 1, nextNode);
        this.parent = null;
      }
    },
  };
  return node;
}

describe("CiteSieve Web Modularization — i18n.js", () => {
  it("enforces strict zh/en key parity, non-empty values, and matching interpolation placeholders", () => {
    const zhKeys = Object.keys(i18n.I18N.zh);
    const enKeys = Object.keys(i18n.I18N.en);
    const zhSet = new Set(zhKeys);
    const enSet = new Set(enKeys);

    assert.ok(zhKeys.length >= 450, `Expected >=450 i18n keys, got ${zhKeys.length}`);
    assert.deepEqual(
      zhKeys.filter((k) => !enSet.has(k)),
      [],
      "Keys present in zh but missing from en"
    );
    assert.deepEqual(
      enKeys.filter((k) => !zhSet.has(k)),
      [],
      "Keys present in en but missing from zh"
    );

    for (const key of zhKeys) {
      assert.ok(String(i18n.I18N.zh[key]).trim().length > 0, `Empty zh string for ${key}`);
      assert.ok(String(i18n.I18N.en[key]).trim().length > 0, `Empty en string for ${key}`);
      const zhVars = [...String(i18n.I18N.zh[key]).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
      const enVars = [...String(i18n.I18N.en[key]).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
      assert.deepEqual(zhVars, enVars, `Interpolation variable mismatch for key "${key}"`);
    }
  });

  it("provides translate(), getText(), getLang(), saveLang(), normalizeLang(), and fieldLabel()", () => {
    assert.equal(i18n.normalizeLang("en-US"), "en");
    assert.equal(i18n.normalizeLang("zh-CN"), "zh");
    assert.equal(i18n.normalizeLang(""), "zh");

    assert.equal(i18n.translate("risk.high", "zh"), "高优先级复核");
    assert.equal(i18n.translate("risk.high", "en"), "High priority");
    assert.equal(i18n.translate("triage.ackProgress", "en", { checked: 3, total: 8 }), "Reviewed 3 / 8");
    assert.equal(i18n.getText("missing.key", "en"), "missing.key");
    assert.equal(i18n.fieldLabel("journal", "zh"), "期刊");
    assert.equal(i18n.fieldLabel("retraction", "en"), "Retraction");

    const store = new Map();
    const mockStorage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
    };
    assert.equal(i18n.getLang(mockStorage), "zh");
    assert.equal(i18n.saveLang("en-GB", mockStorage), "en");
    assert.equal(i18n.getLang(mockStorage), "en");
    store.set("citesieve-lang", "invalid");
    assert.equal(i18n.getLang(mockStorage), "zh");
  });

  it("binds every data-i18n* attribute in index.html to both zh and en", () => {
    const html = fs.readFileSync(HTML_PATH, "utf8");
    const keys = [...html.matchAll(/data-i18n(?:-(?:aria|placeholder))?="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(keys.length >= 150, `Expected >=150 HTML i18n bindings, got ${keys.length}`);
    for (const key of keys) {
      assert.ok(Object.hasOwn(i18n.I18N.zh, key), `Missing zh key referenced by index.html: ${key}`);
      assert.ok(Object.hasOwn(i18n.I18N.en, key), `Missing en key referenced by index.html: ${key}`);
    }
  });
});

describe("CiteSieve Web Modularization — helpers.js & Browser Script Loading", () => {
  it("exports pure state/triage/formatting helpers and re-exports them identically from app.js", () => {
    const expectedHelperExports = [
      "RISK_SORT_ORDER",
      "SAMPLE_BIBTEX",
      "normalizeSourceFailures",
      "affectedKeys",
      "isRetractedReference",
      "normalizeRiskLevel",
      "sortReferencesByRisk",
      "formatSimilarity",
      "sanitizeDisplayText",
      "formatFieldValue",
      "matchesSearch",
      "isBenignPreprintYearDrift",
      "filterReferences",
      "fieldDifference",
      "buildFieldDiffRows",
      "safeHttpUrl",
      "deduplicateReleases",
      "buildRequestHeaders",
      "buildScholarUrl",
      "computeStepStates",
      "previewWindow",
      "mergePreviewRows",
      "formatBibtexEntry",
      "isReferenceAcknowledged",
      "normalizeHealthItems",
      "parseQuickFetchSpec",
      "sourceKindInfo",
      "formatDuplicateGroups",
      "normalizeClaimItems",
      "formatConvergenceSummary",
      "buildJobPayload",
      "getTexLocation",
      "parseContentDispositionFilename",
      "computeReferenceCardSignature",
      "planCardReconciliation",
      "reconcileCardNodes",
    ];
    for (const name of expectedHelperExports) {
      assert.ok(name in helpers, `helpers.js missing export: ${name}`);
      assert.strictEqual(ui[name], helpers[name], `app.js must re-export helpers.${name} identically`);
    }
    assert.strictEqual(ui.I18N, i18n.I18N);
    assert.strictEqual(ui.getText, i18n.getText);
    assert.strictEqual(ui.translate, i18n.translate);
    assert.strictEqual(ui.getLang, i18n.getLang);
    assert.strictEqual(ui.fieldLabel, i18n.fieldLabel);
  });

  it("loads scripts in dependency order in index.html and initializes cleanly in browser-like global scope (zero CommonJS)", () => {
    const html = fs.readFileSync(HTML_PATH, "utf8");
    const scriptSrcs = [...html.matchAll(/<script\s+src="([^"]+)"\s+defer><\/script>/g)].map((m) => m[1]);
    assert.deepEqual(scriptSrcs, [
      "/i18n.js",
      "/review.js",
      "/helpers.js",
      "/batch.js",
      "/pdf.js",
      "/app.js",
    ]);

    const sandbox = {
      URL,
      console,
      setTimeout,
      clearTimeout,
      encodeURIComponent,
      decodeURIComponent,
    };
    sandbox.globalThis = sandbox;
    sandbox.window = sandbox;
    const context = vm.createContext(sandbox);

    for (const srcPath of scriptSrcs) {
      const code = fs.readFileSync(path.join(WEB_DIR, srcPath.replace(/^\//, "")), "utf8");
      vm.runInContext(code, context, { filename: srcPath });
    }

    assert.ok(context.CiteSieveI18n, "Browser global CiteSieveI18n missing");
    assert.ok(context.CiteSieveHelpers, "Browser global CiteSieveHelpers missing");
    assert.ok(context.CiteSieveBatch, "Browser global CiteSieveBatch missing");
    assert.ok(context.CiteSievePDF, "Browser global CiteSievePDF missing");
    assert.ok(context.CiteSieveUI, "Browser global CiteSieveUI missing");
    assert.equal(context.CiteSieveI18n.translate("risk.high", "en"), "High priority");
    assert.equal(context.CiteSieveHelpers.safeHttpUrl("https://doi.org/10.1000/xyz"), "https://doi.org/10.1000/xyz");
    assert.equal(context.CiteSieveUI.safeHttpUrl("javascript:alert(1)"), "");
  });
});

describe("CiteSieve Web — Incremental DOM Card Reconciliation", () => {
  const baseRef = {
    key: "devlin2019bert",
    status: "ERROR",
    bib_title: "BERT: Pre-training of Deep Bidirectional Transformers",
    bib_authors: "Jacob Devlin and Marcus Vance",
    bib_year: "2019",
    hallucination_risk: { level: "medium", reasons: ["Author mismatch"] },
    checks: {
      title: { state: "matched", input_value: "BERT", source_value: "BERT" },
      authors: { state: "mismatch", input_value: "Jacob Devlin", source_value: "Jacob Devlin, Ming-Wei Chang" },
    },
  };

  it("computes stable signatures independent of JSON key order and sensitive to every visual state change", () => {
    const reorderedRef = {
      checks: {
        authors: { source_value: "Jacob Devlin, Ming-Wei Chang", input_value: "Jacob Devlin", state: "mismatch" },
        title: { source_value: "BERT", input_value: "BERT", state: "matched" },
      },
      hallucination_risk: { reasons: ["Author mismatch"], level: "medium" },
      bib_year: "2019",
      bib_authors: "Jacob Devlin and Marcus Vance",
      bib_title: "BERT: Pre-training of Deep Bidirectional Transformers",
      status: "ERROR",
      key: "devlin2019bert",
    };

    const baseCtx = {
      lang: "zh",
      jobId: "job-1",
      isAcked: false,
      savingAck: false,
      isExpanded: false,
      inReviewMode: false,
      isDemo: false,
      isPdfJob: false,
      contextCount: 0,
      refFailures: [],
      claimRaw: null,
      investigation: null,
    };

    const sig1 = helpers.computeReferenceCardSignature(baseRef, baseCtx);
    const sig2 = helpers.computeReferenceCardSignature(reorderedRef, baseCtx);
    assert.equal(sig1, sig2, "Key insertion order must not invalidate card signature");

    // Effective ack comes from ctx.isAcked, so stale ref.acknowledged does not spuriously rebuild
    const sigWithRawAck = helpers.computeReferenceCardSignature({ ...baseRef, acknowledged: true }, baseCtx);
    assert.equal(sig1, sigWithRawAck);

    // Every visual state dimension must invalidate the signature
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, lang: "en" }));
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, jobId: "job-2" }));
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, isAcked: true }));
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, savingAck: true }));
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, isExpanded: true }));
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, inReviewMode: true }));
    assert.notEqual(sig1, helpers.computeReferenceCardSignature(baseRef, { ...baseCtx, contextCount: 2 }));
    assert.notEqual(
      sig1,
      helpers.computeReferenceCardSignature(baseRef, {
        ...baseCtx,
        refFailures: [{ key: "devlin2019bert", source: "openalex", kind: "rate_limited" }],
      })
    );
    assert.notEqual(
      sig1,
      helpers.computeReferenceCardSignature(baseRef, {
        ...baseCtx,
        claimRaw: { items: [{ key: "devlin2019bert", verdict: "NO_CONTEXT" }] },
      })
    );
    assert.notEqual(
      sig1,
      helpers.computeReferenceCardSignature(baseRef, {
        ...baseCtx,
        investigation: { key: "devlin2019bert", mode: "deterministic", summary: "Check authors" },
      })
    );
    assert.notEqual(
      sig1,
      helpers.computeReferenceCardSignature({ ...baseRef, status: "OK" }, baseCtx)
    );
  });

  it("skips rebuilding unchanged cards during polling, ack, and claim-check updates (preserving open details & manual textarea)", () => {
    const container = createMockContainer();
    const refA = { ...baseRef, key: "card_a" };
    const refB = { ...baseRef, key: "card_b", status: "OK", hallucination_risk: { level: "none" } };
    const refC = { ...baseRef, key: "card_c", status: "NOT_FOUND", hallucination_risk: { level: "high" } };

    const sigFor = (ref, overrides = {}) =>
      helpers.computeReferenceCardSignature(ref, { lang: "zh", jobId: "j1", ...overrides });

    let buildCount = 0;
    const buildCard = (ref, sig) => {
      buildCount += 1;
      return createMockCardNode(ref.key, sig);
    };

    // Initial render: 3 cards built
    const initial = helpers.reconcileCardNodes(
      container,
      [refA, refB, refC].map((ref) => ({ key: ref.key, ref, sig: sigFor(ref) })),
      { buildCard }
    );
    assert.deepEqual(initial, { reused: 0, rebuilt: 3, removed: 0 });
    assert.equal(buildCount, 3);

    const [nodeA, nodeB, nodeC] = container.children;
    // Simulate user opening <details> and typing in a manual claim-check textarea on card_a
    nodeA.detailsOpen = true;
    nodeA.textareaDraft = "In Section 3 we follow Devlin et al. to pretrain our encoder.";

    // 1. Poll tick with identical signatures: 0 rebuilds, exact DOM node identity preserved
    const pollSame = helpers.reconcileCardNodes(
      container,
      [refA, refB, refC].map((ref) => ({ key: ref.key, ref, sig: sigFor(ref) })),
      { buildCard }
    );
    assert.deepEqual(pollSame, { reused: 3, rebuilt: 0, removed: 0 });
    assert.strictEqual(container.children[0], nodeA);
    assert.strictEqual(container.children[1], nodeB);
    assert.strictEqual(container.children[2], nodeC);
    assert.equal(container.children[0].detailsOpen, true);
    assert.equal(container.children[0].textareaDraft, "In Section 3 we follow Devlin et al. to pretrain our encoder.");

    // 2. Ack update on card_b only: card_a and card_c stay strictly untouched!
    const ackB = helpers.reconcileCardNodes(
      container,
      [
        { key: refA.key, ref: refA, sig: sigFor(refA) },
        { key: refB.key, ref: refB, sig: sigFor(refB, { isAcked: true }) },
        { key: refC.key, ref: refC, sig: sigFor(refC) },
      ],
      { buildCard }
    );
    assert.deepEqual(ackB, { reused: 2, rebuilt: 1, removed: 0 });
    assert.strictEqual(container.children[0], nodeA);
    assert.notStrictEqual(container.children[1], nodeB);
    assert.strictEqual(container.children[2], nodeC);
    assert.equal(container.children[0].detailsOpen, true);

    // 3. Claim-check update on card_c only: card_a keeps its open <details> and textarea draft!
    const updatedNodeB = container.children[1];
    const claimC = helpers.reconcileCardNodes(
      container,
      [
        { key: refA.key, ref: refA, sig: sigFor(refA) },
        { key: refB.key, ref: refB, sig: sigFor(refB, { isAcked: true }) },
        {
          key: refC.key,
          ref: refC,
          sig: sigFor(refC, { claimRaw: { items: [{ key: "card_c", verdict: "SUPPORTED" }] } }),
        },
      ],
      { buildCard }
    );
    assert.deepEqual(claimC, { reused: 2, rebuilt: 1, removed: 0 });
    assert.strictEqual(container.children[0], nodeA);
    assert.strictEqual(container.children[1], updatedNodeB);
    assert.notStrictEqual(container.children[2], nodeC);

    // 4. Reordering + filtering out card_b + inserting card_d: card_a is reused at its new index
    const refD = { ...baseRef, key: "card_d" };
    const reorderAndFilter = helpers.reconcileCardNodes(
      container,
      [
        { key: refD.key, ref: refD, sig: sigFor(refD) },
        { key: refA.key, ref: refA, sig: sigFor(refA) },
      ],
      { buildCard }
    );
    assert.deepEqual(reorderAndFilter, { reused: 1, rebuilt: 1, removed: 2 });
    assert.deepEqual(
      container.children.map((n) => n.dataset.key),
      ["card_d", "card_a"]
    );
    assert.strictEqual(container.children[1], nodeA);
    assert.equal(container.children[1].textareaDraft, "In Section 3 we follow Devlin et al. to pretrain our encoder.");
  });

  it("plans key-order stability and diff ops accurately via planCardReconciliation", () => {
    const planSame = helpers.planCardReconciliation(
      [
        { key: "k1", sig: "s1" },
        { key: "k2", sig: "s2" },
      ],
      [
        { key: "k1", sig: "s1" },
        { key: "k2", sig: "s2-new" },
      ]
    );
    assert.equal(planSame.keyOrderUnchanged, true);
    assert.deepEqual(planSame.reuseKeys, ["k1"]);
    assert.deepEqual(planSame.rebuildKeys, ["k2"]);
    assert.deepEqual(planSame.removeKeys, []);

    const planReordered = helpers.planCardReconciliation(
      [
        { key: "k1", sig: "s1" },
        { key: "k2", sig: "s2" },
      ],
      [
        { key: "k2", sig: "s2" },
        { key: "k3", sig: "s3" },
      ]
    );
    assert.equal(planReordered.keyOrderUnchanged, false);
    assert.deepEqual(planReordered.reuseKeys, ["k2"]);
    assert.deepEqual(planReordered.rebuildKeys, ["k3"]);
    assert.deepEqual(planReordered.removeKeys, ["k1"]);
  });
});
