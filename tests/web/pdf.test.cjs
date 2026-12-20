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
