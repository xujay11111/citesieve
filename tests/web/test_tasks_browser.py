"""Offline browser coverage for the batch workbench and job history."""

from __future__ import annotations

import re

import pytest

from citesieve.workflow import jobs

pytestmark = [pytest.mark.browser, pytest.mark.loopback]


@pytest.fixture
def offline_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    def verify(entries, **options):
        results = [
            jobs.unverified_reference(entry, RuntimeError("Offline test source"), lang=options["lang"])
            for entry in entries
        ]
        for result in results:
            options["on_result"](result)
        return results

    monkeypatch.setattr(jobs, "verify_entries", verify)
    monkeypatch.setattr(jobs, "needs_follow_up", lambda result: False)


def bib_file(filename: str, key: str) -> dict:
    return {
        "name": filename,
        "mimeType": "application/x-bibtex",
        "buffer": (
            f"@article{{{key}, title={{Test Article}}, author={{A. Author}}, year={{2020}}}}"
        ).encode(),
    }


def test_batch_upload_skips_manual_extraction_and_opens_completed_report(page, offline_audit):
    from playwright.sync_api import expect

    created_files = []
    page.on(
        "request",
        lambda request: created_files.append(request.post_data_json["filename"])
        if request.method == "POST" and request.url.endswith("/api/jobs")
        else None,
    )

    def preview(route):
        filename = route.request.post_data_json["filename"]
        if filename == "manual.txt":
            route.fulfill(
                json={
                    "filename": filename,
                    "entries": [{"ID": "manual", "_extraction_review": True}],
                    "extraction_review_required": True,
                }
            )
        else:
            route.continue_()

    page.route("**/api/preview", preview)
    page.click("#batch-open")
    dialog = page.locator("#tasks-dialog")
    expect(dialog).to_be_visible()
    page.set_input_files(
        "#batch-files",
        [
            {"name": "manual.txt", "mimeType": "text/plain", "buffer": b"Review extraction"},
            bib_file("first.bib", "first"),
            bib_file("second.bib", "second"),
        ],
    )
    page.click("#batch-start")

    rows = page.locator("#batch-rows .task-row")
    expect(rows).to_have_count(3)
    manual = rows.filter(has_text="manual.txt")
    first = rows.filter(has_text="first.bib")
    second = rows.filter(has_text="second.bib")
    expect(manual.locator(".task-open")).to_have_count(0)
    expect(manual).to_contain_text(re.compile(r"跳过|单篇|Skipped|single", re.IGNORECASE))
    expect(first.locator(".task-open")).to_be_enabled()
    # The second file is processed after the first, including its own server poll.
    expect(second.locator(".task-open")).to_be_enabled(timeout=15000)
    expect(page.locator("#batch-stop")).to_be_hidden()
    assert created_files == ["first.bib", "second.bib"]
    second.locator(".task-open").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#job-filename")).to_have_text("second.bib")
    expect(page.locator("#export-html-btn")).to_be_visible()


def test_history_search_open_and_delete_completed_jobs(page, offline_audit):
    from playwright.sync_api import expect

    base_url = page.url.rstrip("/")
    token = page.request.get(f"{base_url}/api/bootstrap").json()["token"]
    headers = {"X-CiteSieve-Token": token}
    job_ids = {}
    for key in ("visible", "filtered"):
        filename = f"{key}.bib"
        response = page.request.post(
            f"{base_url}/api/jobs",
            headers=headers,
            data={
                "filename": filename,
                "entries": [{"ID": key, "ENTRYTYPE": "article", "title": "Offline result"}],
                "settings": {"follow_up": False, "cache": False},
            },
        )
        assert response.status == 202
        job_id = response.json()["id"]
        job_ids[filename] = job_id
        page.wait_for_function(
            """async ({ jobId, token }) => {
                const response = await fetch(`/api/jobs/${jobId}`, {
                    headers: { "X-CiteSieve-Token": token },
                });
                return (await response.json()).status === "completed";
            }""",
            arg={"jobId": job_id, "token": token},
            polling=100,
        )
    page.reload()

    page.click("#history-open")
    dialog = page.locator("#tasks-dialog")
    expect(dialog).to_be_visible()
    rows = page.locator("#history-rows .task-row")
    expect(rows).to_have_count(2)
    page.fill("#history-search", "visible.bib")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("visible.bib")
    rows.locator(".task-open").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#job-filename")).to_have_text("visible.bib")
    expect(page.locator("#export-html-btn")).to_be_visible()

    page.click("#stepper-1")
    page.click("#history-open")
    page.fill("#history-search", "visible.bib")
    expect(rows).to_have_count(1)
    page.once("dialog", lambda confirmation: confirmation.dismiss())
    rows.locator(".task-delete").click()
    expect(rows).to_have_count(1)
    page.once("dialog", lambda confirmation: confirmation.accept())
    with page.expect_response(re.compile(r"/api/jobs/[^/]+/delete$")) as deletion:
        rows.locator(".task-delete").click()
    assert deletion.value.ok
    expect(rows).to_have_count(0)
    page.fill("#history-search", "")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("filtered.bib")
    assert page.request.get(f"{base_url}/api/jobs/{job_ids['visible.bib']}", headers=headers).status == 404


def _two_page_pdf() -> bytes:
    """Use identical searchable text in every engine, including those without page.pdf()."""
    from io import BytesIO

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for lines in (["Manuscript body."], [
        "References",
        "[1] Jane Doe. A Study of Hyphenation. Proceedings of Testing, 2024.",
        "[2] Max Roe. Studies in Language. Methods Journal, 2025.",
    ]):
        sheet = writer.add_blank_page(width=612, height=792)
        sheet[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        stream = DecodedStreamObject()
        text = " ".join(f"({line}) Tj T*" for line in lines)
        stream.set_data(f"BT /F1 12 Tf 20 TL 50 710 Td {text} ET".encode("ascii"))
        sheet[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_pdf_page_highlight_and_history_excerpt(page, offline_audit):
    from playwright.sync_api import expect

    data = _two_page_pdf()
    page.set_input_files("#file-input", {
        "name": "paper.pdf", "mimeType": "application/pdf", "buffer": data,
    })
    page.click("#preview-btn")
    page.check("#confirm-extraction-top")
    page.click("#start-audit-top")
    page.wait_for_selector("#export-html-btn")
    page.locator(".pdf-location").first.click()
    expect(page.locator("#pdf-sheet canvas")).to_be_visible()
    expect(page.locator("#pdf-status")).to_have_attribute("data-matched", "true")
    expect(page.locator("#pdf-number")).to_have_text("2 / 2")
    page.click("#pdf-prev")
    expect(page.locator("#pdf-number")).to_have_text("1 / 2")
    page.click("#pdf-next")
    expect(page.locator("#pdf-number")).to_have_text("2 / 2")
    page.set_viewport_size({"width": 390, "height": 850})
    page.locator(".pdf-location").last.click()
    expect(page.locator("#pdf-excerpt")).to_contain_text("Max Roe")
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    page.reload()
    page.click("#history-open")
    page.click(".task-open")
    page.locator(".pdf-location").first.click()
    expect(page.locator("#pdf-excerpt")).to_contain_text("Jane Doe")
    expect(page.locator("#pdf-sheet canvas")).to_have_count(0)


def test_unreviewed_only_persists_confirmation_and_resets_filter(page, offline_audit):
    from playwright.sync_api import expect

    page.set_input_files("#file-input", bib_file("review.bib", "review"))
    page.click("#preview-btn")
    page.click("#start-audit-top")
    page.wait_for_selector("#export-html-btn")
    page.check("#unreviewed-only")
    with page.expect_response(re.compile(r"/api/jobs/[^/]+/ack$")) as saved:
        page.locator(".ack-label").click()
    assert saved.value.ok
    expect(page.locator(".ref-card")).to_have_count(0)
    expect(page.locator("#references-empty-text")).to_have_text("已确认全部引用。")
    page.click("#reset-filters-btn")
    expect(page.locator(".ack-label input")).to_be_checked()
    page.reload()
    page.click("#history-open")
    page.click(".task-open")
    expect(page.locator(".ack-label input")).to_be_checked()


def test_review_confirm_only_advances_after_persisting(page, offline_audit):
    from playwright.sync_api import expect

    page.click("#try-sample-btn")
    page.click("#start-audit-top")
    page.click("#review-start")
    card = page.locator(".ref-card")
    first = card.get_attribute("data-key")
    expect(page.locator("#review-position")).to_contain_text("1 / 3")
    page.route("**/ack", lambda route: route.fulfill(status=503, json={"error": "Save failed"}), times=1)
    page.click("#review-confirm")
    expect(page.locator("#error-banner")).to_be_visible()
    expect(card).to_have_attribute("data-key", first)
    expect(page.locator("#review-confirm")).to_be_enabled()
    page.click("#review-confirm")
    expect(page.locator("#review-position")).to_contain_text("1 / 2")
    assert card.get_attribute("data-key") != first
    page.click("#review-next")
    page.click("#review-confirm")
    expect(page.locator("#review-position")).to_contain_text("1 / 1")
    page.click("#review-confirm")
    expect(page.locator("#review-controls")).to_be_hidden()
    expect(page.locator("#review-start")).to_be_hidden()
    expect(page.locator("#ack-progress")).to_contain_text("3 / 3")
    page.reload()
    page.click("#history-open")
    page.click(".task-open")
    expect(page.locator(".ack-label input:checked")).to_have_count(3)
    expect(page.locator("#review-start")).to_be_hidden()


def test_finishing_priority_group_keeps_other_groups_pending(page, offline_audit, monkeypatch):
    from playwright.sync_api import expect

    original = jobs.verify_entries

    def mixed(entries, **kwargs):
        result = original(entries, **kwargs)
        result[0]["retracted"] = True
        return result

    monkeypatch.setattr(jobs, "verify_entries", mixed)
    page.click("#try-sample-btn")
    page.click("#start-audit-top")
    page.click("#review-start")
    page.click('[data-scope="priority"]', timeout=5000)
    expect(page.locator("#review-position")).to_contain_text("1 / 1")
    page.click("#review-confirm")
    expect(page.locator("#toast")).to_contain_text("其他组还有 2 条")
    expect(page.locator("#review-controls")).to_be_hidden()
    expect(page.locator("#review-start")).to_contain_text("2")
    page.click("#review-start")
    expect(page.locator("#review-position")).to_contain_text("1 / 2")


def test_bbl_filter_keeps_hidden_entries_and_edits_the_original_row(page, offline_audit):
    from playwright.sync_api import expect

    bibliography = rb"""
    \begin{thebibliography}{2}
    \bibitem{certain}
    S.~Holm, A model of diffusion, Geophysics 79 (2014) 1--5.
    \bibitem{uncertain}
    A.~Lischke, G.~Pang, What is the fractional laplacian?, submitted.
    \end{thebibliography}
    """
    page.set_input_files("#file-input", {
        "name": "paper.bbl", "mimeType": "text/plain", "buffer": bibliography,
    })
    page.click("#preview-btn")
    expect(page.locator("#preview-flagged")).to_contain_text("1", timeout=5000)
    page.click("#preview-flagged")
    row = page.locator("#preview-tbody tr")
    expect(row).to_have_count(1)
    expect(row).to_have_attribute("data-row-index", "1")
    expect(row.locator(".extract-original p")).to_contain_text("submitted")
    expect(row.locator(".row-action-stack button").first).to_be_disabled()
    row.locator("textarea").first.fill("What is the fractional laplacian?")
    page.set_viewport_size({"width": 320, "height": 760})
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    page.click("#preview-flagged")
    expect(row).to_have_count(2)
    with page.expect_request("**/api/jobs") as request:
        page.click("#start-audit-top")
    entries = request.value.post_data_json["entries"]
    assert [entry["ID"] for entry in entries] == ["certain", "uncertain"]
    assert entries[1]["_declared_fields"]["title"] == entries[1]["title"] == "What is the fractional laplacian?"
    page.click("#review-start")
    page.click("#review-next")
    expect(page.locator(".evidence-panel .extract-original p")).to_contain_text("submitted")


def test_history_waits_for_bootstrap_after_reload(page):
    from playwright.sync_api import expect

    page.add_init_script("""
      const originalFetch = window.fetch.bind(window);
      const ready = new Promise(resolve => { window.finishStartup = resolve; });
      window.fetch = async (url, options) => {
        const response = await originalFetch(url, options);
        if (url === '/api/bootstrap') await ready;
        return response;
      };
    """)
    requests = []
    page.on("request", lambda req: requests.append(req) if req.url.endswith("/api/jobs") else None)
    page.reload()
    page.click("#history-open")
    expect(page.locator("#history-view")).to_be_visible()
    assert not requests
    with page.expect_response("**/api/jobs") as result:
        page.evaluate("window.finishStartup()")
    assert result.value.status == 200
    assert len(requests) == 1


def test_titleless_journal_lookup_from_bbl(page, monkeypatch):
    from playwright.sync_api import expect

    from citesieve import sources

    def search(query):
        assert query == "Physical Review C 94 034326 2016 Zhang"
        return [dict(
            source="crossref", crossref_type="journal-article", venue="Physical Review C",
            year="2016", title="An example candidate", authors=["Zhen Zhang", "Lie-Wen Chen"],
            volume="94", article_number="064326", doi="10.1103/physrevc.94.064326", retracted=False,
        )]

    monkeypatch.setattr(sources, "search_crossref_locator", search)
    page.set_input_files("#file-input", {
        "name": "journal.bbl", "mimeType": "text/plain",
        "buffer": rb"""\begin{thebibliography}{1}
        \bibitem{Zhang} Z. Zhang and L.W. Chen, Phys. Rev. C \textbf{94}, 134326 (2016).
        \end{thebibliography}""",
    })
    page.click("#preview-btn")
    page.locator(".locator-inputs input").last.fill("034326", timeout=5000)
    page.click("#start-audit-top")
    page.click("#review-start", timeout=8000)
    record = page.locator(".locator-record")
    expect(record).to_contain_text("An example candidate")
    expect(record.locator("a")).to_have_attribute("href", "https://doi.org/10.1103/physrevc.94.064326")
    for page_number in ("034326", "064326"):
        expect(record.locator(".locator-diff")).to_contain_text(page_number)
    page.set_viewport_size({"width": 320, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth") == 320


def test_locator_filter_confirms_only_visible_rows_and_revokes_edits(page, offline_audit):
    from playwright.sync_api import expect

    items = [rf"\bibitem{{r{i}}} Z. Zhang and L.W. Chen, Phys. Rev. C \textbf{{94}}, {i:06} (2016)."
             for i in range(1, 27)]
    items.insert(1, r"\bibitem{other} A. Author, an unstructured reference, submitted.")
    bib = "\n".join([r"\begin{thebibliography}{27}", *items, r"\end{thebibliography}"])
    page.set_input_files("#file-input", {
        "name": "journal.bbl", "mimeType": "text/plain", "buffer": bib.encode(),
    })
    page.click("#preview-btn")
    expect(page.locator("#preview-locators")).to_contain_text("26")
    expect(page.locator("#preview-flagged")).to_contain_text("1")
    page.click("#preview-locators")
    rows = page.locator("#preview-tbody .locator-preview")
    expect(rows).to_have_count(25)
    expect(rows.first).to_contain_text("000001")
    assert "null" not in rows.first.inner_text()
    page.check("#confirm-extraction-top")
    expect(page.locator("#confirm-extraction-bottom")).to_be_checked()
    expect(page.locator("#preview-progress")).to_contain_text("25 / 27")
    rows.first.locator("button").click()
    editor = page.locator("#preview-tbody tr:not(.locator-preview):visible")
    editor.locator(".locator-inputs input").last.fill("034326")
    rows.first.locator("button").click()
    expect(rows.first).to_contain_text("034326")
    expect(page.locator("#preview-progress")).to_contain_text("24 / 27")
    assert page.locator("#confirm-extraction-top").evaluate("(box) => box.indeterminate")
    page.locator("#preview-pages-bottom button").last.click()
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("000026")
    expect(page.locator("#confirm-extraction-top")).not_to_be_checked()
    rows.first.locator("button").click()
    expect(editor.locator(".row-action-stack button").first).to_be_disabled()
    rows.first.locator(".check-extraction").check()
    expect(page.locator("#confirm-extraction-top")).to_be_checked()
    page.click("#preview-flagged")
    expect(page.locator("#preview-tbody tr")).to_have_count(1)
    expect(page.locator("#confirm-extraction-top")).not_to_be_checked()
    page.set_viewport_size({"width": 320, "height": 820})
    page.click("#lang-toggle")
    page.click("#preview-locators")
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    expect(page.locator("#start-audit-top")).to_contain_text("27")
    with page.expect_request("**/api/jobs") as request:
        page.click("#start-audit-top")
    entries = request.value.post_data_json["entries"]
    assert len(entries) == 27
    assert [entry["ID"] for entry in entries if entry["_extraction_review"]] == ["r1", "other"]
    assert entries[0]["pages"] == entries[0]["_declared_fields"]["pages"] == "034326"
    assert "_locator_ready" not in entries[0]


def test_partial_authors_and_manual_evidence(page, monkeypatch, offline_audit):
    from playwright.sync_api import expect

    original = jobs.unverified_reference

    def unresolved(*args, **kwargs):
        result = original(*args, **kwargs)
        result.update(
            status="UNVERIFIED",
            submitted_links=[
                {"field": "note", "url": "https://github.com/example/pkg/releases/tag/v1",
                 "resource": {"kind": "github_repository", "identifier": "example/pkg",
                              "revision": "v1", "declared_version": "v2"}},
                {"field": "note", "url": "javascript:alert(1)"},
            ],
            candidates=[dict(selection="rejected_identity", title_similarity=91, title="Similar title",
                             authors=["A. Example"], year="2004", doi="10.1234/test", source="crossref")],
        )
        return result

    monkeypatch.setattr(jobs, "unverified_reference", unresolved)
    page.set_input_files("#file-input", {
        "name": "partial.bbl", "mimeType": "text/plain",
        "buffer": rb"""\begin{thebibliography}{1}
        \bibitem{partial} V. Giordano et al., Phys. Rev. C 81, 044611 (2010).
        \end{thebibliography}""",
    })
    page.click("#preview-btn")
    page.click("#preview-partial")
    expect(page.locator(".locator-original")).to_contain_text("et al.")
    page.locator(".locator-preview button").click()
    page.locator("#preview-tbody textarea").last.fill("V. Giordano and S. Bourne")
    with page.expect_request("**/api/jobs") as request:
        page.click("#start-audit-top")
    assert "_authors_truncated" not in request.value.post_data_json["entries"][0]
    page.click("#review-start", timeout=8000)
    link = page.locator(".submitted-links a")
    expect(link).to_have_count(1)
    expect(link).to_have_attribute("href", "https://github.com/example/pkg/releases/tag/v1")
    expect(link).to_contain_text("example/pkg")
    expect(page.locator(".submitted-record")).to_contain_text("v2")
    expect(page.locator(".submitted-record")).to_contain_text("v1")
    page.set_viewport_size({"width": 320, "height": 840})
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    candidate = page.locator(".raw-trace-drawer").filter(has_text="A. Example")
    expect(candidate.locator("a")).to_be_visible()
    expect(candidate.locator("a")).to_have_attribute("href", "https://doi.org/10.1234/test")
