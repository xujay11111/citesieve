## Summary
Briefly describe the motivation and changes in this pull request.

## Checklist
- [ ] Respects CiteSieve's acyclic layer boundaries (`models` → `i18n` → `core` / `sources` → `project` → `workflow` / `web`).
- [ ] All unit tests pass (`pytest -m "not browser" -rs -v`).
- [ ] Lint checks pass cleanly (`ruff check src tests scripts`).
- [ ] Frontend tests pass (`node --test tests/web/*.test.cjs`), with zero external CDN URLs and zero inline `style=` attributes if touching `web/`.
- [ ] Offline benchmark gate passes (`PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --real-snapshot benchmarks/real_public_recorded.jsonl --strict --release`).
- [ ] New security-sensitive code (URL fetching, archive extraction, XML/YAML/CSV handling) includes regression tests and contains zero hardcoded credentials.
