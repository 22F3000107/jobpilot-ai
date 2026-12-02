import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from flask.sessions import SessionInterface, SessionMixin
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from werkzeug.datastructures import CallbackDict

from models import ServerSession, db


SID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{40,50}$")
DATABASE_INDEPENDENT_PATHS = {"/api/health", "/api/ready"}


def _utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ServerSideSession(CallbackDict, SessionMixin):
    def __init__(
        self,
        initial=None,
        sid=None,
        new=False,
        expires_at=None,
        skip_saving=False,
    ):
        self.sid = sid or secrets.token_urlsafe(32)
        self.new = new
        self.modified = False
        self.expires_at = expires_at
        self.skip_saving = skip_saving
        super().__init__(initial or {}, self._on_update)

    def _on_update(self, _updated=None):
        self.modified = True


class DatabaseSessionInterface(SessionInterface):
    session_class = ServerSideSession

    @staticmethod
    def _sid_hash(sid):
        return hashlib.sha256(sid.encode("ascii")).hexdigest()

    @staticmethod
    def _new_session():
        return ServerSideSession(new=True)

    @staticmethod
    def _engine():
        return db.engine

    def open_session(self, app, req):
        if req.path in DATABASE_INDEPENDENT_PATHS:
            return self.session_class(new=True, skip_saving=True)

        sid = req.cookies.get(self.get_cookie_name(app))
        if not sid or not SID_PATTERN.fullmatch(sid):
            return self._new_session()

        sid_hash = self._sid_hash(sid)
        now = _utcnow_naive()
        table = ServerSession.__table__
        with self._engine().begin() as connection:
            row = connection.execute(
                select(
                    table.c.data,
                    table.c.expires_at,
                    table.c.user_id,
                ).where(
                    table.c.sid_hash == sid_hash
                )
            ).first()
            if row is None:
                return self._new_session()
            if row.expires_at <= now:
                connection.execute(
                    delete(table).where(table.c.sid_hash == sid_hash)
                )
                return self._new_session()

        try:
            data = json.loads(row.data)
        except (TypeError, ValueError):
            self._delete_sid(sid)
            return self._new_session()
        if not isinstance(data, dict):
            self._delete_sid(sid)
            return self._new_session()
        if data.get("user_id") != row.user_id:
            self._delete_sid(sid)
            return self._new_session()

        return self.session_class(
            data,
            sid=sid,
            expires_at=row.expires_at,
        )

    def save_session(self, app, session, response):
        if session.skip_saving:
            return

        cookie_name = self.get_cookie_name(app)
        if not session:
            if session.sid and not session.new:
                self._delete_sid(session.sid)
            response.delete_cookie(
                cookie_name,
                path=self.get_cookie_path(app),
                domain=self.get_cookie_domain(app),
                secure=self.get_cookie_secure(app),
                httponly=self.get_cookie_httponly(app),
                samesite=self.get_cookie_samesite(app),
            )
            return

        if session.new or session.modified:
            now = _utcnow_naive()
            expires_at = session.expires_at or (
                now + timedelta(
                    seconds=app.config["AUTH_SESSION_TTL_SECONDS"]
                )
            )
            table = ServerSession.__table__
            values = {
                "sid_hash": self._sid_hash(session.sid),
                "user_id": session.get("user_id"),
                "data": json.dumps(dict(session), separators=(",", ":")),
                "created_at": now,
                "expires_at": expires_at,
            }
            engine = self._engine()
            with engine.begin() as connection:
                connection.execute(
                    delete(table).where(table.c.expires_at <= now)
                )
                if engine.dialect.name == "postgresql":
                    statement = postgresql_insert(table).values(**values)
                elif engine.dialect.name == "sqlite":
                    statement = sqlite_insert(table).values(**values)
                else:
                    raise RuntimeError(
                        "Server sessions require SQLite or PostgreSQL."
                    )
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=[table.c.sid_hash],
                        set_={
                            "data": values["data"],
                            "expires_at": expires_at,
                        },
                    )
                )
            session.expires_at = expires_at
            session.new = False
            session.modified = False

        max_age = max(
            0,
            int((session.expires_at - _utcnow_naive()).total_seconds()),
        )
        response.set_cookie(
            cookie_name,
            session.sid,
            max_age=max_age,
            expires=session.expires_at,
            path=self.get_cookie_path(app),
            domain=self.get_cookie_domain(app),
            secure=self.get_cookie_secure(app),
            httponly=self.get_cookie_httponly(app),
            samesite=self.get_cookie_samesite(app),
        )

    def regenerate(self, session):
        self._delete_sid(session.sid)
        session.clear()
        session.sid = secrets.token_urlsafe(32)
        session.new = True
        session.expires_at = None
        session.modified = True

    def _delete_sid(self, sid):
        if not sid or not SID_PATTERN.fullmatch(sid):
            return
        table = ServerSession.__table__
        with self._engine().begin() as connection:
            connection.execute(
                delete(table).where(
                    table.c.sid_hash == self._sid_hash(sid)
                )
            )


def init_server_sessions(app):
    app.session_interface = DatabaseSessionInterface()


def get_csrf_token(session):
    token = session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token
