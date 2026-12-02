import sqlite3
import tempfile
import unittest
from pathlib import Path

from migrations.migrate_job_ids_sqlite import (
    MigrationError,
    inspect_database,
    migrate_connection,
)


def create_legacy_database(connection):
    connection.executescript(
        """
        CREATE TABLE saved_jobs (
            id INTEGER NOT NULL PRIMARY KEY,
            job_id INTEGER NOT NULL,
            title VARCHAR(200) NOT NULL,
            company VARCHAR(200) NOT NULL,
            location VARCHAR(200),
            job_type VARCHAR(100),
            skills JSON,
            match_score INTEGER,
            saved_at DATETIME
        );
        CREATE INDEX ix_saved_jobs_company ON saved_jobs(company);
        CREATE TABLE applications (
            id INTEGER NOT NULL PRIMARY KEY,
            job_id INTEGER NOT NULL,
            title VARCHAR(200) NOT NULL,
            company VARCHAR(200) NOT NULL,
            location VARCHAR(200),
            job_type VARCHAR(100),
            status VARCHAR(50) NOT NULL,
            applied_at DATETIME,
            notes TEXT,
            apply_url VARCHAR(500),
            follow_up_date DATE
        );
        """
    )


class TestJobIdSQLiteMigration(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "legacy.db"
        self.connection = sqlite3.connect(self.database_path)
        create_legacy_database(self.connection)

    def tearDown(self):
        self.connection.close()
        self.temporary_directory.cleanup()

    def test_migration_preserves_rows_and_converts_numeric_ids_to_text(self):
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company, location, job_type, skills, "
            "match_score, saved_at) "
            "VALUES (10, 730001, 'Analyst', 'Co', 'Bengaluru', "
            "'Full-time', '[\"SQL\"]', 87, '2026-11-27T10:00:00')"
        )
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) "
            "VALUES (11, 'greenhouse-board-730001', 'Engineer', 'Co')"
        )
        self.connection.execute(
            "INSERT INTO applications "
            "(id, job_id, title, company, status, notes, follow_up_date, "
            "apply_url) "
            "VALUES (20, 730001, 'Analyst', 'Co', 'Applied', "
            "'Interview preparation', '2026-11-30', "
            "'https://example.test/jobs/730001')"
        )
        self.connection.commit()

        migrate_connection(self.connection)
        migrate_connection(self.connection)

        saved = self.connection.execute(
            "SELECT id, job_id, location, job_type, skills, match_score, saved_at "
            "FROM saved_jobs ORDER BY id"
        ).fetchall()
        applications = self.connection.execute(
            "SELECT id, job_id, notes, follow_up_date, apply_url FROM applications"
        ).fetchall()
        declared_types = {
            table: {
                column[1]: column[2]
                for column in self.connection.execute(
                    f'PRAGMA table_info("{table}")'
                )
            }["job_id"]
            for table in ("saved_jobs", "applications")
        }
        saved_indexes = {
            row[1]
            for row in self.connection.execute(
                'PRAGMA index_list("saved_jobs")'
            )
        }

        self.assertEqual(
            saved,
            [
                (
                    10,
                    "730001",
                    "Bengaluru",
                    "Full-time",
                    '["SQL"]',
                    87,
                    "2026-11-27T10:00:00",
                ),
                (11, "greenhouse-board-730001", None, None, None, None, None),
            ],
        )
        self.assertEqual(
            applications,
            [
                (
                    20,
                    "730001",
                    "Interview preparation",
                    "2026-11-30",
                    "https://example.test/jobs/730001",
                )
            ],
        )
        self.assertEqual(declared_types, {
            "saved_jobs": "TEXT",
            "applications": "TEXT",
        })
        self.assertIn("ix_saved_jobs_company", saved_indexes)
        self.assertIn("uq_saved_jobs_job_id", saved_indexes)

    def test_migration_trims_whitespace_and_preserves_valid_ids(self):
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) "
            "VALUES (10, ?, 'Analyst', 'Co')",
            ("\u00a0greenhouse-board-730001\t",),
        )
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) "
            "VALUES (11, 'adzuna-730002', 'Engineer', 'Co')"
        )
        self.connection.commit()

        migrate_connection(self.connection)

        rows = self.connection.execute(
            "SELECT id, job_id FROM saved_jobs ORDER BY id"
        ).fetchall()
        self.assertEqual(
            rows,
            [
                (10, "greenhouse-board-730001"),
                (11, "adzuna-730002"),
            ],
        )

    def test_canonical_duplicate_ids_abort_without_changing_the_database(self):
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) VALUES (10, 730001, 'Analyst', 'Co')"
        )
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) "
            "VALUES (11, '730001', 'Analyst', 'Co')"
        )
        self.connection.commit()

        with self.assertRaises(MigrationError):
            migrate_connection(self.connection)

        saved_type = next(
            column[2]
            for column in self.connection.execute(
                'PRAGMA table_info("saved_jobs")'
            )
            if column[1] == "job_id"
        )
        rows = self.connection.execute(
            "SELECT id, job_id FROM saved_jobs ORDER BY id"
        ).fetchall()

        self.assertEqual(saved_type, "INTEGER")
        self.assertEqual(rows, [(10, 730001), (11, 730001)])

    def test_whitespace_ids_that_collide_after_normalization_abort(self):
        original_rows = [
            (10, "\tjob-730001 ", "First record"),
            (11, "\u00a0job-730001", "Conflicting record"),
        ]
        self.connection.executemany(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) VALUES (?, ?, ?, 'Co')",
            original_rows,
        )
        self.connection.commit()

        with self.assertRaisesRegex(MigrationError, "Canonical job_id duplicates"):
            migrate_connection(self.connection)

        saved_type = next(
            column[2]
            for column in self.connection.execute(
                'PRAGMA table_info("saved_jobs")'
            )
            if column[1] == "job_id"
        )
        rows = self.connection.execute(
            "SELECT id, job_id, title FROM saved_jobs ORDER BY id"
        ).fetchall()
        self.assertEqual(saved_type, "INTEGER")
        self.assertEqual(
            rows,
            [
                (10, "\tjob-730001 ", "First record"),
                (11, "\u00a0job-730001", "Conflicting record"),
            ],
        )

    def test_whitespace_only_job_id_aborts_without_changing_database(self):
        self.connection.execute(
            "INSERT INTO saved_jobs "
            "(id, job_id, title, company) "
            "VALUES (10, ' \t\u00a0 ', 'Invalid', 'Co')"
        )
        self.connection.commit()

        with self.assertRaisesRegex(MigrationError, "invalid job_id"):
            migrate_connection(self.connection)

        row = self.connection.execute(
            "SELECT id, job_id FROM saved_jobs"
        ).fetchone()
        job_id_type = next(
            column[2]
            for column in self.connection.execute(
                'PRAGMA table_info("saved_jobs")'
            )
            if column[1] == "job_id"
        )
        self.assertEqual(row, (10, " \t\u00a0 "))
        self.assertEqual(job_id_type, "INTEGER")

    def test_preflight_reports_counts_without_requiring_migration(self):
        self.connection.execute(
            "INSERT INTO applications "
            "(id, job_id, title, company, status) "
            "VALUES (20, 730001, 'Analyst', 'Co', 'Applied')"
        )
        self.connection.commit()

        report = inspect_database(self.connection)

        self.assertEqual(
            [
                (item["table"], item["rows"], item["duplicate_groups"])
                for item in report
            ],
            [("saved_jobs", 0, 0), ("applications", 1, 0)],
        )


if __name__ == "__main__":
    unittest.main()
