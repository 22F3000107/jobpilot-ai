import sqlite3
import unittest

from migrations.create_job_alert_deliveries_sqlite import (
    migrate_connection,
)


class TestJobAlertSQLiteMigration(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")

    def tearDown(self):
        self.connection.close()

    def test_migration_creates_delivery_table_and_is_idempotent(self):
        migrate_connection(self.connection)
        migrate_connection(self.connection)

        columns = {
            row[1]: row[2]
            for row in self.connection.execute(
                'PRAGMA table_info("job_alert_deliveries")'
            )
        }
        indexes = self.connection.execute(
            'PRAGMA index_list("job_alert_deliveries")'
        ).fetchall()

        self.assertEqual(columns["job_id"], "TEXT")
        self.assertEqual(columns["status"], "VARCHAR(20)")
        self.assertEqual(columns["attempt_count"], "INTEGER")
        self.assertIn("claim_token", columns)
        self.assertIn("lease_expires_at", columns)
        self.assertIn("next_attempt_at", columns)
        self.assertIn("accepted_at", columns)
        self.assertIn("delivered_at", columns)
        self.assertTrue(any(
            row[1] == (
                "ix_job_alert_deliveries_recipient_status_batch"
            )
            for row in indexes
        ))
        self.assertTrue(any(row[2] for row in indexes))

    def test_delivery_recipient_and_job_id_are_unique(self):
        migrate_connection(self.connection)
        values = (
            "alerts@example.test",
            "adzuna-123",
            "Data Analyst",
            "Example Co",
            "Bengaluru",
            "2026-12-01T10:00:00+00:00",
            "https://example.test/jobs/123",
        )
        insert = """
        INSERT INTO job_alert_deliveries
            (recipient, job_id, title, company, location, posted_at, apply_url)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """

        self.connection.execute(insert, values)
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(insert, values)

    def test_existing_delivery_rows_get_retry_state_and_safe_statuses(self):
        self.connection.execute(
            """
            CREATE TABLE job_alert_deliveries (
                id INTEGER PRIMARY KEY,
                recipient VARCHAR(320) NOT NULL,
                job_id TEXT NOT NULL,
                title VARCHAR(200) NOT NULL,
                company VARCHAR(200) NOT NULL,
                location TEXT,
                posted_at TEXT NOT NULL,
                apply_url TEXT NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                batch_id VARCHAR(36),
                provider_message_id VARCHAR(255),
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                sent_at DATETIME,
                UNIQUE (recipient, job_id)
            )
            """
        )
        self.connection.executemany(
            """
            INSERT INTO job_alert_deliveries
                (recipient, job_id, title, company, posted_at, apply_url,
                 status, sent_at)
            VALUES
                ('alerts@example.test', ?, 'Role', 'Company',
                 '2026-12-01T10:00:00Z', 'https://example.test/1', ?, ?)
            """,
            [
                ("legacy-pending", "pending", None),
                ("legacy-sent", "sent", "2026-12-01 10:01:00"),
            ],
        )
        self.connection.commit()

        migrate_connection(self.connection)
        migrate_connection(self.connection)

        rows = self.connection.execute(
            "SELECT job_id, status, attempt_count, accepted_at "
            "FROM job_alert_deliveries ORDER BY job_id"
        ).fetchall()
        self.assertEqual(
            [(row[0], row[1], row[2]) for row in rows],
            [
                ("legacy-pending", "queued", 0),
                ("legacy-sent", "accepted", 0),
            ],
        )
        self.assertIsNone(rows[0][3])
        self.assertEqual(rows[1][3], "2026-12-01 10:01:00")


if __name__ == "__main__":
    unittest.main()
