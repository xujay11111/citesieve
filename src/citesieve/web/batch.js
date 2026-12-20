"use strict";

(() => {
  const riskLevels = ["high", "medium", "low", "unknown", "none"];
  const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const isActive = (status) => status === "queued" || status === "running";
  const jobPath = (id) => `/api/jobs/${encodeURIComponent(id)}`;
  const emptyCounts = () => Object.fromEntries(riskLevels.map((level) => [level, 0]));

  function createBatchRunner({
    apiJson,
    readFilePayload,
    settings = {},
    onChange = () => {},
    sleep = delay,
  }) {
    let rows = [];
    let running = false;
    let stopping = false;
    let active = null;
    let cancellation = null;

    function getState() {
      return {
        running,
        stopping,
        rows: rows.map((row) => ({
          ...row,
          progress: { ...row.progress },
          riskCounts: { ...row.riskCounts },
          diagnostics: row.diagnostics.map((item) => ({ ...item })),
        })),
      };
    }

    function publish() {
      onChange(getState());
    }

    function cancelActive() {
      if (!active?.jobId || !isActive(active.status)) return Promise.resolve();
      if (!cancellation) {
        const row = active;
        cancellation = apiJson(`${jobPath(row.jobId)}/cancel`, { method: "POST", body: {} })
          .catch((error) => {
            row.error = error.message || String(error);
            publish();
          });
      }
      return cancellation;
    }

    function stop() {
      if (!running) return Promise.resolve();
      if (stopping) return cancelActive();
      stopping = true;
      for (const row of rows) {
        if (row.status === "pending") {
          row.status = "cancelled";
          row.reason = "stopped";
        }
      }
      publish();
      return cancelActive();
    }

    function applySnapshot(row, snapshot) {
      row.status = snapshot.status;
      if (snapshot.progress) row.progress = { ...row.progress, ...snapshot.progress };
      if (snapshot.error) row.error = snapshot.error;
      const report = snapshot.report;
      if (report?.summary?.risk_counts) {
        row.riskCounts = { ...emptyCounts(), ...report.summary.risk_counts };
      }
      if (Array.isArray(report?.diagnostics)) row.diagnostics = report.diagnostics;
      publish();
    }

    async function poll(row, snapshot) {
      applySnapshot(row, snapshot);
      let failures = 0;
      while (isActive(row.status)) {
        if (stopping) await cancelActive();
        await sleep(failures ? Math.min(8000, 1000 * 2 ** (failures - 1)) : 900);
        let next;
        try {
          next = await apiJson(jobPath(row.jobId));
          failures = 0;
        } catch (error) {
          if ((error.status && error.status < 500) || failures >= 5) throw error;
          failures += 1;
          continue;
        }
        applySnapshot(row, next);
      }
    }

    function stopBeforeStartingJob(row) {
      if (!stopping) return false;
      row.status = "cancelled";
      row.reason = "stopped";
      return true;
    }

    async function audit(file, row, batchSettings) {
      row.status = "previewing";
      publish();
      const payload = { ...await readFilePayload(file) };
      if (stopBeforeStartingJob(row)) return;
      if (batchSettings.grobid_url) payload.grobid_url = batchSettings.grobid_url;
      if (batchSettings.provider?.enabled) payload.provider = batchSettings.provider;
      const preview = await apiJson("/api/preview", { method: "POST", body: payload });
      row.diagnostics = Array.isArray(preview.diagnostics) ? preview.diagnostics : [];
      const entries = Array.isArray(preview.entries) ? preview.entries : [];
      row.progress.total = entries.length;
      if (stopBeforeStartingJob(row)) return;
      const needsReview =
        preview.extraction_review_required ||
        entries.some((entry) => entry._extraction_review) ||
        row.diagnostics.some((item) => item.code === "MULTIPLE_MAIN_TEX");
      if (needsReview) {
        row.status = "skipped";
        row.reason = "extraction_review_required";
        return;
      }
      if (!entries.length) {
        row.status = "failed";
        row.reason = "no_entries";
        return;
      }
      row.status = "queued";
      publish();
      if (stopBeforeStartingJob(row)) return;
      const body = {
        filename: preview.filename || row.filename,
        entries: entries.map((entry, index) => ({
          ...entry,
          ID: String(entry.ID || "").trim() ? entry.ID : `ref_${index + 1}`,
          ENTRYTYPE: String(entry.ENTRYTYPE || "").trim() ? entry.ENTRYTYPE : "article",
          _extraction_review: false,
        })),
        diagnostics: row.diagnostics,
        raw_bib: preview.raw_bib ?? null,
        settings: batchSettings,
      };
      if (preview.citation_contexts) body.citation_contexts = preview.citation_contexts;
      if (preview.source_kind) body.source_kind = preview.source_kind;
      const response = await apiJson("/api/jobs", { method: "POST", body });
      const snapshot = response.job || response;
      row.jobId = snapshot.id || response.id;
      if (!row.jobId) throw new Error("Audit job response did not include an ID");
      await poll(row, { ...snapshot, status: snapshot.status || "running" });
    }

    async function start(files) {
      if (running) throw new Error("A batch audit is already running");
      const queue = Array.from(files);
      const batchSettings = typeof settings === "function" ? settings() : settings;
      rows = queue.map((file) => ({
        filename: file.name,
        status: "pending",
        progress: { checked: 0, total: 0, phase: "" },
        riskCounts: emptyCounts(),
        diagnostics: [],
        error: "",
        reason: "",
        jobId: null,
      }));
      running = true;
      stopping = false;
      try {
        publish();
        for (const [index, file] of queue.entries()) {
          if (stopping) break;
          const row = rows[index];
          active = row;
          cancellation = null;
          try {
            await audit(file, row, batchSettings);
          } catch (error) {
            if (row.jobId || !stopBeforeStartingJob(row)) {
              row.status = "failed";
              row.error = error.message || String(error);
            }
          }
          active = null;
          publish();
        }
      } finally {
        running = false;
        stopping = false;
        publish();
      }
      return getState();
    }

    return { start, stop, getState };
  }

  const batch = { createBatchRunner };
  if (typeof window !== "undefined") window.CiteSieveBatch = batch;
  if (typeof module !== "undefined" && module.exports) module.exports = batch;
})();
