import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import create_engine, select, text

from migrations.migrate_sqlite_to_postgresql import (
    MigrationError,
    migrate_records,
)
from models import User, db


class TestSQLiteToPostgreSQLMigration(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.source_path = Path(self.directory.name) / "legacy.sqlite"
        self._create_source_database()
        self.engine = create_engine("sqlite://")
        db.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                User.__table__.insert().values(
                    id=1,
                    email="owner@example.test",
                    password_hash="test-hash",
                    is_active=True,
                )
            )

    def tearDown(self):
        self.engine.dispose()
        self.directory.cleanup()

    def _create_source_database(self):
        connection = sqlite3.connect(self.source_path)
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
                 '["Python", "SQL"]', '["Analyst"]', '["Remote"]',
                 'Experienced', '2026-11-29 10:11:12.123456',
                 '2026-11-30 11:12:13.123456')
            """
        )
        connection.executemany(
            """
            INSERT INTO saved_jobs VALUES
                (?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            [
                (
                    job_id,
                    f"job-{job_id}",
                    f"Role {job_id}",
                    "Example Co",
                    None if job_id == 30 else "Remote",
                    json.dumps(["SQL", "Python"]),
                    80 + job_id,
                    "2026-11-30 12:13:14.123456",
                )
                for job_id in range(30, 35)
            ],
        )
        connection.executemany(
            """
            INSERT INTO applications VALUES
                (?, ?, ?, ?, NULL, NULL, 'Applied', ?, ?, ?, ?)
            """,
            [
                (
                    row_id,
                    f"app-job-{row_id}",
                    f"Application {row_id}",
                    "Example Co",
                    "2026-11-29 12:13:14.123456",
                    None if row_id == 61 else "Synthetic note",
                    None if row_id == 61 else "2026-12-05",
                    None,
                )
                for row_id in range(60, 63)
            ],
        )
        connection.execute(
            """
            INSERT INTO job_alert_deliveries VALUES
                (90, 'owner@example.test', 'alert-job-90',
                 'Synthetic Alert', 'Example Co', NULL,
                 '2026-11-30T12:00:00+00:00',
                 'https://example.test/jobs/90', 'sent', 'batch-90',
                 'message-90', '2026-11-30 11:00:00',
                 '2026-11-30 12:00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO job_alert_deliveries VALUES
                (91, 'second@example.test', 'alert-job-90',
                 'Synthetic Alert', 'Example Co', NULL,
                 '2026-11-30T12:00:00+00:00',
                 'https://example.test/jobs/90', 'sent', 'batch-91',
                 'message-91', '2026-11-30 11:00:00',
                 '2026-11-30 12:00:00')
            """
        )
        connection.commit()
        connection.close()

    def test_records_are_preserved_owned_and_repeatable(self):
        first = migrate_records(
            self.source_path,
            self.engine,
            apply=True,
        )
        second = migrate_records(
            self.source_path,
            self.engine,
            apply=True,
        )

        self.assertEqual(
            {name: counts["source"] for name, counts in first.items()},
            {
                "user_profiles": 1,
                "saved_jobs": 5,
                "applications": 3,
                "job_alert_deliveries": 2,
            },
        )
        self.assertEqual(
            sum(row["inserted"] for row in first.values()),
            11,
        )
        self.assertEqual(
            sum(row["inserted"] for row in second.values()),
            0,
        )
        self.assertEqual(
            sum(row["already_present"] for row in second.values()),
            11,
        )

        with self.engine.connect() as connection:
            for table_name in (
                "user_profiles",
                "saved_jobs",
                "applications",
                "job_alert_deliveries",
            ):
                table = db.metadata.tables[table_name]
                rows = connection.execute(select(table)).mappings().all()
                self.assertEqual(
                    {row["user_id"] for row in rows},
                    {1},
                )
            profile = connection.execute(
                select(db.metadata.tables["user_profiles"])
            ).mappings().one()
            saved_job_ids = connection.execute(
                select(db.metadata.tables["saved_jobs"].c.id).order_by(
                    db.metadata.tables["saved_jobs"].c.id
                )
            ).scalars().all()
            application = connection.execute(
                select(db.metadata.tables["applications"]).where(
                    db.metadata.tables["applications"].c.id == 61
                )
            ).mappings().one()
            alert = connection.execute(
                select(db.metadata.tables["job_alert_deliveries"]).where(
                    db.metadata.tables["job_alert_deliveries"].c.id == 90
                )
            ).mappings().one()
            self.assertEqual(profile["id"], 7)
            self.assertEqual(saved_job_ids, [30, 31, 32, 33, 34])
            self.assertEqual(profile["skills"], ["Python", "SQL"])
            self.assertIsNone(profile["education"])
            self.assertEqual(
                profile["created_at"],
                datetime(2026, 11, 29, 10, 11, 12, 123456),
            )
            self.assertIsNone(application["notes"])
            self.assertIsNone(application["follow_up_date"])
            self.assertIsNone(application["apply_url"])
            self.assertEqual(alert["id"], 90)
            self.assertEqual(alert["status"], "accepted")
            self.assertEqual(alert["attempt_count"], 0)
            self.assertEqual(
                alert["accepted_at"],
                datetime(2026, 11, 30, 12, 0),
            )
            self.assertEqual(
                connection.execute(
                    select(db.metadata.tables["job_alert_deliveries"].c.id)
                    .where(
                        db.metadata.tables[
                            "job_alert_deliveries"
                        ].c.job_id == "alert-job-90"
                    )
                    .order_by(
                        db.metadata.tables[
                            "job_alert_deliveries"
                        ].c.id
                    )
                ).scalars().all(),
                [90, 91],
            )
            self.assertEqual(
                connection.exec_driver_sql(
                    "PRAGMA integrity_check"
                ).scalar_one(),
                "ok",
            )

    def test_dry_run_does_not_change_target(self):
        report = migrate_records(
            self.source_path,
            self.engine,
            apply=False,
        )
        self.assertEqual(report["saved_jobs"]["inserted"], 5)
        with self.engine.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM saved_jobs")
                ).scalar_one(),
                0,
            )

    def test_conflict_rolls_back_all_rows(self):
        saved_jobs = db.metadata.tables["saved_jobs"]
        with self.engine.begin() as connection:
            connection.execute(
                saved_jobs.insert().values(
                    id=999,
                    user_id=1,
                    job_id="job-30",
                    title="Conflicting target row",
                    company="Example Co",
                )
            )

        with self.assertRaisesRegex(MigrationError, "different row ID"):
            migrate_records(
                self.source_path,
                self.engine,
                apply=True,
            )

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
