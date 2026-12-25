"use strict";
const { it } = require("node:test");
const assert = require("node:assert/strict");
const { matchedItems } = require("../../src/citesieve/web/pdf.js");

it("locates normalized text across PDF spans without unrelated lines", () => {
  const parts = ["Heading", "The eﬀect of hy-", "phenation. 2025", "Other paper"].map(str => ({ str }));
  assert.deepEqual(matchedItems(parts, "The effect of hyphenation, 2025"), parts.slice(1, 3));
  assert.deepEqual(matchedItems([...parts, ...parts], "The effect of hyphenation, 2025"), []);
  assert.deepEqual(matchedItems(parts, "2025"), []);
  assert.deepEqual(matchedItems(parts, "The effect of hyphenation, 2026"), []);
});

it("falls back to multi-anchor token matching (author + year + title prefix) when exact unique match fails", () => {
  const parts = [
    "Page 12 Running Header",
    "K. He, X. Zhang, S. Ren, and J. Sun.",
    "Deep Residual Learning for Image",
    "[Column Break Noise]",
    "Recognition. CVPR 2016.",
    "Other Reference 2020.",
  ].map((str) => ({ str }));
  const ref = {
    bib_title: "Deep Residual Learning for Image Recognition",
    bib_authors: "Kaiming He and Xiangyu Zhang",
    bib_year: "2016",
    raw_reference: "He et al. Deep Residual Learning for Image Recognition. CVPR 2016.",
  };
  // Without refMeta, exact full-string match fails due to column-break noise
  assert.deepEqual(matchedItems(parts, ref.raw_reference), []);
  // With refMeta, multi-anchor fallback highlights the reference span cleanly
  const matched = matchedItems(parts, ref.raw_reference, ref);
  assert.ok(matched.length >= 2);
  assert.ok(matched.some((item) => item.str.includes("Deep Residual Learning")));
  assert.ok(matched.some((item) => item.str.includes("2016")));
  assert.ok(!matched.some((item) => item.str.includes("Other Reference")));
});
