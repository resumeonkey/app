"""
Checks that the Canada `score` keeps the contract of `master` and that `rank_score` is the independent job ranking.

    python scripts/digest_checks/score_contract_check.py [--base 9453f13]

1. Builds a temporary git worktree of the base commit (default: production `master` 9453f13) and scores the SAME grid
   of postings/facts with the base `score_canada` and with this branch's. `score` must be IDENTICAL on every case where the
   inputs this PR deliberately changed do not apply (locations other than the new priority cities; degree handled by facts).
2. `rank_score` = Ajuste (capped at 2/4 without a verified description) + Dif + Prac + penalties, with the same caps (no verified text <= 6;
   foreign-platform / automation / growth-PM total <= 5), clamped to 0..10.
No model, network, database or e-mail. Exit code 1 on any mismatch.
"""
import argparse
import itertools
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

CHILD = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1]); os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
from backend.services import digest_rubrics as r
r.get_settings()
cases = json.loads(sys.stdin.read()); out = []
LONG = " The team builds software for customers and values clear communication and curiosity every day of the week." * 4
for c in cases:
    job = {"title": c["title"], "company": "Acme", "location": c["loc"], "url": "https://x.invalid/1", "source": "greenhouse",
           "snippet": LONG if c["text"] else "Short.", "days_posted": 2, "posted_kind": "published"}
    f = {"fit": c["fit"], "spanish": c["spanish"], "domain_match": c["domain"], "bachelor_no_equiv": c["bach"], "remote_canada": c["remote"]}
    if c["cap"]:
        f["_fit_cap"] = 2
    s = r.score_canada(job, f)
    out.append({"score": s["score"], "rank": s.get("rank_score"), "visa": r.visa_from_title(c["title"])[0], "prac": s["components"]["practicidad"]})
print(json.dumps(out))
'''


def grid():
    titles = ["Implementation Specialist", "Implementation Analyst", "QA Analyst", "Senior QA Analyst", "Product Owner",
              "Business Systems Analyst", "Application Support Analyst", "Customer Success Manager"]
    # locations whose practicality did NOT change in this PR (Vancouver/Toronto/remote/Quebec/other city/unknown)
    locs = ["Vancouver, BC", "Toronto, ON", "Remote, Canada", "Montreal, QC", "Ottawa, ON", "Winnipeg, MB", "Canada"]
    out = []
    for t, l, fit, sp, dom, bach, text, cap in itertools.product(titles, locs, range(5), ["none", "asset", "required"], [False, True],
                                                                  [False, True], [True, False], [False, True]):
        out.append({"title": t, "loc": l, "fit": fit, "spanish": sp, "domain": dom, "bach": bach, "text": text, "cap": cap,
                    "remote": l.startswith("Remote")})
    return out


def run(repo, cases):
    p = subprocess.run([sys.executable, "-c", CHILD, repo], input=json.dumps(cases), capture_output=True, text=True, cwd=repo)
    if p.returncode:
        sys.exit(p.stderr[-2000:])
    return json.loads(p.stdout.strip().splitlines()[-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="9453f13")
    a = ap.parse_args()
    cases = grid()
    with tempfile.TemporaryDirectory() as tmp:
        wt = os.path.join(tmp, "base")
        subprocess.run(["git", "worktree", "add", "--detach", wt, a.base], cwd=ROOT, check=True, capture_output=True)
        try:
            base = run(wt, cases)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", wt], cwd=ROOT, capture_output=True)
    new = run(ROOT, cases)
    same = sum(b["score"] == n["score"] for b, n in zip(base, new))
    bad_score = [(c, b["score"], n["score"]) for c, b, n in zip(cases, base, new) if b["score"] != n["score"]]
    print(f"[1] score == score de master ({a.base}) en {same}/{len(cases)} casos de la rejilla")
    for x in bad_score[:5]:
        print("    DIFERENCIA", x)
    # [2] rank_score = fit+dif+prac+pen with the same caps; compare with the base formula minus visa
    bad_rank = 0
    for c, b, n in zip(cases, base, new):
        pen = -3 if c["bach"] else 0
        if c["loc"].endswith("QC"):
            pen -= 2
        diff = 2 if c["spanish"] in ("required", "asset") else (1 if c["domain"] else 0)
        rank_fit = c["fit"] if c["text"] else min(c["fit"], 2)   # provisional Ajuste: no verified description => max 2/4
        raw = max(0, min(10, rank_fit + diff + n["prac"] + pen))
        if not c["text"]:
            raw = min(raw, 6)
        if c["cap"] and raw > 5:
            raw = 5
        bad_rank += raw != n["rank"]
    print(f"[2] rank_score = ajuste (máx 2 sin texto verificado)+dif+prac+pen con los mismos topes en {len(cases) - bad_rank}/{len(cases)} casos")
    never_above = sum(n["rank"] <= n["score"] for n in new)
    print(f"[3] rank_score <= score (visa inferida y tope provisional solo restan) en {never_above}/{len(cases)} casos")
    ok = not bad_score and not bad_rank and never_above == len(cases)
    print("RESULTADO:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
