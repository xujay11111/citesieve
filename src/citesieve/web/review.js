"use strict";

/* Derive review actions from evidence already present in the report.
   No query, change to source metadata or risk reclassification happens here. */
const CiteSieveReview = (() => {
  const registryNames = new Map(Object.entries({
    crossref: "Crossref", crossref_bibliographic: "Crossref", datacite: "DataCite", datacite_arxiv: "DataCite",
    arxiv: "arXiv", arxiv_history: "arXiv", arxiv_version_html: "arXiv",
    arxiv_abstract_html: "arXiv", openalex: "OpenAlex", openreview: "OpenReview",
    acl_anthology: "ACL Anthology", europe_pmc: "Europe PMC", dblp: "DBLP",
    openlibrary: "Open Library", semantic_scholar: "Semantic Scholar",
    github: "GitHub", github_citation: "GitHub", webpage: "Web",
  }));

  function sourceName(name) {
    const raw = String(name || "");
    const key = raw.toLowerCase().replace(/_(?:expanded_)?title$/, "");
    return registryNames.get(key) || raw;
  }

  function isRetracted(ref) {
    return Boolean(ref.retracted || ref.api_data?.retracted ||
      (ref.issue_details || []).some((item) => item?.code === "RETRACTED"));
  }

  function evidenceSource(ref) {
    return ref.api_data ? sourceName(ref.source || ref.api_data.source) : "";
  }

  function reviewQueue(sortedRefs, riskOf, acknowledged) {
    return sortedRefs.filter((ref) => {
      if (acknowledged(ref)) return false;
      return isRetracted(ref) || riskOf(ref) !== "none" ||
        ["UNVERIFIED", "NOT_FOUND", "ERROR"].includes(ref.status) ||
        Boolean(ref.extraction_review_required || ref._extraction_review);
    });
  }

  function reviewGroups(queue, riskOf) {
    const groups = { priority: [], unresolved: [], minor: [] };
    for (const ref of queue) {
      const risk = riskOf(ref);
      if (isRetracted(ref) || risk === "high" || risk === "medium") {
        groups.priority.push(ref);
      } else if (risk === "unknown" || ["UNVERIFIED", "NOT_FOUND"].includes(ref.status) ||
                 !evidenceSource(ref) || ref.extraction_review_required || ref._extraction_review) {
        groups.unresolved.push(ref);
      } else {
        groups.minor.push(ref);
      }
    }
    return groups;
  }

  function groupFailures(failures) {
    const groups = new Map();
    for (const item of failures) {
      if (!item) continue;
      const source = sourceName(item.source);
      const kind = item.kind || "source_failure";
      const groupKey = JSON.stringify([source, kind]);
      if (!groups.has(groupKey)) {
        groups.set(groupKey, { source, kind, keys: new Set(), affected: new Set(), reasons: new Set() });
      }
      const group = groups.get(groupKey);
      if (item.key) {
        group.keys.add(item.key);
        if (item.unresolved !== false) group.affected.add(item.key);
      }
      const reason = typeof item === "string" ? item : item.reason || item.error || item.message;
      if (reason) group.reasons.add(reason);
    }
    return [...groups.values()].sort((a, b) => b.affected.size - a.affected.size || b.keys.size - a.keys.size);
  }

  function submittedLinks(ref) {
    if (ref.api_data || !["UNVERIFIED", "NOT_FOUND"].includes(ref.status) ||
        !Array.isArray(ref.submitted_links)) return [];
    return ref.submitted_links.filter(link => {
      if (!["note", "howpublished"].includes(link?.field) || typeof link.url !== "string") return false;
      try {
        const url = new URL(link.url);
        return url.protocol === "https:" && !url.username && !url.password;
      } catch { return false; }
    });
  }

  function rejectedCandidates(ref) {
    const unresolved = !ref.api_data && ["UNVERIFIED", "NOT_FOUND"].includes(ref.status);
    return (ref.candidates || []).filter((item) =>
      item.selection === "rejected_year_author_conflict" ||
      (unresolved && item.selection === "rejected_identity" && item.title_similarity >= 90));
  }

  function evidenceFor(ref, failures = []) {
    const trace = Array.isArray(ref.source_trace) ? ref.source_trace : [];
    const latest = new Map(trace.filter(Boolean).map((item) => [item.source, item.outcome]));
    const doi = ref.bib_doi || ref.original_fields?.doi;
    const doiMiss = Boolean(doi && latest.get("crossref") === "no_match" && latest.get("datacite") === "no_match");
    const codes = new Set((ref.issue_details || []).map((i) => i?.code));
    const source = evidenceSource(ref);
    const affected = [...new Set(failures.filter((f) => f?.key === ref.key && f.unresolved !== false)
      .map((f) => sourceName(f.source)).filter(Boolean))];
    let action = "fields";
    if (isRetracted(ref)) action = "retraction";
    else if (ref.manual_only) action = "manualOnly";
    else if (ref.locator_lookup) action = ref.locator_lookup.state === "failed" ? "retry" :
      ref.locator_lookup.records?.length ? "locator" : "manual";
    else if (doiMiss || codes.has("ARXIV_NOT_FOUND") || codes.has("ARXIV_MISMATCH")) action = "identifier";
    else if (codes.has("TITLE_CANDIDATE_IDENTITY_CONFLICT")) action = "candidate";
    else if (codes.has("CANDIDATE_AMBIGUOUS") || ref.tied_candidates?.length > 1) action = "ambiguous";
    else if (codes.has("TITLE_MISMATCH")) action = "title";
    else if (codes.has("AUTHOR_MISMATCH") || codes.has("AUTHOR_ORDER")) action = "author";
    else if (rejectedCandidates(ref).some(item => item.selection === "rejected_identity")) action = "nearTitle";
    else if (submittedLinks(ref).length) action = "checkLinks";
    else if (ref.extraction_review_required || ref._extraction_review) action = "extraction";
    else if (!source || ref.status === "UNVERIFIED") action = affected.length ? "retry" : "manual";
    else if (["DOI_MISMATCH", "YEAR_DIFFERENCE", "VENUE_DIFFERENCE", "ARXIV_VERSION_VARIANT",
              "ARXIV_VERSION_CHOICE", "ARXIV_METADATA_CONFLICT", "SOURCE_VERSION_CONFLICT",
              "SOFTWARE_VERSION_UNSPECIFIED", "SOFTWARE_VERSION_MISMATCH",
              "SOFTWARE_CITATION_TARGET_CHOICE"].some((code) => codes.has(code))) action = "version";
    else if (["AUTHORS_INCOMPLETE", "AUTHOR_ORDER_VARIANT", "AUTHOR_GIVEN_NAME_VARIANT",
              "AUTHOR_GIVEN_NAME_MISSING", "AUTHOR_SPELLING_VARIANT", "AUTHOR_SPACING_VARIANT",
              "AUTHOR_GROUP_UNVERIFIED", "SOURCE_AUTHOR_ENTRY_MISSING"].some((code) => codes.has(code))) action = "author";
    else if (["TITLE_MINOR_DIFFERENCE", "TITLE_WORD_ORDER", "TITLE_SPACING_VARIANT"].some((code) => codes.has(code))) action = "title";
    return { source, affected, doiMiss, action };
  }

  return { sourceName, reviewQueue, reviewGroups, groupFailures, evidenceFor, submittedLinks, rejectedCandidates };
})();

if (typeof module !== "undefined" && module.exports) module.exports = CiteSieveReview;
