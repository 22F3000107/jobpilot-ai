from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, Index, UniqueConstraint

db = SQLAlchemy()


class UserProfile(db.Model):
    __tablename__ = "user_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_user_profiles_user_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True)

    education = db.Column(db.String(250))
    skills = db.Column(db.JSON, default=list)

    preferred_roles = db.Column(db.JSON, default=list)
    preferred_locations = db.Column(db.JSON, default=list)

    experience_level = db.Column(db.String(100))

    created_at = db.Column(
        db.DateTime,
        server_default=db.func.now()
    )

    updated_at = db.Column(
        db.DateTime,
        server_default=db.func.now(),
        onupdate=db.func.now()
    )


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_users_single_account"),
    )

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(320), nullable=False, unique=True)
    password_hash = db.Column(db.String(512), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.now(),
    )


class ServerSession(db.Model):
    __tablename__ = "server_sessions"
    __table_args__ = (
        Index("ix_server_sessions_user_id", "user_id"),
        Index("ix_server_sessions_expires_at", "expires_at"),
    )

    sid_hash = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
    )
    data = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.now(),
    )
    expires_at = db.Column(db.DateTime, nullable=False)


class AuthRateLimit(db.Model):
    __tablename__ = "auth_rate_limits"

    key_hash = db.Column(db.String(64), primary_key=True)
    window_start = db.Column(db.Integer, primary_key=True)
    hits = db.Column(db.Integer, nullable=False, default=0)


class SavedJob(db.Model):
    __tablename__ = "saved_jobs"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "job_id",
            name="uq_saved_jobs_user_job",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    job_id = db.Column(db.Text, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    company = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200))
    job_type = db.Column(db.String(100))
    skills = db.Column(db.JSON)
    match_score = db.Column(db.Integer, default=0)

    saved_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    def to_dict(self):
        return {
            "id": self.id,
            "job_id": self.job_id,
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "job_type": self.job_type,
            "skills": self.skills or [],
            "match_score": self.match_score,
            "saved_at": (
                self.saved_at.isoformat()
                if self.saved_at else None
            ),
        }

class Application(db.Model):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "job_id",
            name="uq_applications_user_job",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Job information
    job_id = db.Column(db.Text, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    company = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200))
    job_type = db.Column(db.String(100))

    # Application tracking
    status = db.Column(
        db.String(50),
        nullable=False,
        default="Applied"
    )

    applied_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    notes = db.Column(db.Text)
    # Follow-up reminder date
    follow_up_date = db.Column(db.Date)

    # Optional job application link
    apply_url = db.Column(db.String(500))

    def to_dict(self):
        return {
            "id": self.id,
            "job_id": self.job_id,
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "job_type": self.job_type,
            "status": self.status,
            "applied_at": (
                self.applied_at.isoformat()
                if self.applied_at else None
            ),
            "notes": self.notes,
            "follow_up_date": (
               self.follow_up_date.isoformat()
               if self.follow_up_date else None
            ),
           "apply_url": self.apply_url,
        }


class JobAlertDelivery(db.Model):
    __tablename__ = "job_alert_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "recipient",
            "job_id",
            name="uq_job_alert_user_job",
        ),
        Index(
            "ix_job_alert_deliveries_user_status_batch",
            "user_id",
            "status",
            "batch_id",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    recipient = db.Column(db.String(320), nullable=False)
    job_id = db.Column(db.Text, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    company = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200))
    posted_at = db.Column(db.Text, nullable=False)
    apply_url = db.Column(db.Text, nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="queued",
        server_default="queued",
    )
    batch_id = db.Column(db.String(36))
    claim_token = db.Column(db.String(36))
    lease_expires_at = db.Column(db.DateTime)
    attempt_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    next_attempt_at = db.Column(db.DateTime)
    last_error = db.Column(db.String(64))
    provider_message_id = db.Column(db.String(255))
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.now(),
    )
    accepted_at = db.Column(db.DateTime)
    delivered_at = db.Column(db.DateTime)
    sent_at = db.Column(db.DateTime)

