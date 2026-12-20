---
name: Citation Edge Case / False Positive / Missed Hallucination
about: Report a false positive, missed hallucination, venue alias gap, or .bbl/PDF parsing edge case.
title: "[citation-case]: "
labels: citation-accuracy
---

Please share only a public or anonymized example. Remove private manuscripts, credentials and identifying paths.

请仅提供公开或脱敏示例，删除未公开稿件、密钥和可识别身份的本地路径。

## Case Type
- [ ] False positive (real valid citation flagged as `high` or `medium`)
- [ ] Missed hallucination (fabricated / retracted / corrupted citation rated `none` or `low`)
- [ ] Venue abbreviation or cross-discipline mapping gap
- [ ] `.bbl` / `.tex` / PDF parsing edge case

## Submitted BibTeX / Reference
```bibtex
@inproceedings{example2025,
  title = {Paste the exact entry or raw reference line here},
  author = {...},
  booktitle = {...},
  year = {2025}
}
```

## Observed vs Expected Result
- **Observed status & risk level**: (e.g., `ERROR` / `medium`)
- **Expected status & risk level**: (e.g., `OK` / `none`, or `ERROR` / `high`)
- **Authoritative Source URL / DOI / arXiv ID**: (link to official publisher, Crossref, arXiv, OpenReview, or Europe PMC page)

## Additional Context
Mention whether `--no-followup`, `--no-cache`, or custom API keys were used.
