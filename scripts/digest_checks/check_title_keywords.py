"""
Reproducible check of `DIGEST_TITLE_KEYWORDS` for the Canada digest.

    python scripts/digest_checks/check_title_keywords.py [--keywords "a,b,c"]

With NO argument it runs three explicit values: the code default, the previous default (master, without the new
families) and a narrow value. With --keywords it checks that value only. For each value it reports, for the new
families and a control title: does the Canada prefilter admit it, and how many keyword hits it gets (the hits order
candidates when more than DIGEST_MAX_LLM_JOBS_PER_LIST reach the model).

Render's environment values cannot be read from here: BEFORE enabling this change, compare the real value of
DIGEST_TITLE_KEYWORDS on the web service with the output of this script (if the variable is unset, the code default applies).
"""
import argparse
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

TITLES = ["Business Systems Analyst", "IT Business Analyst", "HRIS Analyst", "HRIS Specialist", "Implementation Specialist"]
OLD_DEFAULT = ("implementation,onboarding,solutions,qa,quality,tester,support,analyst,product owner,functional,"
               "implementación,funcional,analista,consultor,soporte,calidad,product manager,customer success")
NARROW = "implementation,onboarding,qa,support"


def evaluate(value):
    from backend.config import get_settings
    os.environ["DIGEST_TITLE_KEYWORDS"] = value
    get_settings.cache_clear()
    from backend.services import digest_rubrics as r
    rows = []
    for t in TITLES:
        job = {"title": t, "company": "Acme", "location": "Regina, SK", "url": "https://x.invalid/1", "source": "greenhouse",
               "snippet": "", "days_posted": 2, "posted_kind": "published"}
        rows.append((t, r.prefilter_canada(job), r.title_keyword_hits(t), r.title_prefilter(job)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keywords")
    a = ap.parse_args()
    if a.keywords is not None:
        scenarios = [("valor indicado", a.keywords)]
    else:
        os.environ.pop("DIGEST_TITLE_KEYWORDS", None)
        from backend.config import Settings
        scenarios = [("default del código (= master)", Settings().digest_title_keywords), ("default anterior (master, referencia)", OLD_DEFAULT),
                     ("override estrecho", NARROW)]
    dropped_any = False
    for name, value in scenarios:
        print(f"\n== {name}: DIGEST_TITLE_KEYWORDS={value!r}")
        print(f"{'título':<28} | {'Canadá admite':<22} | hits | filtro de palabras clave (Chile/Remoto)")
        for t, canada, hits, plain in evaluate(value):
            print(f"{t:<28} | {('sí' if canada is None else 'NO: ' + canada):<22} | {hits:^4} | {'pasa' if plain is None else plain}")
            dropped_any |= canada is not None and t != "Implementation Specialist"
    print("\nConclusión:", "un override puede dejar fuera alguna familia nueva en Canadá." if dropped_any else
          "en Canadá las familias nuevas se admiten por familia (regex de título), con cualquiera de estos valores.")
    print("Nota: los 'hits' solo ordenan candidatos cuando hay más de DIGEST_MAX_LLM_JOBS_PER_LIST (60); con 0 hits quedan al final.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
