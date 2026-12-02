import argparse
import sqlite3
from pathlib import Path


PRIVATE_TABLES = (
    "user_profiles",
    "saved_jobs",
    "applications",
    "job_alert_deliveries",
)
REQUIRED_TABLES = PRIVATE_TABLES[:3]
UNIQUE_INDEXES = {
    "user_profiles": ("uq_user_profiles_user_id", ("user_id",)),
    "saved_jobs": (
        "uq_saved_jobs_user_job",
        ("user_id", "job_id"),
    ),
    "applications": (
        "uq_applications_user_job",
        ("user_id", "job_id"),
    ),
    "job_alert_deliveries": (
        "uq_job_alert_user_job",
        ("user_id", "recipient", "job_id"),
    ),
}


class MigrationError(RuntimeError):
    pass


def _quote_identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _table_exists(connection, table):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone() is not None


def _columns(connection, table):
    return {
        row[1]
        for row in connection.execute(
            f"PRAGMA table_info({_quote_identifier(table)})"
        )
    }


def _owner_id(connection):
    if not _table_exists(connection, "users"):
        raise MigrationError(
            "Create the authentication schema and provision user ID 1 first."
        )
    owner = connection.execute(
        "SELECT id, is_active FROM users WHERE id = 1"
    ).fetchone()
    if owner is None or not owner[1]:
        raise MigrationError(
            "Provision an active user with ID 1 before assigning records."
        )
    return owner[0]


def _enforce_single_owner(connection, table):
    quoted_table = _quote_identifier(table)
    if "user_id" not in _columns(connection, table):
        connection.execute(
            f"ALTER TABLE {quoted_table} "
            "ADD COLUMN user_id INTEGER REFERENCES users(id) "
            "ON DELETE CASCADE"
        )

    conflict = connection.execute(
        f"SELECT 1 FROM {quoted_table} "
        "WHERE user_id IS NOT NULL AND user_id != 1 LIMIT 1"
    ).fetchone()
    if conflict:
        raise MigrationError(
            f"{table} contains records owned by a different user."
        )
    connection.execute(
        f"UPDATE {quoted_table} SET user_id = 1 WHERE user_id IS NULL"
    )

    trigger_base = f"tr_{table}_user_id_required"
    connection.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS {_quote_identifier(trigger_base + "_insert")}
        BEFORE INSERT ON {quoted_table}
        WHEN NEW.user_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'user_id is required');
        END
        """
    )
    connection.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS {_quote_identifier(trigger_base + "_update")}
        BEFORE UPDATE OF user_id ON {quoted_table}
        WHEN NEW.user_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'user_id is required');
        END
        """
    )

    if table in UNIQUE_INDEXES:
        index_name, index_columns = UNIQUE_INDEXES[table]
        columns_sql = ", ".join(
            _quote_identifier(column) for column in index_columns
        )
        connection.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS "
            f"{_quote_identifier(index_name)} "
            f"ON {quoted_table} ({columns_sql})"
        )


def migrate_connection(connection):
    if connection.in_transaction:
        raise MigrationError(
            "Migration requires a connection with no active transaction."
        )
    connection.execute("PRAGMA foreign_keys = ON")
    for table in REQUIRED_TABLES:
        if not _table_exists(connection, table):
            raise MigrationError(
                f"Required table {table!r} does not exist."
            )
    owner_id = _owner_id(connection)

    connection.execute("BEGIN IMMEDIATE")
    try:
        for table in PRIVATE_TABLES:
            if _table_exists(connection, table):
                _enforce_single_owner(connection, table)

        if _table_exists(connection, "server_sessions"):
            if "user_id" not in _columns(connection, "server_sessions"):
                connection.execute(
                    "ALTER TABLE server_sessions "
                    "ADD COLUMN user_id INTEGER REFERENCES users(id) "
                    "ON DELETE CASCADE"
                )
                connection.execute("DELETE FROM server_sessions")

        connection.execute(
            "DROP INDEX IF EXISTS uq_saved_jobs_job_id"
        )
        connection.execute(
            "DROP INDEX IF EXISTS uq_applications_job_id"
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return owner_id


def _open_database(path, apply):
    mode = "rw" if apply else "ro"
    return sqlite3.connect(
        f"{path.resolve().as_uri()}?mode={mode}",
        uri=True,
    )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Assign existing SQLite private records to the single "
            "provisioned account."
        )
    )
    parser.add_argument(
        "database",
        type=Path,
        help="Existing SQLite database; this command never creates it.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes; without this flag the command is read-only.",
    )
    arguments = parser.parse_args()
    if not arguments.database.is_file():
        parser.error("database file does not exist")

    connection = _open_database(arguments.database, arguments.apply)
    try:
        if not arguments.apply:
            _owner_id(connection)
            for table in REQUIRED_TABLES:
                count = connection.execute(
                    f"SELECT COUNT(*) FROM {_quote_identifier(table)}"
                ).fetchone()[0]
                print(f"{table}: {count} records")
            print("Dry run only. No database changes were made.")
            return
        owner_id = migrate_connection(connection)
    finally:
        connection.close()

    print(f"Private records assigned to user ID {owner_id}.")


if __name__ == "__main__":
    main()
