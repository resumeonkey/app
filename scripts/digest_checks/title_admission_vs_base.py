"""
Title admission of the three lists, branch vs base (`master`), with DIGEST_TITLE_KEYWORDS UNSET and with an explicit override.

    python scripts/digest_checks/title_admission_vs_base.py [--base 9453f13] [--override "a,b,c"]

Chile and Remote must give EXACTLY the same admission result as the base in both scenarios (this PR does not change the
code default of `digest_title_keywords`). Canada must admit the new families (Business Systems Analyst, IT Business
Analyst, HRIS) in both scenarios, by title family. No model, network, database or e-mail.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TITLES = ["Business Systems Analyst", "IT Business Analyst", "HRIS Analyst", "HRIS Specialist", "Implementation Specialist",
          "QA Analyst", "Product Manager", "Customer Success Manager", "Account Executive", "Warehouse Associate"]
DEFAULT_OVERRIDE = "implementation,onboarding,qa,support"

CHILD = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1]); os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
titles = json.loads(sys.stdin.read())
from backend.services import digest_rubrics as r
out = {}
for t in titles:
    base = {"title": t, "company": "Acme", "url": "https://x.invalid/1", "source": "greenhouse", "snippet": "", "days_posted": 2, "posted_kind": "published"}
    out[t] = {"chile": r.prefilter_chile({**base, "location": "Santiago, Chile"}),
              "remote": r.prefilter_remote({**base, "location": "Remote - Latin America"}),
              "canada": r.prefilter_canada({**base, "location": "Regina, SK"})}
print(json.dumps(out))
'''


def run(repo, override):
    env = {k: v for k, v in os.environ.items() if k != "DIGEST_TITLE_KEYWORDS"}
    if override is not None:
        env["DIGEST_TITLE_KEYWORDS"] = override
    p = subprocess.run([sys.executable, "-c", CHILD, repo], input=json.dumps(TITLES), capture_output=True, text=True, cwd=repo, env=env)
    if p.returncode:
        sys.exit(p.stderr[-2000:])
    return json.loads(p.stdout.strip().splitlines()[-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="9453f13")
    ap.add_argument("--override", default=DEFAULT_OVERRIDE)
    a = ap.parse_args()
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        wt = os.path.join(tmp, "base")
        subprocess.run(["git", "worktree", "add", "--detach", wt, a.base], cwd=ROOT, check=True, capture_output=True)
        try:
            for name, ov in (("variable SIN definir", None), (f"override explícito {a.override!r}", a.override)):
                base, new = run(wt, ov), run(ROOT, ov)
                print(f"\n== {name}")
                print(f"{'título':<26} | {'Chile (base → rama)':<44} | {'Remoto (base → rama)':<44} | Canadá rama")
                for t in TITLES:
                    b, n = base[t], new[t]
                    f = lambda x: x or "admite"
                    print(f"{t:<26} | {f(b['chile'])+' → '+f(n['chile']):<44} | {f(b['remote'])+' → '+f(n['remote']):<44} | {f(n['canada'])}")
                    ok &= b["chile"] == n["chile"] and b["remote"] == n["remote"]
                for t in TITLES[:4]:
                    ok &= new[t]["canada"] is None
                same = all(base[t][k] == new[t][k] for t in TITLES for k in ("chile", "remote"))
                print(f"Chile y Remoto idénticos a la base: {'SÍ' if same else 'NO'} | Canadá admite las 4 familias nuevas: "
                      f"{'SÍ' if all(new[t]['canada'] is None for t in TITLES[:4]) else 'NO'}")
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", wt], cwd=ROOT, capture_output=True)
    print("\nRESULTADO:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
