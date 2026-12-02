import argparse
import sqlite3
from pathlib import Path


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS job_alert_deliveries (
    id INTEGER NOT NULL PRIMARY KEY,
    recipient VARCHAR(320) NOT NULL,
    job_id TEXT NOT NULL,
    title VARCHAR(200) NOT NULL,
    company VARCHAR(200) NOT NULL,
    location VARCHAR(200),
    posted_at TEXT NOT NULL,
    apply_url TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'queued',
    batch_id VARCHAR(36),
    claim_token VARCHAR(36),
    lease_expires_at DATETIME,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    next_attempt_at DATETIME,
    last_error VARCHAR(64),
    provider_message_id VARCHAR(255),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    accepted_at DATETIME,
    delivered_at DATETIME,
    sent_at DATETIME,
    CONSTRAINT uq_job_alert_recipient_job
        UNIQUE (recipient, job_id)
)
"""
CREATE_BATCH_INDEX = """
CREATE INDEX IF NOT EXISTS ix_job_alert_deliveries_recipient_status_batch
ON job_alert_deliveries (recipient, status, batch_id)
"""
CREATE_RETRY_INDEX = """
CREATE INDEX IF NOT EXISTS ix_job_alert_deliveries_retry
ON job_alert_deliveries (
    recipient, status, next_attempt_at, lease_expires_at, created_at
)
"""
ADDITIONAL_COLUMNS = (
    ("claim_token", "VARCHAR(36)"),
    ("lease_expires_at", "DATETIME"),
    ("attempt_count", "INTEGER NOT NULL DEFAULT 0"),
    ("next_attempt_at", "DATETIME"),
    ("last_error", "VARCHAR(64)"),
    ("accepted_at", "DATETIME"),
    ("delivered_at", "DATETIME"),
)


def migrate_connection(connection):
    if connection.in_transaction:
        raise RuntimeError(
            "Migration requires a connection with no active transaction"
        )

    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(CREATE_TABLE)
        existing_columns = {
            row[1]
            for row in connection.execute(
                'PRAGMA table_info("job_alert_deliveries")'
            )
        }
        for name, definition in ADDITIONAL_COLUMNS:
            if name not in existing_columns:
                connection.execute(
                    f'ALTER TABLE job_alert_deliveries '
                    f'ADD COLUMN "{name}" {definition}'
                )
        connection.execute(
            "UPDATE job_alert_deliveries "
            "SET status = 'queued' WHERE status = 'pending'"
        )
        connection.execute(
            "UPDATE job_alert_deliveries "
            "SET status = 'accepted', "
            "accepted_at = COALESCE(accepted_at, sent_at) "
            "WHERE status = 'sent'"
        )
        connection.execute(CREATE_BATCH_INDEX)
        connection.execute(CREATE_RETRY_INDEX)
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
        description=(
            "Create the job-alert delivery table in an existing "
            "SQLite database."
        )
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

    connection = _open_database(
        arguments.database,
        arguments.apply,
    )
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'job_alert_deliveries'"
        ).fetchone() is not None
        if not arguments.apply:
            state = "already exists" if exists else "not installed"
            print(f"job_alert_deliveries: {state}. Dry run only.")
            return
        migrate_connection(connection)
    finally:
        connection.close()

    print("Job-alert SQLite migration completed.")


if __name__ == "__main__":
    main()
