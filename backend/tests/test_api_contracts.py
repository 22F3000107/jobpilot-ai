import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from werkzeug.security import generate_password_hash

import test_bootstrap

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ADZUNA_APP_ID"] = ""
os.environ["ADZUNA_APP_KEY"] = ""
os.environ["GREENHOUSE_BOARD_TOKENS"] = ""
os.environ["JOB_PROVIDER_DISCOVERY_ENABLED"] = "false"

from app import create_app
from models import User, db


class TestBackendApiContracts(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "RATELIMIT_STORAGE_URI": "memory://",
            "TESTING": True,
            "SESSION_COOKIE_SECURE": False,
        })
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()
        self.client = self.app.test_client()
        db.session.add(User(
            email="contract@example.test",
            password_hash=generate_password_hash(
                "contract test password",
                method="scrypt",
            ),
        ))
        db.session.commit()
        csrf = self.client.get("/api/auth/me").get_json()["csrf_token"]
        login = self.client.post(
            "/api/auth/login",
            json={
                "email": "contract@example.test",
                "password": "contract test password",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(login.status_code, 200)
        self.client.environ_base["HTTP_X_CSRF_TOKEN"] = (
            login.get_json()["csrf_token"]
        )

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    @patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True)
    @patch("routes.jobs.fetch_greenhouse_jobs", return_value=[])
    @patch("routes.jobs.fetch_adzuna_jobs")
    def test_jobs_response_matches_frontend_shape_without_provider_calls(
        self,
        fetch_adzuna,
        fetch_greenhouse,
    ):
        job = {
            "id": "adzuna-contract-123",
            "title": "Data Analyst",
            "company": "Example Co",
            "location": "Bengaluru, India",
            "job_type": "Full-time",
            "experience": "Fresher",
            "skills": ["SQL", "Python"],
            "match_score": 0,
            "apply_url": "https://example.test/jobs/123",
            "description": "Analyze datasets.",
            "source": "Adzuna",
            "created": datetime.now(timezone.utc).isoformat(),
            "salary_min": None,
            "salary_max": None,
        }

        def fake_adzuna_fetch(keyword="", location=""):
            return [job] if location == "Bengaluru" else []

        fetch_adzuna.side_effect = fake_adzuna_fetch

        response = self.client.get(
            "/api/jobs/?keyword=&location=Bengaluru&days=1"
        )
        body = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["success"], True)
        self.assertEqual(body["total"], 1)
        self.assertIsInstance(body["jobs"], list)
        self.assertEqual(body["jobs"][0]["id"], "adzuna-contract-123")
        self.assertEqual(body["jobs"][0]["created"], job["created"])
        self.assertEqual(
            body["jobs"][0]["skills"],
            ["SQL", "Python"],
        )
        fetch_adzuna.assert_any_call(keyword="", location="Bengaluru")
        fetch_greenhouse.assert_called_once_with(
            keyword="",
            location="Bengaluru",
        )

    def test_profile_get_and_save_response_shapes_match_frontend(self):
        missing = self.client.get("/api/profile/")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.get_json()["message"], "No profile found")

        saved = self.client.post(
            "/api/profile/",
            json={
                "full_name": "Test User",
                "email": "test@example.test",
                "education": "Data Science",
                "skills": ["Python", "SQL"],
                "preferred_roles": ["Data Analyst"],
                "preferred_locations": ["Bengaluru"],
                "experience_level": "Fresher",
            },
        )
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(saved.get_json()["profile"]["experience_level"], "Fresher")

        retrieved = self.client.get("/api/profile/")
        body = retrieved.get_json()
        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(body["email"], "test@example.test")
        self.assertEqual(body["skills"], ["Python", "SQL"])
        self.assertNotIn("profile", body)


if __name__ == "__main__":
    unittest.main()
