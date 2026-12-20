"""Shared fixtures for the local browser workbench tests."""

from __future__ import annotations

import os
import threading

import pytest

from citesieve.workflow.server import create_server


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        engine = os.environ.get("CITESIEVE_TEST_BROWSER", "chromium")
        if engine == "chromium":
            instance = runtime.chromium.launch(
                executable_path=os.environ.get("CITESIEVE_TEST_CHROMIUM"),
                args=["--no-proxy-server"],
            )
        elif engine == "firefox":
            instance = runtime.firefox.launch(firefox_user_prefs={"network.proxy.type": 0})
        elif engine == "webkit":
            instance = runtime.webkit.launch()
        else:
            pytest.fail(f"Unsupported browser {engine}")
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def page(browser):
    errors = []
    with create_server(port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        view = browser.new_page()
        view.on("pageerror", lambda error: errors.append(str(error)))
        try:
            view.goto(f"http://127.0.0.1:{server.server_port}/")
            yield view
            assert not errors
        finally:
            view.close()
            server.shutdown()
            thread.join()
