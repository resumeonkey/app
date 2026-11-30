"""
Before/after preview of the provisional-Ajuste cap in the Canada ranking (`rank_score`).

Rule under test: without a verified description (same criterion as «sin texto verificado», `has_verified_text`) the
Ajuste that ranks is capped at 2/4, AFTER `apply_fit_floor`. `score` (contract for existing consumers) is unchanged.

    python scripts/digest_checks/canada_fit_cap_preview.py --repo PATH --out result.json [--html preview.html] [--check]
    python scripts/digest_checks/canada_fit_cap_preview.py --compare before.json after.json

Use --repo with a worktree of the BASE commit for «before» and this branch for «after». Postings are the five Canada
postings of the 2026-11-30 digest (company names replaced by "Empresa X") plus extra cases; the model is replaced by
injected facts (the ones the digest showed). No network, e-mail, database or scheduler.
"""
import argparse
import asyncio
import copy
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))

IMPL = ("Implementation Specialist: lead onboarding and configuration for new customers, run discovery calls, translate requirements "
        "into platform configuration, train users and track go-live issues in Jira. 2-4 years in implementation or customer "
        "onboarding. Hybrid, occasional travel for customer workshops. Bachelor's degree or equivalent work experience.")
PM = ("Senior Product Manager for a security platform: own the roadmap, write PRDs, partner with engineering and customer success, "
      "run discovery with enterprise customers, prioritise the backlog with stakeholders, define success metrics and measure adoption "
      "after each release. You will work with sales engineers and support to turn customer feedback into product requirements. "
      "6+ years in B2B SaaS product management. Remote. Bachelor's degree or equivalent experience.")

BASE = {"is_job": True, "modality": "hybrid", "salary_text": None, "central_platform_missing": False, "min_years_required": 3,
        "employer_kind": "direct", "fit": 3, "remote_canada": False, "french_required": False, "posting_language": "en",
        "spanish": "none", "domain_match": False, "bachelor_no_equiv": False}


def _iso(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+0000")


# id, title, company, location, source, text, days, facts
LINK = "linkedin"
POOL_A = [  # the five of the 2026-11-30 digest (anonymized) + one verified competitor for the last slot
    ("E1", "Onboarding Support Coordinator", "Empresa A", "Toronto, Ontario, Canada", LINK, "", 2, {"fit": 4}),
    ("E2", "Client Onboarding Specialist, Commercial Onboarding Team, Calgary - Indigenous hiring", "Empresa B", "Calgary, Canada", LINK, "", 3, {"fit": 4}),
    ("E3", "Client Onboarding Specialist, Commercial Onboarding Team, Calgary, AB", "Empresa B", "Calgary, Canada", LINK, "", 3, {"fit": 4}),
    ("E4", "Senior Consultant - Life Sciences Events Management Software Implementation", "Empresa C", "Toronto, Canada", LINK, "", 0, {"fit": 3}),
    ("E5", "Sr Product Manager", "Empresa D", "Anywhere in the World", "weworkremotely", PM, 0,
     {"fit": 3, "modality": "remote", "remote_canada": True}),
    ("E6", "Implementation Specialist", "Empresa F", "Vancouver, BC", "greenhouse", IMPL, 1, {"fit": 3}),
]
POOL_B = [  # floor / verified-text behaviour
    ("F1", "Implementation Analyst (title only, model Ajuste 1 -> floor 3)", "Empresa G", "Vancouver, BC", LINK, "", 2, {"fit": 1}),
    ("F2", "Implementation Specialist (title only, model Ajuste 4)", "Empresa G", "Regina, SK", LINK, "", 2, {"fit": 4}),
    ("F3", "Implementation Specialist (verified text, Ajuste 4)", "Empresa H", "Regina, SK", "greenhouse", IMPL, 2, {"fit": 4}),
    ("F4", "Implementation Specialist (verified text, Ajuste 3)", "Empresa H", "Saskatoon, SK", "greenhouse", IMPL, 2, {"fit": 3}),
    ("F5", "Business Systems Analyst (title only, Ajuste 2: no floor, no cap applies)", "Empresa I", "Edmonton, AB", LINK, "", 2, {"fit": 2}),
    ("F6", "Implementation Specialist (title only, model Ajuste 2 -> floor 3 -> cap 2)", "Empresa I", "Calgary, AB", LINK, "", 2, {"fit": 2}),
]


def _slug(i):
    return i.lower()


async def run_pool(repo, cases, min_score=0):
    sys.path.insert(0, repo)
    os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
    from backend.services import digest_pipeline as dp
    from backend.services import digest_sources as ds
    from backend.config import get_settings
    from backend.services.digest_rubrics import CANADA
    jobs, facts = [], {}
    for id_, title, company, loc, source, text, days, over in cases:
        j = ds._norm(title, company, loc, f"https://example.invalid/{source}/{_slug(id_)}", source, text, _iso(days), "published")
        jobs.append(j)
        facts[j["url"]] = {**BASE, **over, "city_country": loc}

    async def fake_extract(list_key, batch, provider, model):
        return [copy.deepcopy(facts.get(j["url"])) for j in batch]

    dp.extract_facts = fake_extract
    items, stats, outcomes = await dp.process_list(CANADA, jobs, "inject", "inject", enrich=False)
    s = get_settings()
    if hasattr(dp, "select_canada"):
        main, undated = dp.select_canada(items, min_score, s.digest_max_per_list, s.digest_canada_undated_max)
    else:  # base without select_canada
        main, undated = dp.split_canada_sections([i for i in items if i["score"] >= min_score], s.digest_max_per_list, s.digest_canada_undated_max)
    pos = {i["url"]: n + 1 for n, i in enumerate(main)}
    rows = {}
    for (id_, *_), j in zip(cases, jobs):
        out = outcomes[j["url"]]
        if out[0] != "score":
            rows[id_] = {"outcome": "discard", "reason": out[1]}
            continue
        it = out[1]
        c = it["components"]
        rows[id_] = {"outcome": "score", "score": it["score"], "rank_score": it.get("rank_score", it["score"]),
                     "ajuste": c["ajuste"], "ajuste_sin_tope": c.get("ajuste_sin_tope", c["ajuste"]),
                     "provisional": bool(c.get("ajuste_provisional", False)), "text_verified": it.get("text_verified"),
                     "position": pos.get(j["url"]), "reason": it["reason"]}
    return rows, main, undated


def build_html(main, undated):
    from backend.services.email_service import build_digest_html
    return build_digest_html({"canada": main, "canada_undated": undated, "chile": [], "remote": []}, 0, None)


def fmt(r):
    if r["outcome"] != "score":
        return f"descartada: {r['reason']}"
    pos = f"#{r['position']}" if r["position"] else "fuera del top 5"
    return f"rank {r['rank_score']}/10 · score {r['score']} · Ajuste {r['ajuste']}/4 (sin tope {r['ajuste_sin_tope']}) · {pos}"


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..", "..")))
    ap.add_argument("--out")
    ap.add_argument("--html")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()
    if a.compare:
        b, n = (json.load(open(p)) for p in a.compare)
        print("== Pool A: correo 30-nov (anonimizado) + competidor verificado (min_score=0, top 5)")
        for id_, title, *_ in POOL_A:
            print(f"{id_}  ANTES: {fmt(b['A'][id_])}\n    DESPUÉS: {fmt(n['A'][id_])}   # {title[:60]}")
        same = all(b[p][k]["score"] == n[p][k]["score"] for p in "AB" for k in b[p] if b[p][k]["outcome"] == "score")
        print(f"\n`score` idéntico antes/después en todos los casos puntuados: {'SÍ' if same else 'NO'}")
        return 0 if same else 1
    rowsA, mainA, undA = asyncio.run(run_pool(a.repo, POOL_A))
    rowsB, _, _ = asyncio.run(run_pool(a.repo, POOL_B))
    if a.out:
        json.dump({"repo": a.repo, "A": rowsA, "B": rowsB}, open(a.out, "w"), ensure_ascii=False, indent=1, default=str)
    if a.html:
        open(a.html, "w").write(build_html(mainA, undA))
    print(f"repo: {a.repo}")
    for id_, title, *_ in POOL_A:
        print(f"{id_}: {fmt(rowsA[id_])}  # {title[:55]}")
    for id_, title, *_ in POOL_B:
        print(f"{id_}: {fmt(rowsB[id_])}  # {title[:60]}")
    if not a.check:
        return 0
    order = [i["title"] for i in mainA]
    checks = [
        ("sin texto: Ajuste que rankea ≤ 2 y etiqueta provisional (E1-E4)", all(rowsA[k]["ajuste"] <= 2 for k in ("E1", "E2", "E3", "E4"))
         and all("Ajuste provisional 2/4: descripción no verificada" in rowsA[k]["reason"] for k in ("E1", "E2", "E3", "E4"))),
        ("el piso por título no devuelve el 4/4 (F1: modelo 1 → piso 3 → tope 2)", rowsB["F1"]["ajuste"] == 2 and rowsB["F1"]["ajuste_sin_tope"] == 3),
        ("título solo con Ajuste 4 queda en 2 (F2)", rowsB["F2"]["ajuste"] == 2 and rowsB["F2"]["ajuste_sin_tope"] == 4),
        ("texto verificado conserva su Ajuste (E5=3, E6=3, F3=4, F4=3)", [rowsA["E5"]["ajuste"], rowsA["E6"]["ajuste"], rowsB["F3"]["ajuste"], rowsB["F4"]["ajuste"]] == [3, 3, 4, 3]
         and not any(rowsA[k]["provisional"] for k in ("E5", "E6")) and not any(rowsB[k]["provisional"] for k in ("F3", "F4"))),
        ("Ajuste 2 sin texto y sin piso: no se aplica tope ni etiqueta provisional (F5)", rowsB["F5"]["ajuste"] == 2 and not rowsB["F5"]["provisional"]),
        ("piso 3 sobre Ajuste 2 sin texto: el tope lo deja en 2 con etiqueta (F6)", rowsB["F6"]["ajuste"] == 2 and rowsB["F6"]["ajuste_sin_tope"] == 3 and rowsB["F6"]["provisional"]),
        ("ordenar, desempatar y mostrar usan el mismo Ajuste (position coherente con components)",
         sorted(rowsA[k]["position"] for k in ("E5", "E6")) == [1, 2] and rowsA["E4"]["position"] == 3),
        ("el verificado (E6) entra al top 5 y desplaza a un solo-título", rowsA["E6"]["position"] is not None
         and sum(1 for k in ("E1", "E2", "E3", "E4") if rowsA[k]["position"]) == 3),
    ]
    bad = 0
    for name, ok in checks:
        bad += not ok
        print(f"CHECK {'PASS' if ok else 'FAIL'}: {name}")
    print("orden del listado:", [t[:40] for t in order])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main_cli())
