"""Offline API regressions for kit readiness and master selection."""
from contextlib import contextmanager
import unittest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import database
from backend.models.adaptation import Adaptation
from backend.models.application_kit import ApplicationKit
from backend.models.digest import DigestJob
from backend.models.master import MasterResume
from backend.routers import kits


class KitReadinessTests(unittest.TestCase):
    JOB = "https://example.invalid/jobs/1"
    LETTER = "Synthetic cover letter for a QA role."
    ANSWERS = {"standard": {"example": "synthetic"}, "posting_questions": []}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name) / "synthetic-output.docx"
        self.output.write_bytes(b"synthetic")
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.Session = sessionmaker(bind=self.engine)
        database.Base.metadata.create_all(self.engine)
        with self.Session.begin() as db:
            db.add(MasterResume(id="first", original_filename="first.docx",
                                file_path="fake-first.docx", file_type="docx",
                                full_text="SYNTHETIC FIRST MASTER", is_active=True))
            db.add(MasterResume(id="second", original_filename="second.docx",
                                file_path="fake-second.docx", file_type="docx",
                                full_text="SYNTHETIC SECOND MASTER", is_active=False))
            db.add(DigestJob(job_url=self.JOB, title="QA", company="Example",
                             description="Original description", list_key="canada"))
        app = FastAPI()
        app.include_router(kits.router, prefix="/api/kits")

        def get_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[database.get_db] = get_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.engine.dispose()
        self.tmp.cleanup()

    async def fake_adaptation(self, adaptation_id):
        # Simulate an activation change before actual kit preparation runs.
        with self.Session.begin() as db:
            adap = db.get(Adaptation, adaptation_id)
            adap.status = "done"
            self.output.write_bytes(b"synthetic")
            adap.output_path = str(self.output)
            db.get(MasterResume, "first").is_active = False
            db.get(MasterResume, "second").is_active = True

    @contextmanager
    def offline_mocks(self, *, letter=None, answers=None, adaptation=None):
        with patch.object(kits.storage, "is_remote", return_value=False), patch.object(database, "SessionLocal", self.Session), \
             patch.object(kits, "_run_adaptation_task", adaptation or self.fake_adaptation), \
             patch.object(kits, "generate_cover_letter", letter or AsyncMock(return_value=self.LETTER)) as letter_mock, \
             patch.object(kits, "build_form_answers", answers or AsyncMock(return_value=self.ANSWERS)) as answers_mock:
            yield letter_mock, answers_mock

    def create(self):
        res = self.client.post("/api/kits", json={"job_url": self.JOB})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertFalse(res.json()["ready"])
        return res.json()["id"]

    def detail(self, kit_id):
        with patch.object(kits.storage, "is_remote", return_value=False):
            res = self.client.get(f"/api/kits/{kit_id}")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_master_is_pinned_and_success_still_ready(self):
        with self.offline_mocks() as (letter, answers):
            kit_id = self.create()
            self.assertTrue(self.detail(kit_id)["ready"])
            self.assertEqual(letter.await_args.args[0], "SYNTHETIC FIRST MASTER")
            self.assertEqual(letter.await_args.args[1], "Original description")
            self.assertEqual(answers.await_args.args[0], "SYNTHETIC FIRST MASTER")

    def test_letter_error_not_ready_and_retry_recovers(self):
        failed_letter = AsyncMock(side_effect=RuntimeError("synthetic failure"))
        with self.offline_mocks(letter=failed_letter):
            kit_id = self.create()
            d = self.detail(kit_id)
            self.assertFalse(d["ready"])
            self.assertEqual(d["status"], "error")
            self.assertIsNone(d["cover_letter"])
        with self.offline_mocks() as (letter, _):
            res = self.client.post(f"/api/kits/{kit_id}/regenerate")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertTrue(self.detail(kit_id)["ready"])
            self.assertEqual(letter.await_args.args[0], "SYNTHETIC FIRST MASTER")

    def test_failed_cv_not_ready(self):
        async def failed_adaptation(adaptation_id):
            with self.Session.begin() as db:
                db.get(Adaptation, adaptation_id).status = "error"
        with self.offline_mocks(adaptation=failed_adaptation):
            kit_id = self.create()
            d = self.detail(kit_id)
            self.assertFalse(d["ready"])
            self.assertEqual(d["status"], "error")
            self.assertIsNone(d["cv_download_url"])

    def test_expected_questions_must_be_covered(self):
        with self.Session.begin() as db:
            db.query(DigestJob).filter_by(job_url=self.JOB).one().application_questions = '["Question A", "Question B"]'
        with self.offline_mocks():
            kit_id = self.create()
            self.assertFalse(self.detail(kit_id)["ready"])
        partial = {"standard": {"example": "synthetic"}, "posting_questions": [
            {"question": "Question A", "answer": "FALTA: responder tú"},
            {"question": "Question B", "answer": " "}
        ]}
        with self.offline_mocks(answers=AsyncMock(return_value=partial)):
            self.client.post(f"/api/kits/{kit_id}/regenerate")
            self.assertFalse(self.detail(kit_id)["ready"])
        partial["posting_questions"][1]["answer"] = "FALTA: responder tú"
        with self.offline_mocks(answers=AsyncMock(return_value=partial)):
            self.client.post(f"/api/kits/{kit_id}/regenerate")
            self.assertTrue(self.detail(kit_id)["ready"])

    def test_missing_answers_not_ready(self):
        with self.offline_mocks(answers=AsyncMock(return_value={})):
            d = self.detail(self.create())
            self.assertFalse(d["ready"])
            self.assertEqual(d["status"], "error")

    def test_deleted_local_output_retries(self):
        with self.offline_mocks():
            kit_id = self.create()
        self.output.unlink()
        self.assertFalse(self.detail(kit_id)["ready"])
        with self.offline_mocks():
            res = self.client.post(f"/api/kits/{kit_id}/regenerate")
            self.assertEqual(res.status_code, 200)
            self.assertTrue(self.detail(kit_id)["ready"])

    def test_missing_adaptation_requires_explicit_new_kit(self):
        with self.offline_mocks():
            kit_id = self.create()
        with self.Session.begin() as db:
            db.get(ApplicationKit, kit_id).adaptation_id = None
        d = self.detail(kit_id)
        self.assertFalse(d["ready"])
        self.assertFalse(d["can_regenerate"])
        with self.offline_mocks():
            res = self.client.post(f"/api/kits/{kit_id}/regenerate")
            self.assertEqual(res.status_code, 409)
            new_id = self.create()
            self.assertNotEqual(new_id, kit_id)
            self.assertTrue(self.detail(new_id)["ready"])

    def test_old_false_ready_and_missing_output(self):
        with self.offline_mocks():
            kit_id = self.create()
        with self.Session.begin() as db:
            kit = db.get(ApplicationKit, kit_id)
            kit.cover_letter = "(No se pudo generar la carta: old failure)"
        self.assertEqual(self.detail(kit_id)["status"], "error")
        with self.Session.begin() as db:
            kit = db.get(ApplicationKit, kit_id)
            kit.cover_letter = self.LETTER
            db.get(Adaptation, kit.adaptation_id).output_path = None
        self.assertFalse(self.detail(kit_id)["ready"])
        self.assertEqual(self.detail(kit_id)["status"], "error")


if __name__ == "__main__":
    unittest.main()
