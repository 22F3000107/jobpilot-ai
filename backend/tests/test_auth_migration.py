import sqlite3
import unittest

from migrations.create_auth_tables_sqlite import migrate_connection


class TestAuthSQLiteMigration(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")

    def tearDown(self):
        self.connection.close()

    def test_auth_schema_migration_is_idempotent(self):
        migrate_connection(self.connection)
        migrate_connection(self.connection)

        tables = {
            row[0]
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        self.assertTrue({
            "users",
            "server_sessions",
            "auth_rate_limits",
        }.issubset(tables))
        indexes = {
            row[1]
            for row in self.connection.execute(
                'PRAGMA index_list("server_sessions")'
            )
        }
        self.assertIn("ix_server_sessions_expires_at", indexes)
        columns = {
            row[1]
            for row in self.connection.execute(
                'PRAGMA table_info("server_sessions")'
            )
        }
        self.assertIn("user_id", columns)
        session_indexes = {
            row[1]
            for row in self.connection.execute(
                'PRAGMA index_list("server_sessions")'
            )
        }
        self.assertIn("ix_server_sessions_user_id", session_indexes)

    def test_existing_sessions_are_revoked_and_ownership_added(self):
        self.connection.executescript(
            """
            CREATE TABLE users (
                id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
                email VARCHAR(320) NOT NULL UNIQUE,
                password_hash VARCHAR(512) NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO users (id, email, password_hash)
                VALUES (1, 'owner@example.test', 'test-hash');
            CREATE TABLE server_sessions (
                sid_hash VARCHAR(64) NOT NULL PRIMARY KEY,
                data TEXT NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at DATETIME NOT NULL
            );
            INSERT INTO server_sessions (sid_hash, data, expires_at)
                VALUES ('old-session', '{}', '2026-12-01 10:00:00');
            """
        )
        migrate_connection(self.connection)

        columns = {
            row[1]
            for row in self.connection.execute(
                'PRAGMA table_info("server_sessions")'
            )
        }
        self.assertIn("user_id", columns)
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM server_sessions"
            ).fetchone()[0],
            0,
        )


if __name__ == "__main__":
    unittest.main()
