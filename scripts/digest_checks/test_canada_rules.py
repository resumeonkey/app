"""
Deterministic unit tests for the Canada digest rules (no model, no network, no database).

    python -m unittest scripts/digest_checks/test_canada_rules.py -v      (from the repo root)
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from backend.services import digest_rubrics as r  # noqa: E402
from backend.services import digest_sources as ds  # noqa: E402
from backend.services import ats_client as ats  # noqa: E402
from backend.services.digest_pipeline import select_canada, split_canada_sections  # noqa: E402


def job(title="Implementation Specialist", loc="Vancouver, BC", source="greenhouse", days=2, kind="published", text=""):
    return {"title": title, "company": "Acme", "location": loc, "url": "https://x.invalid/1", "source": source,
            "snippet": text, "days_posted": days, "posted_kind": kind}


FILLER = " The team builds software for customers and values clear communication and curiosity every day of the week."


class Location(unittest.TestCase):
    def test_priority_cities_share_one_priority(self):
        for loc in ["Vancouver, BC", "Burnaby, BC", "Surrey, BC", "North Vancouver, BC", "Coquitlam, BC", "Richmond, BC",
                    "Langley, British Columbia", "Saskatoon, SK", "Regina, SK", "St. John's, NL", "St. John's", "Calgary, AB", "Edmonton, AB"]:
            self.assertIsNotNone(r.priority_city(loc), loc)
            self.assertTrue(r.is_canadian_location(loc), loc)
            self.assertEqual(r._canada_practicality({"location": loc}, {})[0], 2, loc)

    def test_not_priority(self):
        for loc in ["Richmond, VA", "Richmond Hill, ON", "Ottawa, ON", "Winnipeg, MB", "Vancouver, WA", "Vancouver, Washington", "Delta, CO"]:
            self.assertIsNone(r.priority_city(loc), loc)
        self.assertFalse(r.is_canadian_location("Vancouver, WA"))
        self.assertEqual(r._canada_practicality({"location": "Ottawa, ON"}, {})[0], 1)

    def test_toronto_unchanged(self):
        self.assertEqual(r._canada_practicality({"location": "Toronto, ON"}, {})[0], 2)


class Licence(unittest.TestCase):
    def test_required(self):
        for t in ["A valid driver's licence is required for site visits.", "Must have a valid driver’s license.",
                  "Valid class 5 licence and clean driving abstract.", "&lt;li&gt;Valid driver&amp;#39;s license&lt;/li&gt;"]:
            self.assertEqual(r.driver_license_status(t), "required", t)

    def test_optional_or_absent(self):
        self.assertEqual(r.driver_license_status("A valid driver's licence is an asset."), "preferred")
        self.assertEqual(r.driver_license_status("Driver's licence preferred."), "preferred")
        self.assertIsNone(r.driver_license_status("We reimburse your driver's licence renewal fees."))
        self.assertIsNone(r.driver_license_status("Strong communication skills and a license to learn."))


class Degree(unittest.TestCase):
    def test_statuses(self):
        self.assertEqual(r.degree_status("A Bachelor's degree in CS is required."), "required")
        self.assertEqual(r.degree_status("Bachelor's degree or equivalent work experience."), "equiv_ok")
        self.assertEqual(r.degree_status("Bachelor's degree preferred."), "preferred")
        self.assertEqual(r.degree_status("Bachelor's degree in IS, or equivalent combination of education and experience."), "equiv_ok")
        self.assertEqual(r.degree_status("A degree in information systems or related field."), "mentioned")
        self.assertIsNone(r.degree_status("Great team, great product."))

    def test_equivalent_wins_over_required_and_penalty(self):
        txt = ("Bachelor's degree is required. " + "Bachelor's degree or equivalent work experience." + FILLER * 3)
        j = job(text=txt)
        self.assertEqual(r.canada_degree(j, {"bachelor_no_equiv": True}), "equiv_ok")
        scored = r.score_canada(j, {"fit": 3, "bachelor_no_equiv": True})
        self.assertEqual(scored["components"]["penalizacion"], 0)
        self.assertIsNone(scored["degree_gap"])

    def test_mandatory_degree_keeps_penalty_and_shows_gap(self):
        j = job(text="A Bachelor's degree in Computer Science is required." + FILLER * 3)
        scored = r.score_canada(j, {"fit": 3})
        self.assertEqual(scored["components"]["penalizacion"], -r.DEGREE_PENALTY)
        self.assertIn("no acredita", scored["degree_gap"])

    def test_model_fact_used_when_text_is_silent(self):
        j = job(text="Join us." + FILLER * 5)
        self.assertEqual(r.canada_degree(j, {"degree_requirement": "required"}), "required")
        self.assertEqual(r.canada_degree(j, {"degree_requirement": "preferred", "bachelor_no_equiv": True}), "preferred")


class Pathway(unittest.TestCase):
    def test_title_alone_proves_nothing(self):
        p = r.canada_pathway(job(title="QA Analyst", text="Short."), {})
        self.assertIn("NOC 22222", p["possible"])
        self.assertEqual(p["confirmed"], [])
        self.assertEqual(p["status"], "por verificar")

    def test_only_what_the_posting_says_is_confirmed(self):
        t = "Candidates must be legally authorized to work in Canada. We do not offer visa sponsorship." + FILLER * 3
        p = r.canada_pathway(job(title="QA Analyst", text=t), {})
        self.assertTrue(any("autorización" in c for c in p["confirmed"]))
        self.assertTrue(any("NO ofrece" in c for c in p["confirmed"]))

    def test_negated_support_is_not_a_confirmation(self):
        t = "We do not provide immigration support. We do not offer relocation assistance. Sponsorship is not available." + FILLER * 3
        labels = r._pathway_statements(t)
        self.assertIn("El aviso NO ofrece patrocinio", labels)
        self.assertFalse(any("apoyo migratorio" in x for x in labels))
        self.assertEqual(r._pathway_statements("We offer visa sponsorship and LMIA support for the right candidate." + FILLER * 3),
                         ["El aviso menciona apoyo migratorio / LMIA (declaración del aviso, no verificada)"])
        self.assertEqual(r._pathway_statements("We do not offer relocation assistance." + FILLER), [])

    def test_senior_title_infers_nothing(self):
        p = r.canada_pathway(job(title="Senior QA Analyst"), {})
        self.assertIsNone(p["possible"])

    def test_pathway_does_not_change_the_score(self):
        base = r.score_canada(job(title="Implementation Specialist", text=FILLER * 4), {"fit": 3})
        qa = r.score_canada(job(title="QA Analyst", text=FILLER * 4), {"fit": 3})
        self.assertEqual(base["rank_score"], qa["rank_score"])      # NOC 22222 vs TEER 1: no effect on the job ranking
        self.assertNotEqual(base["score"], qa["score"])             # the legacy `score` still carries the title-inferred visa


class Families(unittest.TestCase):
    def setUp(self):
        r.get_settings()

    def test_admission_by_family(self):
        for t in ["Business Systems Analyst", "IT Business Analyst", "HRIS Analyst", "HRIS Specialist", "Sr. Business Systems Analyst"]:
            self.assertIsNone(r.prefilter_canada(job(title=t)), t)

    def test_unrelated_titles_still_rejected(self):
        for t in ["Account Executive", "Warehouse Associate", "Marketing Manager"]:
            self.assertEqual(r.prefilter_canada(job(title=t)), "titulo_sin_palabras_clave", t)

    def test_no_fit_floor_for_new_families_in_canada(self):
        f = {"fit": 1}
        r.apply_fit_floor(job(title="Business Systems Analyst"), f, r.CANADA)
        self.assertEqual(f["fit"], 1)               # duties decide
        g = {"fit": 1}
        r.apply_fit_floor(job(title="Implementation Specialist"), g, r.CANADA)
        self.assertEqual(g["fit"], r.TARGET_ROLE_FIT_FLOOR)   # unchanged for the existing target roles
        h = {"fit": 1}
        r.apply_fit_floor(job(title="Business Systems Analyst"), h, r.CHILE)
        self.assertEqual(h["fit"], r.TARGET_ROLE_FIT_FLOOR)   # other lists untouched


class Dates(unittest.TestCase):
    def test_window_and_sections(self):
        self.assertIsNone(r.prefilter_canada(job(days=7)))
        self.assertEqual(r.prefilter_canada(job(days=8)), "mas_de_7_dias")

    def test_undated_official_goes_on_non_official_is_dropped(self):
        self.assertIsNone(r.prefilter_canada(job(days=None, kind=None, source="greenhouse")))
        self.assertEqual(r.prefilter_canada(job(days=None, kind=None, source="linkedin")), "sin_fecha_verificable")

    def test_updated_date_is_not_a_publish_date(self):
        j = ds._norm("Implementation Specialist", "Acme", "Vancouver, BC", "https://x.invalid/u", "greenhouse", "t", "2020-01-01", "updated")
        self.assertIsNone(j["days_posted"])
        self.assertIsNotNone(j["days_updated"])
        self.assertEqual(r.date_status(j), "updated_only")

    def test_ats_normalizers_flag_the_kind(self):
        gh = ats._normalize_greenhouse({"title": "QA", "absolute_url": "https://x/1", "updated_at": "2026-11-20T10:00:00-05:00"}, "Acme")
        self.assertEqual(gh["posted_kind"], "updated")
        gh2 = ats._normalize_greenhouse({"title": "QA", "absolute_url": "https://x/1", "first_published": "2026-11-20T10:00:00-05:00",
                                         "updated_at": "2026-11-25T10:00:00-05:00"}, "Acme")
        self.assertEqual(gh2["posted_kind"], "published")
        self.assertEqual(gh2["posted"], "2026-11-20T10:00:00-05:00")

    def test_split_sections(self):
        def item(ds_, fit, score=7):
            return {"date_status": ds_, "score": score, "components": {"ajuste": fit}}
        main, undated = split_canada_sections([item("verified", 3), item("undated", 4), item("updated_only", 2), item("verified", 2)], 5, 3)
        self.assertEqual(len(main), 2)
        self.assertEqual(len(undated), 1)   # updated_only with fit 2 is not shown


class DiscardRules(unittest.TestCase):
    def test_licence_excludes_only_when_mandatory(self):
        req = job(text="A valid driver's licence is required for site visits." + FILLER * 3)
        opt = job(text="A valid driver's licence is an asset." + FILLER * 3)
        self.assertEqual(r.postfilter_canada(req, {"fit": 3, "city_country": "Vancouver, BC"}), "licencia_conducir_obligatoria")
        self.assertIsNone(r.postfilter_canada(opt, {"fit": 3, "driver_license": "required"}))  # explicit "asset" wins over the model
        self.assertEqual(r.postfilter_canada(job(text="Join us." + FILLER * 3), {"fit": 3, "driver_license": "required"}),
                         "licencia_conducir_obligatoria")


class ScoreScales(unittest.TestCase):
    """`score` keeps master's contract (title-inferred visa included); `rank_score` is the Canada job ranking."""

    def test_two_scales_same_caps(self):
        j = job(title="Implementation Specialist", text=FILLER * 4)
        s = r.score_canada(j, {"fit": 3, "spanish": "asset"})
        self.assertEqual(s["rank_score"], 3 + 2 + 2)
        self.assertEqual(s["score"], min(10, s["rank_score"] + r.visa_from_title(j["title"])[0]))
        no_text = r.score_canada(job(title="Implementation Specialist", text="Short."), {"fit": 4, "spanish": "asset"})
        self.assertLessEqual(no_text["score"], 6)
        self.assertLessEqual(no_text["rank_score"], 6)
        capped = r.score_canada(j, {"fit": 2, "spanish": "asset", "_fit_cap": 2})
        self.assertLessEqual(capped["score"], r.FIT_CAP_TOTAL)
        self.assertLessEqual(capped["rank_score"], r.FIT_CAP_TOTAL)

    def test_select_canada_uses_rank_score_for_min_and_order(self):
        def item(name, score, rank, fit, ds_="verified", days=1):
            return {"title": name, "url": name, "score": score, "rank_score": rank, "date_status": ds_, "days_posted": days,
                    "components": {"ajuste": fit, "practicidad": 2}}
        items = [item("a", 9, 5, 3), item("b", 6, 6, 3), item("c", 6, 4, 2), item("u", 8, 8, 4, "undated", None)]
        main, undated = select_canada(items, 0, 5, 3)
        self.assertEqual([i["title"] for i in main], ["b", "a", "c"])     # ordered by rank_score, not by score
        self.assertEqual([i["title"] for i in undated], ["u"])
        main, _ = select_canada(items, 5, 5, 3)                            # min_score is on the rank_score scale
        self.assertEqual([i["title"] for i in main], ["b", "a"])           # 'c' has score 6 but rank_score 4 -> out
        main, _ = select_canada(items, 0, 2, 3)
        self.assertEqual(len(main), 2)                                     # trim after ordering


class ProvisionalFit(unittest.TestCase):
    """Without a verified description the Ajuste that ranks is capped at 2/4 (after the title floor); `score` is untouched."""

    def _run(self, title, text, fit, list_key=None):
        j = job(title=title, text=text)
        f = {"fit": fit, "fit_base": fit}
        r.apply_fit_floor(j, f, r.CANADA)
        return j, f, r.score_canada(j, f)

    def test_cap_applies_without_text_and_is_labelled(self):
        _, _, s = self._run("Implementation Specialist", "Short.", 4)
        self.assertEqual(s["components"]["ajuste"], 2)
        self.assertEqual(s["components"]["ajuste_sin_tope"], 4)
        self.assertTrue(s["components"]["ajuste_provisional"])
        self.assertIn("Ajuste provisional 2/4: descripción no verificada", s["reason"])
        self.assertFalse(s["text_verified"])

    def test_floor_cannot_restore_it(self):
        j, f, s = self._run("Implementation Analyst", "Short.", 1)     # model 1 -> floor 3 -> cap 2
        self.assertEqual(f["fit"], r.TARGET_ROLE_FIT_FLOOR)
        self.assertEqual(s["components"]["ajuste"], 2)

    def test_verified_text_keeps_its_fit(self):
        for fit in (3, 4):
            _, _, s = self._run("Implementation Specialist", FILLER * 4, fit)
            self.assertEqual(s["components"]["ajuste"], fit)
            self.assertFalse(s["components"]["ajuste_provisional"])
            self.assertNotIn("provisional", s["reason"])
            self.assertTrue(s["text_verified"])

    def test_no_label_when_no_cap_is_applied(self):
        _, _, s = self._run("Business Systems Analyst", "Short.", 2)   # no floor in Canada for this family, fit already 2
        self.assertEqual(s["components"]["ajuste"], 2)
        self.assertFalse(s["components"]["ajuste_provisional"])
        self.assertNotIn("provisional", s["reason"])

    def test_score_is_unchanged_by_the_cap(self):
        j = job(title="Implementation Specialist", text="Short.")
        s = r.score_canada(j, {"fit": 4})
        self.assertEqual(s["score"], min(r.NO_TEXT_MAX_SCORE, 4 + 0 + r.visa_from_title(j["title"])[0] + 2))   # legacy formula, fit 4
        self.assertEqual(s["rank_score"], 2 + 0 + 2)
        self.assertEqual(s["components"]["ajuste"], 2)

    def test_same_criterion_as_sin_texto_verificado(self):
        for text in ("", "Short.", "Please log in to view this job. " * 20):
            j = job(text=text)
            s = r.score_canada(j, {"fit": 4})
            self.assertEqual(s["text_verified"], r.has_verified_text(j))
            self.assertEqual(s["components"]["ajuste_provisional"], not r.has_verified_text(j))

    def test_sorting_and_sections_use_the_capped_fit(self):
        def item(title, fit_rank, ds_="verified"):
            return {"title": title, "url": title, "score": 6, "rank_score": 4, "date_status": ds_, "days_posted": 1,
                    "components": {"ajuste": fit_rank, "practicidad": 2}}
        _, undated = select_canada([item("a", 2, "undated"), item("b", 3, "undated")], 0, 5, 3)
        self.assertEqual([i["title"] for i in undated], ["b"])         # a provisional 2/4 is not «buen calce»


if __name__ == "__main__":
    unittest.main()
