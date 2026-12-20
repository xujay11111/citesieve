# Extraction preview validation

See the [latest audit](stage4-audit.md) for the updated groups and remaining review burden. The counts below describe the earlier build.

On 2026-12-20 the installed local build was checked with the archived TeX source for [Nucleon Effective Masses in Neutron-Rich Matter, arXiv 1801.01213v1](https://arxiv.org/abs/1801.01213v1). This is a targeted regression check. The source was used during development and does not establish performance on new papers.

## Selection and field comparison

The source file `LCCX-PPNP-Arxiv.tex` contains 430 bibliography entries. Four keys have no citations in the text (`Che09`, `Fam06prl`, `Kry08`, `Kry10`). All 426 selected records retained their original reference text after whitespace normalization. The four repeated keys `Cha97`, `Fri81`, `Xu-tensor` and `Eng97` have eight records. These records retain separate working IDs and no inferred claim contexts.

| Preview group | Count | Scope |
| --- | ---: | --- |
| Journal lookup | 211 | A single untitled journal citation with transparent formatting, a complete declared author list, venue, volume, page or article number and year |
| Check first | 215 | Four more structured entries sharing ambiguous keys and 211 entries outside the strict journal layout |

An independent parse compared authors, journal, volume, page or article number and year with the source text for all 215 structured entries. Formatting and author separators were normalized. Two math-mode umlauts in the surname Krüger were corrected. All 215 then agreed with the source. Bibliographic correctness and publisher identities were outside this check.

The earlier build flagged 425 entries for extraction review. It missed `Gal58`, which pairs an original and translated edition. The updated preview flags all 426. The new grouping helps prioritize inspection and does not constitute an automatic confirmation or a measurement of time saved. The translation still requires manual field correction. The URLs for `Exfor` and `LRP2015` retain their declared paths without surrounding math delimiters. Link availability was not tested.

## Remaining formats

A manual review and mutually exclusive grouping of the 211 remaining entries found 95 single journal-style records outside the grammar, 49 truncated author lists, 23 combined works or translated editions, 16 books or other resources, 15 explicit identifiers or URLs and 13 journal macros. These are working categories for future parser tests.

## Interaction contract

The preview uses pages of 25. Each page checkbox covers only flagged records on that page of the active filter. Editing an entry invalidates its check. Starting an audit includes all retained entries in source order. The server independently validates lookup eligibility. An extraction check confirms transcription only. A titleless locator search leaves candidates unverified.

Run the focused tests from the source checkout with Playwright and Chromium installed.

```bash
python -m pytest -q tests/project/test_bbl.py tests/web/test_tasks_browser.py
node --test tests/web/workbench.test.cjs
```
