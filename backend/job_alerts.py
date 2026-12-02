import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from flask import current_app
from sqlalchemy import and_, or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from email_service import (
    EmailServiceError,
    send_job_digest,
    validate_email_configuration,
)
from models import JobAlertDelivery, User, UserProfile, db
from routes import jobs as jobs_route


class JobAlertError(RuntimeError):
    pass


CLAIM_LEASE_SECONDS = 120
RETRY_BASE_SECONDS = 60
RETRY_MAX_SECONDS = 3600


def _enabled(name):
    return os.getenv(name, "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _utc_naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def _rank_alert_jobs(jobs, profile_skills):
    """Score alert jobs against the owner's profile, best match first.
    sorted() is stable, so ties keep their discovery order."""
    for job in jobs:
        job["match_score"] = jobs_route._score_job(job, profile_skills or [])
    return sorted(jobs, key=lambda job: job.get("match_score", 0), reverse=True)

def _discover_jobs(now):
    with jobs_route.capture_provider_outcomes() as outcomes:
        adzuna_jobs = jobs_route.fetch_adzuna_jobs(
            keyword="",
            location="Bengaluru",
        )
        remote_india_jobs = [
            job
            for job in jobs_route.fetch_adzuna_jobs(
                keyword="",
                location="India",
            )
            if jobs_route.is_remote_india_job(job)
        ]
        greenhouse_jobs = jobs_route.fetch_greenhouse_jobs(
            keyword="",
            location="Bengaluru",
        )

    provider_status = jobs_route._provider_status_response(
        outcomes=outcomes,
    )
    configured_providers = {
        provider: status
        for provider, status in provider_status.items()
        if status["status"] != "unavailable"
    }
    if not configured_providers:
        raise JobAlertError(
            "No job providers are configured; no alert run was completed."
        )

    for provider, status in configured_providers.items():
        if not outcomes.get(provider):
            provider_status[provider] = {
                "status": "failed",
                "reason": "no_outcome",
            }

    failed_providers = {
        provider: status
        for provider, status in provider_status.items()
        if status["status"] == "failed"
    }
    if len(failed_providers) == len(configured_providers):
        failures = ", ".join(
            f"{provider}:{status['reason']}"
            for provider, status in sorted(failed_providers.items())
        )
        raise JobAlertError(
            "All configured job providers failed "
            f"({failures}); no alert run was completed."
        )

    unique_jobs = {}
    skipped_invalid_url = 0
    candidate_jobs = jobs_route.filter_entry_level_jobs(
        adzuna_jobs + remote_india_jobs + greenhouse_jobs,
        days=1,
        now=now,
    )
    candidate_jobs = jobs_route.remove_unreachable_jobs(candidate_jobs)
    for job in candidate_jobs:

        apply_url = jobs_route._safe_http_url(job.get("apply_url"))
        if not apply_url:
            skipped_invalid_url += 1
            continue

        if not isinstance(job.get("id"), str) or not job["id"].strip():
            continue

        key = jobs_route._job_dedup_key(job)
        existing = unique_jobs.get(key)
        if existing is None or (
            job.get("source") == "Greenhouse"
            and existing.get("source") != "Greenhouse"
        ):
            normalized = dict(job)
            normalized["apply_url"] = apply_url
            unique_jobs[key] = normalized

    return (
        list(unique_jobs.values()),
        skipped_invalid_url,
        provider_status,
    )


def _persist_new_deliveries(user_id, recipient, jobs):
    inserted = 0
    batch_id = str(uuid4())
    for job in jobs:
        delivery = JobAlertDelivery(
            user_id=user_id,
            recipient=recipient,
            job_id=job["id"].strip(),
            title=job["title"],
            company=job["company"],
            location=job.get("location"),
            posted_at=job["created"],
            apply_url=job["apply_url"],
            status="queued",
            batch_id=batch_id,
        )
        try:
            with db.session.begin_nested():
                db.session.add(delivery)
                db.session.flush()
        except IntegrityError:
            existing = JobAlertDelivery.query.filter_by(
                user_id=user_id,
                recipient=recipient,
                job_id=job["id"].strip(),
            ).first()
            if existing is None:
                raise
        else:
            inserted += 1

    db.session.commit()
    return inserted


def _claimable_filter(now):
    return or_(
        JobAlertDelivery.status == "queued",
        and_(
            JobAlertDelivery.status == "failed",
            JobAlertDelivery.next_attempt_at <= now,
        ),
        and_(
            JobAlertDelivery.status == "claimed",
            or_(
                JobAlertDelivery.lease_expires_at.is_(None),
                JobAlertDelivery.lease_expires_at <= now,
            ),
        ),
    )


def _deferred_filter(now):
    return or_(
        and_(
            JobAlertDelivery.status == "claimed",
            JobAlertDelivery.lease_expires_at > now,
        ),
        and_(
            JobAlertDelivery.status == "failed",
            JobAlertDelivery.next_attempt_at > now,
        ),
    )


def _claim_pending_batch(user_id, recipient, now=None):
    now = now or _utc_naive_now()
    scoped = JobAlertDelivery.query.filter_by(
        user_id=user_id,
        recipient=recipient,
    )

    try:
        candidate = (
            scoped
            .filter(_claimable_filter(now))
            .order_by(JobAlertDelivery.created_at, JobAlertDelivery.id)
            .with_for_update(skip_locked=True)
            .first()
        )
        if candidate is None:
            has_deferred = (
                scoped
                .filter(_deferred_filter(now))
                .first()
                is not None
            )
            db.session.commit()
            return None if has_deferred else []

        batch_id = candidate.batch_id or str(uuid4())
        if db.engine.dialect.name == "postgresql":
            acquired = db.session.execute(
                text(
                    "SELECT pg_try_advisory_xact_lock("
                    "hashtextextended(:batch_id, 0))"
                ),
                {"batch_id": batch_id},
            ).scalar_one()
            if not acquired:
                db.session.rollback()
                return None

        if candidate.batch_id is None:
            rows = [candidate]
            candidate.batch_id = batch_id
        else:
            rows = (
                scoped
                .filter_by(batch_id=batch_id)
                .order_by(JobAlertDelivery.created_at, JobAlertDelivery.id)
                .with_for_update()
                .all()
            )

        if not rows or any(
            not _claimable_filter_for_row(row, now)
            for row in rows
        ):
            db.session.rollback()
            return None

        claim_token = str(uuid4())
        lease_expires_at = now + timedelta(
            seconds=CLAIM_LEASE_SECONDS
        )
        for delivery in rows:
            if delivery.status == "claimed":
                delivery.last_error = "lease_expired"
            delivery.status = "claimed"
            delivery.batch_id = batch_id
            delivery.claim_token = claim_token
            delivery.lease_expires_at = lease_expires_at
            delivery.attempt_count += 1

        db.session.commit()
        return rows
    except SQLAlchemyError:
        db.session.rollback()
        raise


def _claimable_filter_for_row(delivery, now):
    if delivery.status == "queued":
        return True
    if delivery.status == "failed":
        return (
            delivery.next_attempt_at is not None
            and delivery.next_attempt_at <= now
        )
    if delivery.status == "claimed":
        return (
            delivery.lease_expires_at is None
            or delivery.lease_expires_at <= now
        )
    return False


def _mark_batch_accepted(batch_id, claim_token, provider_message_id):
    now = _utc_naive_now()
    updated = (
        JobAlertDelivery.query
        .filter_by(
            batch_id=batch_id,
            status="claimed",
            claim_token=claim_token,
        )
        .update(
            {
                "status": "accepted",
                "provider_message_id": provider_message_id,
                "accepted_at": now,
                "claim_token": None,
                "lease_expires_at": None,
                "next_attempt_at": None,
                "last_error": None,
            },
            synchronize_session=False,
        )
    )
    db.session.commit()
    if not updated:
        raise JobAlertError(
            "The alert claim expired before acceptance could be recorded."
        )
    return updated


def _mark_batch_failed(batch_id, claim_token, error):
    rows = (
        JobAlertDelivery.query
        .filter_by(
            batch_id=batch_id,
            status="claimed",
            claim_token=claim_token,
        )
        .all()
    )
    if not rows:
        db.session.commit()
        return 0

    retry_delay = min(
        RETRY_BASE_SECONDS * (2 ** min(
            max(max(row.attempt_count for row in rows) - 1, 0),
            10,
        )),
        RETRY_MAX_SECONDS,
    )
    next_attempt_at = (
        _utc_naive_now() + timedelta(seconds=retry_delay)
        if error.retryable
        else None
    )
    for delivery in rows:
        delivery.status = "failed"
        delivery.last_error = error.code[:64]
        delivery.next_attempt_at = next_attempt_at
        delivery.claim_token = None
        delivery.lease_expires_at = None

    db.session.commit()
    return len(rows)


def _failed_delivery_count(user_id, recipient):
    return JobAlertDelivery.query.filter_by(
        user_id=user_id,
        recipient=recipient,
        status="failed",
    ).count()


def _run_summary(
    user_id,
    recipient,
    *,
    discovered=0,
    queued=0,
    claimed=0,
    accepted=0,
    skipped_invalid_url=0,
    provider_status=None,
    in_progress=False,
):
    return {
        "discovered": discovered,
        "queued": queued,
        "claimed": claimed,
        "accepted": accepted,
        "failed": _failed_delivery_count(user_id, recipient),
        "delivered": 0,
        "skipped_invalid_url": skipped_invalid_url,
        "provider_status": provider_status or {},
        "in_progress": in_progress,
    }


def run_job_alerts():
    if not _enabled("JOB_ALERTS_ENABLED"):
        raise JobAlertError(
            "Job alerts are disabled; set JOB_ALERTS_ENABLED=true."
        )
    if not jobs_route.PROVIDER_DISCOVERY_ENABLED:
        raise JobAlertError(
            "Provider discovery is disabled; set "
            "JOB_PROVIDER_DISCOVERY_ENABLED=true."
        )

    recipient = os.getenv("JOB_ALERT_RECIPIENT", "").strip()
    if not recipient:
        raise JobAlertError(
            "Set JOB_ALERT_RECIPIENT to the configured alert address."
        )
    try:
        validate_email_configuration()
    except EmailServiceError as error:
        raise JobAlertError(str(error)) from error

    user = User.query.filter_by(is_active=True).order_by(User.id).first()
    if user is None:
        raise JobAlertError(
            "Provision the private account before running job alerts."
        )

    db.session.commit()
    pending = _claim_pending_batch(user.id, recipient)
    discovered_count = 0
    queued_count = 0
    skipped_invalid_url = 0
    provider_status = {}
    if pending == []:
        now = datetime.now(timezone.utc)
        jobs, skipped_invalid_url, provider_status = _discover_jobs(now)
        profile = UserProfile.query.filter_by(user_id=user.id).first()
        jobs = _rank_alert_jobs(jobs, profile.skills if profile else [])
        discovered_count = len(jobs)
        queued_count = _persist_new_deliveries(
            user.id,
            recipient,
            jobs,
        )
        pending = _claim_pending_batch(user.id, recipient)

    if pending is None:
        return _run_summary(
            user.id,
            recipient,
            discovered=discovered_count,
            queued=queued_count,
            skipped_invalid_url=skipped_invalid_url,
            provider_status=provider_status,
            in_progress=True,
        )

    if not pending:
        return _run_summary(
            user.id,
            recipient,
            discovered=discovered_count,
            queued=queued_count,
            skipped_invalid_url=skipped_invalid_url,
            provider_status=provider_status,
        )

    batch_id = pending[0].batch_id
    claim_token = pending[0].claim_token
    try:
        provider_message_id = send_job_digest(
            recipient,
            pending,
            batch_id,
        )
    except EmailServiceError as error:
        failed = _mark_batch_failed(batch_id, claim_token, error)
        retry = (
            "A retry is scheduled."
            if error.retryable
            else "Automatic retry is disabled for this failure."
        )
        raise JobAlertError(
            f"Email provider failure ({error.code}); "
            f"{failed} delivery record(s) marked failed. {retry}"
        ) from error

    accepted = _mark_batch_accepted(
        batch_id,
        claim_token,
        provider_message_id,
    )
    return _run_summary(
        user.id,
        recipient,
        discovered=discovered_count,
        queued=queued_count,
        claimed=len(pending),
        accepted=accepted,
        skipped_invalid_url=skipped_invalid_url,
        provider_status=provider_status,
    )
