"""Smoke tests for the CiteSieve foundation package (version, i18n, models)."""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import citesieve
from citesieve.i18n import (
    DEFAULT_LANG,
    SUPPORTED_LANGS,
    category_label,
    normalize_lang,
    risk_label,
    status_label,
    t,
)
from citesieve.models import (
    CHECK_STATES,
    ENTRY_STATUSES,
    FOLLOW_UP_OUTCOMES,
    RISK_LEVELS,
    RISK_ORDER,
    SCHEMA_VERSION,
    CheckResult,
    PatchHunk,
    SourceRecord,
    VerificationResult,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_version_and_constants() -> None:
    config = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', config, re.MULTILINE)
    assert version and citesieve.__version__ == version[1]
    assert SCHEMA_VERSION == 2
    assert ENTRY_STATUSES == ("OK", "WARNING", "ERROR", "NOT_FOUND", "UNVERIFIED")
    assert RISK_LEVELS == ("high", "medium", "low", "unknown", "none")
    assert [RISK_ORDER[level] for level in RISK_LEVELS] == [0, 1, 2, 3, 4]
    assert "matched" in CHECK_STATES
    assert "SUPPORTED" in FOLLOW_UP_OUTCOMES


def test_version_consistency_across_project_files() -> None:
    config = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"$', config, re.MULTILINE)
    assert match is not None
    expected_version = match[1]
    minor_match = re.match(r"^(\d+\.\d+)\.", expected_version)
    assert minor_match is not None
    expected_series = f"`{minor_match[1]}.x`"

    assert citesieve.__version__ == expected_version

    security_md = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert expected_series in security_md

    architecture_md = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert f'"tool_version": "{expected_version}"' in architecture_md

    demo_json = json.loads(
        (REPO_ROOT / "src" / "citesieve" / "web" / "demo.json").read_text(encoding="utf-8")
    )
    assert demo_json["report"]["run"]["tool_version"] == expected_version


def test_packaging_and_action_hygiene() -> None:
    action_text = (REPO_ROOT / "action.yml").read_text(encoding="utf-8")
    version_pos = action_text.find('if [ -n "$INPUT_CITESIEVE_VERSION" ]')
    local_pos = action_text.find('elif [ -f "${ACTION_PATH}/pyproject.toml" ]')
    assert version_pos != -1 and local_pos != -1 and version_pos < local_pos

    pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.setuptools.exclude-package-data]" in pyproject_text
    assert ".gitkeep" in pyproject_text
    assert not (REPO_ROOT / "src" / "citesieve" / "web" / ".gitkeep").exists()

    for rel in ("Dockerfile", "docker-compose.yml", ".github/dependabot.yml"):
        assert (REPO_ROOT / rel).is_file()


def test_benchmark_runner_review_burden_metrics() -> None:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts.benchmark_runner import compute_metrics, render_summary_markdown

    rows = [
        {"category": "real:test", "label": "negative", "status": "OK", "predicted_risk": "none"},
        {
            "category": "real:test",
            "label": "negative",
            "status": "ERROR",
            "predicted_risk": "medium",
        },
        {
            "category": "real:test",
            "label": "negative",
            "status": "UNVERIFIED",
            "predicted_risk": "unknown",
        },
        {
            "category": "real:test",
            "label": "negative",
            "status": "WARNING",
            "predicted_risk": "low",
        },
    ]
    metrics = compute_metrics(rows, total_seconds=0.1)
    assert metrics["fpr_high"] == 0.0
    assert metrics["fpr_medium"] == 0.25
    assert metrics["unknown_rate"] == 0.25
    assert metrics["review_burden"] == 0.75
    assert metrics["real_review_rate"] == 0.75

    summary_md = render_summary_markdown(metrics, mode="offline")
    assert "FPR@medium" in summary_md
    assert "Unknown rate" in summary_md
    assert "Review burden" in summary_md


def test_i18n_zh_and_en() -> None:
    assert DEFAULT_LANG == "zh"
    assert SUPPORTED_LANGS == ("zh", "en")
    assert normalize_lang("zh-CN") == "zh"
    assert normalize_lang("en-US") == "en"
    assert normalize_lang(None) == "zh"

    for level in RISK_LEVELS:
        assert risk_label(level, "zh") != f"risk.{level}"
        assert risk_label(level, "en") != f"risk.{level}"

    for status in ENTRY_STATUSES:
        assert status_label(status, "zh") != f"status.{status}"
        assert status_label(status, "en") != f"status.{status}"

    assert category_label("source_required", "en") != "category.source_required"
    assert "78.5%" in t("issue.TITLE_MISMATCH", lang="en", score=78.5)
    assert "78.5%" in t("issue.TITLE_MISMATCH", lang="zh", score=78.5)
    assert t("missing.key.example", lang="en") == "missing.key.example"


def test_model_roundtrips() -> None:
    check = CheckResult(state="matched", input_value="2024", source_value="2024")
    assert CheckResult.from_dict(check.to_dict()) == check

    rec = SourceRecord(
        source="crossref",
        title="Attention Is All You Need",
        authors=["Ashish Vaswani"],
        year="2017",
        doi="10.48550/arXiv.1706.03762",
        retracted=False,
    )
    restored_rec = SourceRecord.from_dict(rec.to_dict())
    assert restored_rec.title == rec.title
    assert restored_rec.authors == rec.authors
    assert restored_rec.retracted is False

    res = VerificationResult(
        key="vaswani2017",
        status="OK",
        bib_title="Attention Is All You Need",
        source="crossref",
        match_score=100,
        checks={"title": check.to_dict()},
    )
    restored_res = VerificationResult.from_dict(res.to_dict())
    assert restored_res.key == "vaswani2017"
    assert restored_res.status == "OK"
    assert restored_res.match_score == 100

    hunk = PatchHunk(
        key="vaswani2017",
        field="year",
        old_value="2016",
        new_value="2017",
        start_offset=42,
        end_offset=46,
        line_start=4,
        line_end=4,
        reason="Match Crossref year",
        evidence_ids=["ev-1"],
        source_urls=["https://doi.org/10.48550/arXiv.1706.03762"],
    )
    assert PatchHunk.from_dict(hunk.to_dict()) == hunk


def _module_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    return imported


def test_layer0_text_purity_and_boundaries() -> None:
    src_root = REPO_ROOT / "src" / "citesieve"

    # Layer-0 text.py must import ONLY Python stdlib modules (zero internal or 3rd-party deps).
    text_imports = _module_imports(src_root / "text.py")
    stdlib_names = sys.stdlib_module_names
    for mod in text_imports:
        top_level = mod.split(".", 1)[0]
        assert top_level in stdlib_names, f"citesieve/text.py imports non-stdlib module: {mod}"
        assert not mod.startswith("citesieve"), f"citesieve/text.py imports internal module: {mod}"

    # core/ may import Layer-0 (citesieve.text, models, i18n) but never sources/project/workflow/web.
    core_forbidden = ("citesieve.sources", "citesieve.project", "citesieve.workflow", "citesieve.web")
    for path in (src_root / "core").rglob("*.py"):
        for mod in _module_imports(path):
            assert not mod.startswith(core_forbidden), f"{path} violates layer boundary: {mod}"

    # sources/ may import Layer-0 (citesieve.text, models, i18n) but never core/project/workflow/web.
    sources_forbidden = ("citesieve.core", "citesieve.project", "citesieve.workflow", "citesieve.web")
    for path in (src_root / "sources").rglob("*.py"):
        for mod in _module_imports(path):
            assert not mod.startswith(sources_forbidden), f"{path} violates layer boundary: {mod}"

    # Single-source-of-truth identity: sources._text and core modules re-export citesieve.text directly.
    import citesieve.core.compare.identifiers as core_ids
    import citesieve.core.compare.title as core_title
    import citesieve.core.names as core_names
    import citesieve.sources._text as sources_text
    import citesieve.text as layer0_text

    shared_with_sources = (
        "clean_text",
        "expand_latex_commands",
        "strip_html_tags",
        "normalize_title",
        "normalize_doi",
        "extract_arxiv_id",
        "split_authors",
        "first_author_surname",
        "github_repository",
    )
    for fn_name in shared_with_sources:
        assert getattr(sources_text, fn_name) is getattr(layer0_text, fn_name), (
            f"sources._text.{fn_name} must be identical to citesieve.text.{fn_name}"
        )

    assert core_names.expand_latex_commands is layer0_text.expand_latex_commands
    assert core_names.split_authors is layer0_text.split_authors
    assert core_title.normalize_title is layer0_text.normalize_title
    assert core_title.strip_thousands_commas is layer0_text.strip_thousands_commas
    assert core_ids.normalize_doi is layer0_text.normalize_doi
    assert core_ids.extract_arxiv_id is layer0_text.extract_arxiv_id
    assert core_ids.github_repository is layer0_text.github_repository

    # Secret scrubbing helpers remain intact in sources._text.
    assert callable(sources_text.strip_api_key_from_url)
    assert callable(sources_text.sanitize_secrets)

