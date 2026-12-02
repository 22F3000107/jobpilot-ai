import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from werkzeug.security import generate_password_hash
from sqlalchemy.exc import IntegrityError

import test_bootstrap

from app import create_app
from models import ServerSession, User, db


class TestAuthentication(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "RATELIMIT_STORAGE_URI": "memory://",
            "AUTH_SESSION_TTL_SECONDS": 3600,
        })
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()
        db.session.add(User(
            email="owner@example.test",
            password_hash=generate_password_hash(
                "correct horse battery staple",
                method="scrypt",
            ),
        ))
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    def request(self, method, path, **kwargs):
        return getattr(self.client, method)(
            path,
            base_url="https://localhost",
            **kwargs,
        )

    def csrf_token(self):
        response = self.request("get", "/api/auth/me")
        self.assertEqual(response.status_code, 200)
        return response.get_json()["csrf_token"]

    def authenticate(self):
        token = self.csrf_token()
        response = self.request(
            "post",
            "/api/auth/login",
            json={
                "email": "OWNER@example.test",
                "password": "correct horse battery staple",
            },
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        return response.get_json()["csrf_token"]

    def test_auth_me_issues_csrf_token_without_exposing_private_data(self):
        response = self.request("get", "/api/auth/me")
        body = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertFalse(body["authenticated"])
        self.assertTrue(body["csrf_token"])
        self.assertNotIn("account", body)
        cookie = response.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("SameSite=Lax", cookie)

    def test_login_verifies_hash_and_rotates_opaque_session(self):
        csrf = self.csrf_token()
        anonymous_sid = self.client.get_cookie("jobpilot_session").value
        response = self.request(
            "post",
            "/api/auth/login",
            json={
                "email": "owner@example.test",
                "password": "incorrect password",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 401)

        response = self.request(
            "post",
            "/api/auth/login",
            json={
                "email": "OWNER@example.test",
                "password": "correct horse battery staple",
            },
            headers={"X-CSRF-Token": csrf},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["authenticated"])
        self.assertNotIn(
            "password_hash",
            response.get_json()["account"],
        )
        authenticated_sid = self.client.get_cookie("jobpilot_session").value
        self.assertNotEqual(anonymous_sid, authenticated_sid)
        authenticated_session = ServerSession.query.filter_by(
            sid_hash=hashlib.sha256(
                authenticated_sid.encode("ascii")
            ).hexdigest()
        ).one()
        self.assertEqual(authenticated_session.user_id, 1)
        self.assertEqual(
            ServerSession.query.filter_by(
                sid_hash=hashlib.sha256(
                    anonymous_sid.encode("ascii")
                ).hexdigest()
            ).count(),
            0,
        )

    def test_expired_session_is_rejected(self):
        self.authenticate()
        sid = self.client.get_cookie("jobpilot_session").value
        session_row = db.session.get(
            ServerSession,
            hashlib.sha256(sid.encode("ascii")).hexdigest()
        )
        session_row.expires_at = (
            datetime.now(timezone.utc).replace(tzinfo=None)
            - timedelta(seconds=1)
        )
        db.session.commit()

        response = self.request("get", "/api/auth/me")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["authenticated"])

    def test_logout_revokes_the_server_session(self):
        csrf = self.authenticate()
        sid = self.client.get_cookie("jobpilot_session").value

        response = self.request(
            "post",
            "/api/auth/logout",
            headers={"X-CSRF-Token": csrf},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["authenticated"])
        self.assertEqual(
            ServerSession.query.filter_by(
                sid_hash=hashlib.sha256(sid.encode("ascii")).hexdigest()
            ).count(),
            0,
        )
        self.assertFalse(
            self.request("get", "/api/auth/me").get_json()["authenticated"]
        )

    def test_csrf_is_required_for_login_and_logout(self):
        response = self.request(
            "post",
            "/api/auth/login",
            json={
                "email": "owner@example.test",
                "password": "correct horse battery staple",
            },
        )
        self.assertEqual(response.status_code, 403)

        csrf = self.csrf_token()
        response = self.request(
            "post",
            "/api/auth/login",
            json={
                "email": "owner@example.test",
                "password": "correct horse battery staple",
            },
            headers={"X-CSRF-Token": "wrong-token"},
        )
        self.assertEqual(response.status_code, 403)

        response = self.request(
            "post",
            "/api/auth/logout",
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200)

    def test_login_is_rate_limited(self):
        csrf = self.csrf_token()
        statuses = []
        for _ in range(6):
            response = self.request(
                "post",
                "/api/auth/login",
                json={
                    "email": "owner@example.test",
                    "password": "wrong password",
                },
                headers={"X-CSRF-Token": csrf},
            )
            statuses.append(response.status_code)

        self.assertEqual(statuses[:5], [401] * 5)
        self.assertEqual(statuses[5], 429)

    def test_private_endpoints_require_authentication_even_in_demo_mode(self):
        self.app.config["DEMO_MODE"] = True
        requests = [
            ("get", "/api/profile/"),
            ("post", "/api/profile/"),
            ("get", "/api/saved-jobs/"),
            ("post", "/api/saved-jobs/"),
            ("delete", "/api/saved-jobs/1"),
            ("get", "/api/applications/"),
            ("post", "/api/applications/"),
            ("patch", "/api/applications/1"),
            ("delete", "/api/applications/1"),
        ]

        for method, path in requests:
            response = self.request(method, path, json={})
            self.assertEqual(
                response.status_code,
                401,
                f"{method.upper()} {path} should require authentication",
            )

    def test_authenticated_private_writes_require_csrf(self):
        self.authenticate()

        response = self.request(
            "post",
            "/api/saved-jobs/",
            json={
                "job_id": "demo-job",
                "title": "Synthetic Analyst",
                "company": "Example",
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_demo_endpoints_are_public_and_synthetic(self):
        self.app.config["DEMO_MODE"] = True

        profile = self.request("get", "/api/demo/profile/")
        jobs = self.request("get", "/api/demo/jobs/")
        saved = self.request("get", "/api/demo/saved-jobs/")
        applications = self.request("get", "/api/demo/applications/")

        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.get_json()["email"], "demo@example.test")
        self.assertEqual(jobs.status_code, 200)
        self.assertTrue(all(
            job["source"] == "Demo"
            for job in jobs.get_json()
        ))
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(applications.status_code, 200)

    def test_provision_command_hashes_password_and_does_not_echo_it(self):
        db.session.delete(User.query.one())
        db.session.commit()
        runner = self.app.test_cli_runner()
        password = "a-private-test-password"
        result = runner.invoke(
            args=["provision-account"],
            input=(
                "new-owner@example.test\n"
                f"{password}\n"
                f"{password}\n"
            ),
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn(password, result.output)
        user = User.query.filter_by(
            email="new-owner@example.test"
        ).one()
        self.assertNotEqual(user.password_hash, password)

    def test_provision_command_refuses_a_second_account(self):
        result = self.app.test_cli_runner().invoke(
            args=["provision-account"],
        )
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("already exists", result.output)

    def test_database_enforces_a_single_account(self):
        db.session.add(User(
            email="second@example.test",
            password_hash="not-used",
        ))
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()


if __name__ == "__main__":
    unittest.main()
