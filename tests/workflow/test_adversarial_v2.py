"""Offline regression tests for Phase 3 expanded adversarial benchmark (adversarial_v2.jsonl)."""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import benchmark_runner as br  # noqa: E402

ADVERSARIAL_V2_PATH = REPO_ROOT / "benchmarks" / "adversarial_v2.jsonl"

EXPECTED_CATEGORY_COUNTS: dict[str, int] = {
    "short_title_fabricated_authors": 3,
    "fabricated_proceedings_editors": 3,
    "single_coauthor_swap_4": 3,
    "hyphenated_prefix_corruption": 4,
    "extreme_year_fabrication": 3,
    "fabricated_book": 3,
    "dead_github_software_url": 3,
    "cjk_non_latin_corruption": 4,
    "noisy_api_real_world": 4,
}


def test_adversarial_v2_schema_and_coverage() -> None:
    assert ADVERSARIAL_V2_PATH.is_file(), f"Missing dataset: {ADVERSARIAL_V2_PATH}"

    cases = br.load_jsonl(ADVERSARIAL_V2_PATH)
    assert 24 <= len(cases) <= 32
    assert len(cases) == sum(EXPECTED_CATEGORY_COUNTS.values())

    ids = [c["id"] for c in cases]
    assert len(set(ids)) == len(cases)

    counts = Counter(c["category"] for c in cases)
    assert counts == EXPECTED_CATEGORY_COUNTS

    for case in cases:
        assert case["label"] == "positive"
        assert case["expected_min_risk"] in {"high", "medium"}
        assert isinstance(case["entry"], dict)
        assert isinstance(case["mock_sources"], dict)
        assert case["entry"].get("ID")
        assert case["entry"].get("title")

    by_cat: dict[str, list[dict]] = {}
    for case in cases:
        by_cat.setdefault(case["category"], []).append(case)

    # 1. Short-title (<=3 words) fabricated authors without DOI
    for case in by_cat["short_title_fabricated_authors"]:
        assert len(case["entry"]["title"].split()) <= 3
        assert not case["entry"].get("doi")

    # 2. @proceedings with fabricated editors (no author field)
    for case in by_cat["fabricated_proceedings_editors"]:
        assert case["entry"]["ENTRYTYPE"] == "proceedings"
        assert case["entry"].get("editor")
        assert not case["entry"].get("author")

    # 3. 1-of-4 coauthor swap
    for case in by_cat["single_coauthor_swap_4"]:
        declared = [a.strip() for a in case["entry"]["author"].split(" and ") if a.strip()]
        assert len(declared) == 4

    # 4. Hyphenated / prefix polarity corruptions
    hyph_pairs = " ".join(
        c["entry"]["title"] + " " + c["mock_sources"]["crossref_title"][0]["title"]
        for c in by_cat["hyphenated_prefix_corruption"]
    ).lower()
    for term in ("self-supervised", "sub-linear", "unidirectional", "bidirectional", "semi-supervised"):
        assert term in hyph_pairs

    # 5. Extreme year fabrication (abs(year_diff) >= 5)
    for case in by_cat["extreme_year_fabrication"]:
        given_y = int(case["entry"]["year"])
        src_obj = (
            case["mock_sources"].get("crossref_doi")
            or case["mock_sources"]["crossref_title"][0]
        )
        assert abs(given_y - int(src_obj["year"])) >= 5

    # 6. Fabricated @book without DOI/arXiv
    for case in by_cat["fabricated_book"]:
        assert case["entry"]["ENTRYTYPE"] == "book"
        assert not case["entry"].get("doi")
        assert not case["entry"].get("eprint")

    # 7. Dead GitHub URLs
    for case in by_cat["dead_github_software_url"]:
        assert "github.com/" in str(case["entry"].get("url") or "").lower()

    # 8. CJK / non-Latin coverage
    cjk_re = re.compile(r"[\u4e00-\u9fff]")
    for case in by_cat["cjk_non_latin_corruption"]:
        assert cjk_re.search(case["entry"]["title"])
        assert cjk_re.search(case["entry"]["author"])

    # 9. Noisy real-world API: HTML tags, retraction, candidate tie
    noisy = by_cat["noisy_api_real_world"]
    noisy_blob = json.dumps(noisy, ensure_ascii=False)
    assert "<i>" in noisy_blob and "<sub>" in noisy_blob
    assert any(
        (c["mock_sources"].get("crossref_doi") or {}).get("retracted") is True
        for c in noisy
    )
    assert any(
        len(c["mock_sources"].get("crossref_title") or []) >= 2
        for c in noisy
    )


def test_adversarial_v2_offline_replay_100pct_detection(tmp_path: Path) -> None:
    out_dir = tmp_path / "adv2-offline"
    result = br.run_offline_mode(ADVERSARIAL_V2_PATH, out_dir=out_dir)

    metrics = result["metrics"]
    rows = result["rows"]
    expected_total = sum(EXPECTED_CATEGORY_COUNTS.values())

    assert len(rows) == expected_total
    assert metrics["total_cases"] == expected_total
    assert metrics["evaluated_cases"] == expected_total
    assert metrics["positive_cases"] == expected_total
    assert metrics["real_negative_cases"] == 0
    assert metrics["unreplayable_cases"] == 0
    assert metrics["partial_replay_cases"] == 0

    # Assert 100% detection (high or medium) across every single case
    assert metrics["recall_high_medium"] == 1.0
    for row in rows:
        assert row["predicted_risk"] in {"high", "medium"}, (
            f"Missed adversarial case {row['id']} ({row['category']}): "
            f"predicted_risk={row['predicted_risk']}, status={row['status']}, reasons={row['reasons']}"
        )
        assert row["pass"] is True, (
            f"Case {row['id']} failed expected_min_risk={row['expected_min_risk']}: "
            f"predicted_risk={row['predicted_risk']}"
        )

    for category, count in EXPECTED_CATEGORY_COUNTS.items():
        cat_metrics = metrics["by_category"][category]
        assert cat_metrics["total"] == count
        assert cat_metrics["passed"] == count
        assert cat_metrics["pass_rate"] == 1.0

    # Retracted noisy-HTML case and completely fabricated CJK case must be high risk
    by_id = {row["id"]: row for row in rows}
    assert by_id["adv2-noisy-03"]["retracted"] is True
    assert by_id["adv2-noisy-03"]["predicted_risk"] == "high"
    assert by_id["adv2-cjk-04"]["predicted_risk"] == "high"

    # Output artifacts written cleanly
    assert (out_dir / "offline_results.jsonl").is_file()
    assert (out_dir / "metrics.json").is_file()
    assert (out_dir / "summary.md").is_file()
    assert len(br.load_jsonl(out_dir / "offline_results.jsonl")) == expected_total
