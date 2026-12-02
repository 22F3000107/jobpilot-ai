import argparse
import sqlite3
from pathlib import Path


CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
    email VARCHAR(320) NOT NULL UNIQUE,
    password_hash VARCHAR(512) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""
CREATE_SERVER_SESSIONS = """
CREATE TABLE IF NOT EXISTS server_sessions (
    sid_hash VARCHAR(64) NOT NULL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    data TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NOT NULL
)
"""
CREATE_SESSION_USER_INDEX = """
CREATE INDEX IF NOT EXISTS ix_server_sessions_user_id
ON server_sessions (user_id)
"""
CREATE_EXPIRY_INDEX = """
CREATE INDEX IF NOT EXISTS ix_server_sessions_expires_at
ON server_sessions (expires_at)
"""
CREATE_AUTH_RATE_LIMITS = """
CREATE TABLE IF NOT EXISTS auth_rate_limits (
    key_hash VARCHAR(64) NOT NULL,
    window_start INTEGER NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key_hash, window_start)
)
"""


def migrate_connection(connection):
    if connection.in_transaction:
        raise RuntimeError(
            "Migration requires a connection with no active transaction"
        )

    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(CREATE_USERS)
        connection.execute(CREATE_SERVER_SESSIONS)
        session_columns = {
            row[1]
            for row in connection.execute(
                'PRAGMA table_info("server_sessions")'
            )
        }
        if "user_id" not in session_columns:
            connection.execute(
                "ALTER TABLE server_sessions "
                "ADD COLUMN user_id INTEGER REFERENCES users(id) "
                "ON DELETE CASCADE"
            )
            connection.execute("DELETE FROM server_sessions")
        connection.execute(CREATE_SESSION_USER_INDEX)
        connection.execute(CREATE_EXPIRY_INDEX)
        connection.execute(CREATE_AUTH_RATE_LIMITS)
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _open_database(path, apply):
    mode = "rw" if apply else "ro"
    return sqlite3.connect(
        f"{path.resolve().as_uri()}?mode={mode}",
        uri=True,
    )


def main():
    parser = argparse.ArgumentParser(
        description="Create authentication tables in an existing SQLite DB."
    )
    parser.add_argument(
        "database",
        type=Path,
        help="Existing SQLite database file; it is never created by this command",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the migration (without this flag the command is read-only)",
    )
    arguments = parser.parse_args()

    if not arguments.database.is_file():
        parser.error("database file does not exist")

    connection = _open_database(arguments.database, arguments.apply)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        installed = {
            "users",
            "server_sessions",
            "auth_rate_limits",
        }.issubset(tables)
        if not arguments.apply:
            state = "already installed" if installed else "not installed"
            print(f"authentication tables: {state}. Dry run only.")
            return
        migrate_connection(connection)
    finally:
        connection.close()

    print("Authentication table migration completed.")


if __name__ == "__main__":
    main()
