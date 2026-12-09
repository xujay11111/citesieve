"""Shared pytest configuration for CiteSieve.

Do NOT add global autouse network mocks here — each test suite should mock only
the exact boundaries it owns so end-to-end regressions are never masked.
"""

from __future__ import annotations
