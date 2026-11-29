"""
Deterministic replay of the 15 digest calibrations (13 fixtures + 2 already-applied checks).

Same code path as POST /api/digest/calibrate (process_list on the fixtures) but the LLM is replaced by
the facts recorded in calibration_facts_run41458397602.json, so the result only depends on the code.

    python scripts/digest_checks/replay_calibration.py [--repo PATH]

--repo lets you run the same replay against another checkout (e.g. a worktree of master for a "before" run).
Exit code 1 if any calibration fails. Expected results are never edited here.
"""
import argparse
import asyncio
import copy
import json
import os
import sys

ap = argparse.ArgumentParser()
ap.add_argument("--repo", default=os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
args = ap.parse_args()
sys.path.insert(0, args.repo)
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from backend.services import digest_pipeline as dp  # noqa: E402
from backend.services.digest_fixtures import APPLIED_FIXTURES, FIXTURES, check  # noqa: E402
from backend.services.digest_rubrics import LIST_KEYS  # noqa: E402
from backend.routers.digest import _is_applied, _load_applied  # noqa: E402

RECORDED = json.load(open(os.path.join(os.path.dirname(__file__), "calibration_facts_run41458397602.json")))


def _facts_for(job: dict, label: str):
    for key, facts in RECORDED.items():
        if not key.startswith("_") and key in label:
            return copy.deepcopy(facts)
    return None


async def main() -> int:
    by_url = {fx["job"]["url"]: _facts_for(fx["job"], fx["label"]) for fx in FIXTURES}

    async def fake_extract(list_key, jobs, provider, model):
        return [copy.deepcopy(by_url.get(j["url"])) for j in jobs]

    dp.extract_facts = fake_extract
    outcomes: dict = {}
    for key in LIST_KEYS:
        jobs = [f["job"] for f in FIXTURES if f["list"] == key]
        if jobs:
            _, _, out = await dp.process_list(key, jobs, "replay", "replay", enrich=False)
            outcomes.update(out)

    failed = 0
    print(f"repo: {args.repo}")
    for fx in FIXTURES:
        out = outcomes.get(fx["job"]["url"], ("discard", "sin_resultado", None))
        ok = check(fx["expect"], out)
        failed += not ok
        shown = (f"score={out[1]['score']}" + (f" rank_score={out[1]['rank_score']}" if "rank_score" in out[1] else "")) if out[0] == "score" else f"descartada: {out[1]}"
        print(f"{'PASS' if ok else 'FAIL'} | {fx['label'][:78]} | {shown} | esperado={json.dumps(fx['expect'])}")
    applied = _load_applied()
    for label, job in APPLIED_FIXTURES:
        ok = _is_applied(job, applied)
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} | {label[:78]} | {'ya_postulada' if ok else 'NO EXCLUIDA'} | esperado=excluida")
    total = len(FIXTURES) + len(APPLIED_FIXTURES)
    print(f"TOTAL {total - failed}/{total} PASS")
    return 1 if failed else 0


sys.exit(asyncio.run(main()))
