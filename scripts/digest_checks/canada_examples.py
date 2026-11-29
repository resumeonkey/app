"""
Reproducible before/after examples for the Canada digest list.

Runs the REAL pipeline (process_list: prefilters, fit floor/cap, postfilters, scoring, ranking, sections) on
fixed postings. The model is replaced by facts written here ("hechos inyectados"), so the result depends only on
the code. Nothing is fetched, no e-mail is sent, no database or scheduler is touched.

    python scripts/digest_checks/canada_examples.py --repo PATH --out result.json [--html preview.html] [--check]
    python scripts/digest_checks/canada_examples.py --compare before.json after.json

Use --repo with a worktree of `master` for the "before" run and with this branch for "after".
"""
import argparse
import asyncio
import copy
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))


def _iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+0000")


# ── postings (text written for these examples; sentences mimic real boards) ─────────────────────────────────
T_BSA_GOOD = ("We are hiring a Business Systems Analyst to join our internal systems team. You will gather and document requirements "
              "from business stakeholders, configure Salesforce and our service platform, write test cases and coordinate user acceptance "
              "testing (UAT), triage defects in Jira and support releases into production. 2-4 years of experience in business systems, "
              "implementation or QA. Hybrid, 2 days per week in the office.")
T_BSA_BAD = ("The Business Systems Analyst owns month-end financial reporting, builds forecasting models in Excel and Python, prepares board "
             "dashboards and partners with the FP&A team on budget variance analysis. Strong SQL and statistics required. 5+ years in a finance "
             "analytics role. CPA preferred. This role sits in the Finance department and has no customer-facing or systems implementation duties.")
T_ITBA = ("As an IT Business Analyst you will elicit requirements for application projects, write user stories with acceptance criteria, "
          "coordinate user acceptance testing with business users and vendors, and maintain Jira backlogs. You will help roll out new tools to "
          "internal teams and train users. SQL and Confluence are an asset. Bachelor's degree or equivalent work experience.")
T_HRIS_WORKDAY = ("HRIS Analyst: you will be the day-to-day Workday administrator, configure Workday business processes, maintain Workday "
                  "security roles, build Workday reports and support payroll integrations. 3+ years of hands-on Workday HCM configuration is "
                  "required. Workday certification is an asset. You will run user acceptance testing for each Workday release.")
T_HRIS_SPEC = ("HRIS Specialist: support our HR information system for 400 employees, manage user access, run data validations and "
               "reconciliation reports, document processes, and help roll out updates with user acceptance testing. You will use Jira for "
               "requests, SQL for data checks and Salesforce for onboarding workflows. 2-3 years of experience in HR systems or application support.")
T_SUPPORT_L2 = ("Application Support Analyst (L2) providing tier 2 support for our SaaS platform: reproduce customer issues, analyse logs and SQL, "
                "escalate confirmed defects to development with evidence, update knowledge-base articles and join a weekly on-call rotation. "
                "2+ years in application support, comfortable with REST APIs and Postman.")
T_QA_UAT = ("QA Analyst focused on manual testing and UAT: design test cases from requirements, execute regression cycles, log defects in Jira "
            "and sign off releases with the business users. You will work with developers and product owners in a hybrid team. 3+ years of "
            "manual QA experience in business applications. Experience with Postman for API checks is an asset.")
T_IMPL = ("Implementation Specialist: lead onboarding and configuration for new customers, run discovery calls, translate requirements into "
          "platform configuration, train users and track go-live issues in Jira. Spanish is an asset for our Latin American clients. 2-4 years "
          "in implementation or customer onboarding. Occasional travel up to 10% for customer workshops.")

BASE_FACTS = {"is_job": True, "modality": "hybrid", "city_country": "Canada", "salary_text": None, "central_platform_missing": False,
              "min_years_required": 3, "employer_kind": "direct", "fit": 3, "remote_canada": False, "french_required": False,
              "posting_language": "en", "spanish": "none", "domain_match": False, "bachelor_no_equiv": False}

# id, title, company, location, source, text, days (None = no date), posted_kind, fact overrides
EXAMPLES = [
    ("A1", "Business Systems Analyst (duties fit)", "Acme Cloud", "Vancouver, BC", "greenhouse", T_BSA_GOOD, 3, "published", {"fit": 3}),
    ("A2", "Business Systems Analyst (duties unrelated: finance)", "Northline Foods", "Vancouver, BC", "greenhouse", T_BSA_BAD, 3, "published", {"fit": 1}),
    ("A3", "IT Business Analyst", "Prairie Logic", "Calgary, AB", "greenhouse", T_ITBA, 2, "published", {"fit": 3}),
    ("A4", "HRIS Analyst (Workday is the core of the job)", "Pacific Payroll", "Edmonton, AB", "ashby", T_HRIS_WORKDAY, 2, "published", {"fit": 3, "central_platform_missing": True}),
    ("A5", "HRIS Specialist", "Harbour Health", "Burnaby, BC", "lever", T_HRIS_SPEC, 4, "published", {"fit": 3}),
    ("A6", "Application Support Analyst L2", "Wheatfield Software", "Saskatoon, SK", "greenhouse", T_SUPPORT_L2, 2, "published", {"fit": 2, "domain_match": True}),
    ("A7", "QA Analyst UAT", "Atlantic Apps", "St. John's", "ashby", T_QA_UAT, 2, "published", {"fit": 3}),
    ("A8a", "Implementation Specialist", "Fjord Software", "Burnaby, BC", "greenhouse", T_IMPL, 3, "published", {"fit": 3, "spanish": "asset"}),
    ("A8b", "Senior Implementation Specialist", "Fjord Software", "Burnaby, BC", "greenhouse", T_IMPL, 3, "published", {"fit": 3, "spanish": "asset"}),
    ("A9", "Implementation Specialist (bachelor REQUIRED)", "Granary Tech", "Regina, SK",
     "greenhouse", T_IMPL + " A Bachelor's degree in Computer Science or a related field is required.", 3, "published",
     {"fit": 3, "spanish": "asset", "bachelor_no_equiv": True}),
    ("A10", "Implementation Specialist (bachelor OR equivalent; model misread it)", "Granary Tech", "Regina, SK",
     "greenhouse", T_IMPL + " Bachelor's degree or equivalent work experience.", 3, "published",
     {"fit": 3, "spanish": "asset", "bachelor_no_equiv": True}),
    ("A11", "Implementation Specialist (bachelor only an asset; model misread it)", "Granary Tech", "Regina, SK",
     "greenhouse", T_IMPL + " A Bachelor's degree is an asset.", 3, "published", {"fit": 3, "spanish": "asset", "bachelor_no_equiv": True}),
    ("A12", "Application Support Analyst (driver's licence REQUIRED)", "Oilfield Systems", "Edmonton, AB",
     "greenhouse", T_SUPPORT_L2 + " A valid driver's licence is required for site visits.", 2, "published", {"fit": 2}),
    ("A13", "Application Support Analyst (driver's licence only an asset)", "Oilfield Systems", "Edmonton, AB",
     "greenhouse", T_SUPPORT_L2 + " A valid driver's licence is an asset.", 2, "published", {"fit": 2}),
    ("A14", "Implementation Analyst (published 12 days ago)", "Harbour Cloud", "Vancouver, BC", "greenhouse", T_IMPL, 12, "published", {"fit": 4, "spanish": "asset"}),
    ("A15", "Implementation Analyst (published 6 days ago)", "Harbour Cloud", "Vancouver, BC", "greenhouse", T_IMPL, 6, "published", {"fit": 4, "spanish": "asset"}),
    ("A16", "Implementation Specialist (official, open, NO date)", "Summit SaaS", "Calgary, AB", "greenhouse", T_IMPL, None, None, {"fit": 4, "spanish": "asset"}),
    ("A17", "Implementation Specialist (official, only UPDATED 2 days ago)", "Summit SaaS", "Edmonton, AB", "greenhouse", T_IMPL, 2, "updated", {"fit": 4, "spanish": "asset"}),
    ("A18", "Implementation Specialist (LinkedIn, no date)", "Blue Peak", "Vancouver, BC", "linkedin", T_IMPL, None, None, {"fit": 4, "spanish": "asset"}),
]

# Geographic parity: the SAME posting and facts, only the location changes.
PARITY_LOCATIONS = ["Vancouver, BC", "Burnaby, BC", "Surrey, BC", "Richmond, BC", "North Vancouver, BC", "Saskatoon, SK", "Regina, SK",
                    "St. John's, NL", "St. John's", "Calgary, AB", "Edmonton, AB", "Toronto, ON", "Ottawa, ON", "Winnipeg, MB"]
PRIORITY_SET = {"Vancouver, BC", "Burnaby, BC", "Surrey, BC", "Richmond, BC", "North Vancouver, BC", "Saskatoon, SK", "Regina, SK",
                "St. John's, NL", "St. John's", "Calgary, AB", "Edmonton, AB"}

# What the AFTER code must do (checked with --check). ("discard", reason) | ("main"|"undated", None)
EXPECT_AFTER = {
    "A1": ("main", None), "A2": ("discard", "encaje_bajo"), "A3": ("main", None), "A4": ("main", None), "A5": ("main", None),
    "A6": ("main", None), "A7": ("main", None), "A8a": ("main", None), "A8b": ("main", None), "A9": ("main", None),
    "A10": ("main", None), "A11": ("main", None), "A12": ("discard", "licencia_conducir_obligatoria"), "A13": ("main", None),
    "A14": ("discard", "mas_de_7_dias"), "A15": ("main", None), "A16": ("undated", None), "A17": ("undated", None),
    "A18": ("discard", "sin_fecha_verificable"),
}


def _slug(i: str) -> str:
    return i.lower().replace(" ", "-")


async def run(repo: str):
    sys.path.insert(0, repo)
    os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
    import inspect
    from backend.services import digest_pipeline as dp
    from backend.services import digest_sources as ds
    from backend.services.digest_rubrics import CANADA
    has_kind = "posted_kind" in inspect.signature(ds._norm).parameters

    def mk(id_, title, company, loc, source, text, days, kind):
        posted = None if days is None else _iso(days)
        url = f"https://example.invalid/{source}/{_slug(id_)}"
        if has_kind:
            return ds._norm(title, company, loc, url, source, text, posted, kind)
        return ds._norm(title, company, loc, url, source, text, posted)

    jobs, facts_by_url = [], {}
    for id_, title, company, loc, source, text, days, kind, over in EXAMPLES:
        j = mk(id_, title, company, loc, source, text, days, kind)
        jobs.append(j)
        facts_by_url[j["url"]] = {**BASE_FACTS, **over, "city_country": loc}
    for n, loc in enumerate(PARITY_LOCATIONS):
        j = mk(f"P{n}", "Implementation Specialist", "Parity Inc", loc, "greenhouse", T_IMPL, 3, "published")
        jobs.append(j)
        facts_by_url[j["url"]] = {**BASE_FACTS, "fit": 3, "spanish": "asset", "city_country": loc}

    async def fake_extract(list_key, batch, provider, model):
        return [copy.deepcopy(facts_by_url.get(j["url"])) for j in batch]

    dp.extract_facts = fake_extract
    items, stats, outcomes = await dp.process_list(CANADA, jobs, "inject", "inject", enrich=False)

    # Classify every scored posting without the top-5 cut ("main" / "undated"); the digest preview keeps the cut.
    split = getattr(dp, "split_canada_sections", None)
    if split:
        all_main, all_undated = split(items, 999, 999)
    else:
        all_main, all_undated = list(items), []
    section_of = {i["url"]: "main" for i in all_main}
    section_of.update({i["url"]: "undated" for i in all_undated})
    main, undated = all_main[:5], all_undated[:3]

    rows = {}
    for j in jobs:
        out = outcomes.get(j["url"])
        row = {"outcome": out[0] if out else "none"}
        if out and out[0] == "score":
            it = out[1]
            row.update(score=it["score"], rank_score=it.get("rank_score", it["score"]), reason=it["reason"], components=it["components"],
                       section=section_of.get(j["url"], "not_in_top"), pathway=it.get("pathway"),
                       degree_gap=it.get("degree_gap"), logistics=it.get("logistics"), date_status=it.get("date_status"))
        else:
            row["reason"] = out[1] if out else "?"
        rows[j["url"].rsplit("/", 1)[-1]] = row
    return rows, items, main, undated, stats


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..", "..")))
    ap.add_argument("--out")
    ap.add_argument("--html")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()

    if a.compare:
        before, after = (json.load(open(p)) for p in a.compare)
        print(f"{'caso':<5} | {'ANTES (master)':<46} | DESPUÉS")
        for id_, title, *_ in EXAMPLES:
            k = _slug(id_)
            print(f"{id_:<5} | {_fmt(before['rows'][k]):<46} | {_fmt(after['rows'][k])}   # {title}")
        print("\nParidad geográfica (mismo aviso, distinta ubicación): prac/score")
        for n, loc in enumerate(PARITY_LOCATIONS):
            k = _slug(f"P{n}")
            print(f"{loc:<22} | {_prac(before['rows'][k]):<34} | {_prac(after['rows'][k])}")
        return 0

    rows, items, main, undated, stats = asyncio.run(run(a.repo))
    result = {"repo": a.repo, "rows": rows, "stats": stats["dropped"]}
    if a.out:
        json.dump(result, open(a.out, "w"), ensure_ascii=False, indent=1, default=str)
    if a.html:
        from backend.services.email_service import build_digest_html
        lists = {"canada": main, "chile": [], "remote": []}
        if undated:
            lists["canada_undated"] = undated
        open(a.html, "w").write(build_digest_html(lists, 0, None))
    print(f"repo: {a.repo}")
    for id_, title, *_ in EXAMPLES:
        print(f"{id_:<5} | {_fmt(rows[_slug(id_)]):<56} | {title}")
    bad = 0
    if a.check:
        for id_, (kind, reason) in EXPECT_AFTER.items():
            r = rows[_slug(id_)]
            got = ("discard", r["reason"]) if r["outcome"] == "discard" else (r.get("section"), None)
            ok = got[0] == kind and (reason is None or got[1] == reason)
            bad += not ok
            print(f"CHECK {'PASS' if ok else 'FAIL'} {id_}: esperado {kind}/{reason} -> {got}")
        pracs = {loc: rows[_slug(f'P{n}')].get("components", {}).get("practicidad") for n, loc in enumerate(PARITY_LOCATIONS)}
        in_set = {pracs[l] for l in PRIORITY_SET}
        ok = in_set == {2} and all(isinstance(v, int) for v in pracs.values())
        bad += not ok
        print(f"CHECK {'PASS' if ok else 'FAIL'} paridad: ciudades prioritarias comparten practicidad {sorted(in_set)}; "
              f"otras ciudades: { {l: pracs[l] for l in PARITY_LOCATIONS if l not in PRIORITY_SET} }")
    return 1 if bad else 0


def _fmt(r: dict) -> str:
    if r["outcome"] != "score":
        return f"descartada: {r['reason']}"
    rs = r.get("rank_score", r["score"])
    return f"{rs}/10 [{r.get('section', 'principal')}]" + (f" (score {r['score']})" if rs != r["score"] else "")


def _prac(r: dict) -> str:
    if r["outcome"] != "score":
        return f"descartada: {r['reason']}"
    return f"prac {r['components'].get('practicidad')} · {r.get('rank_score', r['score'])}/10"


if __name__ == "__main__":
    sys.exit(main_cli())
