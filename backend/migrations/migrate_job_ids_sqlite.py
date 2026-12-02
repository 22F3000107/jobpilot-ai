import argparse
import re
import sqlite3
from pathlib import Path

from job_ids import normalize_job_id


TABLES = ("saved_jobs", "applications")
UNIQUE_INDEXES = {
    "saved_jobs": "uq_saved_jobs_job_id",
    "applications": "uq_applications_job_id",
}


class MigrationError(RuntimeError):
    pass


def quote_identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _table_info(connection, table):
    return connection.execute(
        f"PRAGMA table_info({quote_identifier(table)})"
    ).fetchall()


def _table_exists(connection, table):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone() is not None


def _duplicate_group_count(connection, table):
    counts = {}
    for (job_id,) in connection.execute(
        f"SELECT job_id FROM {quote_identifier(table)}"
    ):
        try:
            normalized = normalize_job_id(job_id)
        except ValueError as error:
            raise MigrationError(
                f"{table} contains an invalid job_id"
            ) from error
        counts[normalized] = counts.get(normalized, 0) + 1
    return sum(count > 1 for count in counts.values())


def _normalize_job_ids(connection, table):
    quoted_table = quote_identifier(table)
    for row_id, job_id in connection.execute(
        f"SELECT id, job_id FROM {quoted_table}"
    ):
        try:
            normalized = normalize_job_id(job_id)
        except ValueError as error:
            raise MigrationError(
                f"{table} contains an invalid job_id"
            ) from error
        if job_id != normalized:
            connection.execute(
                f"UPDATE {quoted_table} SET job_id = ? WHERE id = ?",
                (normalized, row_id),
            )


def inspect_database(connection):
    _ensure_no_foreign_key_links(connection)
    report = []
    for table in TABLES:
        if not _table_exists(connection, table):
            raise MigrationError(f"Required table {table!r} does not exist")

        columns = _table_info(connection, table)
        job_id_column = next(
            (column for column in columns if column[1] == "job_id"),
            None,
        )
        if job_id_column is None:
            raise MigrationError(
                f"Required column {table}.job_id does not exist"
            )

        report.append({
            "table": table,
            "job_id_type": job_id_column[2],
            "rows": connection.execute(
                f"SELECT COUNT(*) FROM {quote_identifier(table)}"
            ).fetchone()[0],
            "duplicate_groups": _duplicate_group_count(connection, table),
        })

    return report


def _ensure_no_foreign_key_links(connection):
    table_names = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]

    for table in table_names:
        foreign_keys = connection.execute(
            f"PRAGMA foreign_key_list({quote_identifier(table)})"
        ).fetchall()
        for foreign_key in foreign_keys:
            referenced_table = foreign_key[2]
            if table in TABLES or referenced_table in TABLES:
                raise MigrationError(
                    "SQLite migration does not support foreign-key links "
                    f"to or from {table!r}; no changes were made"
                )


def _rebuild_table(connection, table):
    original_sql = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()[0]
    replacement = f"__{table}_job_id_text_new"
    if _table_exists(connection, replacement):
        raise MigrationError(
            f"Temporary table {replacement!r} already exists; no changes were made"
        )

    table_pattern = re.compile(
        rf'(?is)(CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)'
        rf'(?:"{re.escape(table)}"|`{re.escape(table)}`|'
        rf'\[{re.escape(table)}\]|{re.escape(table)})(?=\s*\()'
    )
    create_sql, table_replacements = table_pattern.subn(
        rf'\1{quote_identifier(replacement)}',
        original_sql,
        count=1,
    )
    if table_replacements != 1:
        raise MigrationError(
            f"Could not safely rewrite the {table!r} table definition"
        )

    column_pattern = re.compile(
        r'(?i)(?P<column>"job_id"|`job_id`|\[job_id\]|\bjob_id\b)'
        r'(?P<space>\s+)(?P<type>[A-Z][A-Z0-9_]*(?:\s*\([^)]*\))?)'
    )
    create_sql, column_replacements = column_pattern.subn(
        r"\g<column>\g<space>TEXT",
        create_sql,
        count=1,
    )
    if column_replacements != 1:
        raise MigrationError(
            f"Could not safely change {table}.job_id to TEXT"
        )

    preserved_sql = [
        row[0]
        for row in connection.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE tbl_name = ? AND type IN ('index', 'trigger') "
            "AND sql IS NOT NULL",
            (table,),
        )
    ]
    columns = [column[1] for column in _table_info(connection, table)]
    quoted_columns = ", ".join(
        quote_identifier(column) for column in columns
    )
    selected_columns = ", ".join(
        (
            f"CAST({quote_identifier(column)} AS TEXT)"
            if column == "job_id"
            else quote_identifier(column)
        )
        for column in columns
    )

    connection.execute(create_sql)
    connection.execute(
        f"INSERT INTO {quote_identifier(replacement)} ({quoted_columns}) "
        f"SELECT {selected_columns} FROM {quote_identifier(table)}"
    )
    connection.execute(f"DROP TABLE {quote_identifier(table)}")
    connection.execute(
        f"ALTER TABLE {quote_identifier(replacement)} "
        f"RENAME TO {quote_identifier(table)}"
    )

    for statement in preserved_sql:
        connection.execute(statement)


def migrate_connection(connection):
    if connection.in_transaction:
        raise MigrationError(
            "Migration requires a connection with no active transaction"
        )

    connection.execute("BEGIN IMMEDIATE")
    try:
        report = inspect_database(connection)
        collisions = [
            item for item in report if item["duplicate_groups"] > 0
        ]
        if collisions:
            tables = ", ".join(item["table"] for item in collisions)
            raise MigrationError(
                "Canonical job_id duplicates exist in "
                f"{tables}; no records were changed"
            )

        for item in report:
            _normalize_job_ids(connection, item["table"])
            if item["job_id_type"].upper() != "TEXT":
                _rebuild_table(connection, item["table"])

        for table, index_name in UNIQUE_INDEXES.items():
            connection.execute(
                f"CREATE UNIQUE INDEX IF NOT EXISTS "
                f"{quote_identifier(index_name)} "
                f"ON {quote_identifier(table)} ({quote_identifier('job_id')})"
            )

        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _open_database(path, apply):
    mode = "rw" if apply else "ro"
    uri = f"{path.resolve().as_uri()}?mode={mode}"
    return sqlite3.connect(uri, uri=True)


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Explicit SQLite migration: convert saved-job and application "
            "job IDs to text."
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

    connection = _open_database(arguments.database, arguments.apply)
    try:
        report = inspect_database(connection)
        for item in report:
            print(
                f"{item['table']}: type={item['job_id_type']}, "
                f"rows={item['rows']}, "
                f"canonical_duplicate_groups={item['duplicate_groups']}"
            )
        if not arguments.apply:
            print("Dry run only. No database changes were made.")
            return
    finally:
        connection.close()

    connection = _open_database(arguments.database, apply=True)
    try:
        migrate_connection(connection)
    finally:
        connection.close()

    print("SQLite job ID migration completed.")


if __name__ == "__main__":
    main()
