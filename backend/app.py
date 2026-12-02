import os

import click
from flask import Flask, jsonify
from flask_cors import CORS
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

from models import db
from routes.auth import auth_bp, provision_account_command
from routes.demo import demo_bp
from routes.jobs import jobs_bp
from routes.profile import profile_bp
from routes.saved_jobs import saved_jobs_bp
from routes.applications import applications_bp

from extensions import limiter


REQUIRED_APPLICATION_TABLES = frozenset({
    "user_profiles",
    "saved_jobs",
    "applications",
    "job_alert_deliveries",
    "users",
    "server_sessions",
    "auth_rate_limits",
})


def _resolve_database_configuration(config):
    runtime_environment = (
        config.get("JOBPILOT_ENV")
        or os.getenv("JOBPILOT_ENV")
    )
    if not runtime_environment and config.get("TESTING"):
        runtime_environment = "development"
    if not isinstance(runtime_environment, str):
        raise RuntimeError(
            "Set JOBPILOT_ENV to 'development' or 'production'."
        )

    runtime_environment = runtime_environment.strip().lower()
    if runtime_environment not in {"development", "production"}:
        raise RuntimeError(
            "JOBPILOT_ENV must be 'development' or 'production'."
        )

    if runtime_environment == "production":
        if "DATABASE_URL" in config:
            raw_database_url = config["DATABASE_URL"]
        else:
            raw_database_url = os.getenv("DATABASE_URL")
    elif "SQLALCHEMY_DATABASE_URI" in config:
        raw_database_url = config["SQLALCHEMY_DATABASE_URI"]
    elif "DATABASE_URL" in config:
        raw_database_url = config["DATABASE_URL"]
    else:
        raw_database_url = os.getenv("DATABASE_URL")

    if raw_database_url is None or not str(raw_database_url).strip():
        if runtime_environment == "production":
            raise RuntimeError(
                "DATABASE_URL is required in production."
            )
        raw_database_url = "sqlite:///jobpilot.db"

    if isinstance(raw_database_url, str):
        raw_database_url = raw_database_url.strip()
        if raw_database_url.startswith("postgres://"):
            raw_database_url = raw_database_url.replace(
                "postgres://", "postgresql+psycopg://", 1
            )
        elif raw_database_url.startswith("postgresql://"):
            raw_database_url = raw_database_url.replace(
                "postgresql://", "postgresql+psycopg://", 1
            )

    try:
        database_url = make_url(raw_database_url)
    except (ArgumentError, TypeError):
        raise RuntimeError("DATABASE_URL is invalid.") from None

    if runtime_environment == "production":
        if (
            database_url.drivername != "postgresql+psycopg"
            or not database_url.database
        ):
            raise RuntimeError(
                "Production requires a PostgreSQL DATABASE_URL."
            )
    elif database_url.get_backend_name() not in {"sqlite", "postgresql"}:
        raise RuntimeError(
            "Development DATABASE_URL must use SQLite or PostgreSQL."
        )

    return (
        runtime_environment,
        database_url.render_as_string(hide_password=False),
    )


def _verify_postgresql_connection(app):
    with app.app_context():
        with db.engine.connect() as connection:
            connection.execute(text("SELECT 1"))


def _database_is_ready():
    with db.engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        existing_tables = set(inspect(connection).get_table_names())
    return REQUIRED_APPLICATION_TABLES.issubset(existing_tables)


def create_app(config=None):
    app = Flask(__name__)
    config_values = dict(config or {})
    runtime_environment, database_url = _resolve_database_configuration(
        config_values
    )

    app.config["RATELIMIT_STORAGE_URI"] = os.getenv(
        "RATELIMIT_STORAGE_URI", "memory://"
    )
    app.config["DEMO_MODE"] = (
        os.getenv("DEMO_MODE", "false").lower() == "true"
    )

    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config.setdefault("AUTH_SESSION_TTL_SECONDS", 8 * 60 * 60)
    app.config["SESSION_COOKIE_NAME"] = "jobpilot_session"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SECURE"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config.setdefault("SESSION_COOKIE_PATH", "/")

    frontend_origins = os.getenv(
        "FRONTEND_URL",
        "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")

    if config is not None:
        config_values.pop("DATABASE_URL", None)
        config_values.pop("SQLALCHEMY_DATABASE_URI", None)
        app.config.update(config_values)
    app.config["JOBPILOT_ENV"] = runtime_environment
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url

    CORS(
        app,
        resources={
            r"/api/*": {
                "origins": [
                    origin.strip()
                    for origin in frontend_origins
                    if origin.strip()
                ]
            }
        }
    )

    try:
        db.init_app(app)
        if runtime_environment == "production":
            _verify_postgresql_connection(app)
    except (ArgumentError, ModuleNotFoundError, SQLAlchemyError):
        if runtime_environment == "production":
            raise RuntimeError(
                "Production PostgreSQL is invalid or unavailable; "
                "verify DATABASE_URL and database connectivity."
            ) from None
        raise

    limiter.init_app(app)
    from server_sessions import init_server_sessions

    init_server_sessions(app)

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(demo_bp, url_prefix="/api/demo")
    app.register_blueprint(jobs_bp, url_prefix="/api/jobs")
    app.register_blueprint(profile_bp, url_prefix="/api/profile")
    app.register_blueprint(
        saved_jobs_bp,
        url_prefix="/api/saved-jobs"
    )
    app.register_blueprint(
        applications_bp,
        url_prefix="/api/applications"
    )

    @app.route("/")
    def home():
        return jsonify({
            "message": "Welcome to JobPilot AI API!",
            "status": "running"
        })

    @app.route("/api/health")
    def health():
        return jsonify({"status": "healthy"})

    @app.route("/api/ready")
    def readiness():
        try:
            ready = _database_is_ready()
        except SQLAlchemyError:
            app.logger.warning("Database readiness check failed.")
            return jsonify({"status": "not_ready"}), 503

        if not ready:
            app.logger.warning("Database readiness check failed.")
            return jsonify({"status": "not_ready"}), 503
        return jsonify({"status": "ready"}), 200

    @app.cli.command("init-db")
    def init_db_command():
        init_database(app)
        print("Database tables initialized.")

    app.cli.add_command(provision_account_command)

    @app.cli.command("send-job-alerts")
    def send_job_alerts_command():
        from job_alerts import JobAlertError, run_job_alerts

        try:
            result = run_job_alerts()
        except JobAlertError as error:
            raise click.ClickException(str(error)) from error

        provider_summary = ", ".join(
            f"{provider}={details['status']}({details.get('reason', 'n/a')})"
            for provider, details in sorted(
                result["provider_status"].items()
            )
        ) or "not_run"
        print(
            "Job alerts completed: "
            f"discovered={result['discovered']} "
            f"queued={result['queued']} "
            f"claimed={result['claimed']} "
            f"accepted={result['accepted']} "
            f"failed_records={result['failed']} "
            f"delivered={result['delivered']} "
            f"in_progress={result['in_progress']} "
            f"skipped_invalid_url={result['skipped_invalid_url']} "
            f"providers={provider_summary}"
        )

    return app


def init_database(app):
    with app.app_context():
        db.create_all()


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, port=5000)