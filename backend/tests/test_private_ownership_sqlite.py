import sqlite3
import unittest

from migrations.migrate_private_ownership_sqlite import (
    MigrationError,
    migrate_connection,
)


class TestPrivateOwnershipSQLiteMigration(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.executescript(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                email TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1
            );
            INSERT INTO users (id, email, password_hash)
                VALUES (1, 'owner@example.test', 'test-hash');
            CREATE TABLE user_profiles (id INTEGER PRIMARY KEY, email TEXT);
            CREATE TABLE saved_jobs (
                id INTEGER PRIMARY KEY,
                job_id TEXT NOT NULL
            );
            CREATE UNIQUE INDEX uq_saved_jobs_job_id
                ON saved_jobs (job_id);
            CREATE TABLE applications (
                id INTEGER PRIMARY KEY,
                job_id TEXT NOT NULL
            );
            CREATE UNIQUE INDEX uq_applications_job_id
                ON applications (job_id);
            CREATE TABLE job_alert_deliveries (
                id INTEGER PRIMARY KEY,
                recipient TEXT NOT NULL,
                job_id TEXT NOT NULL,
                UNIQUE (recipient, job_id)
            );
            CREATE TABLE server_sessions (
                sid_hash TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                expires_at DATETIME NOT NULL
            );
            """
        )
        self.connection.executemany(
            "INSERT INTO user_profiles (id, email) VALUES (?, ?)",
            [(1, "profile@example.test")],
        )
        self.connection.executemany(
            "INSERT INTO saved_jobs (id, job_id) VALUES (?, ?)",
            [(row_id, f"job-{row_id}") for row_id in range(1, 6)],
        )
        self.connection.executemany(
            "INSERT INTO applications (id, job_id) VALUES (?, ?)",
            [(row_id, f"app-{row_id}") for row_id in range(1, 4)],
        )
        self.connection.execute(
            "INSERT INTO job_alert_deliveries "
            "(id, recipient, job_id) VALUES (1, 'owner@example.test', 'alert-1')"
        )
        self.connection.execute(
            "INSERT INTO server_sessions (sid_hash, data, expires_at) "
            "VALUES ('opaque-hash', '{}', '2026-12-01 10:00:00')"
        )
        self.connection.commit()

    def tearDown(self):
        self.connection.close()

    def test_owner_assignment_and_repeat_run(self):
        self.assertEqual(migrate_connection(self.connection), 1)
        migrate_connection(self.connection)

        for table in (
            "user_profiles",
            "saved_jobs",
            "applications",
            "job_alert_deliveries",
        ):
            owners = {
                row[0]
                for row in self.connection.execute(
                    f'SELECT user_id FROM "{table}"'
                )
            }
            self.assertEqual(owners, {1})

        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM server_sessions"
            ).fetchone()[0],
            0,
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO saved_jobs (id, job_id, user_id) "
                "VALUES (99, 'job-1', 1)"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO applications (id, job_id, user_id) "
                "VALUES (99, 'app-1', 1)"
            )

    def test_migration_rolls_back_if_records_have_another_owner(self):
        self.connection.execute(
            "ALTER TABLE saved_jobs ADD COLUMN user_id INTEGER"
        )
        self.connection.execute(
            "UPDATE saved_jobs SET user_id = 2 WHERE id = 1"
        )
        self.connection.commit()

        with self.assertRaisesRegex(MigrationError, "different user"):
            migrate_connection(self.connection)

        columns = {
            row[1]
            for row in self.connection.execute(
                'PRAGMA table_info("user_profiles")'
            )
        }
        self.assertNotIn("user_id", columns)
        self.assertEqual(
            self.connection.execute(
                "SELECT user_id FROM saved_jobs WHERE id = 1"
            ).fetchone()[0],
            2,
        )


if __name__ == "__main__":
    unittest.main()
