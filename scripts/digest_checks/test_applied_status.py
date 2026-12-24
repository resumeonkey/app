"""Offline regression for exactly matched, explicitly applied URLs in the digest."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.database import Base
from backend.models.adaptation import Adaptation
from backend.models.application_kit import ApplicationKit
from backend.models.master import MasterResume
from backend.models.saved_job import SavedJob
from backend.routers import digest


def url(number):
    return f"https://jobs.example.invalid/vacancy/{number}"


class AppliedStatusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        timestamp = datetime.now(timezone.utc)
        self.db.add(MasterResume(id="synthetic-master", original_filename="fake.docx",
                                 file_path="unused", file_type="docx"))
        self.db.add_all([
            Adaptation(master_id="synthetic-master", job_description="Synthetic",
                       job_url=url(1), applied_at=timestamp),
            ApplicationKit(job_url=url(2), applied_at=timestamp),
            SavedJob(url=url(3), applied_at=timestamp),
            Adaptation(master_id="synthetic-master", job_description="Synthetic",
                       job_url=url(4), status="done"),
            ApplicationKit(job_url=url(5), status="ready"),
            SavedJob(url=url(6)),
            Adaptation(master_id="synthetic-master", job_description="Synthetic",
                       applied_at=timestamp),
            SavedJob(url=url(7), applied_at=timestamp),
            ApplicationKit(job_url=url(7), applied_at=timestamp),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_only_explicitly_marked_urls(self):
        self.assertEqual(digest._applied_job_urls(self.db), {url(1), url(2), url(3), url(7)})

    def test_unmark_without_other_applied_record(self):
        job = self.db.query(SavedJob).filter_by(url=url(3)).one()
        job.applied_at = None
        self.db.commit()
        self.assertNotIn(url(3), digest._applied_job_urls(self.db))

    async def test_run_filters_before_scoring_all_lists(self):
        # Every candidate has the same title and employer: different URLs
        # remain distinct. All network/LLM/email entry points are patched.
        jobs = [
            {"url": url(n), "title": "QA Analyst", "company": "Example Corp"}
            for n in range(1, 9)
        ]
        seen = {}

        async def process(key, fresh, *args, **kwargs):
            seen[key] = [j["url"] for j in fresh]
            return [], {"scored": 0}, {}

        with patch.object(digest, "_load_applied", return_value=[]), \
             patch.object(digest, "fetch_list_jobs", AsyncMock(return_value=(jobs, {"mock": len(jobs)}))), \
             patch.object(digest, "process_list", side_effect=process), \
             patch.object(digest, "complete_descriptions", AsyncMock()), \
             patch.object(digest, "send_digest_email", AsyncMock()) as email:
            result = await digest.run_digest(dry_run=True, db=self.db)

        for key in digest.LIST_KEYS:
            self.assertEqual(seen[key], [url(4), url(5), url(6), url(8)])
            self.assertEqual(result.stats[key]["excluded_applied_url"], 4)
            self.assertEqual(result.stats[key]["excluded_applied_or_sent"], 4)
        email.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
