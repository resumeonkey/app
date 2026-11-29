"""
Full-digest preview for the Canada list, using the SAME selection code as POST /api/digest/run
(process_list -> select_canada -> build_digest_html). The model is replaced by injected facts; nothing is fetched,
no e-mail is sent, no database/scheduler/Render is touched.

    python scripts/digest_checks/canada_preview.py [--min-score N] [--html out.html] [--check]

Effective config: the Render cron calls /api/digest/run WITHOUT query parameters, so min_score = 0 (the route default);
digest_min_fit = 2 (code default) and DIGEST_MAX_PER_LIST = 5. Render's own env values are not readable from here; the
override check is `--min-score 5`.

Scale of `min_score` for Canada: `rank_score` (0-10, the job score printed in the e-mail badge, WITHOUT the immigration
contribution inferred from the title). Chile/Remote keep `score`.
"""
import argparse
import asyncio
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from canada_examples import BASE_FACTS, T_BSA_BAD, T_BSA_GOOD, _iso  # noqa: E402
from backend.config import get_settings  # noqa: E402
from backend.services import digest_pipeline as dp  # noqa: E402
from backend.services import digest_sources as ds  # noqa: E402
from backend.services.digest_rubrics import CANADA  # noqa: E402
from backend.services.email_service import build_digest_html  # noqa: E402

# id, title, company, location, source, text, days, kind, fact overrides, expected at min_score 0, expected at min_score 5
CASES = [
    ("R",   "Business Systems Analyst", "Empresa A", "Regina, SK", "greenhouse", T_BSA_GOOD, 3, "published", {"fit": 3}, "main", "main"),
    ("V",   "Business Systems Analyst", "Empresa A", "Vancouver, BC", "greenhouse", T_BSA_GOOD, 3, "published", {"fit": 3}, "main", "main"),
    ("T",   "Business Systems Analyst", "Empresa A", "Toronto, ON", "greenhouse", T_BSA_GOOD, 3, "published", {"fit": 3}, "main", "main"),
    ("LOW", "Business Systems Analyst", "Empresa B", "Regina, SK", "greenhouse", T_BSA_BAD, 3, "published", {"fit": 1}, "discard:encaje_bajo", "discard:encaje_bajo"),
    ("MID", "Business Systems Analyst", "Empresa C", "Vancouver, BC", "greenhouse", T_BSA_BAD, 3, "published", {"fit": 2}, "main", "below_min"),
    ("U1",  "Business Systems Analyst", "Empresa D", "Calgary, AB", "greenhouse", T_BSA_GOOD, None, None, {"fit": 3}, "undated", "undated"),
    ("U2",  "Business Systems Analyst", "Empresa E", "Vancouver, BC", "linkedin", T_BSA_GOOD, None, None, {"fit": 3}, "discard:sin_fecha_verificable", "discard:sin_fecha_verificable"),
]


async def run(min_score: int):
    s = get_settings()
    jobs, facts = [], {}
    for id_, title, company, loc, source, text, days, kind, over, *_ in CASES:
        j = ds._norm(title, company, loc, f"https://example.invalid/{source}/{id_.lower()}", source, text,
                     None if days is None else _iso(days), kind)
        jobs.append(j)
        facts[j["url"]] = {**BASE_FACTS, **over, "city_country": loc}

    async def fake_extract(list_key, batch, provider, model):
        return [copy.deepcopy(facts.get(j["url"])) for j in batch]

    dp.extract_facts = fake_extract
    items, stats, outcomes = await dp.process_list(CANADA, jobs, "inject", "inject", enrich=False)
    main, undated = dp.select_canada(items, min_score, s.digest_max_per_list, s.digest_canada_undated_max)
    where = {i["url"]: "main" for i in main}
    where.update({i["url"]: "undated" for i in undated})
    rows = {}
    for (id_, *_), j in zip(CASES, jobs):
        out = outcomes[j["url"]]
        if out[0] == "discard":
            rows[id_] = ("discard:" + out[1], None)
        else:
            it = out[1]
            rows[id_] = (where.get(j["url"], "below_min"), it)
    return rows, main, undated


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-score", type=int, default=0)
    ap.add_argument("--html")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    print(f"config efectiva: min_score={a.min_score} (cron: sin parámetro => 0) | digest_min_fit={s.digest_min_fit} | "
          f"max_per_list={s.digest_max_per_list} | undated_max={s.digest_canada_undated_max} | ventana={s.digest_canada_max_age_days} días")
    rows, main, undated = asyncio.run(run(a.min_score))
    bad = 0
    for case in CASES:
        id_, title, company, loc = case[:4]
        got, it = rows[id_]
        exp = case[9 if a.min_score < 5 else 10]
        detail = ""
        if it:
            c = it["components"]
            detail = (f"rank_score {it['rank_score']}/10 (Ajuste {c['ajuste']} Dif {c['diferenciador']} Prac {c['practicidad']}) | "
                      f"score {it['score']} | vía: {it['pathway']['status']}")
        ok = got == exp
        bad += not ok
        print(f"{'PASS' if (ok or not a.check) else 'FAIL'} {id_:<4} {title[:24]:<24} {loc:<14} -> {got:<30} {detail}"
              + ("" if ok else f"  [esperado {exp}]"))
    print(f"listado principal: {[i['title'] + ' · ' + i['location'] for i in main]}")
    print(f"«fecha no publicada»: {[i['title'] + ' · ' + i['location'] for i in undated]}")
    if a.html:
        lists = {"canada": main, "canada_undated": undated, "chile": [], "remote": []}
        open(a.html, "w").write(build_digest_html(lists, 0, None))
        print("HTML:", a.html)
    return 1 if (bad and a.check) else 0


if __name__ == "__main__":
    sys.exit(main_cli())
