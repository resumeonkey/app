# Digest Canada checks (no model, no network, no e-mail, no database)

Run from the repo root with the backend dependencies installed.

| What | Command |
|---|---|
| 15 calibrations, replayed with the facts the real model returned on 2026-11-02 (run 41458397602) | `python scripts/digest_checks/replay_calibration.py` |
| Unit tests of the Canada rules (licence, degree, pathway, cities, dates, families) | `python -m unittest scripts/digest_checks/test_canada_rules.py -v` |
| Fresh list deduplication (mocked sources, no network or LLM) | `python -m unittest scripts/digest_checks/test_fresh_identity.py -v` |
| 19 before/after examples + geographic parity, through the real `process_list` | `python scripts/digest_checks/canada_examples.py --repo . --out after.json --html after.html --check` |
| Same examples on `master` (use a worktree: `git worktree add /tmp/wt origin/master`) | `python scripts/digest_checks/canada_examples.py --repo /tmp/wt --out before.json --html before.html` |
| Side-by-side table | `python scripts/digest_checks/canada_examples.py --compare before.json after.json` |

The replay tests the deterministic code only; it does not test the model. Facts in `canada_examples.py` are injected
by hand ("hechos inyectados"). Expected calibration results live in `backend/services/digest_fixtures.py` and are never
edited by these scripts.

## Score scales (Canada)

* `score` keeps the contract of `master` (calibration, `DigestSent`, saved jobs): Ajuste + Dif + Visa(title-inferred) + Prac + penalties, same caps.
* `rank_score` is the Canada job ranking: the same without the title-inferred visa. The digest orders, applies `min_score`,
  trims and shows the e-mail badge with `rank_score` (`select_canada` in `digest_pipeline.py`). Migration status (`pathway`) is shown apart.

| What | Command |
|---|---|
| `score` identical to base (13,440-case grid, base worktree) and `rank_score` independent | `python scripts/digest_checks/score_contract_check.py [--base 9453f13]` |
| Full e-mail preview, effective config (cron sends no `min_score` => 0) | `python scripts/digest_checks/canada_preview.py --check --html preview.html` |
| Same with a representative override | `python scripts/digest_checks/canada_preview.py --check --min-score 5 --html preview_min5.html` |
| `DIGEST_TITLE_KEYWORDS` with explicit values (compare with Render's real value BEFORE enabling) | `python scripts/digest_checks/check_title_keywords.py [--keywords "a,b"]` |
| Admisión por título de Chile/Remoto idéntica a `master` (variable sin definir y con override) y Canadá admite las familias nuevas | `python scripts/digest_checks/title_admission_vs_base.py [--override "a,b"]` |

`digest_title_keywords` keeps the code default of `master`; Canada admits Business Systems Analyst / IT Business Analyst / HRIS by title family (`_CANADA_FAMILY`), independent of that variable.

## Provisional Ajuste (Canada `rank_score`)

Without a verified description (`has_verified_text`, the same criterion as «sin texto verificado») the Ajuste that ranks is capped at 2/4 in `score_canada`, after `apply_fit_floor`. The e-mail shows «Ajuste provisional 2/4: descripción no verificada». `score` is unchanged.

| What | Command |
|---|---|
| Before/after with the 5 postings of the 2026-11-30 digest (anonymized) + a verified competitor for the last slot | `python scripts/digest_checks/canada_fit_cap_preview.py --repo /path/to/base-worktree --out before.json --html before.html` then `... --out after.json --html after.html --check` then `... --compare before.json after.json` |

## Fresh listing identity

Within each fetched list, collapse equal URLs (ignoring only known tracking parameters) and explicit employer-issued requisition numbers scoped to the same employer. Preserve distinct requisitions even when their titles and locations match, and keep unknown or placeholder employer identities rather than guessing. Explicit structured requisition IDs take precedence over text labels. Discarded rows cannot add new aliases that suppress later listings: this is intentionally conservative rather than inferring transitive identity. Canada ATS boards are fetched first, so their listing is retained over a matching portal repost. This does not change the historic sent/applied filters or scoring rubrics.


## Explicit application status

The digest excludes exact HTTP(S) posting URLs explicitly marked applied in the application kits, adaptations or saved jobs tables before scoring. A prepared kit/finished CV alone is not enough. The three views do not persist employer-issued requisition IDs, and status is not synchronized across all views: a positive applied flag in any view takes precedence. Different URLs are not treated as matches by the new status filter. Existing CSV and sent-history filters are unchanged. No schema migration is needed for models already initialized by `init_db`.

Offline tests (SQLite and mocked external work): `python -m unittest scripts/digest_checks/test_applied_status.py -v`.
