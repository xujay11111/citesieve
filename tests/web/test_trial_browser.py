"""Local, anonymous timing worksheet. These checks do not measure human speed."""

import csv
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser


def test_review_trial_counterbalance_pause_and_export(browser):
    from playwright.sync_api import expect

    root = Path(__file__).resolve().parents[2] / "docs" / "trial"
    view = browser.new_page(viewport={"width": 320, "height": 800}, has_touch=True)
    requests = []
    view.on("request", lambda request: requests.append(request.url))
    try:
        view.goto((root / "index.html").as_uri())
        view.locator("#plan").select_option(index=3)
        assert view.evaluate("document.documentElement.scrollWidth") == 320
        for group, method in [("B", "工具"), ("A", "人工")]:
            expect(view.locator("#task")).to_contain_text(f"{group} 组 · {method}")
            view.tap("#begin")
            expect(view.locator("#file")).to_have_attribute("href", group + ".bib")
            view.tap("#wait")
            expect(view.locator("#tasks select").first).to_be_disabled()
            view.tap("#pause")
            expect(view.locator("#wait")).to_be_disabled()
            view.tap("#pause")
            expect(view.locator("#end")).to_be_disabled()
            for i, field in enumerate(view.locator("#tasks select").all()):
                field.select_option(index=1 + i % 5)
            view.tap("#end")
        expect(view.locator("#session")).to_be_hidden()
        with view.expect_download() as download:
            view.tap("#save")
        with download.value.path().open(encoding="utf-8-sig") as output:
            rows = list(csv.DictReader(output))
        assert [r["书目组"] for r in rows] == ["B", "A"]
        assert all(r["判断5"] == "无法核实" and float(r["等待秒数"]) > 0 for r in rows)
        assert all(request.startswith(("file:", "blob:")) for request in requests)
    finally:
        view.close()
