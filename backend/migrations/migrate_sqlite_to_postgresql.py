import argparse
import json
import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import MetaData, create_engine, select, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

from job_ids import normalize_job_id


TABLES = (
    "user_profiles",
    "saved_jobs",
    "applications",
    "job_alert_deliveries",
)
REQUIRED_SOURCE_TABLES = TABLES[:3]
JSON_COLUMNS = {
    "skills",
    "preferred_roles",
    "preferred_locations",
}
DATETIME_COLUMNS = {
    "created_at",
    "updated_at",
    "saved_at",
    "applied_at",
    "sent_at",
    "lease_expires_at",
    "next_attempt_at",
    "accepted_at",
    "delivered_at",
}
DATE_COLUMNS = {"follow_up_date"}
OPTIONAL_ALERT_COLUMNS = {
    "claim_token",
    "lease_expires_at",
    "attempt_count",
    "next_attempt_at",
    "last_error",
    "accepted_at",
    "delivered_at",
}


class MigrationError(RuntimeError):
    pass


def _read_source(path):
    if not path.is_file():
        raise MigrationError("The source SQLite database does not exist.")

    connection = sqlite3.connect(
        f"{path.resolve().as_uri()}?mode=ro",
        uri=True,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    integrity = connection.execute("PRAGMA integrity_check").fetchall()
    if len(integrity) != 1 or integrity[0][0] != "ok":
        connection.close()
        raise MigrationError("The source SQLite database failed integrity_check.")

    source_tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    missing = set(REQUIRED_SOURCE_TABLES) - source_tables
    if missing:
        connection.close()
        raise MigrationError(
            "The source database is missing required tables: "
            + ", ".join(sorted(missing))
        )
    return connection, source_tables


def _validate_source_owner(source, source_tables, owner_user_id):
    for table_name in TABLES:
        if table_name not in source_tables:
            continue
        columns = {
            row[1]
            for row in source.execute(
                f'PRAGMA table_info("{table_name}")'
            )
        }
        if "user_id" not in columns:
            continue
        mismatch = source.execute(
            f'SELECT 1 FROM "{table_name}" '
            "WHERE user_id IS NOT NULL AND user_id != ? LIMIT 1",
            (owner_user_id,),
        ).fetchone()
        if mismatch is not None:
            raise MigrationError(
                f"Source {table_name} contains records owned by another user."
            )


def _normalize_value(column, value):
    if value is None:
        return None
    if column == "job_id":
        return str(value)
    if column in JSON_COLUMNS and isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError as error:
            raise MigrationError(
                f"Invalid JSON value in source column {column}."
            ) from error
    if column in DATETIME_COLUMNS and isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as error:
            raise MigrationError(
                f"Invalid timestamp in source column {column}."
            ) from error
        if parsed.utcoffset() is not None:
            raise MigrationError(
                f"Timezone-aware value in {column} cannot be represented "
                "by the PostgreSQL timestamp-without-time-zone schema."
            )
        return parsed
    if column in DATE_COLUMNS and isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise MigrationError(
                f"Invalid date in source column {column}."
            ) from error
    return value


def _source_rows(source, table_name, target_table):
    quoted_name = '"' + table_name.replace('"', '""') + '"'
    source_columns = {
        row[1]
        for row in source.execute(
            f"PRAGMA table_info({quoted_name})"
        )
    }
    target_columns = set(target_table.c.keys())
    allowed_extra = {"user_id"}
    optional_missing = (
        OPTIONAL_ALERT_COLUMNS - source_columns
        if table_name == "job_alert_deliveries"
        else set()
    )
    missing = (
        target_columns
        - allowed_extra
        - source_columns
        - optional_missing
    )
    extra = source_columns - target_columns - allowed_extra
    if missing or extra:
        raise MigrationError(
            f"Source schema mismatch for {table_name}; "
            f"missing={sorted(missing)}, unexpected={sorted(extra)}."
        )

    job_ids = set()
    for source_row in source.execute(f"SELECT * FROM {quoted_name}"):
        row = {
            column: _normalize_value(column, source_row[column])
            for column in target_columns
            if column != "user_id" and column in source_columns
        }
        for column in optional_missing:
            row[column] = 0 if column == "attempt_count" else None
        if table_name == "job_alert_deliveries":
            if row.get("status") == "pending":
                row["status"] = "queued"
            elif row.get("status") == "sent":
                row["status"] = "accepted"
                row["accepted_at"] = (
                    row.get("accepted_at") or row.get("sent_at")
                )
        if "job_id" in row:
            try:
                normalized_job_id = normalize_job_id(row["job_id"])
            except ValueError as error:
                raise MigrationError(
                    f"Invalid job_id in source table {table_name}."
                ) from error
            if (
                isinstance(row["job_id"], str)
                and row["job_id"] != normalized_job_id
            ):
                raise MigrationError(
                    f"Non-canonical job_id in source table {table_name}; "
                    "review and normalize it in a backed-up source copy first."
                )
            row["job_id"] = normalized_job_id
            duplicate_key = (
                (row["recipient"], row["job_id"])
                if table_name == "job_alert_deliveries"
                else row["job_id"]
            )
            if duplicate_key in job_ids:
                raise MigrationError(
                    f"Duplicate canonical job_id in source table {table_name}."
                )
            job_ids.add(duplicate_key)
        yield row


def _row_matches(existing, expected):
    return all(existing[column] == value for column, value in expected.items())


def _validate_job_id_conflict(connection, table, row):
    if "job_id" not in row:
        return
    identity = [
        table.c.user_id == row["user_id"],
        table.c.job_id == row["job_id"],
        table.c.id != row["id"],
    ]
    if table.name == "job_alert_deliveries":
        identity.append(table.c.recipient == row["recipient"])
    duplicate = connection.execute(
        select(table.c.id).where(*identity)
    ).first()
    if duplicate is not None:
        raise MigrationError(
            f"Target {table.name} already contains this user's job_id "
            "under a different row ID."
        )


def _insert_or_verify(connection, table, row, dialect_name):
    _validate_job_id_conflict(connection, table, row)
    existing = connection.execute(
        select(table).where(table.c.id == row["id"])
    ).mappings().first()
    if existing is not None:
        if not _row_matches(existing, row):
            raise MigrationError(
                f"Target {table.name} row ID {row['id']} conflicts with source data."
            )
        return False

    if dialect_name == "postgresql":
        statement = postgresql_insert(table).values(**row)
    elif dialect_name == "sqlite":
        statement = sqlite_insert(table).values(**row)
    else:
        raise MigrationError(
            "The destination must use PostgreSQL; SQLite is supported only "
            "for isolated migration tests."
        )

    connection.execute(
        statement.on_conflict_do_nothing(index_elements=[table.c.id])
    )
    inserted = connection.execute(
        select(table).where(table.c.id == row["id"])
    ).mappings().first()
    if inserted is None or not _row_matches(inserted, row):
        raise MigrationError(
            f"Could not verify migrated {table.name} row ID {row['id']}."
        )
    return True


def _reset_postgresql_sequences(connection, table_names):
    for table_name in table_names:
        connection.execute(
            text(
                "SELECT setval("
                "pg_get_serial_sequence(:table_name, 'id'), "
                f"COALESCE(MAX(id), 1), MAX(id) IS NOT NULL"
                f") FROM {table_name}"
            ),
            {"table_name": table_name},
        )


def migrate_records(source_path, target_engine, owner_user_id=1, apply=False):
    if target_engine.dialect.name not in {"postgresql", "sqlite"}:
        raise MigrationError("The destination must be PostgreSQL.")

    source, source_tables = _read_source(Path(source_path))
    try:
        _validate_source_owner(source, source_tables, owner_user_id)
        metadata = MetaData()
        report = {}
        with target_engine.begin() as connection:
            metadata.reflect(bind=connection)
            target_tables = metadata.tables
            missing_targets = set(TABLES + ("users",)) - set(target_tables)
            if missing_targets:
                raise MigrationError(
                    "The destination schema is incomplete: "
                    + ", ".join(sorted(missing_targets))
                )

            users = target_tables["users"]
            user = connection.execute(
                select(users.c.id, users.c.is_active).where(
                    users.c.id == owner_user_id
                )
            ).first()
            if user is None or not user.is_active:
                raise MigrationError(
                    "Provision an active destination user before migrating records."
                )

            for table_name in TABLES:
                if (
                    table_name == "job_alert_deliveries"
                    and table_name not in source_tables
                ):
                    report[table_name] = {
                        "source": 0,
                        "inserted": 0,
                        "already_present": 0,
                    }
                    continue

                table = target_tables[table_name]
                inserted = 0
                already_present = 0
                source_rows = list(_source_rows(
                    source,
                    table_name,
                    table,
                ))
                source_count = len(source_rows)
                if table_name == "user_profiles" and source_count > 1:
                    raise MigrationError(
                        "The single-account schema supports at most one "
                        "source profile."
                    )

                for source_row in source_rows:
                    row = dict(source_row)
                    row["user_id"] = owner_user_id
                    if apply:
                        added = _insert_or_verify(
                            connection,
                            table,
                            row,
                            target_engine.dialect.name,
                        )
                    else:
                        _validate_job_id_conflict(
                            connection,
                            table,
                            row,
                        )
                        existing = connection.execute(
                            select(table).where(table.c.id == row["id"])
                        ).mappings().first()
                        if existing is not None and not _row_matches(
                            existing,
                            row,
                        ):
                            raise MigrationError(
                                f"Target {table_name} row ID {row['id']} "
                                "conflicts with source data."
                            )
                        added = existing is None
                    if added:
                        inserted += 1
                    else:
                        already_present += 1

                report[table_name] = {
                    "source": source_count,
                    "inserted": inserted,
                    "already_present": already_present,
                }

            if apply and target_engine.dialect.name == "postgresql":
                _reset_postgresql_sequences(
                    connection,
                    TABLES[:-1]
                    + (
                        ("job_alert_deliveries",)
                        if "job_alert_deliveries" in source_tables
                        else ()
                    ),
                )
        return report
    finally:
        source.close()


def _target_url_from_environment(name, allow_remote):
    if not name.startswith("JOBPILOT_MIGRATION_"):
        raise MigrationError(
            "Use a dedicated JOBPILOT_MIGRATION_* variable, not DATABASE_URL."
        )
    raw_url = os.environ.get(name)
    if not raw_url:
        raise MigrationError(f"Set the {name} environment variable.")
    try:
        url = make_url(raw_url)
    except ArgumentError as error:
        raise MigrationError("The target database URL is invalid.") from error
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    elif url.drivername == "postgres":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise MigrationError("The target URL must use PostgreSQL with psycopg.")
    if url.host not in {"localhost", "127.0.0.1", "::1"} and not allow_remote:
        raise MigrationError(
            "Remote PostgreSQL targets require --allow-remote-target."
        )
    return url


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Read a SQLite database without modifying it and migrate private "
            "records to a pre-migrated PostgreSQL database."
        )
    )
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--target-url-env",
        default="JOBPILOT_MIGRATION_DATABASE_URL",
        help="Environment variable containing the PostgreSQL URL.",
    )
    parser.add_argument("--target-database", required=True)
    parser.add_argument(
        "--allow-remote-target",
        action="store_true",
        help="Allow a non-loopback target; requires explicit target confirmation.",
    )
    parser.add_argument(
        "--confirm-target-database",
        help="Must exactly match the target database name when using --apply.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Commit the migration; otherwise perform a read-only dry run.",
    )
    arguments = parser.parse_args()

    try:
        url = _target_url_from_environment(
            arguments.target_url_env,
            arguments.allow_remote_target,
        )
        if url.database != arguments.target_database:
            raise MigrationError(
                "The target database name does not match the URL."
            )
        if arguments.apply and (
            arguments.confirm_target_database != url.database
        ):
            raise MigrationError(
                "For --apply, pass --confirm-target-database with the exact "
                "target database name."
            )
        engine = create_engine(url, pool_pre_ping=True)
        try:
            report = migrate_records(
                arguments.source,
                engine,
                apply=arguments.apply,
            )
        finally:
            engine.dispose()
    except ModuleNotFoundError as error:
        if error.name != "psycopg":
            raise
        parser.exit(
            2,
            "Migration stopped without changes: the declared psycopg "
            "driver is not installed in this environment.\n",
        )
    except SQLAlchemyError as error:
        parser.exit(
            2,
            "Migration stopped without committing target rows "
            f"(database error: {type(error).__name__}).\n",
        )
    except (MigrationError, OSError, sqlite3.Error) as error:
        parser.exit(2, f"Migration stopped without committing changes: {error}\n")

    for table_name, counts in report.items():
        print(
            f"{table_name}: source={counts['source']}, "
            f"inserted={counts['inserted']}, "
            f"already_present={counts['already_present']}"
        )
    print(
        "Migration committed."
        if arguments.apply
        else "Dry run only. No target rows were changed."
    )


if __name__ == "__main__":
    main()
