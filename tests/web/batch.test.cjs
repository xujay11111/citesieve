const test = require("node:test");
const assert = require("node:assert/strict");
const { createBatchRunner } = require("../../src/citesieve/web/batch.js");

const file = (name) => ({ name });
const readFilePayload = async ({ name }) => ({ filename: name, content: "bib", format: "bib" });
const sleep = async () => {};

test("runs each eligible file in order and retains summaries across skips and failures", async () => {
  const calls = [];
  const changes = [];
  const options = { lang: "zh", grobid_url: "http://example.test", provider: { enabled: true } };
  const diagnostic = { code: "DUPLICATE_KEY", message: "Duplicate key" };
  let polls = 0;
  const runner = createBatchRunner({
    readFilePayload,
    settings: () => options,
    sleep,
    onChange: (state) => changes.push(state),
    apiJson: async (path, { method = "GET", body } = {}) => {
      calls.push([path, method, body?.filename]);
      if (path === "/api/preview") {
        assert.equal(body.grobid_url, options.grobid_url);
        assert.equal(body.provider.enabled, true);
        if (body.filename === "broken.bib") throw new Error("Preview failure");
        if (body.filename === "empty.bib") return { entries: [], diagnostics: [diagnostic] };
        if (body.filename === "project.zip") {
          return { entries: [], diagnostics: [{ code: "MULTIPLE_MAIN_TEX" }] };
        }
        if (body.filename === "paper.pdf") {
          return { entries: [{ ID: "pdf" }], extraction_review_required: true };
        }
        return { entries: [{}], diagnostics: [diagnostic], raw_bib: "bib", source_kind: "bib" };
      }
      if (path === "/api/jobs") {
        assert.deepEqual(body.entries, [{ ID: "ref_1", ENTRYTYPE: "article", _extraction_review: false }]);
        assert.deepEqual(body.settings, options);
        assert.deepEqual(body.diagnostics, [diagnostic]);
        assert.equal(body.raw_bib, "bib");
        assert.equal(body.source_kind, "bib");
        return { job: { id: "job/id", status: "queued" } };
      }
      assert.equal(path, "/api/jobs/job%2Fid");
      polls += 1;
      if (polls === 1) throw Object.assign(new Error("Temporary failure"), { status: 503 });
      if (polls === 2) return { status: "running", progress: { checked: 0, total: 1, phase: "follow_up" } };
      return {
        status: "completed",
        progress: { checked: 1, total: 1 },
        report: { summary: { risk_counts: { high: 1 } }, diagnostics: [diagnostic] },
      };
    },
  });

  const final = await runner.start(["paper.pdf", "broken.bib", "empty.bib", "ok.bib", "project.zip"].map(file));
  assert.deepEqual(calls.map(([path, method, name]) => [path, name]), [
    ["/api/preview", "paper.pdf"],
    ["/api/preview", "broken.bib"],
    ["/api/preview", "empty.bib"],
    ["/api/preview", "ok.bib"],
    ["/api/jobs", "ok.bib"],
    ["/api/jobs/job%2Fid", undefined],
    ["/api/jobs/job%2Fid", undefined],
    ["/api/jobs/job%2Fid", undefined],
    ["/api/preview", "project.zip"],
  ]);
  assert.deepEqual(final.rows.map(({ status }) => status), ["skipped", "failed", "failed", "completed", "skipped"]);
  assert.equal(final.rows[0].reason, "extraction_review_required");
  assert.equal(final.rows[1].error, "Preview failure");
  assert.equal(final.rows[2].reason, "no_entries");
  assert.equal(final.rows[4].reason, "extraction_review_required");
  assert.deepEqual(final.rows[3].riskCounts, { high: 1, medium: 0, low: 0, unknown: 0, none: 0 });
  assert.deepEqual(final.rows[3].diagnostics, [diagnostic]);
  assert.ok(changes.some(({ rows }) => rows[3].progress.phase === "follow_up"));
  assert.equal(final.running, false);
});

test("cancels an audit created while a stop is pending and skips the remaining files", async () => {
  const calls = [];
  let runner;
  let stop;
  runner = createBatchRunner({
    readFilePayload,
    sleep,
    apiJson: async (path) => {
      calls.push(path);
      if (path === "/api/preview") return { entries: [{ ID: "one" }] };
      if (path === "/api/jobs") {
        stop = runner.stop();
        return { id: "one", status: "queued" };
      }
      if (path.endsWith("/cancel")) return {};
      return { status: "cancelled" };
    },
  });
  const final = await runner.start([file("one.bib"), file("two.bib")]);
  await stop;
  assert.deepEqual(calls, ["/api/preview", "/api/jobs", "/api/jobs/one/cancel", "/api/jobs/one"]);
  assert.deepEqual(final.rows.map(({ status }) => status), ["cancelled", "cancelled"]);
  assert.equal(final.running, false);
});

test("stopping during extraction never creates a job", async () => {
  const calls = [];
  let finishPreview;
  let startPreview;
  const previewStarted = new Promise((resolve) => { startPreview = resolve; });
  const runner = createBatchRunner({
    readFilePayload,
    sleep,
    apiJson: async (path) => {
      calls.push(path);
      startPreview();
      return new Promise((resolve) => { finishPreview = resolve; });
    },
  });
  const pending = runner.start([file("one.bib"), file("two.bib")]);
  await previewStarted;
  await runner.stop();
  finishPreview({ entries: [{ ID: "one" }] });
  const final = await pending;
  assert.deepEqual(calls, ["/api/preview"]);
  assert.deepEqual(final.rows.map(({ status }) => status), ["cancelled", "cancelled"]);
});
