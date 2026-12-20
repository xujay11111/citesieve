"use strict";

const { it } = require("node:test");
const assert = require("node:assert/strict");
const review = require("../../src/citesieve/web/review.js");

it("uses the latest direct DOI lookup from both registries", () => {
  const source_trace = ["crossref", "datacite"].map(source => ({ source, outcome: "no_match" }));
  const ref = { bib_doi: "10.1234/a", source_trace };
  assert.equal(review.evidenceFor(ref).action, "identifier");
  for (const outcome of ["failed", "found"]) {
    source_trace.push({ source: "crossref", outcome });
    assert.equal(review.evidenceFor(ref).doiMiss, false);
  }
});

it("asks for version checks on ties and prioritizes retractions", () => {
  const ref = { issue_details: [{ code: "CANDIDATE_AMBIGUOUS" }] };
  assert.equal(review.evidenceFor(ref).action, "ambiguous");
  assert.equal(review.evidenceFor({ ...ref, retracted: true }).action, "retraction");
});

it("groups failures without counting resolved or duplicate keys as pending", () => {
  const items = [{ key: "a", source: "crossref" }, { key: "a", source: "crossref_title" },
    { key: "b", source: "crossref", unresolved: false }];
  const groups = review.groupFailures(items);
  assert.equal(groups.length, 1);
  assert.deepEqual([...groups[0].affected], ["a"]);
  assert.equal(review.evidenceFor({ key: "a" }, items).action, "retry");
  assert.equal(review.evidenceFor({ key: "b" }, items).action, "manual");
});

it("keeps unverified and extraction checks, skips acknowledged and clear items", () => {
  const refs = [{ risk: "high", done: true }, { risk: "unknown" }, { status: "UNVERIFIED" },
    { extraction_review_required: true }, { risk: "none" }];
  assert.deepEqual(review.reviewQueue(refs, r => r.risk || "none", r => r.done), refs.slice(1, 4));
});

it("includes every retraction marker even when the recorded risk is none", () => {
  const refs = [
    { retracted: true },
    { api_data: { retracted: true } },
    { issue_details: [{ code: "RETRACTED" }] },
    { retracted: true, done: true },
  ];
  const queue = review.reviewQueue(refs, () => "none", r => r.done);
  assert.deepEqual(queue, refs.slice(0, 3));
  assert.deepEqual(review.reviewGroups(queue, () => "none"), {
    priority: queue, unresolved: [], minor: [],
  });
});

it("partitions the review queue by priority, preserving original order and entries", () => {
  const evidence = { source: "crossref", api_data: { title: "A paper" } };
  const refs = Object.freeze([
    { ...evidence, risk: "low" },
    { ...evidence, risk: "medium", status: "UNVERIFIED" },
    { risk: "unknown" },
    { ...evidence, risk: "low", status: "UNVERIFIED" },
    { risk: "high", extraction_review_required: true },
    { ...evidence, risk: "none", extraction_review_required: true },
    { ...evidence, risk: "none", _extraction_review: true },
    { risk: "low", source: "crossref" },
    { ...evidence, risk: "low", status: "NOT_FOUND" },
    { risk: "low", api_data: { source: "arxiv" } },
  ].map(Object.freeze));
  const groups = review.reviewGroups(refs, ref => ref.risk);
  assert.deepEqual(groups.priority, [refs[1], refs[4]]);
  assert.deepEqual(groups.unresolved, [refs[2], refs[3], refs[5], refs[6], refs[7], refs[8]]);
  assert.deepEqual(groups.minor, [refs[0], refs[9]]);
  assert.equal(Object.values(groups).flat().length, refs.length);
});

it("offers field-specific advice for author, version and title variants", () => {
  const ref = { api_data: { source: "crossref" } };
  const expected = {
    AUTHOR_ORDER_VARIANT: "author", AUTHOR_GIVEN_NAME_VARIANT: "author",
    AUTHOR_SPACING_VARIANT: "author", AUTHOR_SPELLING_VARIANT: "author",
    AUTHORS_INCOMPLETE: "author", ARXIV_VERSION_VARIANT: "version",
    ARXIV_VERSION_CHOICE: "version", SOFTWARE_VERSION_MISMATCH: "version",
    SOURCE_VERSION_CONFLICT: "version", TITLE_MINOR_DIFFERENCE: "title",
  };
  for (const [code, action] of Object.entries(expected)) {
    assert.equal(review.evidenceFor({ ...ref, issue_details: [{ code }] }).action, action, code);
  }
  assert.equal(review.evidenceFor({ ...ref, issue_details: [{ code: "AUTHOR_MISMATCH" },
    { code: "YEAR_DIFFERENCE" }] }).action, "author");
});

it("partitions the demo report into its six review items", () => {
  const { report } = require("../../src/citesieve/web/demo.json");
  const riskOf = ref => ref.hallucination_risk.level;
  const queue = review.reviewQueue(report.references, riskOf, () => false);
  const groups = review.reviewGroups(queue, riskOf);
  assert.equal(queue.length, 6);
  assert.deepEqual(Object.values(groups).map(group => group.length), [4, 0, 2]);
});

it("keeps locator evidence searchable and out of copied citations", () => {
  const ui = require("../../src/citesieve/web/app.js");
  const ref = {
    key: "paper", extraction_review_required: true,
    original_fields: { journal: "Phys. Rev. C", volume: "94", pages: "034326", year: "2016" },
    locator_lookup: { state: "conflict", records: [{ title: "Candidate", doi: "10.1234/test", first_page: "064326" }] },
  };
  assert.equal(review.evidenceFor(ref).action, "locator");
  assert.equal(ui.matchesSearch(ref, "064326"), true);
  assert.equal(ui.matchesSearch(ref, "034326"), true);
  assert.match(ui.formatBibtexEntry(ref), /pages = \{034326\}/);
  assert.doesNotMatch(ui.formatBibtexEntry(ref), /064326|Candidate|10\.1234/);
  assert.match(new URL(ui.buildScholarUrl(ref)).searchParams.get("q"), /034326/);
  ref.locator_lookup.state = "failed";
  assert.equal(review.evidenceFor(ref).action, "retry");
});

it("uses actionable evidence ahead of generic retry advice without promoting an unverified link", () => {
  const ui = require("../../src/citesieve/web/app.js");
  const ref = { key: "a", status: "NOT_FOUND", submitted_links: [
    { field: "note", url: "https://github.com/org/pkg", resource: { identifier: "org/pkg", revision: "v1.3" } },
    { field: "note", url: "javascript:alert(1)" },
    { field: "note", url: "https://u:p@example.org/" },
  ] };
  const failures = [{ key: "a", source: "crossref" }];
  assert.equal(review.submittedLinks(ref).length, 1);
  assert.equal(review.evidenceFor(ref, failures).action, "checkLinks");
  assert.equal(review.evidenceFor(ref, failures).source, "");
  assert.equal(ui.matchesSearch(ref, "org/pkg v1.3"), true);
  assert.equal(ui.matchesSearch({ ...ref, api_data: { title: "Found" } }, "v1.3"), false);
  ref.candidates = [{ selection: "rejected_identity", title_similarity: 90, doi: "10.1234/other" }];
  assert.equal(ui.matchesSearch(ref, "10.1234/other"), true);
  assert.equal(review.evidenceFor(ref, failures).action, "nearTitle");
  assert.equal(review.evidenceFor({ ...ref, manual_only: true }).action, "manualOnly");
  assert.equal(review.evidenceFor({ ...ref, retracted: true }).action, "retraction");
});
