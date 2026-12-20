"""Chromium regression tests for the local workbench, without external queries."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.browser, pytest.mark.loopback]


def test_read_only_demo_and_responsive_layout(page):
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.click("#demo-open")
    page.wait_for_selector(".ref-card")
    assert page.locator(".ref-card").count() == 7
    assert page.locator(".retracted-badge").is_visible()
    assert page.locator("#job-actions").is_hidden()
    assert page.locator("#retry-affected").is_hidden()
    assert page.locator(".ack-label, .btn-claim-check").count() == 0
    for step in ("#stepper-3", "#stepper-1"):
        page.click(step)
        for _ in range(2):
            for width in (320, 390, 768, 1024, 1440):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.evaluate("document.documentElement.scrollWidth") == width
                if step == "#stepper-3" and width == 390:
                    assert page.locator(".ref-lead").first.bounding_box()["y"] < 850
            page.click("#lang-toggle")
    assert not any("/api/jobs" in url for url in requests)


def test_running_cancelled_and_completed_controls(page):
    demo = page.request.get(page.url + "demo.json").json()
    demo["id"] = "test-job"
    job = {**demo, "report": {}, "status": "running", "progress": {"checked": 0, "total": 7}}
    page.route("**/api/jobs", lambda route: route.fulfill(json={"id": job["id"], "job": job}))
    page.route("**/api/jobs/test-job", lambda route: route.fulfill(json=job))
    page.click("#try-sample-btn")
    page.click("#start-audit-top")
    page.wait_for_selector("#audit-progress")
    assert page.is_hidden("#export-html-btn")
    assert page.is_hidden("#references-empty")
    assert page.is_hidden("#triage-grid")
    job.update(status="cancelled", report=demo["report"])
    page.wait_for_selector("#audit-progress", state="hidden")
    assert page.is_hidden("#export-html-btn")
    assert page.is_hidden("#toggle-revision-btn")
    page.click("#stepper-2")
    job.update(demo)
    page.click("#start-audit-top")
    page.wait_for_selector("#export-html-btn")
    assert page.is_visible("#retry-affected")
    page.route("**/test-job/continue", lambda route: route.fulfill(json={"status": "running"}))
    job.update(status="running")
    with page.expect_request("**/test-job/continue") as retry:
        page.click("#retry-affected")
    assert len(set(retry.value.post_data_json["keys"])) == 4
    page.wait_for_selector("#audit-progress")
    assert page.is_hidden("#export-html-btn")


def test_comparison_displays_per_key_changes(page):
    from playwright.sync_api import expect

    job = page.request.get(page.url + "demo.json").json()
    job.update(id="child", parent_job_id="parent")
    page.route("**/api/jobs", lambda route: route.fulfill(json={"id": "child", "job": job}))
    page.route("**/api/jobs/child", lambda route: route.fulfill(json=job))
    comparison = {
        "before_risk_counts": {"high": 2},
        "after_risk_counts": {"high": 0},
        "resolved_keys": ["fixed"],
        "changes": [
            {"key": "fixed", "before": "high", "after": "none"},
            {"key": "removed", "before": "high", "after": None},
        ],
    }
    page.route("**/parent/compare/child", lambda route: route.fulfill(json=comparison))
    page.click("#try-sample-btn")
    page.click("#start-audit-top")
    page.click("#compare-head")
    expect(page.locator(".compare-row")).to_have_count(2)
    expect(page.locator(".compare-row").last).to_contain_text("已移除")
    expect(page.locator(".compare-row").first).to_contain_text("未见异常")


def test_home_example_links_open_highlighted_evidence(page):
    from playwright.sync_api import expect

    page.click('[data-demo-key="devlin2019bert"]')
    card = page.locator('article[data-key="devlin2019bert"]')
    expect(card.locator(".evidence-panel")).to_be_visible()
    expect(card.locator(".diff-val-col mark").first).to_contain_text("Marcus Vance")
    assert page.evaluate('document.activeElement.closest("article").dataset.key') == "devlin2019bert"
    assert not page.locator("#unreviewed-control").is_visible()


def test_review_queue_prioritizes_evidence_and_preserves_filters(page):
    from playwright.sync_api import expect

    page.click("#demo-open")
    page.fill("#result-search", "lison")
    expect(page.locator(".ref-card")).to_have_count(1)
    page.click("#review-start")
    expect(page.locator("#queue-items button")).to_have_count(6)
    expect(page.locator("#review-confirm")).to_be_hidden()
    expect(page.locator(".ref-card")).to_have_attribute("data-key", "mehra2020retracted")
    expect(page.locator(".diff-field-col").first).to_have_text("撤稿状态")
    expect(page.locator(".notice-doi")).to_have_count(4)
    expect(page.locator(".notice-doi").first).to_have_attribute("href", "https://doi.org/10.1016/s0140-6736(20)31174-0")
    page.locator("#queue-items button").nth(3).click()
    expect(page.locator(".ref-card")).to_have_attribute("data-key", "devlin2019bert")
    expect(page.locator(".diff-field-col").first).to_have_text("作者")
    expect(page.locator(".source-basis")).to_contain_text("Crossref")
    expect(page.locator(".lookup-note")).to_contain_text("DBLP")
    page.set_viewport_size({"width": 320, "height": 700})
    page.click("#review-prev")
    expect(page.locator("#review-position")).to_contain_text("3 / 6")
    assert page.locator("#review-exit").bounding_box()["y"] >= page.locator(".topbar").bounding_box()["height"]
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    page.click("#review-exit")
    expect(page.locator("#result-search")).to_have_value("lison")
    expect(page.locator(".ref-card")).to_have_attribute("data-key", "lison2021acl")


def test_tied_records_link_to_distinct_versions_on_mobile(page):
    from playwright.sync_api import expect

    def with_candidates(route):
        response = route.fetch()
        job = response.json()
        ref = next(r for r in job["report"]["references"] if r["key"] == "devlin2019bert")
        ref["tied_candidates"] = [
            {"source": "openreview", "title": "First version", "url": "https://openreview.net/forum?id=abc"},
            {"source": "crossref", "title": "Second version", "doi": "10.1234/" + "a" * 70},
            {"source": "example", "title": "<script>", "url": "https://user:secret@example.org"},
        ]
        route.fulfill(response=response, json=job)

    page.route("**/demo.json", with_candidates)
    page.click("#demo-open")
    page.click("#review-start")
    page.locator("#queue-items button").nth(3).click()
    page.set_viewport_size({"width": 320, "height": 700})
    expect(page.locator(".tied-records li")).to_have_count(3)
    links = page.locator(".tied-records a")
    expect(links).to_have_count(2)
    expect(links.first).to_have_attribute("href", "https://openreview.net/forum?id=abc")
    expect(links.last).to_have_attribute("href", "https://doi.org/10.1234/" + "a" * 70)
    expect(page.locator(".tied-records script")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") == 320


def test_review_scopes_share_identical_titles_and_preserve_selection(page):
    from playwright.sync_api import expect

    def mixed(route):
        response = route.fetch()
        job = response.json()
        refs = {r["key"]: r for r in job["report"]["references"]}
        refs["vaswani2017dup"]["hallucination_risk"]["level"] = "unknown"
        refs["vaswani2017attention"]["tied_candidates"] = [
            {"title": "Shared title", "source": "crossref", "year": "2017", "doi": "10.1234/first"},
            {"title": "Shared title", "source": "openreview", "year": "2017", "url": "https://openreview.net/forum?id=two"},
        ]
        route.fulfill(response=response, json=job)

    page.route("**/demo.json", mixed)
    page.click("#demo-open")
    page.click("#review-start")
    expect(page.locator("#review-groups button")).to_have_count(4)
    page.click('[data-scope="priority"]')
    expect(page.locator("#queue-items button")).to_have_count(4)
    page.click('[data-scope="minor"]')
    expect(page.locator("#review-position")).to_contain_text("1 / 1")
    expect(page.locator("#review-next")).to_be_disabled()
    expect(page.locator(".tie-title")).to_have_text("Shared title")
    expect(page.locator(".tie-info a")).to_have_count(2)
    page.set_viewport_size({"width": 320, "height": 740})
    for _ in range(2):
        assert page.evaluate("document.documentElement.scrollWidth") == 320
        page.click("#lang-toggle")
    page.click('[data-scope="all"]')
    expect(page.locator(".ref-card")).to_have_attribute("data-key", "vaswani2017attention")
    page.click('[data-scope="unresolved"]')
    expect(page.locator(".ref-card")).to_have_attribute("data-key", "vaswani2017dup")
    page.click("#review-exit")
    page.click("#review-start")
    expect(page.locator('[data-scope="all"]')).to_have_attribute("aria-pressed", "true")


def test_matching_sources_preserve_forum_link_and_do_not_add_pending_review(page):
    from playwright.sync_api import expect

    def matched(route):
        response = route.fetch()
        job = response.json()
        ref = next(r for r in job["report"]["references"] if r["hallucination_risk"]["level"] == "none")
        ref["corroborating_records"] = [
            {"source": "crossref", "year": "2023", "doi": "10.1234/demo", "venue": "Conference"},
            {"source": "openreview_title", "year": "2023", "doi": "10.1234/demo",
             "metadata_route": "dblp_via_openreview", "url": "https://openreview.net/forum?id=version2"},
        ]
        route.fulfill(response=response, json=job)

    page.route("**/demo.json", matched)
    page.click("#demo-open")
    card = page.locator(".ref-card").filter(has=page.locator(".record-agreement"))
    expect(card).to_have_count(1)
    card.locator(".ref-card-actions button").first.click()
    expect(card.locator(".matched-records a").last).to_have_attribute("href", "https://openreview.net/forum?id=version2")
    expect(card.locator(".matched-records")).to_contain_text("DBLP（经 OpenReview）")
    page.set_viewport_size({"width": 320, "height": 720})
    page.click("#lang-toggle")
    expect(card.locator(".matched-records")).to_contain_text("DBLP via OpenReview")
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    page.click("#review-start")
    expect(page.locator("#review-position")).to_contain_text("1 of 6")


def test_delayed_language_default_preserves_demo_focus(page):
    from playwright.sync_api import expect

    page.add_init_script("""
      const original = window.fetch.bind(window);
      const pending = new Promise(resolve => { window.finishBootstrap = resolve; });
      window.fetch = async (url, options) => {
        if (url !== '/api/bootstrap') return original(url, options);
        await pending;
        return new Response(JSON.stringify({lang: 'en', version: 'late', token: 'example'}));
      };
    """)
    page.reload()
    page.click('[data-demo-key="devlin2019bert"]')
    button = page.locator('article[data-key="devlin2019bert"] .ref-card-actions button').first
    expect(button).to_be_focused()
    page.evaluate("window.finishBootstrap()")
    expect(page.locator("#app-version")).to_have_text("vlate")
    expect(button).to_be_focused()
