# Digest Canada checks (no model, no network, no e-mail, no database)

Run from the repo root with the backend dependencies installed.

| What | Command |
|---|---|
| 15 calibrations, replayed with the facts the real model returned on 2026-11-02 (run 41458397602) | `python scripts/digest_checks/replay_calibration.py` |
| Unit tests of the Canada rules (licence, degree, pathway, cities, dates, families) | `python -m unittest scripts/digest_checks/test_canada_rules.py -v` |
| 19 before/after examples + geographic parity, through the real `process_list` | `python scripts/digest_checks/canada_examples.py --repo . --out after.json --html after.html --check` |
| Same examples on `master` (use a worktree: `git worktree add /tmp/wt origin/master`) | `python scripts/digest_checks/canada_examples.py --repo /tmp/wt --out before.json --html before.html` |
| Side-by-side table | `python scripts/digest_checks/canada_examples.py --compare before.json after.json` |

The replay tests the deterministic code only; it does not test the model. Facts in `canada_examples.py` are injected
by hand ("hechos inyectados"). Expected calibration results live in `backend/services/digest_fixtures.py` and are never
edited by these scripts.
