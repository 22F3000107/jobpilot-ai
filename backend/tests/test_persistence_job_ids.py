import unittest

from werkzeug.security import generate_password_hash

import test_bootstrap

from app import create_app
from models import User, db


class TestPersistenceJobIds(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "TESTING": True,
            "DEMO_MODE": False,
            "SESSION_COOKIE_SECURE": False,
            "RATELIMIT_STORAGE_URI": "memory://",
        })
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()
        db.session.add(User(
            email="private@example.test",
            password_hash=generate_password_hash(
                "test password with enough length",
                method="scrypt",
            ),
        ))
        db.session.commit()
        self.client = self.app.test_client()
        csrf = self.client.get("/api/auth/me").get_json()["csrf_token"]
        login_response = self.client.post(
            "/api/auth/login",
            json={
                "email": "private@example.test",
                "password": "test password with enough length",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(login_response.status_code, 200)
        self.client.environ_base["HTTP_X_CSRF_TOKEN"] = (
            login_response.get_json()["csrf_token"]
        )

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    def test_saved_provider_ids_round_trip_and_prevent_duplicates(self):
        payload = {
            "job_id": "adzuna-123",
            "title": "Data Analyst",
            "company": "Example Co",
        }

        first = self.client.post("/api/saved-jobs/", json=payload)
        duplicate = self.client.post("/api/saved-jobs/", json=payload)
        jobs = self.client.get("/api/saved-jobs/").get_json()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.get_json()["job"]["job_id"], "adzuna-123")
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(len(jobs), 1)

    def test_numeric_ids_are_canonicalized_and_provider_namespaces_do_not_collide(self):
        base_payload = {
            "title": "Data Analyst",
            "company": "Example Co",
        }

        numeric = self.client.post(
            "/api/saved-jobs/",
            json={**base_payload, "job_id": 123},
        )
        adzuna = self.client.post(
            "/api/saved-jobs/",
            json={**base_payload, "job_id": "adzuna-123"},
        )
        greenhouse = self.client.post(
            "/api/saved-jobs/",
            json={**base_payload, "job_id": "greenhouse-board-123"},
        )
        numeric_duplicate = self.client.post(
            "/api/saved-jobs/",
            json={**base_payload, "job_id": "123"},
        )

        self.assertEqual(numeric.status_code, 201)
        self.assertEqual(numeric.get_json()["job"]["job_id"], "123")
        self.assertEqual(adzuna.status_code, 201)
        self.assertEqual(greenhouse.status_code, 201)
        self.assertEqual(numeric_duplicate.status_code, 200)
        self.assertEqual(
            len(self.client.get("/api/saved-jobs/").get_json()),
            3,
        )

    def test_saved_provider_job_can_be_removed_by_saved_row_id(self):
        response = self.client.post(
            "/api/saved-jobs/",
            json={
                "job_id": "greenhouse-board-456",
                "title": "Data Engineer",
                "company": "Example Co",
            },
        )
        saved_row_id = response.get_json()["job"]["id"]

        deleted = self.client.delete(
            f"/api/saved-jobs/{saved_row_id}"
        )

        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/saved-jobs/").get_json(), [])

    def test_string_application_ids_round_trip_and_reject_duplicates(self):
        payload = {
            "job_id": "greenhouse-board-789",
            "title": "Data Engineer",
            "company": "Example Co",
        }

        first = self.client.post("/api/applications/", json=payload)
        duplicate = self.client.post("/api/applications/", json=payload)
        applications = self.client.get("/api/applications/").get_json()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(
            first.get_json()["application"]["job_id"],
            "greenhouse-board-789",
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(len(applications), 1)

    def test_numeric_application_ids_are_canonicalized_without_provider_collisions(self):
        base_payload = {
            "title": "Data Analyst",
            "company": "Example Co",
        }

        numeric = self.client.post(
            "/api/applications/",
            json={**base_payload, "job_id": 321},
        )
        numeric_duplicate = self.client.post(
            "/api/applications/",
            json={**base_payload, "job_id": "321"},
        )
        adzuna = self.client.post(
            "/api/applications/",
            json={**base_payload, "job_id": "adzuna-321"},
        )
        greenhouse = self.client.post(
            "/api/applications/",
            json={**base_payload, "job_id": "greenhouse-board-321"},
        )

        self.assertEqual(numeric.status_code, 201)
        self.assertEqual(numeric.get_json()["application"]["job_id"], "321")
        self.assertEqual(numeric_duplicate.status_code, 409)
        self.assertEqual(adzuna.status_code, 201)
        self.assertEqual(greenhouse.status_code, 201)
        self.assertEqual(len(self.client.get("/api/applications/").get_json()), 3)

    def test_application_update_and_delete_keep_internal_row_id_numeric(self):
        created = self.client.post(
            "/api/applications/",
            json={
                "job_id": "adzuna-321",
                "title": "Data Analyst",
                "company": "Example Co",
            },
        ).get_json()["application"]
        application_id = created["id"]

        updated = self.client.patch(
            f"/api/applications/{application_id}",
            json={
                "status": "Interview",
                "notes": "Prepare project examples",
                "follow_up_date": "2026-11-30",
            },
        )
        retrieved = self.client.get("/api/applications/").get_json()
        deleted = self.client.delete(
            f"/api/applications/{application_id}"
        )

        self.assertIsInstance(application_id, int)
        self.assertEqual(
            updated.get_json()["application"]["job_id"],
            "adzuna-321",
        )
        self.assertEqual(
            updated.get_json()["application"]["status"],
            "Interview",
        )
        self.assertEqual(
            updated.get_json()["application"]["notes"],
            "Prepare project examples",
        )
        self.assertEqual(
            updated.get_json()["application"]["follow_up_date"],
            "2026-11-30",
        )
        self.assertEqual(
            retrieved[0]["follow_up_date"],
            "2026-11-30",
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/applications/").get_json(), [])

    def test_invalid_follow_up_date_returns_bad_request(self):
        response = self.client.post(
            "/api/applications/",
            json={
                "job_id": "adzuna-invalid-date",
                "title": "Data Analyst",
                "company": "Example Co",
                "follow_up_date": "not-a-date",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid follow-up date", response.get_json()["message"])
        self.assertEqual(self.client.get("/api/applications/").get_json(), [])


    def test_invalid_application_status_returns_bad_request(self):
        created = self.client.post(
            "/api/applications/",
            json={
                "job_id": "adzuna-invalid-status",
                "title": "Data Analyst",
                "company": "Example Co",
            },
        )
        application_id = created.get_json()["application"]["id"]

        response = self.client.patch(
            f"/api/applications/{application_id}",
            json={"status": "Hired"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["message"], "Invalid status")
        self.assertIn("Offer", response.get_json()["valid_statuses"])

    def test_missing_required_fields_are_rejected(self):
        saved_missing_title = self.client.post(
            "/api/saved-jobs/",
            json={"job_id": "adzuna-missing-title", "company": "Example Co"},
        )
        saved_missing_company = self.client.post(
            "/api/saved-jobs/",
            json={"job_id": "adzuna-missing-company", "title": "Data Analyst"},
        )
        application_missing_title = self.client.post(
            "/api/applications/",
            json={"job_id": "adzuna-app-missing-title", "company": "Example Co"},
        )
        application_missing_company = self.client.post(
            "/api/applications/",
            json={"job_id": "adzuna-app-missing-company", "title": "Data Analyst"},
        )
        application_missing_job_id = self.client.post(
            "/api/applications/",
            json={"title": "Data Analyst", "company": "Example Co"},
        )

        for response in (
            saved_missing_title,
            saved_missing_company,
            application_missing_title,
            application_missing_company,
            application_missing_job_id,
        ):
            self.assertEqual(response.status_code, 400)

    def test_deleting_nonexistent_records_returns_not_found(self):
        saved_job = self.client.delete("/api/saved-jobs/999999")
        application = self.client.delete("/api/applications/999999")

        self.assertEqual(saved_job.status_code, 404)
        self.assertEqual(
            saved_job.get_json()["message"],
            "Saved job not found",
        )
        self.assertEqual(application.status_code, 404)
        self.assertEqual(
            application.get_json()["message"],
            "Application not found",
        )

    def test_demo_mode_does_not_replace_private_authentication(self):
        self.app.config["DEMO_MODE"] = True

        saved_get = self.client.get("/api/saved-jobs/")
        saved_post = self.client.post(
            "/api/saved-jobs/",
            json={
                "job_id": "adzuna-demo",
                "title": "Data Analyst",
                "company": "Example Co",
            },
        )
        saved_delete = self.client.delete("/api/saved-jobs/1")

        application_get = self.client.get("/api/applications/")
        application_post = self.client.post(
            "/api/applications/",
            json={
                "job_id": "adzuna-demo",
                "title": "Data Analyst",
                "company": "Example Co",
            },
        )
        application_patch = self.client.patch(
            "/api/applications/1",
            json={"status": "Interview"},
        )
        application_delete = self.client.delete("/api/applications/1")

        self.assertEqual(saved_get.status_code, 200)
        self.assertEqual(saved_post.status_code, 201)
        self.assertEqual(saved_delete.status_code, 200)
        self.assertEqual(application_get.status_code, 200)
        self.assertEqual(application_post.status_code, 201)
        self.assertEqual(application_patch.status_code, 200)
        self.assertEqual(application_delete.status_code, 200)


if __name__ == "__main__":
    unittest.main()
