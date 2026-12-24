"""Offline regression tests for source-level fresh-list dedup."""
import unittest
from unittest.mock import AsyncMock, patch

from backend.services.digest_identity import deduplicate_jobs


def job(url, *, company="Example Corp", title="QA Analyst", source="linkedin", **extra):
    return dict(url=url, company=company, title=title, source=source, **extra)


class FreshIdentityTests(unittest.TestCase):
    def test_same_explicit_requisition_cross_portal(self):
        official = job("https://boards.example/jobs/123", source="greenhouse", requisition_id="RQ-100")
        repost = job("https://social.example/jobs/789", title="QA Analyst • Req ID: RQ-100")
        self.assertEqual(deduplicate_jobs([official, repost]), [official])

    def test_same_title_distinct_requisitions(self):
        jobs = [job("https://boards.example/jobs/1", requisition_id="RQ-101"),
                job("https://social.example/jobs/2", snippet="Requisition #RQ-102")]
        self.assertEqual(deduplicate_jobs(jobs), jobs)

    def test_source_local_id_and_unknown_not_enough(self):
        jobs = [job("https://boards.example/jobs/3", id="100"),
                job("https://social.example/jobs/4", id="100")]
        self.assertEqual(deduplicate_jobs(jobs), jobs)

    def test_conflicting_requisition_in_duplicate_url_does_not_poison_later_job(self):
        first = job("https://example.org/jobs/1", requisition_id="RQ-100")
        conflict = job("https://example.org/jobs/1", requisition_id="RQ-200")
        distinct = job("https://example.org/jobs/2", requisition_id="RQ-200")
        self.assertEqual(deduplicate_jobs([first, conflict, distinct]), [first, distinct])

    def test_conflicting_url_in_duplicate_requisition_does_not_poison_later_job(self):
        first = job("https://example.org/jobs/1", requisition_id="RQ-100")
        conflict = job("https://example.org/jobs/2", requisition_id="RQ-100")
        distinct = job("https://example.org/jobs/2", requisition_id="RQ-200")
        self.assertEqual(deduplicate_jobs([first, conflict, distinct]), [first, distinct])

    def test_placeholder_company_not_enough(self):
        for company in ["Confidential", "Unknown", "Not disclosed", "N/A", ""]:
            jobs = [job("https://boards.example/jobs/1", company=company, requisition_id="RQ-100"),
                    job("https://social.example/jobs/2", company=company, requisition_id="RQ-100")]
            self.assertEqual(deduplicate_jobs(jobs), jobs)

    def test_structured_requisition_precedes_conflicting_snippet(self):
        official = job("https://boards.example/jobs/1", requisition_id="RQ-100",
                       snippet="Req ID: RQ-200")
        same = job("https://social.example/jobs/2", snippet="Requisition #RQ-100")
        distinct = job("https://social.example/jobs/3", snippet="Requisition #RQ-200")
        self.assertEqual(deduplicate_jobs([official, same, distinct]), [official, distinct])

    def test_same_requisition_different_employer(self):
        jobs = [job("https://boards.example/jobs/3", requisition_id="RQ-103"),
                job("https://social.example/jobs/4", company="Other Corp", requisition_id="RQ-103")]
        self.assertEqual(deduplicate_jobs(jobs), jobs)

    def test_known_tracking_removed_but_job_query_preserved(self):
        first = job("https://example.org/careers?jobId=123&utm_source=abc")
        repost = job("https://example.org/careers?jobId=123&gh_src=def")
        distinct = job("https://example.org/careers?jobId=124")
        self.assertEqual(deduplicate_jobs([first, repost, distinct]), [first, distinct])

    def test_ambiguous_requisition_not_enough(self):
        first = job("https://boards.example/jobs/1", requisition_id="RQ-123")
        repost = job("https://social.example/jobs/2", snippet="Req ID: RQ-123 or Req ID: RQ-456")
        self.assertEqual(deduplicate_jobs([first, repost]), [first, repost])


class FetchFreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_list_jobs_uses_identity_before_scoring(self):
        from backend.services import digest_sources as ds
        official = job("https://boards.example/jobs/1", source="greenhouse", requisition_id="RQ-100")
        repost = job("https://social.example/jobs/2", title="QA Analyst • Requisition ID: RQ-100")
        distinct = job("https://social.example/jobs/3", snippet="Requisition #RQ-101")
        with patch.object(ds, "_canada_ats", AsyncMock(return_value=[official])), \
             patch.object(ds, "_linkedin", AsyncMock(return_value=[repost, distinct])):
            results, counts = await ds.fetch_list_jobs(ds.CANADA)
        self.assertEqual(results, [official, distinct])
        self.assertEqual(counts, {"company_boards": 1, "linkedin": 2})

    async def test_greenhouse_requisition_survives_normalization(self):
        from backend.services import digest_sources as ds
        from backend.services.ats_client import _normalize_greenhouse
        ats_row = _normalize_greenhouse(
            {"id": 555, "requisition_id": "RQ-100", "title": "QA Analyst",
             "absolute_url": "https://boards.example/jobs/1"}, "Example Corp")
        with patch.object(ds, "fetch_ats_jobs", AsyncMock(return_value=[ats_row])):
            result = await ds._canada_ats()
        self.assertEqual(result[0]["requisition_id"], "RQ-100")


if __name__ == "__main__":
    unittest.main()
