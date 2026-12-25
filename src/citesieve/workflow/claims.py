"""Optional Phase 2 citation-claim consistency verification against authoritative abstracts.

Strictly independent from bibliography existence/metadata verification: NEVER mutates
result['status'] or result['hallucination_risk'].
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from rapidfuzz import fuzz

from citesieve import __version__, sources
from citesieve.i18n import normalize_lang
from citesieve.project.intake import _check_provider_url

_DISCLAIMER: dict[str, str] = {
    "zh": "仅基于公开摘要，不构成全文判决；请对照原文核实细节。",
    "en": "Based on public abstract only; does not constitute a full-text judgment.",
}

_MAX_LLM_ABSTRACT_CHARS: int = 6000
_LLM_RETRY_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
_LLM_MAX_RETRIES: int = 2
_LLM_MAX_WORKERS: int = 4

_STOPWORDS: frozenset[str] = frozenset(
    {
        "about", "above", "after", "again", "against", "also", "although", "among",
        "another", "approach", "based", "because", "been", "before", "being", "between",
        "both", "could", "demonstrate", "demonstrated", "demonstrates", "does", "during",
        "each", "either", "even", "existing", "first", "following", "found", "from",
        "further", "have", "having", "however", "into", "just", "like", "many", "method",
        "methods", "model", "models", "more", "most", "much", "only", "other", "over",
        "paper", "papers", "present", "presented", "presents", "previous", "prior",
        "propose", "proposed", "proposes", "recent", "recently", "report", "reported",
        "result", "results", "same", "several", "show", "showed", "shown", "shows",
        "similar", "since", "some", "study", "such", "than", "that", "their", "them",
        "then", "there", "these", "they", "this", "those", "through", "under", "used",
        "using", "very", "well", "were", "what", "when", "where", "which", "while",
        "with", "within", "without", "work", "works", "would", "citation",
    }
)

_SHORT_STOPWORDS: frozenset[str] = frozenset(
    {
        "in", "on", "at", "to", "of", "by", "as", "is", "it", "or", "an", "be", "we",
        "he", "if", "no", "so", "up", "do", "go", "my", "us", "me", "the", "and", "for",
        "are", "but", "not", "you", "all", "can", "had", "her", "was", "one", "our",
        "out", "has", "his", "how", "its", "may", "new", "now", "old", "see", "two",
        "way", "who", "did", "get", "let", "put", "say", "she", "too", "use", "fig",
        "eq", "tab", "sec", "ref", "et", "al", "vs", "via", "per",
    }
)

_LOWERCASE_DOMAIN_ACRONYMS: frozenset[str] = frozenset(
    {
        "llm", "cnn", "gan", "rag", "nlp", "vit", "auc", "f1", "rl", "dna", "rna",
        "iou", "gpu", "cpu", "gnn", "rnn", "vae", "mlp", "svm", "knn", "pca", "svd",
        "ner", "ocr", "qa", "kv", "fid", "mse", "mae", "snr", "fps", "dpo", "sft",
        "moe", "fp8", "bf16",
    }
)

_EN_WORD_RE = re.compile(r"[a-z][a-z0-9_-]{3,}")
_SHORT_ACRONYM_RE = re.compile(r"\b(?:[A-Z][A-Z0-9]{1,2}|[a-z][A-Z][A-Za-z0-9]|[A-Z][a-z][A-Z])\b")
_SHORT_LOWER_WORD_RE = re.compile(r"\b[a-z][a-z0-9]{1,2}\b")
_CJK_CHUNK_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_NUMERIC_CLAIM_RE = re.compile(r"\b\d+(?:\.\d+)?(?:%|\s*x\b|\s*×|\s*(?:ms|s|gb|mb|kb|m|b|k)\b)?", re.I)
_STRUCTURAL_NUM_PREFIX_RE = re.compile(
    r"(?:"
    r"\b(?:table|tables|tab\.?|fig\.?|figs\.?|figure|figures|section|sections|sec\.?|secs\.?|"
    r"eq\.?|eqs\.?|equation|equations|alg\.?|algorithm|algorithms|chapter|ch\.?|appendix|"
    r"step|steps|phase|phases|part|parts|item|items|listing|listings|epoch|epochs)\s*(?:\(\s*)?"
    r"|(?:表|图|节|式|公式|算法|第)\s*"
    r")$",
    re.I,
)
_YEAR_ONLY_RE = re.compile(r"^(?:19|20)\d{2}$")
_ABSTRACT_SENT_RE = re.compile(r"(?<=[.!?。！？])\s+")
_ELLIPSIS_SPLIT_RE = re.compile(r"(?:\[\s*(?:\.\.\.|…)\s*\]|\.{3,}|…)")
_REASONING_MODEL_RE = re.compile(r"^(?:o1|o3|o4|gpt-5)(?:$|[-_.:/])", re.I)
_VALID_LLM_VERDICTS: frozenset[str] = frozenset(
    {"SUPPORTED", "PARTIALLY_SUPPORTED", "NOT_IN_ABSTRACT", "CONTRADICTED"}
)


def _backoff_sleep(seconds: float) -> None:
    time.sleep(seconds)


def is_reasoning_model(model: str) -> bool:
    """Return True for OpenAI-family reasoning models that reject temperature=0."""
    raw = str(model or "").strip()
    if not raw:
        return False
    leaf = raw.rsplit("/", 1)[-1]
    return bool(_REASONING_MODEL_RE.match(raw) or _REASONING_MODEL_RE.match(leaf))


def extract_first_json_object(text: str) -> dict[str, Any]:
    """Extract and parse the first balanced JSON object from an LLM response."""
    cleaned = str(text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass

    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(cleaned):
        start = cleaned.find("{", idx)
        if start < 0:
            break
        try:
            obj, _end = decoder.raw_decode(cleaned, start)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        idx = start + 1
    raise ValueError("LLM response did not contain a valid JSON object")


def _truncate_abstract(abstract: str, max_chars: int = _MAX_LLM_ABSTRACT_CHARS) -> str:
    text = str(abstract or "").strip()
    if len(text) <= max_chars:
        return text
    cutoff = text.rfind(" ", 0, max_chars)
    if cutoff < int(max_chars * 0.7):
        cutoff = max_chars
    return text[:cutoff].rstrip() + "..."


def _norm_for_grounding(text: str) -> str:
    norm = unicodedata.normalize("NFKC", str(text or "")).lower()
    norm = re.sub(r"[^\w\s\u4e00-\u9fff]", " ", norm)
    return re.sub(r"\s+", " ", norm).strip()


def _extract_keywords(text: str) -> set[str]:
    raw_nfkc = unicodedata.normalize("NFKC", str(text or ""))
    norm = raw_nfkc.lower()
    words = {w for w in _EN_WORD_RE.findall(norm) if w not in _STOPWORDS}
    for acr in _SHORT_ACRONYM_RE.findall(raw_nfkc):
        low = acr.lower()
        if low not in _SHORT_STOPWORDS:
            words.add(low)
    for tok in _SHORT_LOWER_WORD_RE.findall(norm):
        if tok in _LOWERCASE_DOMAIN_ACRONYMS:
            words.add(tok)
    for chunk in _CJK_CHUNK_RE.findall(norm):
        if len(chunk) <= 4:
            words.add(chunk)
        else:
            for idx in range(len(chunk) - 1):
                words.add(chunk[idx : idx + 2])
    return words


def _extract_claim_numbers(text: str) -> set[str]:
    norm_text = unicodedata.normalize("NFKC", str(text or ""))
    nums: set[str] = set()
    for m in _NUMERIC_CLAIM_RE.finditer(norm_text):
        prefix = norm_text[max(0, m.start() - 24) : m.start()]
        if _STRUCTURAL_NUM_PREFIX_RE.search(prefix):
            continue
        raw = re.sub(r"\s+", "", m.group(0)).lower()
        core_num = re.match(r"\d+(?:\.\d+)?", raw)
        if not core_num:
            continue
        digits = core_num.group(0)
        if _YEAR_ONLY_RE.fullmatch(digits) and not raw.endswith("%"):
            continue
        # Ignore bare single digits like "1" or "2" unless attached to %/x/units
        if len(digits) == 1 and raw == digits:
            continue
        nums.add(digits)
    return nums


def _best_abstract_sentence(claim_text: str, abstract: str) -> str:
    sentences = [s.strip() for s in _ABSTRACT_SENT_RE.split(abstract.strip()) if s.strip()]
    if not sentences:
        return abstract.strip()[:300]
    claim_kw = _extract_keywords(claim_text)
    if not claim_kw:
        return sentences[0][:300]
    best = max(
        sentences,
        key=lambda s: (len(claim_kw & _extract_keywords(s)), fuzz.token_set_ratio(claim_text, s)),
    )
    return best[:360]


def _verify_quote_grounding(quote: str, abstract: str) -> bool:
    """Mandatory anti-hallucination check: quote must appear verbatim or fuzzy >= 88% in abstract.

    Supports ellipsis-split quotes (e.g. ``segment A ... segment B``) by requiring every
    non-empty segment to be at least 16 normalized chars and grounded in the abstract.
    """
    raw_quote = str(quote or "").strip()
    norm_abs = _norm_for_grounding(abstract)
    if not raw_quote or not norm_abs:
        return False
    if _ELLIPSIS_SPLIT_RE.search(raw_quote):
        segments = [_norm_for_grounding(seg) for seg in _ELLIPSIS_SPLIT_RE.split(raw_quote)]
        segments = [seg for seg in segments if seg]
        if not segments:
            return False
        for seg in segments:
            if len(seg) < 16:
                return False
            if seg not in norm_abs and float(fuzz.partial_ratio(seg, norm_abs)) < 88.0:
                return False
        return True
    norm_quote = _norm_for_grounding(raw_quote)
    if len(norm_quote) < 8:
        return False
    if norm_quote in norm_abs:
        return True
    return float(fuzz.partial_ratio(norm_quote, norm_abs)) >= 88.0


def _lexical_claim_check(
    claim_sentence: str,
    claim_context: str,
    abstract: str,
    *,
    lang: str,
) -> dict[str, Any]:
    claim_text = claim_context or claim_sentence
    claim_kw = _extract_keywords(claim_text)
    abs_kw = _extract_keywords(abstract)
    matched = sorted(claim_kw & abs_kw)
    overlap_ratio = len(matched) / max(1, len(claim_kw))

    claim_nums = _extract_claim_numbers(claim_sentence or claim_text)
    abs_nums = _extract_claim_numbers(abstract)
    missing_nums = sorted(n for n in claim_nums if n not in abs_nums)

    flags: list[str] = []
    if missing_nums:
        flags.append("NUMERIC_MISMATCH_HINT")

    if len(matched) == 0:
        verdict = "NOT_IN_ABSTRACT"
        rationale = (
            "正文引述关键词未在公开摘要中出现，建议核对原文正文。"
            if lang == "zh"
            else "Claim keywords were not found in the public abstract; check full text."
        )
    elif missing_nums:
        verdict = "NUMERIC_MISMATCH_HINT"
        num_str = ", ".join(missing_nums[:4])
        rationale = (
            f"正文提及数值（{num_str}）未见于摘要（命中关键词 {len(matched)} 个），请核对实验数据。"
            if lang == "zh"
            else f"Claim numbers ({num_str}) do not appear in the abstract ({len(matched)} matched terms)."
        )
    elif len(matched) >= 3 or overlap_ratio >= 0.35:
        verdict = "LEXICAL_MATCH"
        rationale = (
            f"摘要命中 {len(matched)} 个核心术语（重合度 {overlap_ratio * 100:.0f}%）。"
            if lang == "zh"
            else f"Abstract overlaps on {len(matched)} key terms ({overlap_ratio * 100:.0f}% overlap)."
        )
    else:
        verdict = "LOW_OVERLAP"
        rationale = (
            f"摘要仅命中 {len(matched)} 个相关词，可能引述了正文细节而非摘要内容。"
            if lang == "zh"
            else f"Only {len(matched)} overlapping term(s) in abstract; claim may refer to full-text details."
        )

    best_quote = _best_abstract_sentence(claim_text, abstract) if matched else ""
    return {
        "verdict": verdict,
        "claim_quote": claim_sentence[:360],
        "abstract_quote": best_quote,
        "rationale": rationale,
        "matched_keywords": matched[:12],
        "overlap_ratio": round(overlap_ratio, 3),
        "flags": flags,
        "grounding_verified": bool(best_quote),
        "grounding_failed": False,
    }


def _llm_claim_check(
    claim_sentence: str,
    claim_context: str,
    abstract: str,
    provider: dict[str, Any],
    *,
    allow_private_provider: bool,
    lang: str,
) -> dict[str, Any]:
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    model = str(provider.get("model") or "").strip()
    api_key = str(provider.get("api_key") or "").strip()
    if not base_url or not model:
        raise ValueError("LLM provider requires base_url and model")
    if "\n" in api_key or "\r" in api_key:
        raise ValueError("Invalid API key header characters")
    _check_provider_url(base_url, allow_private_provider=allow_private_provider)

    endpoint = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    system_prompt = (
        "You verify whether a citing manuscript's claim is consistent with the cited paper's abstract ONLY. "
        'Return strict JSON: {"verdict":"SUPPORTED|PARTIALLY_SUPPORTED|NOT_IN_ABSTRACT|CONTRADICTED",'
        '"claim_quote":"exact quote from claim","abstract_quote":"exact verbatim quote from abstract",'
        '"rationale":"1-2 concise sentences"}. '
        "Never fabricate quotes; abstract_quote MUST be copied verbatim from the provided abstract "
        "(leave abstract_quote empty when verdict is NOT_IN_ABSTRACT)."
    )
    if lang == "zh":
        system_prompt += " Write the rationale in Simplified Chinese (简体中文)."
    prompt_abstract = _truncate_abstract(abstract)
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "claim_sentence": claim_sentence,
                        "claim_context": claim_context,
                        "cited_abstract": prompt_abstract,
                        "language": lang,
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    if not is_reasoning_model(model):
        body["temperature"] = 0

    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"CiteSieve/{__version__}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, hdrs: Any, newurl: str) -> Any:
            _check_provider_url(newurl, allow_private_provider=allow_private_provider)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    handlers: list[Any] = []
    ep_host = (urllib.parse.urlsplit(endpoint).hostname or "").strip("[]").casefold()
    if ep_host in {"127.0.0.1", "localhost", "::1"}:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(_SafeRedirect())
    opener = urllib.request.build_opener(*handlers)

    def _call_once(req_body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            endpoint, data=json.dumps(req_body).encode("utf-8"), headers=headers, method="POST"
        )
        with opener.open(req, timeout=45) as resp:
            raw_resp = resp.read(1024 * 1024 + 1)
            if len(raw_resp) > 1024 * 1024:
                raise ValueError("LLM response exceeded 1MB limit")
            return json.loads(raw_resp.decode("utf-8"))

    retried_without_temp = False
    attempt = 0
    try:
        while True:
            try:
                payload = _call_once(body)
                break
            except urllib.error.HTTPError as exc:
                if exc.code == 400 and "temperature" in body and not retried_without_temp:
                    body = {k: v for k, v in body.items() if k != "temperature"}
                    retried_without_temp = True
                    continue
                if exc.code in _LLM_RETRY_STATUSES and attempt < _LLM_MAX_RETRIES:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    delay = 0.5 * (2 ** attempt)
                    if retry_after:
                        try:
                            delay = min(5.0, max(0.1, float(retry_after)))
                        except ValueError:
                            pass
                    attempt += 1
                    _backoff_sleep(delay)
                    continue
                raise
        content = str(payload["choices"][0]["message"]["content"]).strip()
        parsed = extract_first_json_object(content)
    except (urllib.error.URLError, OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        return {
            "verdict": "UNVERIFIED",
            "claim_quote": claim_sentence[:360],
            "abstract_quote": "",
            "rationale": f"LLM claim check failed: {exc}",
            "matched_keywords": [],
            "overlap_ratio": 0.0,
            "flags": ["LLM_ERROR"],
            "grounding_verified": False,
            "grounding_failed": False,
        }

    verdict = str(parsed.get("verdict") or "").strip().upper()
    if verdict not in _VALID_LLM_VERDICTS:
        verdict = "UNVERIFIED"
    claim_quote = str(parsed.get("claim_quote") or claim_sentence).strip()
    abstract_quote = str(parsed.get("abstract_quote") or "").strip()
    rationale = str(parsed.get("rationale") or "").strip()

    # Mandatory anti-hallucination quote grounding verification.
    # For NOT_IN_ABSTRACT, ignore any placeholder quote (e.g. "N/A" / "None") rather than
    # downgrading a valid NOT_IN_ABSTRACT verdict to GROUNDING_FAILED.
    if verdict == "NOT_IN_ABSTRACT":
        abstract_quote = ""
        requires_quote = False
        grounded = False
    else:
        requires_quote = verdict in {"SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTED"} or bool(
            abstract_quote
        )
        grounded = _verify_quote_grounding(abstract_quote, abstract) if abstract_quote else False
    grounding_failed = bool(requires_quote and not grounded)
    flags: list[str] = []
    if grounding_failed:
        verdict = "UNVERIFIED"
        flags.append("GROUNDING_FAILED")
        rationale = (
            "模型返回的摘要引文未通过原文匹配校验，已自动降级为未确认（GROUNDING_FAILED）。"
            if lang == "zh"
            else "LLM abstract_quote failed verbatim/fuzzy grounding against the fetched abstract; downgraded to UNVERIFIED."
        )

    matched = sorted(_extract_keywords(claim_context or claim_sentence) & _extract_keywords(abstract))
    return {
        "verdict": verdict,
        "claim_quote": claim_quote[:360],
        "abstract_quote": abstract_quote[:360],
        "rationale": rationale,
        "matched_keywords": matched[:12],
        "overlap_ratio": round(
            len(matched) / max(1, len(_extract_keywords(claim_context or claim_sentence))), 3
        ),
        "flags": flags,
        "grounding_verified": grounded,
        "grounding_failed": grounding_failed,
    }


def check_claims(
    contexts: dict[str, list[dict[str, Any]]],
    results: list[dict[str, Any]],
    *,
    provider: dict[str, Any] | None = None,
    keys: list[str] | None = None,
    allow_private_provider: bool = False,
    lang: str = "zh",
) -> dict[str, Any]:
    """Check citing manuscript claims against fetched abstracts without mutating bibliography verdicts."""
    resolved_lang = normalize_lang(lang)
    disclaimer = _DISCLAIMER[resolved_lang]
    use_llm = bool(
        isinstance(provider, dict)
        and str(provider.get("base_url") or "").strip()
        and str(provider.get("model") or "").strip()
    )
    if use_llm and isinstance(provider, dict):
        base_url = str(provider.get("base_url") or "").strip().rstrip("/")
        api_key = str(provider.get("api_key") or "").strip()
        if "\n" in api_key or "\r" in api_key:
            raise ValueError("Invalid API key header characters")
        _check_provider_url(base_url, allow_private_provider=allow_private_provider)
    mode = "llm" if use_llm else "lexical"

    result_by_key = {str(r.get("key") or ""): r for r in results if isinstance(r, dict)}
    if keys is not None:
        target_keys = list(dict.fromkeys(k for k in keys if k in result_by_key))
    else:
        target_keys = list(dict.fromkeys(k for k in result_by_key if contexts.get(k)))

    fetch_abs = getattr(sources, "fetch_abstract_for_result", None)

    def _resolve_abstract(res: dict[str, Any]) -> dict[str, Any]:
        if callable(fetch_abs):
            try:
                return fetch_abs(res) or {}
            except Exception:
                return {"abstract": "", "source": "", "url": "", "available": False}
        api = res.get("api_data") or {}
        raw_abs = str(api.get("abstract") or (api.get("extra") or {}).get("abstract") or "").strip()
        return {
            "abstract": raw_abs,
            "source": str(res.get("source") or ""),
            "url": str(api.get("url") or ""),
            "available": bool(raw_abs),
        }

    # Cache abstract lookups strictly once per unique citation key (and pre-fetch concurrently for >1 keys)
    abstract_cache: dict[str, dict[str, Any]] = {}
    if len(target_keys) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(target_keys))) as pool:
            futs = {
                k: sources.submit_in_context(pool, _resolve_abstract, result_by_key[k])
                for k in target_keys
            }
            for k in target_keys:
                abstract_cache[k] = futs[k].result()
    elif len(target_keys) == 1:
        only_key = target_keys[0]
        abstract_cache[only_key] = _resolve_abstract(result_by_key[only_key])

    items: list[dict[str, Any] | None] = []
    llm_tasks: list[tuple[int, dict[str, Any], str, str, str]] = []

    for key in target_keys:
        res = result_by_key[key]
        title = str(
            (res.get("api_data") or {}).get("title")
            or res.get("bib_title")
            or (res.get("original_fields") or {}).get("title")
            or ""
        )
        abs_info = abstract_cache.get(key) or _resolve_abstract(res)

        abstract = str(abs_info.get("abstract") or "").strip()
        abs_source = str(abs_info.get("source") or "")
        abs_url = str(abs_info.get("url") or "")

        key_contexts = contexts.get(key) or []
        if not key_contexts:
            # On-demand check without .tex manuscript context: still return fetched abstract cleanly
            items.append(
                {
                    "key": key,
                    "title": title,
                    "file": "",
                    "line": 0,
                    "section": "",
                    "claim_sentence": "",
                    "claim_context": "",
                    "abstract": abstract,
                    "abstract_source": abs_source,
                    "abstract_url": abs_url,
                    "verdict": "UNVERIFIED",
                    "claim_quote": "",
                    "abstract_quote": abstract[:320] if abstract else "",
                    "rationale": (
                        "未提供正文引用上下文（请上传包含 .tex 的项目或粘贴正文句），已附公开摘要供人工对照。"
                        if resolved_lang == "zh"
                        else "No manuscript citation context available (upload a .tex project or provide context); public abstract attached for manual review."
                    ),
                    "matched_keywords": [],
                    "overlap_ratio": 0.0,
                    "flags": ["NO_CONTEXT"],
                    "grounding_verified": False,
                    "grounding_failed": False,
                    "disclaimer": disclaimer,
                }
            )
            continue

        # Check up to first 3 occurrences per key to stay concise
        for ctx in key_contexts[:3]:
            sentence = str(ctx.get("sentence") or "").strip()
            context_text = str(ctx.get("context") or sentence).strip()
            base_item = {
                "key": key,
                "title": title,
                "file": str(ctx.get("file") or ""),
                "line": int(ctx.get("line") or 0),
                "section": str(ctx.get("section") or ""),
                "claim_sentence": sentence,
                "claim_context": context_text,
                "abstract": abstract,
                "abstract_source": abs_source,
                "abstract_url": abs_url,
                "disclaimer": disclaimer,
            }
            if not abstract:
                check_res = {
                    "verdict": "UNVERIFIED",
                    "claim_quote": sentence[:360],
                    "abstract_quote": "",
                    "rationale": (
                        "未能获取该文献的公开摘要，无法进行摘要一致性核查。"
                        if resolved_lang == "zh"
                        else "No public abstract available for this reference."
                    ),
                    "matched_keywords": [],
                    "overlap_ratio": 0.0,
                    "flags": ["NO_ABSTRACT"],
                    "grounding_verified": False,
                    "grounding_failed": False,
                }
                items.append({**base_item, **check_res})
            elif use_llm and isinstance(provider, dict):
                slot = len(items)
                items.append(None)
                llm_tasks.append((slot, base_item, sentence, context_text, abstract))
            else:
                check_res = _lexical_claim_check(
                    sentence, context_text, abstract, lang=resolved_lang
                )
                items.append({**base_item, **check_res})

    if llm_tasks and isinstance(provider, dict):
        if len(llm_tasks) == 1:
            slot, base_item, sentence, context_text, abstract = llm_tasks[0]
            check_res = _llm_claim_check(
                sentence,
                context_text,
                abstract,
                provider,
                allow_private_provider=allow_private_provider,
                lang=resolved_lang,
            )
            items[slot] = {**base_item, **check_res}
        else:
            workers = min(_LLM_MAX_WORKERS, len(llm_tasks))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                fut_map = {
                    slot: (
                        base_item,
                        sources.submit_in_context(
                            pool,
                            _llm_claim_check,
                            sentence,
                            context_text,
                            abstract,
                            provider,
                            allow_private_provider=allow_private_provider,
                            lang=resolved_lang,
                        ),
                    )
                    for slot, base_item, sentence, context_text, abstract in llm_tasks
                }
                for slot, (base_item, fut) in fut_map.items():
                    items[slot] = {**base_item, **fut.result()}

    final_items = [item for item in items if item is not None]
    verdict_counts = dict(Counter(item["verdict"] for item in final_items))
    return {
        "mode": mode,
        "disclaimer": disclaimer,
        "checked_count": len(final_items),
        "verdict_counts": verdict_counts,
        "items": final_items,
    }


__all__ = ["check_claims", "extract_first_json_object", "is_reasoning_model"]
