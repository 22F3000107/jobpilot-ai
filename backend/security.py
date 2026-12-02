import hmac

from flask import g, jsonify, request, session

from models import User, db


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def current_authenticated_user():
    user_id = session.get("user_id")
    if not isinstance(user_id, int):
        return None

    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        session.clear()
        return None

    g.current_user = user
    return user


def validate_csrf_request():
    expected = session.get("csrf_token")
    supplied = request.headers.get("X-CSRF-Token", "")
    if (
        not isinstance(expected, str)
        or not expected
        or not supplied
        or not hmac.compare_digest(expected, supplied)
    ):
        return jsonify({"error": "CSRF token is missing or invalid."}), 403
    return None


def protect_private_request():
    if current_authenticated_user() is None:
        return jsonify({"error": "Authentication required."}), 401
    if request.method in UNSAFE_METHODS:
        return validate_csrf_request()
    return None


def protect_auth_request():
    if request.method in UNSAFE_METHODS:
        return validate_csrf_request()
    return None
