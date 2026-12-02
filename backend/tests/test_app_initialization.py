import os
import tempfile
import unittest
from pathlib import Path

import test_bootstrap

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ADZUNA_APP_ID"] = ""
os.environ["ADZUNA_APP_KEY"] = ""
os.environ["GREENHOUSE_BOARD_TOKENS"] = ""
os.environ["JOB_PROVIDER_DISCOVERY_ENABLED"] = "false"

from sqlalchemy import inspect

from app import app, create_app
from models import db


class TestApplicationInitialization(unittest.TestCase):
    def test_local_development_defaults_to_sqlite(self):
        test_app = create_app({
            "JOBPILOT_ENV": "development",
            "DATABASE_URL": "",
        })

        self.assertEqual(
            test_app.config["SQLALCHEMY_DATABASE_URI"],
            "sqlite:///jobpilot.db",
        )

    def test_imported_application_does_not_create_tables(self):
        test_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "RATELIMIT_STORAGE_URI": "memory://",
        })

        with test_app.app_context():
            table_names = inspect(db.engine).get_table_names()

        self.assertEqual(table_names, [])

    def test_explicit_initialization_creates_tables_in_disposable_sqlite(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "jobpilot-test.sqlite"
            test_app = create_app({
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": (
                    f"sqlite:///{database_path}"
                ),
                "RATELIMIT_STORAGE_URI": "memory://",
            })

            self.assertFalse(database_path.exists())
            result = test_app.test_cli_runner().invoke(
                args=["init-db"]
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertTrue(database_path.exists())

            with test_app.app_context():
                table_names = set(inspect(db.engine).get_table_names())
                db.engine.dispose()

            self.assertTrue({
                "user_profiles",
                "saved_jobs",
                "applications",
                "job_alert_deliveries",
                "users",
                "server_sessions",
                "auth_rate_limits",
            }.issubset(table_names))

    def test_production_requires_database_url(self):
        with self.assertRaisesRegex(
            RuntimeError,
            "DATABASE_URL is required in production",
        ):
            create_app({
                "JOBPILOT_ENV": "production",
                "DATABASE_URL": "",
            })

    def test_production_does_not_fall_back_to_sqlalchemy_uri(self):
        from unittest.mock import patch

        with patch.dict(os.environ, {"DATABASE_URL": ""}):
            with self.assertRaisesRegex(
                RuntimeError,
                "DATABASE_URL is required in production",
            ):
                create_app({
                    "JOBPILOT_ENV": "production",
                    "SQLALCHEMY_DATABASE_URI": (
                        "postgresql://test-user@127.0.0.1/"
                        "jobpilot_production_test"
                    ),
                })

    def test_production_rejects_non_postgresql_database(self):
        with self.assertRaisesRegex(
            RuntimeError,
            "Production requires a PostgreSQL DATABASE_URL",
        ):
            create_app({
                "JOBPILOT_ENV": "production",
                "DATABASE_URL": "sqlite:///not-production.sqlite",
            })

    def test_production_rejects_malformed_database_url(self):
        with self.assertRaisesRegex(RuntimeError, "DATABASE_URL is invalid"):
            create_app({
                "JOBPILOT_ENV": "production",
                "DATABASE_URL": "://malformed",
            })

    def test_production_validates_postgresql_configuration(self):
        from unittest.mock import patch

        with (
            patch("app.db.init_app") as initialize_database,
            patch("app._verify_postgresql_connection") as verify_database,
        ):
            test_app = create_app({
                "JOBPILOT_ENV": "production",
                "DATABASE_URL": (
                    "postgresql://test-user@127.0.0.1/jobpilot_production_test"
                ),
            })

        self.assertEqual(
            test_app.config["SQLALCHEMY_DATABASE_URI"],
            (
                "postgresql+psycopg://test-user@127.0.0.1/"
                "jobpilot_production_test"
            ),
        )
        initialize_database.assert_called_once_with(test_app)
        verify_database.assert_called_once_with(test_app)

    def test_production_database_unavailable_fails_with_safe_error(self):
        from sqlalchemy.exc import OperationalError
        from unittest.mock import patch

        with patch(
            "app._verify_postgresql_connection",
            side_effect=OperationalError(
                "SELECT 1",
                {},
                Exception("synthetic connection failure"),
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Production PostgreSQL is invalid or unavailable",
            ) as raised:
                create_app({
                    "JOBPILOT_ENV": "production",
                    "DATABASE_URL": (
                        "postgresql://test-user@127.0.0.1/"
                        "jobpilot_production_test"
                    ),
                })

        self.assertNotIn("synthetic connection failure", str(raised.exception))
        self.assertNotIn("test-user", str(raised.exception))

    def test_readiness_succeeds_when_database_and_schema_are_ready(self):
        test_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
        })
        with test_app.app_context():
            db.create_all()

        response = test_app.test_client().get("/api/ready")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ready"})
        with test_app.app_context():
            db.drop_all()
            db.engine.dispose()

    def test_readiness_fails_when_database_is_unavailable(self):
        from sqlalchemy.exc import OperationalError
        from unittest.mock import patch

        test_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
        })
        with patch(
            "app._database_is_ready",
            side_effect=OperationalError(
                "SELECT 1",
                {},
                Exception("synthetic database detail"),
            ),
        ):
            response = test_app.test_client().get("/api/ready")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"status": "not_ready"})
        self.assertNotIn(
            "synthetic database detail",
            response.get_data(as_text=True),
        )

    def test_readiness_fails_when_required_tables_are_missing(self):
        test_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
        })

        response = test_app.test_client().get("/api/ready")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"status": "not_ready"})

    def test_liveness_remains_healthy_when_database_is_unavailable(self):
        from sqlalchemy.exc import OperationalError
        from unittest.mock import patch

        test_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
        })
        with patch(
            "server_sessions.DatabaseSessionInterface._engine",
            side_effect=OperationalError(
                "SELECT",
                {},
                Exception("synthetic database detail"),
            ),
        ):
            response = test_app.test_client().get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "healthy"})

    def test_readiness_reports_database_failure_without_session_access(self):
        from sqlalchemy.exc import OperationalError
        from unittest.mock import patch

        test_app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
        })
        with (
            patch(
                "server_sessions.DatabaseSessionInterface._engine",
                side_effect=OperationalError(
                    "SELECT",
                    {},
                    Exception("synthetic session database detail"),
                ),
            ),
            patch(
                "app._database_is_ready",
                side_effect=OperationalError(
                    "SELECT",
                    {},
                    Exception("synthetic readiness database detail"),
                ),
            ),
        ):
            response = test_app.test_client().get("/api/ready")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"status": "not_ready"})
        self.assertNotIn(
            "synthetic readiness database detail",
            response.get_data(as_text=True),
        )


if __name__ == "__main__":
    unittest.main()
