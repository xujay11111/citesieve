"""Unit and adversarial regression tests for citesieve.core.compare."""

from __future__ import annotations

import re

import pytest

from citesieve.core.compare import (
    canonical_venue_match,
    compare_entry,
    extract_arxiv_id,
    github_repository,
    is_pdf_glued_title,
    is_title_with_glued_suffix,
    normalize_doi,
    normalize_title,
    normalize_venue,
    title_word_difference,
)
from citesieve.models import CHECK_STATES


def test_normalize_title_strips_thousands_commas_before_punctuation() -> None:
    assert normalize_title("Training on 1,000 GPUs") == "training on 1000 gpus"
    assert normalize_title("Training on 1000 GPUs") == "training on 1000 gpus"
    assert normalize_title("Scaling to 1,000,000 Tokens") == "scaling to 1000000 tokens"
    assert normalize_title("A, B, and 1,000x Speedup") == "a b and 1000x speedup"
    # Unicode NFKC ligature normalization (ﬁ, ﬂ, ﬀ, ﬃ, ﬄ)
    assert (
        normalize_title("Structured information extraction from scienti\ufb01c text")
        == normalize_title("Structured information extraction from scientific text")
    )
    assert normalize_title("E\ufb03cient \ufb02ow and o\ufb04ine learning") == "efficient flow and offline learning"

    entry = {
        "ID": "scale2024",
        "ENTRYTYPE": "inproceedings",
        "title": "Training Vision Models on 1,000 GPUs",
        "author": "Alice Smith",
        "year": "2024",
        "booktitle": "NeurIPS",
    }
    api_data = {
        "title": "Training Vision Models on 1000 GPUs",
        "authors": ["Alice Smith"],
        "year": "2024",
        "venue": "Advances in Neural Information Processing Systems",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    assert res["status"] == "OK"
    assert res["checks"]["title"]["state"] == "matched"
    assert res["checks"]["venue"]["state"] == "matched"


def test_title_word_difference_detects_negations_and_model_versions() -> None:
    kind, words = title_word_difference(
        normalize_title("Attention Is All You Need"),
        normalize_title("Attention Is Not All You Need"),
    )
    assert kind == "critical"
    assert "not" in words

    kind2, words2 = title_word_difference(
        normalize_title("GPT-4 Technical Report"),
        normalize_title("GPT-3 Technical Report"),
    )
    assert kind2 == "critical"
    assert any(w in {"4", "3"} for w in words2)


@pytest.mark.parametrize(
    ("left", "right", "expected_kind"),
    [
        # Negation-prefix flips -> critical
        ("Unsupervised Pretraining of Deep Transformers", "Supervised Pretraining of Deep Transformers", "critical"),
        ("Inaccurate Calibration of Modern Neural Networks", "Accurate Calibration of Modern Neural Networks", "critical"),
        ("Nonparametric Bayesian Density Estimation", "Parametric Bayesian Density Estimation", "critical"),
        ("Asynchronous Distributed Stochastic Gradient Descent", "Synchronous Distributed Stochastic Gradient Descent", "critical"),
        ("Imbalanced Classification with Focal Loss", "Balanced Classification with Focal Loss", "critical"),
        ("Decentralized Federated Learning Over Graphs", "Centralized Federated Learning Over Graphs", "critical"),
        # Scientific antonym / regime flips -> critical
        ("Zero-Shot Learning with Language Models", "Few-Shot Learning with Language Models", "critical"),
        ("High-Cost Fine-Tuning of Large Models", "Low-Cost Fine-Tuning of Large Models", "critical"),
        ("Preventing Training Data from Large Language Models", "Extracting Training Data from Large Language Models", "critical"),
        ("Quadratic-Time Attention for Long Sequences", "Linear-Time Attention for Long Sequences", "critical"),
        ("Sparse Attention in Vision Transformers", "Dense Attention in Vision Transformers", "critical"),
        ("Offline Reinforcement Learning from Static Data", "Online Reinforcement Learning from Static Data", "critical"),
        ("Defending Neural Classifiers Against Perturbations", "Attacking Neural Classifiers Against Perturbations", "critical"),
        # Benign non-antonym word differences & prefix false-friends -> minor (NOT critical!)
        ("Deep Residual Learning for Visual Recognition", "Deep Residual Learning for Image Recognition", "minor"),
        ("Informative Representation Learning for Vision", "Form Representation Learning for Vision", "minor"),
        ("Fine Tuning Strategies for Language Models", "Define Tuning Strategies for Language Models", "minor"),
        ("Seeing Around the Corner with Fast Neural Rendering", "Seeing Round the Corner with Fast Neural Rendering", "minor"),
    ],
)
def test_title_word_difference_scientific_antonyms_and_polarity_flips(
    left: str, right: str, expected_kind: str
) -> None:
    kind, words = title_word_difference(normalize_title(left), normalize_title(right))
    assert kind == expected_kind
    assert words

    entry = {"ID": "pol", "ENTRYTYPE": "article", "title": left, "author": "Alice Smith", "year": "2024"}
    api_data = {"title": right, "authors": ["Alice Smith"], "year": "2024"}
    compared = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=90, lang="en")
    if expected_kind == "critical":
        assert compared["checks"]["title"]["state"] == "mismatch"
        assert any(i["code"] == "TITLE_MISMATCH" for i in compared["issue_details"])
    else:
        assert compared["checks"]["title"]["state"] == "needs_review"
        assert any(i["code"] == "TITLE_MINOR_DIFFERENCE" for i in compared["issue_details"])


def test_roman_arabic_structural_numeral_equivalence_in_titles() -> None:
    # Real physics paper ladd1994: "Part 1. Theoretical foundation" <-> "Part I. Theoretical Foundation"
    entry = {
        "ID": "ladd1994",
        "ENTRYTYPE": "article",
        "title": "Numerical simulations of particulate suspensions via a discretized Boltzmann equation. Part 1. Theoretical foundation",
        "author": "Anthony J. C. Ladd",
        "year": "1994",
    }
    api_data = {
        "title": "Numerical simulations of particulate suspensions via a discretized Boltzmann equation. Part I. Theoretical Foundation",
        "authors": ["Anthony J. C. Ladd"],
        "year": "1994",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=98, lang="en")
    assert res["status"] == "OK"
    assert res["checks"]["title"]["state"] == "matched"

    # Additional structural markers (Phase III <-> Phase 3, Volume IV <-> Volume 4)
    assert title_word_difference(
        normalize_title("A Phase III Randomized Clinical Trial"),
        normalize_title("A Phase 3 Randomized Clinical Trial"),
    ) == ("same", [])
    assert title_word_difference(
        normalize_title("Handbook of Statistics Volume IV"),
        normalize_title("Handbook of Statistics Volume 4"),
    ) == ("same", [])

    # Genuine number / part mismatches MUST remain critical TITLE_MISMATCH!
    for left_t, right_t in (
        ("Boltzmann Equation Part 1 Theoretical Foundation", "Boltzmann Equation Part 2 Theoretical Foundation"),
        ("Boltzmann Equation Part 1 Theoretical Foundation", "Boltzmann Equation Part II Theoretical Foundation"),
        ("Boltzmann Equation Part I Theoretical Foundation", "Boltzmann Equation Part II Theoretical Foundation"),
        ("GPT-4 Technical Report on Multimodal Reasoning", "GPT-3 Technical Report on Multimodal Reasoning"),
        ("An Image is Worth 16x16 Words at Scale", "An Image is Worth 32x32 Words at Scale"),
    ):
        bad_entry = {"ID": "bad", "ENTRYTYPE": "article", "title": left_t, "author": "Alice Smith", "year": "2024"}
        bad_api = {"title": right_t, "authors": ["Alice Smith"], "year": "2024"}
        bad_res = compare_entry(bad_entry, api_data=bad_api, source="crossref_title", match_score=92, lang="en")
        assert bad_res["checks"]["title"]["state"] == "mismatch"
        assert any(i["code"] == "TITLE_MISMATCH" for i in bad_res["issue_details"])


def test_is_pdf_glued_title() -> None:
    assert is_pdf_glued_title("Compositional3dassetscreationusing diffusion models") is True
    assert is_pdf_glued_title("Deepresiduallearningforvisualrecognition") is True
    assert is_pdf_glued_title("Deep Residual Learning for Image Recognition") is False
    # Ignore URLs and DOIs
    assert is_pdf_glued_title("Dataset at https://github.com/superlongorganization/superlongrepositoryname") is False
    assert is_pdf_glued_title("Record 10.1000/verylongunbrokendoisuffixidentifier123456") is False
    # Ignore CJK titles with no spaces
    assert is_pdf_glued_title("基于深度残差网络的大规模多模态表征学习与推理方法研究") is False


def test_identifiers_helpers() -> None:
    assert normalize_doi("https://doi.org/10.48550/arXiv.1706.03762") == "10.48550/arXiv.1706.03762"
    assert normalize_doi("doi:10.1145/12345.67890") == "10.1145/12345.67890"
    assert extract_arxiv_id("https://arxiv.org/pdf/2301.12345v2.pdf") == "2301.12345v2"
    assert extract_arxiv_id("10.48550/arXiv.1706.03762") == "1706.03762"
    assert extract_arxiv_id({"eprint": "2401.00001", "archiveprefix": "arXiv"}) == "2401.00001"
    assert extract_arxiv_id({"journal": "arXiv preprint arXiv:1706.03762"}) == "1706.03762"
    assert github_repository("https://github.com/bulletphysics/bullet3.git") == "bulletphysics/bullet3"
    assert github_repository("https://github.com/bulletphysics/bullet3/issues/1") == ""


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("NeurIPS", "Advances in Neural Information Processing Systems", True),
        ("NIPS", "Advances in Neural Information Processing Systems", True),
        ("NeurIPS 2023", "Thirty-seventh Conference on Neural Information Processing Systems", True),
        ("ICLR", "International Conference on Learning Representations", True),
        ("ICML", "Proceedings of the International Conference on Machine Learning", True),
        ("CVPR", "2023 IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR)", True),
        ("ICCV", "IEEE/CVF International Conference on Computer Vision", True),
        ("ECCV", "European Conference on Computer Vision", True),
        ("ACL", "Proceedings of the 61st Annual Meeting of the Association for Computational Linguistics", True),
        ("EMNLP", "Proceedings of the 2023 Conference on Empirical Methods in Natural Language Processing", True),
        ("EMNLP", "Findings of the Association for Computational Linguistics: EMNLP 2023", False),
        ("NAACL", "North American Chapter of the Association for Computational Linguistics", True),
        ("EACL", "European Chapter of the Association for Computational Linguistics", True),
        ("TACL", "Transactions of the Association for Computational Linguistics", True),
        ("AAAI", "Proceedings of the AAAI Conference on Artificial Intelligence", True),
        ("IJCAI", "International Joint Conference on Artificial Intelligence", True),
        ("SIGGRAPH", "ACM Transactions on Graphics", False),
        ("RSS", "Robotics: Science and Systems", True),
        ("ICRA", "IEEE International Conference on Robotics and Automation", True),
        ("IROS", "IEEE/RSJ International Conference on Intelligent Robots and Systems", True),
        ("CoRL", "Conference on Robot Learning", True),
        ("KDD", "ACM SIGKDD International Conference on Knowledge Discovery and Data Mining", True),
        ("WWW", "Proceedings of the ACM Web Conference 2024", True),
        ("SIGIR", "ACM SIGIR Conference on Research and Development in Information Retrieval", True),
        ("CHI", "CHI Conference on Human Factors in Computing Systems", True),
        ("OSDI", "USENIX Symposium on Operating Systems Design and Implementation", True),
        ("SOSP", "ACM Symposium on Operating Systems Principles", True),
        ("NSDI", "USENIX Symposium on Networked Systems Design and Implementation", True),
        ("TPAMI", "IEEE Transactions on Pattern Analysis and Machine Intelligence", True),
        ("JMLR", "Journal of Machine Learning Research", True),
        ("PNAS", "Proceedings of the National Academy of Sciences of the United States of America", True),
        ("Nature", "Nature", True),
        ("Science", "Science", True),
        # Cross-discipline BioMed, Physics, Math, Systems & Security venues
        ("NEJM", "The New England Journal of Medicine", True),
        ("N Engl J Med", "New England Journal of Medicine", True),
        ("Lancet", "The Lancet", True),
        ("BMJ", "British Medical Journal", True),
        ("JAMA", "Journal of the American Medical Association", True),
        ("Cell", "Cell", True),
        ("Nat Med", "Nature Medicine", True),
        ("Nat Methods", "Nature Methods", True),
        ("Nat Biotechnol", "Nature Biotechnology", True),
        ("Nat Commun", "Nature Communications", True),
        ("Sci Adv", "Science Advances", True),
        ("PRL", "Physical Review Letters", True),
        ("Phys. Rev. Lett.", "Physical Review Letters", True),
        ("PRD", "Physical Review D", True),
        ("Phys. Rev. D", "Physical Review D", True),
        ("JHEP", "Journal of High Energy Physics", True),
        ("Ann. Math.", "Annals of Mathematics", True),
        ("IEEE S&P", "IEEE Symposium on Security and Privacy", True),
        ("CCS", "Proceedings of the ACM SIGSAC Conference on Computer and Communications Security", True),
        ("USENIX Security", "32nd USENIX Security Symposium", True),
        ("NDSS", "Network and Distributed System Security Symposium", True),
        ("PLDI", "ACM SIGPLAN Conference on Programming Language Design and Implementation", True),
        ("POPL", "Symposium on Principles of Programming Languages", True),
        ("ISCA", "International Symposium on Computer Architecture", True),
        ("MICRO", "56th IEEE/ACM International Symposium on Microarchitecture", True),
        ("MICRO-56", "International Symposium on Microarchitecture", True),
        ("ASPLOS", "Architectural Support for Programming Languages and Operating Systems", True),
        ("PVLDB", "Proceedings of the VLDB Endowment", True),
        ("VLDB", "Very Large Data Bases", True),
        ("SIGMOD", "ACM SIGMOD International Conference on Management of Data", True),
        ("ICSE", "International Conference on Software Engineering", True),
        ("FSE", "Foundations of Software Engineering", True),
        ("MICCAI", "Medical Image Computing and Computer Assisted Intervention", True),
        ("Bioinformatics", "Bioinformatics", True),
        ("ISMB", "Intelligent Systems for Molecular Biology", True),
        # Non-matching venues MUST return False (zero cross-venue collisions!)
        ("NeurIPS", "ICLR", False),
        ("ACL", "TACL", False),
        ("ACL", "Findings of the Association for Computational Linguistics: EMNLP 2023", False),
        ("Nature", "Nature Machine Intelligence", False),
        ("Nature", "Nature Medicine", False),
        ("Nature Medicine", "Nature Communications", False),
        ("Nature Medicine", "Nature Biotechnology", False),
        ("Science", "Science Advances", False),
        ("Cell", "Cell Reports", False),
        ("Lancet", "Lancet Oncology", False),
        ("PRL", "PRD", False),
        ("Bioinformatics", "BMC Bioinformatics", False),
        ("MICRO", "IEEE Micro", False),
    ],
)
def test_canonical_venue_match(left: str, right: str, expected: bool) -> None:
    assert normalize_venue(left)
    assert canonical_venue_match(left, right) is expected


def test_compare_entry_formats_similarity_to_one_decimal_place() -> None:
    entry = {
        "ID": "sim1",
        "ENTRYTYPE": "article",
        "title": "Deep Residual Learning for Visual Recognition",
        "author": "Kaiming He",
        "year": "2016",
    }
    api_data = {
        "title": "Deep Residual Learning for Image Recognition",
        "authors": ["Kaiming He"],
        "year": "2016",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=91, lang="en")
    msg = res["issues"][0]
    # Must contain a 1-decimal percentage (e.g. 90.9%) and NEVER a raw float like 90.9090909%
    assert re.search(r"\b\d{1,3}\.\d%", msg)
    assert not re.search(r"\d\.\d{2,}%", msg)


def test_compare_entry_retracted_emits_error_and_flag() -> None:
    entry = {
        "ID": "ret2020",
        "ENTRYTYPE": "article",
        "title": "Retracted Study on Example Phenomenon",
        "author": "Alice Smith",
        "year": "2020",
        "doi": "10.1000/retracted",
    }
    api_data = {
        "title": "Retracted Study on Example Phenomenon",
        "authors": ["Alice Smith"],
        "year": "2020",
        "doi": "10.1000/retracted",
        "retracted": True,
        "retraction_notice": "Retraction Watch / Crossref update-to",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref", match_score=100, lang="en")
    assert res["retracted"] is True
    assert res["status"] == "ERROR"
    assert any(item["code"] == "RETRACTED" and item["severity"] == "error" for item in res["issue_details"])


def test_compare_entry_annotates_benign_preprint_year_drift() -> None:
    entry = {
        "ID": "vaswani2017",
        "ENTRYTYPE": "inproceedings",
        "title": "Attention Is All You Need",
        "author": "Ashish Vaswani and Noam Shazeer",
        "booktitle": "NeurIPS",
        "year": "2018",
    }
    api_data = {
        "title": "Attention Is All You Need",
        "authors": ["Ashish Vaswani", "Noam Shazeer"],
        "year": "2017",
        "venue": "arXiv",
        "arxiv_id": "1706.03762",
    }
    res = compare_entry(entry, api_data=api_data, source="arxiv_title", match_score=100, lang="en")
    assert res["checks"]["year"]["state"] == "needs_review"
    assert res["checks"]["year"]["benign_preprint_year_drift"] is True
    year_issue = next(i for i in res["issue_details"] if i["code"] == "YEAR_DIFFERENCE")
    assert year_issue["benign_preprint_year_drift"] is True


def test_compare_entry_thesis_types_verify_authors_and_valid_check_states() -> None:
    for kind in ("phdthesis", "mastersthesis", "thesis"):
        entry = {
            "ID": f"t_{kind}",
            "ENTRYTYPE": kind,
            "title": "Advances in Formal Verification",
            "author": "Alice Fake",
            "year": "2022",
        }
        api_data = {
            "title": "Advances in Formal Verification",
            "authors": ["Bob Real"],
            "year": "2022",
        }
        res = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=100, lang="zh")
        assert res["checks"]["authors"]["state"] == "mismatch"
        assert any(i["code"] == "AUTHOR_MISMATCH" for i in res["issue_details"])
        for check in res["checks"].values():
            assert check["state"] in CHECK_STATES


def test_compare_entry_not_found_unverified_and_pdf_glued_extraction() -> None:
    entry = {
        "ID": "glued",
        "ENTRYTYPE": "article",
        "title": "Compositional3dassetscreationusing diffusion",
        "author": "Alice Smith",
        "year": "2024",
    }
    nf = compare_entry(entry, api_data=None, source=None, match_score=0, lang="en")
    assert nf["status"] == "NOT_FOUND"
    codes = {i["code"] for i in nf["issue_details"]}
    assert {"SOURCE_NOT_FOUND", "PDF_GLUED_EXTRACTION"} <= codes

    unv = compare_entry(
        entry,
        api_data=None,
        source=None,
        match_score=0,
        api_errors=["crossref: timeout"],
        lang="zh",
    )
    assert unv["status"] == "UNVERIFIED"
    assert any(i["code"] == "SOURCE_UNAVAILABLE" for i in unv["issue_details"])


def test_compare_entry_book_editors_doi_mismatch_and_software_version() -> None:
    book = {
        "ID": "book2023",
        "ENTRYTYPE": "book",
        "title": "Handbook of Citation Auditing",
        "editor": "Alice Smith",
        "year": "2023",
        "doi": "10.1000/wrong",
    }
    api_data = {
        "title": "Handbook of Citation Auditing",
        "authors": [],
        "editors": ["Alice Smith"],
        "year": "2023",
        "doi": "10.1000/right",
    }
    res = compare_entry(book, api_data=api_data, source="crossref", match_score=100, lang="en")
    assert res["checks"]["authors"]["state"] == "not_provided"
    assert res["checks"]["editors"]["state"] == "matched"
    assert res["checks"]["identifier"]["state"] == "mismatch"
    assert any(i["code"] == "DOI_MISMATCH" for i in res["issue_details"])

    sw = {
        "ID": "pkg1",
        "ENTRYTYPE": "software",
        "title": "CiteSieve",
        "author": "{CiteSieve Team}",
        "year": "2026",
        "version": "1.0.0",
    }
    sw_api = {
        "source": "github_citation",
        "title": "CiteSieve",
        "authors": ["CiteSieve Team"],
        "year": "2026",
        "software_version": "v2.0.0",
    }
    sw_res = compare_entry(sw, api_data=sw_api, source="github_citation", match_score=100, lang="en")
    assert sw_res["checks"]["software_version"]["state"] == "needs_review"
    assert any(i["code"] == "SOFTWARE_VERSION_MISMATCH" for i in sw_res["issue_details"])


def test_is_title_with_glued_suffix_accepts_pdf_venues_and_rejects_hallucinations() -> None:
    # Real PDF glued trailing venue cases (arXiv:2612.13684v1 ref-060 & ref-055)
    assert is_title_with_glued_suffix(
        "Interaction models for collaborative agents . Thinking Machines Lab: Connectionism",
        "Interaction models for collaborative agents",
    )
    assert is_title_with_glued_suffix(
        "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation.Science Advances, 9(13)",
        "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation",
    )
    assert is_title_with_glued_suffix(
        "Scaling Vision Transformers to Large Datasets (NeurIPS 2024)",
        "Scaling Vision Transformers to Large Datasets",
    )

    # Short api_title (< 4 normalized words) MUST be rejected
    assert not is_title_with_glued_suffix(
        "Deep Learning. Science Advances, 9(13)",
        "Deep Learning",
    )
    # Negations, mid-title number swaps, and fabricated sequels MUST be rejected
    assert not is_title_with_glued_suffix(
        "Learning Representations without Contrastive Loss",
        "Learning Representations with Contrastive Loss",
    )
    assert not is_title_with_glued_suffix(
        "Attention Is All You Need Without Self-Attention",
        "Attention Is All You Need",
    )
    assert not is_title_with_glued_suffix(
        "GPT-5 Technical Report for Multimodal Reasoning. Science Advances, 9(13)",
        "GPT-4 Technical Report for Multimodal Reasoning",
    )
    assert not is_title_with_glued_suffix(
        "Deep Residual Learning for Image Recognition: Part 2",
        "Deep Residual Learning for Image Recognition",
    )
    assert not is_title_with_glued_suffix(
        "Deep Residual Learning for Image Recognition. Part 2",
        "Deep Residual Learning for Image Recognition",
    )
    assert not is_title_with_glued_suffix(
        "Deep Residual Learning for Image Recognition. Revisited",
        "Deep Residual Learning for Image Recognition",
    )
    assert not is_title_with_glued_suffix(
        "Deep Residual Learning for Image Recognition v2",
        "Deep Residual Learning for Image Recognition",
    )


def test_compare_entry_pdf_glued_suffix_emits_needs_review_not_mismatch() -> None:
    entry = {
        "ID": "ref055",
        "ENTRYTYPE": "article",
        "title": "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation.Science Advances, 9(13)",
        "author": "Andrew Reece and Gus Cooney",
        "year": "2023",
        "_extraction_review": True,
    }
    api_data = {
        "title": "The CANDOR corpus: Insights from a large multimodal dataset of naturalistic conversation",
        "authors": ["Andrew Reece", "Gus Cooney"],
        "year": "2023",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref", match_score=90, lang="en")
    assert res["status"] == "WARNING"
    assert res["checks"]["title"]["state"] == "needs_review"
    assert res["original_fields"].get("_extraction_review") is True
    codes = {i["code"] for i in res["issue_details"]}
    assert "PDF_TITLE_SUFFIX_GLUED" in codes
    assert "TITLE_MISMATCH" not in codes

    # Mid-title negation corruption MUST still be TITLE_MISMATCH error
    bad_entry = {
        "ID": "neg1",
        "ENTRYTYPE": "article",
        "title": "Learning Representations without Contrastive Loss",
        "author": "Alice Smith",
        "year": "2024",
        "_extraction_review": True,
    }
    bad_api = {
        "title": "Learning Representations with Contrastive Loss",
        "authors": ["Alice Smith"],
        "year": "2024",
    }
    bad_res = compare_entry(bad_entry, api_data=bad_api, source="crossref_title", match_score=93, lang="en")
    assert bad_res["status"] == "ERROR"
    assert bad_res["checks"]["title"]["state"] == "mismatch"
    assert any(i["code"] == "TITLE_MISMATCH" for i in bad_res["issue_details"])


def test_normalize_title_strips_html_jats_and_unescapes_entities() -> None:
    assert normalize_title("<i>p</i>-extensions of number fields") == "p extensions of number fields"
    assert (
        normalize_title("Catalytic Reduction of CO<sub>2</sub> &amp; H<sub>2</sub>O &ndash; A Review")
        == normalize_title("Catalytic Reduction of CO2 & H2O - A Review")
    )
    assert (
        normalize_title("<scp>DNA</scp> <jats:italic>in vivo</jats:italic> 10<sup>6</sup>&#x2013;fold")
        == "dna in vivo 106 fold"
    )
    entry = {
        "ID": "yakovlev",
        "ENTRYTYPE": "article",
        "title": "On p-extensions of local fields with wild ramification",
        "author": "A. V. Yakovlev",
        "year": "1975",
    }
    api_data = {
        "title": "On <i>p</i>-extensions of local fields with wild ramification",
        "authors": ["A. V. Yakovlev"],
        "year": "1975",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=100, lang="en")
    assert res["status"] == "OK"
    assert res["checks"]["title"]["state"] == "matched"


@pytest.mark.parametrize(
    ("left", "right", "expected_kind"),
    [
        ("Self-Supervised Representation Learning for Medical Imaging", "Supervised Representation Learning for Medical Imaging", "critical"),
        ("Selfsupervised Representation Learning for Medical Imaging", "Supervised Representation Learning for Medical Imaging", "critical"),
        ("Sub-Linear Algorithms for Graph Streaming", "Linear Algorithms for Graph Streaming", "critical"),
        ("Sublinear Algorithms for Graph Streaming", "Linear Algorithms for Graph Streaming", "critical"),
        ("Semi-Supervised Node Classification on Citation Graphs", "Supervised Node Classification on Citation Graphs", "critical"),
        ("Weakly-Supervised Object Localization in Natural Scenes", "Supervised Object Localization in Natural Scenes", "critical"),
        ("Over-Parameterized Neural Networks Generalize Well", "Parameterized Neural Networks Generalize Well", "critical"),
        ("Over-Smoothing Analysis in Graph Neural Networks", "Under-Smoothing Analysis in Graph Neural Networks", "critical"),
        ("Multi-Modal Foundation Models for Clinical Triage", "Mono-Modal Foundation Models for Clinical Triage", "critical"),
        ("Unidirectional Attention for Streaming Speech Models", "Bidirectional Attention for Streaming Speech Models", "critical"),
        ("Uni-Directional Attention for Streaming Speech Models", "Bi-Directional Attention for Streaming Speech Models", "critical"),
        # Prepositional 'over' vs 'on' must stay minor (not false-positive critical)
        ("Multi-Hop Reasoning Over Knowledge Graphs", "Multi-Hop Reasoning on Knowledge Graphs", "minor"),
    ],
)
def test_hyphen_split_modifier_and_polarity_contrasts(
    left: str, right: str, expected_kind: str
) -> None:
    kind, words = title_word_difference(normalize_title(left), normalize_title(right))
    assert kind == expected_kind
    assert words


def test_repeated_acronym_digit_does_not_trigger_numeric_conflict() -> None:
    # Real holdout-round2 case (1801.01204v1:icd9)
    entry = {
        "ID": "icd9",
        "ENTRYTYPE": "article",
        "title": "International Classification of Diseases, 9th revision (icd9)",
        "author": "World Health Organization",
        "year": "1978",
    }
    api_data = {
        "title": "International Classification of Diseases (ICD), 9th revision",
        "authors": ["World Health Organization"],
        "year": "1978",
    }
    res = compare_entry(entry, api_data=api_data, source="crossref_title", match_score=96, lang="en")
    assert res["checks"]["title"]["state"] != "mismatch"
    assert not any(i["code"] == "TITLE_MISMATCH" for i in res["issue_details"])

    # Genuine distinct number in acronym (icd10 vs 9th revision) MUST still mismatch!
    bad_entry = {**entry, "title": "International Classification of Diseases, 9th revision (icd10)"}
    bad_res = compare_entry(bad_entry, api_data=api_data, source="crossref_title", match_score=94, lang="en")
    assert bad_res["checks"]["title"]["state"] == "mismatch"


def test_venue_track_qualifiers_acm_tog_and_series_letters() -> None:
    from citesieve.core.compare.venues import canonical_venue_display

    # Track qualifiers must never collapse to main conferences in matching OR display
    for main, qualified in (
        ("ACL", "Proceedings of the Workshop on Trustworthy NLP at ACL 2024"),
        ("EMNLP", "Findings of the Association for Computational Linguistics: EMNLP 2023"),
        ("CVPR", "CVPR 2024 Workshop on Autonomous Driving"),
        ("NeurIPS", "NeurIPS 2024 Tutorial on Foundation Models"),
        ("ACL", "Proceedings of the ACL 2024 System Demonstrations"),
        ("WWW", "Companion Proceedings of the ACM Web Conference 2024"),
        ("ACL", "ACL 2024 Student Research Workshop"),
        ("NAACL", "NAACL 2024 Industry Track"),
    ):
        assert canonical_venue_match(main, qualified) is False
        assert canonical_venue_display(qualified, style="short") == qualified
        assert canonical_venue_display(qualified, style="full") == qualified

    # ACM TOG separated from SIGGRAPH
    assert canonical_venue_match("SIGGRAPH", "ACM Transactions on Graphics") is False
    assert canonical_venue_display("ACM Transactions on Graphics", style="short") == "ACM TOG"
    assert canonical_venue_display("SIGGRAPH", style="short") == "SIGGRAPH"

    # Distinct trailing series letters/numerals must NOT fuzzy-match
    assert canonical_venue_match("Physical Review C", "Physical Review E") is False
    assert canonical_venue_match("Phys. Rev. C", "Phys. Rev. E") is False
    assert canonical_venue_match("Journal of Physics A", "Journal of Physics B") is False
    assert canonical_venue_match("J. Phys. A", "J. Phys. B") is False
    assert canonical_venue_match("Annals of Statistics Series I", "Annals of Statistics Series II") is False
    # Same series letter still matches cleanly
    assert canonical_venue_match("Phys. Rev. C", "Physical Review C") is True
