import hashlib
import json
import os
import re
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import g
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from werkzeug.security import generate_password_hash

import test_bootstrap

from app import create_app
from models import (
    Application,
    AuthRateLimit,
    JobAlertDelivery,
    SavedJob,
    ServerSession,
    User,
    UserProfile,
    db,
)


TEST_DATABASE = "jobpilot_api_test"
TEST_EMAIL = "api-test-owner@example.test"
TEST_PASSWORD = "jobpilot-api-test-password"
TEST_PROFILE_MARKER = "PRIVATE_API_TEST_CANARY"
MIGRATION_FILES = (
    "20261127_core_schema.postgresql.sql",
    "20261128_job_id_text.postgresql.sql",
    "20261201_job_alert_deliveries.postgresql.sql",
    "20261202_auth_sessions.postgresql.sql",
    "20261202_private_data_ownership.postgresql.sql",
    "20261203_job_alert_leases.postgresql.sql",
)
REQUIRED_TABLES = {
    "user_profiles",
    "saved_jobs",
    "applications",
    "job_alert_deliveries",
    "users",
    "server_sessions",
    "auth_rate_limits",
}


class TestPostgreSQLAPIIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw_url = os.environ.get("JOBPILOT_TEST_POSTGRES_URL")
        if not raw_url:
            raise unittest.SkipTest(
                "Set JOBPILOT_TEST_POSTGRES_URL to the dedicated local "
                "jobpilot_api_test database."
            )

        url = make_url(raw_url)
        if (
            url.drivername not in {"postgresql", "postgresql+psycopg"}
            or url.host != "127.0.0.1"
            or url.database != TEST_DATABASE
        ):
            raise RuntimeError(
                "PostgreSQL API tests only accept 127.0.0.1/"
                "jobpilot_api_test."
            )
        if url.drivername == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
        cls.url = url
        cls.migrations_path = (
            Path(__file__).resolve().parents[1] / "migrations"
        )

        engine = create_engine(cls.url)
        try:
            with engine.connect() as connection:
                cls._assert_database_identity(connection)
                tables = set(
                    connection.execute(
                        text(
                            "SELECT tablename FROM pg_tables "
                            "WHERE schemaname = 'public'"
                        )
                    ).scalars()
                )
                if not REQUIRED_TABLES.issubset(tables):
                    raise RuntimeError(
                        "The dedicated API test database is not migrated."
                    )

                users = connection.execute(
                    text("SELECT id, is_active FROM public.users")
                ).all()
                if users != [(1, True)]:
                    raise RuntimeError(
                        "The dedicated database must contain exactly one "
                        "active synthetic account with ID 1."
                    )
                for table in (
                    "user_profiles",
                    "saved_jobs",
                    "applications",
                    "job_alert_deliveries",
                    "server_sessions",
                    "auth_rate_limits",
                ):
                    count = connection.execute(
                        text(f'SELECT count(*) FROM public."{table}"')
                    ).scalar_one()
                    if count:
                        raise RuntimeError(
                            "The public test schema must contain no "
                            "application or authentication records."
                        )
        finally:
            engine.dispose()

    @staticmethod
    def _assert_database_identity(connection):
        database, address = connection.execute(
            text(
                "SELECT current_database(), inet_server_addr()::text"
            )
        ).one()
        if database != TEST_DATABASE or not address.startswith("127."):
            raise RuntimeError(
                "Refusing to use a PostgreSQL target other than the "
                "dedicated loopback API test database."
            )

    @classmethod
    def tearDownClass(cls):
        if not hasattr(cls, "url"):
            return
        engine = create_engine(cls.url)
        try:
            with engine.connect() as connection:
                cls._assert_database_identity(connection)
                for table in (
                    "user_profiles",
                    "saved_jobs",
                    "applications",
                    "job_alert_deliveries",
                    "server_sessions",
                    "auth_rate_limits",
                ):
                    count = connection.execute(
                        text(f'SELECT count(*) FROM public."{table}"')
                    ).scalar_one()
                    if count:
                        raise AssertionError(
                            "API tests unexpectedly changed the public "
                            "test schema."
                        )
                users = connection.execute(
                    text("SELECT id, is_active FROM public.users")
                ).all()
                if users != [(1, True)]:
                    raise AssertionError(
                        "API tests unexpectedly changed the public "
                        "synthetic account."
                    )
        finally:
            engine.dispose()

    def setUp(self):
        self.schema = f"jp_api_{uuid.uuid4().hex}"
        self.schema_created = False
        self.admin_engine = create_engine(self.url)
        self.app = None
        self.engine = None

        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.addCleanup(self._cleanup_schema)
        decoy_database = Path(temp_dir.name) / "must-not-be-opened.sqlite"

        with self.admin_engine.begin() as connection:
            self._assert_database_identity(connection)
            exists = connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_namespace "
                    "WHERE nspname = :schema)"
                ),
                {"schema": self.schema},
            ).scalar_one()
            if exists:
                raise RuntimeError(
                    "Generated API test schema already exists; refusing "
                    "to reuse it."
                )
            connection.exec_driver_sql(
                f'CREATE SCHEMA "{self.schema}"'
            )
            self.schema_created = True

        with patch.dict(
            os.environ,
            {"DATABASE_URL": f"sqlite:///{decoy_database}"},
        ):
            self.app = create_app(
                {
                    "TESTING": True,
                    "SQLALCHEMY_DATABASE_URI": self.url,
                    "DEMO_MODE": True,
                    "AUTH_SESSION_TTL_SECONDS": 3600,
                    "RATELIMIT_STORAGE_URI": "memory://",
                }
            )

        if decoy_database.exists():
            raise AssertionError(
                "The explicitly configured API test app opened DATABASE_URL."
            )

        with self.app.app_context():
            self.engine = db.engine

        def set_test_search_path(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute(f'SET search_path TO "{self.schema}"')
            cursor.close()

        event.listen(self.engine, "connect", set_test_search_path)
        self._apply_migrations()
        self._assert_app_schema()
        self._seed_test_records()
        self.client = self.app.test_client()

    def _assert_app_schema(self):
        with self.engine.connect() as connection:
            database, address, schema = connection.execute(
                text(
                    "SELECT current_database(), inet_server_addr()::text, "
                    "current_schema()"
                )
            ).one()
        if (
            database != TEST_DATABASE
            or not address.startswith("127.")
            or schema != self.schema
        ):
            raise RuntimeError(
                "The test app is not connected to its isolated schema."
            )

    def _apply_migrations(self):
        raw_connection = self.engine.raw_connection()
        try:
            cursor = raw_connection.cursor()
            for name in MIGRATION_FILES:
                sql = (self.migrations_path / name).read_text(
                    encoding="utf-8"
                )
                cursor.execute(sql, prepare=False)
            raw_connection.commit()
        except Exception:
            raw_connection.rollback()
            raise
        finally:
            raw_connection.close()

    def _seed_test_records(self):
        with self.app.app_context():
            db.session.add(
                User(
                    id=1,
                    email=TEST_EMAIL,
                    password_hash=generate_password_hash(
                        TEST_PASSWORD,
                        method="scrypt",
                    ),
                    is_active=True,
                )
            )
            db.session.commit()
            db.session.add(
                UserProfile(
                    id=1,
                    user_id=1,
                    full_name=TEST_PROFILE_MARKER,
                    email="api-test-profile@example.test",
                    skills=["synthetic"],
                    preferred_roles=["synthetic"],
                    preferred_locations=["local"],
                )
            )
            db.session.add(
                SavedJob(
                    user_id=1,
                    job_id="api-test-seeded-job",
                    title=TEST_PROFILE_MARKER,
                    company="Synthetic Test Company",
                )
            )
            db.session.add(
                Application(
                    user_id=1,
                    job_id="api-test-seeded-application",
                    title="Synthetic Test Application",
                    company="Synthetic Test Company",
                    status="Applied",
                    notes=TEST_PROFILE_MARKER,
                )
            )
            db.session.commit()

    def _request(self, method, path, **kwargs):
        return getattr(self.client, method)(
            path,
            base_url="https://localhost",
            environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
            **kwargs,
        )

    def _authenticate(self):
        anonymous = self._request("get", "/api/auth/me")
        self.assertEqual(anonymous.status_code, 200)
        token = anonymous.get_json()["csrf_token"]
        response = self._request(
            "post",
            "/api/auth/login",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["authenticated"])
        return response.get_json()["csrf_token"]

    def _cleanup_schema(self):
        if self.engine is not None:
            try:
                if self.app is not None:
                    with self.app.app_context():
                        db.session.remove()
                        with self.engine.begin() as connection:
                            self._assert_database_identity(connection)
                            current_schema = connection.execute(
                                text("SELECT current_schema()")
                            ).scalar_one()
                            if current_schema != self.schema:
                                raise RuntimeError(
                                    "Refusing cleanup outside the isolated "
                                    "API test schema."
                                )
                            connection.execute(
                                text("DELETE FROM server_sessions")
                            )
                            connection.execute(
                                text("DELETE FROM auth_rate_limits")
                            )
                            remaining = connection.execute(
                                text(
                                    "SELECT "
                                    "(SELECT count(*) FROM server_sessions) + "
                                    "(SELECT count(*) FROM auth_rate_limits)"
                                )
                            ).scalar_one()
                            if remaining:
                                raise AssertionError(
                                    "Test sessions or rate-limit rows remain."
                                )
                        db.session.remove()
            finally:
                self.engine.dispose()

        if self.schema_created:
            if not re.fullmatch(r"jp_api_[0-9a-f]{32}", self.schema):
                raise RuntimeError(
                    "Refusing to drop a schema outside the API test prefix."
                )
            with self.admin_engine.begin() as connection:
                self._assert_database_identity(connection)
                connection.exec_driver_sql(
                    f'DROP SCHEMA "{self.schema}" CASCADE'
                )
            self.schema_created = False
        self.admin_engine.dispose()

    def test_app_uses_explicit_dedicated_database_and_isolated_schema(self):
        configured_url = make_url(
            self.app.config["SQLALCHEMY_DATABASE_URI"]
        )
        self.assertEqual(configured_url.database, TEST_DATABASE)
        self.assertEqual(configured_url.host, "127.0.0.1")

        with self.app.app_context():
            database, address, schema = db.session.execute(
                text(
                    "SELECT current_database(), inet_server_addr()::text, "
                    "current_schema()"
                )
            ).one()
        self.assertEqual(database, TEST_DATABASE)
        self.assertTrue(address.startswith("127."))
        self.assertEqual(schema, self.schema)

    def test_anonymous_private_routes_and_demo_isolation(self):
        session = self._request("get", "/api/auth/me")
        self.assertEqual(session.status_code, 200)
        self.assertFalse(session.get_json()["authenticated"])
        self.assertTrue(session.get_json()["csrf_token"])
        cookie = session.headers["Set-Cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=Lax"):
            self.assertIn(flag, cookie)

        for path in (
            "/api/profile/",
            "/api/saved-jobs/",
            "/api/applications/",
        ):
            self.assertEqual(
                self._request("get", path).status_code,
                401,
                path,
            )

        demo_responses = [
            self._request("get", "/api/demo/profile/"),
            self._request("get", "/api/demo/jobs/"),
            self._request("get", "/api/demo/saved-jobs/"),
            self._request("get", "/api/demo/applications/"),
        ]
        self.assertTrue(
            all(response.status_code == 200 for response in demo_responses)
        )
        self.assertEqual(
            demo_responses[0].get_json()["email"],
            "demo@example.test",
        )
        self.assertTrue(
            all(
                job["source"] == "Demo"
                for job in demo_responses[1].get_json()
            )
        )
        demo_payload = json.dumps(
            [response.get_json() for response in demo_responses],
            default=str,
        )
        self.assertNotIn(TEST_PROFILE_MARKER, demo_payload)

    def test_login_csrf_rotation_persistence_expiry_and_logout(self):
        anonymous = self._request("get", "/api/auth/me")
        csrf = anonymous.get_json()["csrf_token"]
        anonymous_sid = self.client.get_cookie("jobpilot_session").value

        self.assertEqual(
            self._request(
                "post",
                "/api/auth/login",
                json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
            ).status_code,
            403,
        )
        self.assertEqual(
            self._request(
                "post",
                "/api/auth/login",
                json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
                headers={"X-CSRF-Token": "invalid"},
            ).status_code,
            403,
        )

        login = self._request(
            "post",
            "/api/auth/login",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.get_json()["authenticated"])
        self.assertNotEqual(
            login.get_json()["csrf_token"],
            csrf,
        )
        authenticated_sid = self.client.get_cookie(
            "jobpilot_session"
        ).value
        self.assertNotEqual(anonymous_sid, authenticated_sid)

        sid_hash = hashlib.sha256(
            authenticated_sid.encode("ascii")
        ).hexdigest()
        with self.app.app_context():
            stored_session = db.session.get(ServerSession, sid_hash)
            self.assertIsNotNone(stored_session)
            self.assertEqual(stored_session.user_id, 1)

        self.assertTrue(
            self._request("get", "/api/auth/me")
            .get_json()["authenticated"]
        )

        with self.app.app_context():
            stored_session = db.session.get(ServerSession, sid_hash)
            stored_session.expires_at = (
                datetime.now(timezone.utc).replace(tzinfo=None)
                - timedelta(seconds=1)
            )
            db.session.commit()

        expired = self._request("get", "/api/auth/me")
        self.assertEqual(expired.status_code, 200)
        self.assertFalse(expired.get_json()["authenticated"])
        with self.app.app_context():
            self.assertIsNone(db.session.get(ServerSession, sid_hash))

        re_login = self._request(
            "post",
            "/api/auth/login",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
            headers={
                "X-CSRF-Token": expired.get_json()["csrf_token"]
            },
        )
        self.assertEqual(re_login.status_code, 200)
        second_sid = self.client.get_cookie("jobpilot_session").value
        second_sid_hash = hashlib.sha256(
            second_sid.encode("ascii")
        ).hexdigest()

        logout = self._request(
            "post",
            "/api/auth/logout",
            headers={
                "X-CSRF-Token": re_login.get_json()["csrf_token"]
            },
        )
        self.assertEqual(logout.status_code, 200)
        self.assertFalse(logout.get_json()["authenticated"])
        with self.app.app_context():
            self.assertIsNone(
                db.session.get(ServerSession, second_sid_hash)
            )

        self.client.set_cookie(
            "jobpilot_session",
            second_sid,
            domain="localhost",
        )
        stale = self._request("get", "/api/auth/me")
        self.assertFalse(stale.get_json()["authenticated"])

    def test_profile_read_and_update_are_committed_in_isolated_schema(self):
        csrf = self._authenticate()
        profile = self._request("get", "/api/profile/")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(
            profile.get_json()["full_name"],
            TEST_PROFILE_MARKER,
        )

        update = self._request(
            "post",
            "/api/profile/",
            json={
                "full_name": "API Test Updated Profile",
                "email": "api-test-updated@example.test",
                "education": "Synthetic integration data",
                "skills": ["PostgreSQL"],
                "preferred_roles": ["Test Engineer"],
                "preferred_locations": ["Loopback"],
                "experience_level": "Test",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(update.status_code, 201)
        self.assertEqual(
            update.get_json()["profile"]["full_name"],
            "API Test Updated Profile",
        )
        refreshed = self._request("get", "/api/profile/")
        self.assertEqual(
            refreshed.get_json()["full_name"],
            "API Test Updated Profile",
        )

    def test_saved_job_read_create_delete_and_spoofed_owner(self):
        csrf = self._authenticate()
        initial = self._request("get", "/api/saved-jobs/")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(len(initial.get_json()), 1)

        job_id = f"api-test-disposable-{uuid.uuid4().hex}"
        created = self._request(
            "post",
            "/api/saved-jobs/",
            json={
                "job_id": job_id,
                "title": "API Test Disposable Job",
                "company": "Synthetic Test Company",
                "user_id": 999,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(created.status_code, 201)
        saved_row_id = created.get_json()["job"]["id"]
        with self.app.app_context():
            saved_job = db.session.get(SavedJob, saved_row_id)
            self.assertEqual(saved_job.user_id, 1)
            self.assertEqual(saved_job.job_id, job_id)

        self.assertEqual(
            len(self._request("get", "/api/saved-jobs/").get_json()),
            2,
        )
        deleted = self._request(
            "delete",
            f"/api/saved-jobs/{saved_row_id}",
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            len(self._request("get", "/api/saved-jobs/").get_json()),
            1,
        )

    def test_application_read_create_update_delete_and_spoofed_owner(self):
        csrf = self._authenticate()
        initial = self._request("get", "/api/applications/")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(len(initial.get_json()), 1)

        job_id = f"api-test-disposable-app-{uuid.uuid4().hex}"
        created = self._request(
            "post",
            "/api/applications/",
            json={
                "job_id": job_id,
                "title": "API Test Disposable Application",
                "company": "Synthetic Test Company",
                "notes": "Synthetic integration data",
                "user_id": 999,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(created.status_code, 201)
        application_id = created.get_json()["application"]["id"]
        with self.app.app_context():
            application = db.session.get(Application, application_id)
            self.assertEqual(application.user_id, 1)
            self.assertEqual(application.job_id, job_id)

        updated = self._request(
            "patch",
            f"/api/applications/{application_id}",
            json={
                "status": "Assessment",
                "notes": "Updated synthetic test data",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            updated.get_json()["application"]["status"],
            "Assessment",
        )

        deleted = self._request(
            "delete",
            f"/api/applications/{application_id}",
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            len(self._request("get", "/api/applications/").get_json()),
            1,
        )

    def test_routes_filter_records_by_authenticated_owner(self):
        csrf = self._authenticate()
        with self.app.app_context():
            saved_job_id = db.session.query(SavedJob.id).filter_by(
                job_id="api-test-seeded-job"
            ).scalar()
            application_id = db.session.query(Application.id).filter_by(
                job_id="api-test-seeded-application"
            ).scalar()

        other_user = SimpleNamespace(id=2)

        def authenticate_as_other_user():
            g.current_user = other_user
            return other_user

        with patch(
            "security.current_authenticated_user",
            new=authenticate_as_other_user,
        ):
            self.assertEqual(
                self._request("get", "/api/profile/").status_code,
                404,
            )
            self.assertEqual(
                self._request("get", "/api/saved-jobs/").get_json(),
                [],
            )
            self.assertEqual(
                self._request("get", "/api/applications/").get_json(),
                [],
            )
            self.assertEqual(
                self._request(
                    "delete",
                    f"/api/saved-jobs/{saved_job_id}",
                    headers={"X-CSRF-Token": csrf},
                ).status_code,
                404,
            )
            self.assertEqual(
                self._request(
                    "patch",
                    f"/api/applications/{application_id}",
                    json={"status": "Assessment"},
                    headers={"X-CSRF-Token": csrf},
                ).status_code,
                404,
            )

        with self.app.app_context():
            self.assertIsNotNone(db.session.get(SavedJob, saved_job_id))
            self.assertIsNotNone(db.session.get(Application, application_id))

    def test_private_writes_require_csrf(self):
        self._authenticate()
        response = self._request(
            "post",
            "/api/saved-jobs/",
            json={
                "job_id": f"api-test-csrf-{uuid.uuid4().hex}",
                "title": "API Test Disposable Job",
                "company": "Synthetic Test Company",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_concurrent_alert_runs_claim_a_batch_only_once(self):
        from job_alerts import run_job_alerts
        from routes import jobs as jobs_route

        job = {
            "id": f"adzuna-concurrent-{uuid.uuid4().hex}",
            "title": "Data Analyst Intern",
            "company": "Synthetic Test Company",
            "location": "Bengaluru, India",
            "created": datetime.now(timezone.utc).isoformat(),
            "apply_url": "https://example.test/jobs/concurrent",
            "source": "Adzuna",
        }
        entered_resend = threading.Event()
        release_resend = threading.Event()
        resend_calls = []
        calls_lock = threading.Lock()

        def fake_adzuna(keyword="", location=""):
            results = [job] if location == "Bengaluru" else []
            jobs_route._record_provider_outcome(
                "adzuna",
                results,
                search_succeeded=True,
            )
            return results

        def fake_greenhouse(keyword="", location=""):
            jobs_route._record_provider_outcome(
                "greenhouse",
                [],
                search_succeeded=True,
            )
            return []

        def fake_resend(recipient, deliveries, idempotency_key):
            with calls_lock:
                resend_calls.append(idempotency_key)
            entered_resend.set()
            if not release_resend.wait(timeout=10):
                raise TimeoutError("Test did not release mocked Resend call.")
            return "synthetic-resend-accepted"

        def run_in_isolated_app_context():
            with self.app.app_context():
                return run_job_alerts()

        with (
            patch.dict(os.environ, {
                "JOB_ALERTS_ENABLED": "true",
                "JOB_ALERT_RECIPIENT": "alerts@example.test",
                "RESEND_API_KEY": "synthetic-resend-key",
                "JOB_ALERT_FROM": "JobPilot <alerts@example.test>",
            }),
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True),
            patch("routes.jobs.ADZUNA_APP_ID", "synthetic-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "synthetic-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["synthetic-board"],
            ),
            patch(
                "job_alerts.jobs_route.fetch_adzuna_jobs",
                side_effect=fake_adzuna,
            ),
            patch(
                "job_alerts.jobs_route.fetch_greenhouse_jobs",
                side_effect=fake_greenhouse,
            ),
            patch(
                "job_alerts.send_job_digest",
                side_effect=fake_resend,
            ),
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(run_in_isolated_app_context)
                self.assertTrue(entered_resend.wait(timeout=10))
                second = executor.submit(run_in_isolated_app_context)
                try:
                    second_result = second.result(timeout=10)
                finally:
                    release_resend.set()
                first_result = first.result(timeout=10)

        self.assertEqual(len(resend_calls), 1)
        self.assertEqual(first_result["accepted"], 1)
        self.assertTrue(second_result["in_progress"])
        with self.app.app_context():
            delivery = JobAlertDelivery.query.one()
            self.assertEqual(delivery.status, "accepted")
            self.assertEqual(delivery.attempt_count, 1)

    def test_expired_postgresql_alert_lease_is_reclaimed_for_retry(self):
        from job_alerts import run_job_alerts

        expired_at = (
            datetime.now(timezone.utc).replace(tzinfo=None)
            - timedelta(seconds=1)
        )
        with self.app.app_context():
            db.session.add(
                JobAlertDelivery(
                    user_id=1,
                    recipient="alerts@example.test",
                    job_id=f"expired-pg-alert-{uuid.uuid4().hex}",
                    title="Synthetic Expired Lease",
                    company="Synthetic Test Company",
                    posted_at="2026-12-01T10:00:00+00:00",
                    apply_url="https://example.test/jobs/expired-pg",
                    status="claimed",
                    batch_id="stable-postgresql-expired-batch",
                    claim_token="stale-postgresql-token",
                    lease_expires_at=expired_at,
                    attempt_count=1,
                )
            )
            db.session.commit()

        with (
            patch.dict(os.environ, {
                "JOB_ALERTS_ENABLED": "true",
                "JOB_ALERT_RECIPIENT": "alerts@example.test",
                "RESEND_API_KEY": "synthetic-resend-key",
                "JOB_ALERT_FROM": "JobPilot <alerts@example.test>",
            }),
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True),
            patch(
                "job_alerts.send_job_digest",
                return_value="synthetic-resend-accepted",
            ) as send_digest,
        ):
            with self.app.app_context():
                result = run_job_alerts()

        self.assertEqual(result["accepted"], 1)
        self.assertEqual(
            send_digest.call_args.args[2],
            "stable-postgresql-expired-batch",
        )
        with self.app.app_context():
            delivery = JobAlertDelivery.query.one()
            self.assertEqual(delivery.status, "accepted")
            self.assertEqual(delivery.attempt_count, 2)
            self.assertIsNone(delivery.claim_token)
            self.assertIsNone(delivery.lease_expires_at)


if __name__ == "__main__":
    unittest.main()
