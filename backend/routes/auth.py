import hashlib
import time

import click
from flask import Blueprint, current_app, jsonify, request, session
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from werkzeug.security import check_password_hash, generate_password_hash

from models import AuthRateLimit, User, db
from security import current_authenticated_user, protect_auth_request
from server_sessions import get_csrf_token


auth_bp = Blueprint("auth", __name__)
auth_bp.before_request(protect_auth_request)
LOGIN_ATTEMPTS_PER_MINUTE = 5
DUMMY_PASSWORD_HASH = generate_password_hash(
    "password-verification-timing-only",
    method="scrypt",
)


def _login_rate_limited():
    now = int(time.time())
    window_start = now - now % 60
    address = request.remote_addr or "unknown"
    keys = (
        hashlib.sha256(f"ip:{address}".encode("utf-8")).hexdigest(),
        hashlib.sha256(b"single-private-account").hexdigest(),
    )
    table = AuthRateLimit.__table__
    engine = db.engine
    with engine.begin() as connection:
        connection.execute(
            table.delete().where(
                table.c.window_start < window_start - 60
            )
        )
        for key_hash in keys:
            values = {
                "key_hash": key_hash,
                "window_start": window_start,
                "hits": 1,
            }
            if engine.dialect.name == "postgresql":
                statement = postgresql_insert(table).values(**values)
            elif engine.dialect.name == "sqlite":
                statement = sqlite_insert(table).values(**values)
            else:
                raise RuntimeError(
                    "Login rate limiting requires SQLite or PostgreSQL."
                )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[
                        table.c.key_hash,
                        table.c.window_start,
                    ],
                    set_={"hits": table.c.hits + 1},
                )
            )
        hits = connection.execute(
            select(table.c.hits).where(
                table.c.key_hash.in_(keys),
                table.c.window_start == window_start,
            )
        ).scalars().all()
    return any(count > LOGIN_ATTEMPTS_PER_MINUTE for count in hits)


@auth_bp.route("/me", methods=["GET"])
def get_current_session():
    user = current_authenticated_user()
    response = {
        "authenticated": user is not None,
        "csrf_token": get_csrf_token(session),
    }
    if user is not None:
        response["account"] = {
            "id": user.id,
            "email": user.email,
        }
    return jsonify(response), 200


@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Email and password are required."}), 400

    email = data.get("email")
    password = data.get("password")
    if (
        not isinstance(email, str)
        or not isinstance(password, str)
        or not email.strip()
        or not password
        or len(email) > 320
        or len(password) > 1024
    ):
        return jsonify({"error": "Email and password are required."}), 400

    normalized_email = email.strip().casefold()
    if _login_rate_limited():
        return jsonify({"error": "Too many sign-in attempts."}), 429

    user = User.query.filter_by(email=normalized_email).first()
    password_hash = (
        user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    )
    password_matches = check_password_hash(password_hash, password)
    if (
        user is None
        or not user.is_active
        or not password_matches
    ):
        return jsonify({"error": "Invalid email or password."}), 401

    current_app.session_interface.regenerate(session)
    session["user_id"] = user.id
    session["csrf_token"] = get_csrf_token(session)
    return jsonify({
        "authenticated": True,
        "account": {"id": user.id, "email": user.email},
        "csrf_token": session["csrf_token"],
    }), 200


@auth_bp.route("/logout", methods=["POST"])
def logout():
    current_app.session_interface.regenerate(session)
    csrf_token = get_csrf_token(session)
    return jsonify({
        "authenticated": False,
        "csrf_token": csrf_token,
    }), 200


@click.command("provision-account")
def provision_account_command():
    """Create the single private account; public registration is disabled."""
    if User.query.count():
        raise click.ClickException(
            "A private account already exists; provisioning is disabled."
        )

    email = click.prompt("Account email").strip().casefold()
    if "@" not in email or len(email) > 320:
        raise click.ClickException("Enter a valid account email.")

    password = click.prompt(
        "Account password",
        hide_input=True,
        confirmation_prompt=True,
    )
    if len(password) < 12 or len(password) > 1024:
        raise click.ClickException(
            "The account password must be between 12 and 1024 characters."
        )

    user = User(
        email=email,
        password_hash=generate_password_hash(password, method="scrypt"),
    )
    db.session.add(user)
    db.session.commit()
    click.echo("Private account provisioned.")
