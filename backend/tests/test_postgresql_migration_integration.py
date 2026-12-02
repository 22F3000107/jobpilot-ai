import os
import re
import sqlite3
import tempfile
import unittest
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from migrations.migrate_sqlite_to_postgresql import migrate_records


class TestPostgreSQLMigrationIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw_url = os.environ.get("JOBPILOT_TEST_POSTGRES_URL")
        if not raw_url:
            raise unittest.SkipTest(
                "Set JOBPILOT_TEST_POSTGRES_URL to a disposable local "
                "jobpilot_test_* PostgreSQL database to run integration tests."
            )

        url = make_url(raw_url)
        if (
            url.drivername not in {"postgresql", "postgresql+psycopg"}
            or url.host != "127.0.0.1"
            or url.database != "jobpilot_api_test"
        ):
            raise RuntimeError(
                "PostgreSQL migration tests only accept the dedicated "
                "127.0.0.1/jobpilot_api_test database."
            )
        if url.drivername == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
        engine = create_engine(url)
        try:
            with engine.connect() as connection:
                database, address = connection.execute(
                    text(
                        "SELECT current_database(), inet_server_addr()::text"
                    )
                ).one()
                if (
                    database != "jobpilot_api_test"
                    or not address.startswith("127.")
                ):
                    raise RuntimeError(
                        "PostgreSQL migration tests require the dedicated "
                        "loopback API test database."
                    )
        finally:
            engine.dispose()
        cls.url = url
        cls.migrations_path = (
            Path(__file__).resolve().parents[1] / "migrations"
        )

    def setUp(self):
        self.schema, self.admin_engine, self.engine = self._new_schema()
        try:
            self._apply_migrations()
        except Exception:
            self._drop_schema(self.schema, self.admin_engine, self.engine)
            raise

    def tearDown(self):
        self._drop_schema(self.schema, self.admin_engine, self.engine)

    def _new_schema(self):
        schema = f"jp_api_migration_{uuid.uuid4().hex}"
        admin_engine = create_engine(self.url)
        with admin_engine.begin() as connection:
            database, address = connection.execute(
                text(
                    "SELECT current_database(), inet_server_addr()::text"
                )
            ).one()
            if (
                database != "jobpilot_api_test"
                or not address.startswith("127.")
            ):
                raise RuntimeError(
                    "Refusing to create a migration schema outside the "
                    "dedicated loopback API test database."
                )
            connection.exec_driver_sql(
                f'CREATE SCHEMA "{schema}"'
            )

        engine = create_engine(self.url)

        def set_test_search_path(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute(f'SET search_path TO "{schema}"')
            cursor.close()

        event.listen(engine, "connect", set_test_search_path)
        return schema, admin_engine, engine

    @staticmethod
    def _drop_schema(schema, admin_engine, engine):
        if not re.fullmatch(r"jp_api_migration_[0-9a-f]{32}", schema):
            raise RuntimeError(
                "Refusing to drop a schema outside the migration test prefix."
            )
        engine.dispose()
        with admin_engine.begin() as connection:
            database, address = connection.execute(
                text(
                    "SELECT current_database(), inet_server_addr()::text"
                )
            ).one()
            if (
                database != "jobpilot_api_test"
                or not address.startswith("127.")
            ):
                raise RuntimeError(
                    "Refusing to drop a migration schema outside the "
                    "dedicated loopback API test database."
                )
            connection.exec_driver_sql(
                f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'
            )
        admin_engine.dispose()

    def _apply_migrations(self, engine=None, migration_names=None):
        engine = engine or self.engine
        migration_names = migration_names or (
            "20261127_core_schema.postgresql.sql",
            "20261128_job_id_text.postgresql.sql",
            "20261201_job_alert_deliveries.postgresql.sql",
            "20261202_auth_sessions.postgresql.sql",
            "20261202_private_data_ownership.postgresql.sql",
            "20261203_job_alert_leases.postgresql.sql",
        )
        raw_connection = engine.raw_connection()
        try:
            cursor = raw_connection.cursor()
            for name in migration_names:
                sql = (self.migrations_path / name).read_text()
                cursor.execute(sql, prepare=False)
            raw_connection.commit()
        except Exception:
            raw_connection.rollback()
            raise
        finally:
            raw_connection.close()

    @staticmethod
    def _create_source(path):
        connection = sqlite3.connect(path)
        connection.executescript(
            """
            CREATE TABLE user_profiles (
                id INTEGER PRIMARY KEY,
                full_name VARCHAR(150) NOT NULL,
                email VARCHAR(150) NOT NULL,
                education VARCHAR(250),
                skills JSON,
                preferred_roles JSON,
                preferred_locations JSON,
                experience_level VARCHAR(100),
                created_at DATETIME,
                updated_at DATETIME
            );
            CREATE TABLE saved_jobs (
                id INTEGER PRIMARY KEY,
                job_id TEXT NOT NULL,
                title VARCHAR(200) NOT NULL,
                company VARCHAR(200) NOT NULL,
                location VARCHAR(200),
                job_type VARCHAR(100),
                skills JSON,
                match_score INTEGER,
                saved_at DATETIME
            );
            CREATE TABLE applications (
                id INTEGER PRIMARY KEY,
                job_id TEXT NOT NULL,
                title VARCHAR(200) NOT NULL,
                company VARCHAR(200) NOT NULL,
                location VARCHAR(200),
                job_type VARCHAR(100),
                status VARCHAR(50) NOT NULL,
                applied_at DATETIME,
                notes TEXT,
                follow_up_date DATE,
                apply_url VARCHAR(500)
            );
            CREATE TABLE job_alert_deliveries (
                id INTEGER PRIMARY KEY,
                recipient VARCHAR(320) NOT NULL,
                job_id TEXT NOT NULL,
                title VARCHAR(200) NOT NULL,
                company VARCHAR(200) NOT NULL,
                location VARCHAR(200),
                posted_at TEXT NOT NULL,
                apply_url TEXT NOT NULL,
                status VARCHAR(20) NOT NULL,
                batch_id VARCHAR(36),
                provider_message_id VARCHAR(255),
                created_at DATETIME NOT NULL,
                sent_at DATETIME,
                UNIQUE (recipient, job_id)
            );
            """
        )
        connection.execute(
            """
            INSERT INTO user_profiles VALUES
                (7, 'Synthetic Owner', 'owner@example.test', NULL,
                 '["Python"]', '["Analyst"]', '["Remote"]',
                 'Experienced', '2026-11-29 10:11:12.123456',
                 '2026-11-30 11:12:13.123456')
            """
        )
        connection.executemany(
            """
            INSERT INTO saved_jobs
                (id, job_id, title, company, saved_at)
            VALUES (?, ?, ?, ?, '2026-11-30 12:13:14.123456')
            """,
            [
                (row_id, f"job-{row_id}", f"Role {row_id}", "Example Co")
                for row_id in range(30, 35)
            ],
        )
        connection.executemany(
            """
            INSERT INTO applications
                (id, job_id, title, company, status, applied_at)
            VALUES (?, ?, ?, ?, 'Applied', '2026-11-29 12:13:14.123456')
            """,
            [
                (
                    row_id,
                    f"application-{row_id}",
                    f"Application {row_id}",
                    "Example Co",
                )
                for row_id in range(60, 63)
            ],
        )
        connection.executemany(
            """
            INSERT INTO job_alert_deliveries VALUES
                (?, ?, 'same-alert-job', 'Synthetic Alert', 'Example Co',
                 NULL, '2026-11-30T12:00:00+00:00',
                 'https://example.test/jobs/90', 'sent', ?, ?,
                 '2026-11-30 12:00:00', NULL)
            """,
            [
                (90, "owner@example.test", "batch-90", "message-90"),
                (91, "second@example.test", "batch-91", "message-91"),
            ],
        )
        connection.commit()
        connection.close()

    def test_empty_schema_and_auth_schema_creation(self):
        with self.engine.connect() as connection:
            tables = set(
                connection.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = current_schema()"
                    )
                ).scalars()
            )
            self.assertTrue({
                "users",
                "server_sessions",
                "auth_rate_limits",
                "user_profiles",
                "saved_jobs",
                "applications",
                "job_alert_deliveries",
            }.issubset(tables))
            for table in (
                "user_profiles",
                "saved_jobs",
                "applications",
                "job_alert_deliveries",
            ):
                nullable = connection.execute(
                    text(
                        "SELECT is_nullable FROM information_schema.columns "
                        "WHERE table_schema = current_schema() "
                        "AND table_name = :table AND column_name = 'user_id'"
                    ),
                    {"table": table},
                ).scalar_one()
                self.assertEqual(nullable, "NO")

    def test_alert_lease_migration_normalizes_status_and_is_idempotent(self):
        migration = ("20261203_job_alert_leases.postgresql.sql",)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, password_hash) "
                    "VALUES (1, 'owner@example.test', 'test-hash')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO job_alert_deliveries "
                    "(user_id, recipient, job_id, title, company, posted_at, "
                    "apply_url, status, batch_id, sent_at) VALUES "
                    "(1, 'alerts@example.test', 'legacy-pending', 'Role', "
                    "'Company', '2026-12-01T10:00:00Z', "
                    "'https://example.test/1', 'pending', 'batch-pending', "
                    "NULL), "
                    "(1, 'alerts@example.test', 'legacy-sent', 'Role', "
                    "'Company', '2026-12-01T10:00:00Z', "
                    "'https://example.test/2', 'sent', 'batch-sent', "
                    "'2026-12-01 10:01:00')"
                )
            )

        self._apply_migrations(
            engine=self.engine,
            migration_names=migration,
        )
        self._apply_migrations(
            engine=self.engine,
            migration_names=migration,
        )

        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT job_id, status, attempt_count, accepted_at, "
                    "claim_token, lease_expires_at "
                    "FROM job_alert_deliveries ORDER BY job_id"
                )
            ).all()
            status_default = connection.execute(
                text(
                    "SELECT column_default FROM information_schema.columns "
                    "WHERE table_schema = current_schema() "
                    "AND table_name = 'job_alert_deliveries' "
                    "AND column_name = 'status'"
                )
            ).scalar_one()

        self.assertEqual(
            [(row.job_id, row.status, row.attempt_count) for row in rows],
            [
                ("legacy-pending", "queued", 0),
                ("legacy-sent", "accepted", 0),
            ],
        )
        self.assertIsNone(rows[0].accepted_at)
        self.assertEqual(
            rows[1].accepted_at,
            datetime(2026, 12, 1, 10, 1),
        )
        self.assertIsNone(rows[0].claim_token)
        self.assertIsNone(rows[0].lease_expires_at)
        self.assertIn("queued", status_default)

    def test_postgresql_job_id_migration_normalizes_whitespace(self):
        schema, admin_engine, engine = self._new_schema()
        try:
            self._apply_migrations(
                engine=engine,
                migration_names=("20261127_core_schema.postgresql.sql",),
            )
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "ALTER TABLE saved_jobs "
                    "ALTER COLUMN job_id TYPE TEXT USING job_id::text"
                )
                connection.exec_driver_sql(
                    "ALTER TABLE applications "
                    "ALTER COLUMN job_id TYPE TEXT USING job_id::text"
                )
                connection.execute(
                    text(
                        "INSERT INTO saved_jobs "
                        "(id, job_id, title, company) "
                        "VALUES (10, :job_id, 'Analyst', 'Example Co')"
                    ),
                    {"job_id": "\u00a0greenhouse-board-10\t"},
                )
                connection.execute(
                    text(
                        "INSERT INTO applications "
                        "(id, job_id, title, company, status) "
                        "VALUES (20, :job_id, 'Engineer', 'Example Co', "
                        "'Applied')"
                    ),
                    {"job_id": " adzuna-20 "},
                )

            self._apply_migrations(
                engine=engine,
                migration_names=("20261128_job_id_text.postgresql.sql",),
            )

            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(
                        text("SELECT id, job_id FROM saved_jobs")
                    ).one(),
                    (10, "greenhouse-board-10"),
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT id, job_id FROM applications")
                    ).one(),
                    (20, "adzuna-20"),
                )
        finally:
            self._drop_schema(schema, admin_engine, engine)

    def test_postgresql_job_id_collision_aborts_without_changing_rows(self):
        schema, admin_engine, engine = self._new_schema()
        try:
            self._apply_migrations(
                engine=engine,
                migration_names=("20261127_core_schema.postgresql.sql",),
            )
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "ALTER TABLE saved_jobs "
                    "ALTER COLUMN job_id TYPE TEXT USING job_id::text"
                )
                connection.execute(
                    text(
                        "INSERT INTO saved_jobs "
                        "(id, job_id, title, company) VALUES "
                        "(10, ' shared-job ', 'First record', 'Example Co'), "
                        "(11, 'shared-job', 'Conflicting record', 'Example Co')"
                    )
                )

            with self.assertRaisesRegex(
                Exception,
                "collide after normalization",
            ):
                self._apply_migrations(
                    engine=engine,
                    migration_names=("20261128_job_id_text.postgresql.sql",),
                )

            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(
                        text(
                            "SELECT id, job_id, title FROM saved_jobs "
                            "ORDER BY id"
                        )
                    ).all(),
                    [
                        (10, " shared-job ", "First record"),
                        (11, "shared-job", "Conflicting record"),
                    ],
                )
                self.assertIsNone(
                    connection.execute(
                        text(
                            "SELECT to_regclass("
                            "'uq_saved_jobs_job_id')"
                        )
                    ).scalar_one()
                )
        finally:
            self._drop_schema(schema, admin_engine, engine)

    def test_postgresql_job_id_normalization_rejects_empty_ids(self):
        for table in ("saved_jobs", "applications"):
            with self.subTest(table=table):
                schema, admin_engine, engine = self._new_schema()
                try:
                    self._apply_migrations(
                        engine=engine,
                        migration_names=(
                            "20261127_core_schema.postgresql.sql",
                        ),
                    )
                    with engine.begin() as connection:
                        connection.exec_driver_sql(
                            f"ALTER TABLE {table} "
                            "ALTER COLUMN job_id TYPE TEXT USING job_id::text"
                        )
                        if table == "saved_jobs":
                            connection.execute(
                                text(
                                    "INSERT INTO saved_jobs "
                                    "(id, job_id, title, company) "
                                    "VALUES (10, :job_id, 'Invalid', 'Example Co')"
                                ),
                                {"job_id": " \u00a0\t"},
                            )
                        else:
                            connection.execute(
                                text(
                                    "INSERT INTO applications "
                                    "(id, job_id, title, company, status) "
                                    "VALUES (20, :job_id, 'Invalid', "
                                    "'Example Co', 'Applied')"
                                ),
                                {"job_id": " \u00a0\t"},
                            )

                    with self.assertRaisesRegex(Exception, "invalid empty job_id"):
                        self._apply_migrations(
                            engine=engine,
                            migration_names=(
                                "20261128_job_id_text.postgresql.sql",
                            ),
                        )

                    with engine.connect() as connection:
                        self.assertEqual(
                            connection.execute(
                                text(f"SELECT job_id FROM {table}")
                            ).scalar_one(),
                            " \u00a0\t",
                        )
                finally:
                    self._drop_schema(schema, admin_engine, engine)

    def test_populated_schema_with_existing_ownership_columns(self):
        schema, admin_engine, engine = self._new_schema()
        try:
            self._apply_migrations(
                engine=engine,
                migration_names=(
                    "20261127_core_schema.postgresql.sql",
                    "20261128_job_id_text.postgresql.sql",
                    "20261201_job_alert_deliveries.postgresql.sql",
                    "20261202_auth_sessions.postgresql.sql",
                ),
            )
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id, email, password_hash) "
                        "VALUES (1, 'owner@example.test', 'test-hash')"
                    )
                )
                for table in (
                    "user_profiles",
                    "saved_jobs",
                    "applications",
                    "job_alert_deliveries",
                    "server_sessions",
                ):
                    connection.exec_driver_sql(
                        f"ALTER TABLE {table} ADD COLUMN user_id INTEGER"
                    )
                connection.execute(
                    text(
                        "INSERT INTO user_profiles "
                        "(id, full_name, email) VALUES "
                        "(7, 'Synthetic Owner', 'owner@example.test')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO saved_jobs "
                        "(id, job_id, title, company) VALUES "
                        "(30, 'legacy-saved-job', 'Analyst', 'Example Co')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO applications "
                        "(id, job_id, title, company) VALUES "
                        "(60, 'legacy-application', 'Engineer', 'Example Co')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO job_alert_deliveries "
                        "(id, recipient, job_id, title, company, posted_at, "
                        "apply_url) VALUES "
                        "(90, 'owner@example.test', 'legacy-alert', "
                        "'Analyst', 'Example Co', '2026-12-01', "
                        "'https://example.test/jobs/90')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO server_sessions "
                        "(sid_hash, data, expires_at, user_id) VALUES "
                        "('legacy-session', '{}', '2026-12-02 00:00:00', 1)"
                    )
                )

            self._apply_migrations(
                engine=engine,
                migration_names=(
                    "20261202_private_data_ownership.postgresql.sql",
                ),
            )
            with engine.connect() as connection:
                for table in (
                    "user_profiles",
                    "saved_jobs",
                    "applications",
                    "job_alert_deliveries",
                ):
                    self.assertEqual(
                        connection.execute(
                            text(
                                f"SELECT COUNT(*) FROM {table} "
                                "WHERE user_id = 1"
                            )
                        ).scalar_one(),
                        1,
                    )
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM server_sessions")
                    ).scalar_one(),
                    0,
                )

            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO server_sessions "
                        "(sid_hash, data, expires_at, user_id) VALUES "
                        "('new-session', '{}', '2026-12-02 00:00:00', 1)"
                    )
                )
            self._apply_migrations(
                engine=engine,
                migration_names=(
                    "20261202_private_data_ownership.postgresql.sql",
                ),
            )
            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(
                        text(
                            "SELECT COUNT(*) FROM server_sessions "
                            "WHERE sid_hash = 'new-session'"
                        )
                    ).scalar_one(),
                    1,
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM jobpilot_migration_markers")
                    ).scalar_one(),
                    1,
                )
        finally:
            self._drop_schema(schema, admin_engine, engine)

    def test_data_migration_ownership_counts_sequences_and_repeat_run(self):
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, password_hash) "
                    "VALUES (1, 'owner@example.test', 'test-hash')"
                )
            )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "legacy.sqlite"
            self._create_source(source)
            first = migrate_records(source, self.engine, apply=True)
            second = migrate_records(source, self.engine, apply=True)

        self.assertEqual(first["user_profiles"]["source"], 1)
        self.assertEqual(first["saved_jobs"]["source"], 5)
        self.assertEqual(first["applications"]["source"], 3)
        self.assertEqual(first["job_alert_deliveries"]["source"], 2)
        self.assertEqual(
            sum(row["already_present"] for row in second.values()),
            11,
        )
        with self.engine.begin() as connection:
            for table in ("user_profiles", "saved_jobs", "applications"):
                self.assertEqual(
                    connection.execute(
                        text(
                            f"SELECT COUNT(*) FROM {table} "
                            "WHERE user_id != 1"
                        )
                    ).scalar_one(),
                    0,
                )
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM user_profiles WHERE user_id = 1"
                    )
                ).scalar_one(),
                1,
            )
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM saved_jobs WHERE user_id = 1"
                    )
                ).scalar_one(),
                5,
            )
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM applications WHERE user_id = 1"
                    )
                ).scalar_one(),
                3,
            )
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM job_alert_deliveries "
                        "WHERE user_id != 1"
                    )
                ).scalar_one(),
                0,
            )
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO saved_jobs "
                        "(user_id, job_id, title, company) "
                        "VALUES (1, 'job-30', 'Duplicate', 'Example Co')"
                    )
                )
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO saved_jobs "
                        "(user_id, job_id, title, company) "
                        "VALUES (2, 'foreign-owner', 'Invalid', 'Example Co')"
                    )
                )

        maxima = {
            "user_profiles": 7,
            "saved_jobs": 34,
            "applications": 62,
            "job_alert_deliveries": 91,
        }
        with self.engine.connect() as connection:
            for table, maximum_id in maxima.items():
                next_id = connection.execute(
                    text(
                        "SELECT nextval(pg_get_serial_sequence("
                        f"'{table}', 'id'))"
                    )
                ).scalar_one()
                self.assertGreater(
                    next_id,
                    maximum_id,
                    f"{table} sequence did not advance past migrated IDs",
                )

    def test_conflict_rolls_back_migrated_records(self):
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, email, password_hash) "
                    "VALUES (1, 'owner@example.test', 'test-hash')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO saved_jobs "
                    "(id, user_id, job_id, title, company) "
                    "VALUES (999, 1, 'job-30', 'Conflict', 'Example Co')"
                )
            )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "legacy.sqlite"
            self._create_source(source)
            with self.assertRaisesRegex(
                RuntimeError,
                "different row ID",
            ):
                migrate_records(source, self.engine, apply=True)

        with self.engine.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM user_profiles")
                ).scalar_one(),
                0,
            )
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM saved_jobs")
                ).scalar_one(),
                1,
            )


if __name__ == "__main__":
    unittest.main()
