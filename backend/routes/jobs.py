from contextlib import contextmanager
from contextvars import ContextVar
from flask import Blueprint, g, has_request_context, jsonify, request
from extensions import limiter
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
import logging
import os
import re
import time
from urllib.parse import unquote_plus, urlsplit
import math
import requests
import time
from concurrent.futures import ThreadPoolExecutor


from models import UserProfile
from security import current_authenticated_user

logger = logging.getLogger(__name__)
_PROVIDER_OUTCOME_CAPTURE = ContextVar(
    "job_provider_outcome_capture",
    default=None,
)

PROVIDER_SECRET_REDACTION = "[REDACTED]"
SENSITIVE_CREDENTIAL_FIELDS = {
    "appid",
    "applicationid",
    "appkey",
    "applicationkey",
    "adzunaappid",
    "adzunaapplicationid",
    "adzunaappkey",
    "adzunaapplicationkey",
    "apikey",
    "key",
    "clientid",
    "clientsecret",
    "accesstoken",
    "accesskey",
    "authorization",
    "password",
    "passwd",
    "passphrase",
    "token",
    "secret",
    "credential",
    "credentials",
}
JOB_IDENTIFIER_FIELDS = {"id", "jobid", "providerjobid"}

CREDENTIAL_ASSIGNMENT_PATTERN = re.compile(
    r"(?P<prefix>\b(?P<name>adzuna[_-]?app(?:lication)?[_-]?"
    r"(?:id|key)|app(?:lication)?[_-]?(?:id|key)|"
    r"api[_-]?key|key|client[_-]?(?:id|secret)|"
    r"access[_-]?(?:token|key)|authorization|password|passwd|"
    r"passphrase|token|secret|credentials?)\b\s*[:=]\s*)"
    r"(?:(?P<quote>['\"])(?P<quoted>[^'\"\r\n]*)(?P=quote)|"
    r"(?P<bare>[^\s,;&\"']+))",
    re.IGNORECASE,
)
CREDENTIAL_QUERY_PATTERN = re.compile(
    r"(?P<separator>[?&;])(?P<name>[^=&#;]+)="
    r"(?P<value>[^&#;]*)"
)


class ProviderResponseError(ValueError):
    pass


def _configured_adzuna_credentials():
    credentials = []
    for name, value in (
        ("app_id", ADZUNA_APP_ID),
        ("app_key", ADZUNA_APP_KEY),
    ):
        if not isinstance(value, str) or not value.strip():
            continue

        for candidate in (value, value.strip()):
            if candidate and (name, candidate) not in credentials:
                credentials.append((name, candidate))

    return credentials


def _normalize_credential_name(value):
    return re.sub(r"[^a-z0-9]", "", unquote_plus(value).lower())


def _contains_configured_credential(value, credentials):
    decoded_value = unquote_plus(value)
    return any(
        secret in value or secret in decoded_value
        for _, secret in credentials
    )


def _redact_provider_text(value, field_name=None):
    # Unlabelled prose is not substring-scanned because short credentials
    # can collide with ordinary content; only explicit contexts are safe.
    if not isinstance(value, str):
        return value

    normalized_field = _normalize_credential_name(
        str(field_name or "")
    )
    if normalized_field in JOB_IDENTIFIER_FIELDS:
        return value
    if (
        normalized_field == "company"
        and value in GREENHOUSE_BOARD_TOKENS
    ):
        return value

    credentials = _configured_adzuna_credentials()
    if not credentials:
        return value

    if any(
        value == secret or unquote_plus(value) == secret
        for _, secret in credentials
    ):
        return PROVIDER_SECRET_REDACTION

    if (
        normalized_field in SENSITIVE_CREDENTIAL_FIELDS
        and _contains_configured_credential(value, credentials)
    ):
        return PROVIDER_SECRET_REDACTION

    def redact_assignment(match):
        name = _normalize_credential_name(match.group("name"))
        if name not in SENSITIVE_CREDENTIAL_FIELDS:
            return match.group(0)

        quote = match.group("quote") or ""
        assigned_value = (
            match.group("quoted")
            if quote
            else match.group("bare")
        )
        if not _contains_configured_credential(
            assigned_value,
            credentials,
        ):
            return match.group(0)

        return (
            match.group("prefix")
            + quote
            + PROVIDER_SECRET_REDACTION
            + quote
        )

    value = CREDENTIAL_ASSIGNMENT_PATTERN.sub(
        redact_assignment,
        value,
    )

    def redact_query_value(match):
        parameter_name = _normalize_credential_name(match.group("name"))
        if parameter_name not in SENSITIVE_CREDENTIAL_FIELDS:
            return match.group(0)
        if not _contains_configured_credential(
            match.group("value"),
            credentials,
        ):
            return match.group(0)
        return (
            f"{match.group('separator')}{match.group('name')}="
            f"{PROVIDER_SECRET_REDACTION}"
        )

    return CREDENTIAL_QUERY_PATTERN.sub(redact_query_value, value)


def _redact_provider_secrets(value, field_name=None):
    if isinstance(value, str):
        return _redact_provider_text(value, field_name)

    if isinstance(value, dict):
        redacted = {}
        for key, child in value.items():
            redacted_key = (
                _redact_provider_text(key)
                if isinstance(key, str)
                else key
            )
            redacted[redacted_key] = _redact_provider_secrets(
                child,
                field_name=key,
            )
        return redacted

    if isinstance(value, list):
        return [
            _redact_provider_secrets(item)
            for item in value
        ]

    if isinstance(value, tuple):
        return tuple(
            _redact_provider_secrets(item)
            for item in value
        )

    return value


def _is_valid_provider_job_id(value):
    if isinstance(value, bool):
        return False

    if isinstance(value, int):
        return value > 0

    return isinstance(value, str) and bool(value.strip())


def _is_credential_colliding_provider_id(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return False

    credentials = _configured_adzuna_credentials()
    return bool(credentials) and _contains_configured_credential(
        str(value),
        credentials,
    )


def _has_credential_colliding_identifier(value):
    if not isinstance(value, dict):
        return False

    return any(
        isinstance(key, str)
        and _normalize_credential_name(key) in JOB_IDENTIFIER_FIELDS
        and _is_credential_colliding_provider_id(child)
        for key, child in value.items()
    )


def _filter_credential_colliding_listings(listings):
    safe_listings = []
    collision_count = 0
    for listing in listings:
        if _has_credential_colliding_identifier(listing):
            collision_count += 1
            continue
        safe_listings.append(listing)
    return safe_listings, collision_count


def _report_credential_collisions(provider, count, board=None):
    if not count:
        return

    logger.warning(
        "%s rejected provider IDs that collide with configured "
        "credentials (count=%s)",
        provider,
        count,
    )
    diagnostic_fields = {
        "reason": "credential_collision",
        "rejected_ids": count,
    }
    if board is not None:
        diagnostic_fields["board"] = board
    _log_pipeline_diagnostic(
        f"{provider.lower()}_identifier_rejection",
        **diagnostic_fields,
    )


def _safe_http_url(value):
    """Return an absolute HTTP(S) URL, otherwise an empty string."""
    if not isinstance(value, str) or not value.strip():
        return ""

    try:
        parsed = urlsplit(value.strip())
        hostname = parsed.hostname
        port = parsed.port
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not hostname
            or any(character.isspace() for character in hostname)
            or parsed.username is not None
            or parsed.password is not None
        ):
            return ""
        if port is not None and not 0 <= port <= 65535:
            return ""
        return value.strip()
    except ValueError:
        return ""



LINK_CHECK_TIMEOUT_SECONDS = 4
LINK_CHECK_MAX_PER_REQUEST = 25
LINK_CHECK_WORKERS = 8
LINK_CHECK_CACHE_SECONDS = 3600
GONE_STATUS_CODES = {404, 410}
LINK_CHECK_CACHE = {}
LINK_CHECK_ENABLED = os.getenv("LINK_CHECK_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def _link_is_live(url):
    """
    Return True unless the posting is clearly gone (404/410).
    Returns None when the check itself failed, so the caller can decide.
    """
    now = time.time()
    cached = LINK_CHECK_CACHE.get(url)
    if cached and now - cached[1] < LINK_CHECK_CACHE_SECONDS:
        return cached[0]

    try:
        response = requests.head(
            url,
            timeout=LINK_CHECK_TIMEOUT_SECONDS,
            allow_redirects=True,
        )
        if response.status_code in {403, 405, 501}:
            # Some servers reject HEAD; retry with a lightweight GET.
            response = requests.get(
                url,
                timeout=LINK_CHECK_TIMEOUT_SECONDS,
                allow_redirects=True,
                stream=True,
            )
            response.close()
    except requests.RequestException:
        return None

    live = response.status_code not in GONE_STATUS_CODES
    LINK_CHECK_CACHE[url] = (live, now)
    return live


def remove_unreachable_jobs(job_list):
    if not LINK_CHECK_ENABLED:
        return job_list
    """
    Keep only jobs whose apply link is live. Checks at most
    LINK_CHECK_MAX_PER_REQUEST links; the rest are dropped unverified.
    """
    candidates = job_list[:LINK_CHECK_MAX_PER_REQUEST]
    with ThreadPoolExecutor(max_workers=LINK_CHECK_WORKERS) as pool:
        results = list(
            pool.map(lambda job: _link_is_live(job.get("apply_url")), candidates)
        )

    kept = []
    for job, live in zip(candidates, results):
        # None means the check failed transiently: keep the job.
        if live is None or live:
            kept.append(job)
    return kept

def _safe_salary_range(salary_min, salary_max):
    """Return a valid non-negative salary range or (None, None)."""

    def valid_amount(value):
        if isinstance(value, bool) or not isinstance(
            value, (int, float)
        ):
            return False

        return math.isfinite(value) and value >= 0

    if salary_min is None and salary_max is None:
        return None, None

    if salary_min is not None and not valid_amount(salary_min):
        return None, None

    if salary_max is not None and not valid_amount(salary_max):
        return None, None

    if (
        salary_min is not None
        and salary_max is not None
        and salary_min > salary_max
    ):
        return None, None

    return salary_min, salary_max

def _is_valid_adzuna_listing(job):
    if not isinstance(job, dict):
        return False

    if not _is_valid_provider_job_id(job.get("id")):
        return False

    if not isinstance(job.get("title"), str) or not job["title"].strip():
        return False

    for field in ("company", "location"):
        value = job.get(field)
        if value is not None and not isinstance(value, dict):
            return False
        if (
            isinstance(value, dict)
            and value.get("display_name") is not None
            and not isinstance(value.get("display_name"), str)
        ):
            return False

    for field in ("description", "redirect_url"):
        value = job.get(field)
        if value is not None and not isinstance(value, str):
            return False

    return True


def _is_valid_greenhouse_listing(job):
    if not isinstance(job, dict):
        return False

    if not _is_valid_provider_job_id(job.get("id")):
        return False

    if not isinstance(job.get("title"), str) or not job["title"].strip():
        return False

    location = job.get("location")
    if location is not None and not isinstance(location, dict):
        return False
    if (
        isinstance(location, dict)
        and location.get("name") is not None
        and not isinstance(location.get("name"), str)
    ):
        return False

    for field in ("content", "absolute_url"):
        value = job.get(field)
        if value is not None and not isinstance(value, str):
            return False

    return True


def _is_valid_greenhouse_detail(details):
    if not isinstance(details, dict):
        return False

    location = details.get("location")
    if location is not None and not isinstance(location, dict):
        return False
    if (
        isinstance(location, dict)
        and location.get("name") is not None
        and not isinstance(location.get("name"), str)
    ):
        return False

    for field in (
        "title",
        "content",
        "absolute_url",
        "first_published",
    ):
        value = details.get(field)
        if value is not None and not isinstance(value, str):
            return False

    return True


def _has_adzuna_credentials():
    return bool(
        isinstance(ADZUNA_APP_ID, str)
        and ADZUNA_APP_ID.strip()
        and isinstance(ADZUNA_APP_KEY, str)
        and ADZUNA_APP_KEY.strip()
    )


def _missing_provider_configuration():
    missing = {}
    if not _has_adzuna_credentials():
        missing["adzuna"] = {
            "status": "unavailable",
            "reason": "missing_credentials",
        }
    if not GREENHOUSE_BOARD_TOKENS:
        missing["greenhouse"] = {
            "status": "unavailable",
            "reason": "missing_board_configuration",
        }
    return missing


def _record_provider_outcome(
    provider,
    jobs,
    *,
    search_succeeded=False,
    failure_reasons=(),
):
    outcome = {
        "search_succeeded": search_succeeded,
        "jobs_returned": len(jobs),
        "failure_reasons": sorted(set(failure_reasons)),
    }

    captured_outcomes = _PROVIDER_OUTCOME_CAPTURE.get()
    if captured_outcomes is not None:
        captured_outcomes.setdefault(provider, []).append(outcome)

    if has_request_context():
        request_outcomes = getattr(g, "job_provider_outcomes", None)
        if request_outcomes is not None:
            request_outcomes.setdefault(provider, []).append(outcome)


@contextmanager
def capture_provider_outcomes():
    outcomes = {}
    token = _PROVIDER_OUTCOME_CAPTURE.set(outcomes)
    try:
        yield outcomes
    finally:
        _PROVIDER_OUTCOME_CAPTURE.reset(token)


def _provider_failure_reason(error):
    if isinstance(error, requests.Timeout):
        return "timeout"
    if isinstance(error, requests.HTTPError):
        return "http_error"
    if isinstance(error, (ProviderResponseError, ValueError)):
        return "malformed_response"
    return "request_error"


def _provider_status_response(
    providers=("adzuna", "greenhouse"),
    outcomes=None,
):
    missing_configuration = _missing_provider_configuration()
    if outcomes is None:
        outcomes = (
            getattr(g, "job_provider_outcomes", {})
            if has_request_context()
            else {}
        )
    response = {}

    for provider in providers:
        if provider in missing_configuration:
            response[provider] = missing_configuration[provider]
            continue

        provider_outcomes = outcomes.get(provider, [])
        failure_reasons = sorted({
            reason
            for outcome in provider_outcomes
            for reason in outcome["failure_reasons"]
        })
        search_succeeded = any(
            outcome["search_succeeded"]
            for outcome in provider_outcomes
        )
        jobs_returned = sum(
            outcome["jobs_returned"]
            for outcome in provider_outcomes
        )

        if failure_reasons:
            status = "partial_failure" if search_succeeded else "failed"
            reason = (
                failure_reasons[0]
                if len(failure_reasons) == 1
                else "multiple_failures"
            )
            response[provider] = {
                "status": status,
                "reason": reason,
            }
            if len(failure_reasons) > 1:
                response[provider]["failure_reasons"] = failure_reasons
        elif jobs_returned:
            response[provider] = {
                "status": "success",
                "reason": "results_available",
            }
        elif provider_outcomes and search_succeeded:
            response[provider] = {
                "status": "success_empty",
                "reason": "no_results",
            }
        else:
            response[provider] = {
                "status": "success_empty",
                "reason": "no_results",
            }

    return response



def is_job_within_date_range(created, days=1, now=None):
    """
    Check whether a job was posted within the selected date range.
    Reject missing, invalid and future timestamps.
    """

    if not created:
        return False

    try:
        posted_date = datetime.fromisoformat(
            created.replace("Z", "+00:00")
        )

        if posted_date.tzinfo is None:
            posted_date = posted_date.replace(tzinfo=timezone.utc)

        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        cutoff_date = current_time - timedelta(days=days)

        return cutoff_date <= posted_date <= current_time

    except (ValueError, TypeError, AttributeError):
        return False


load_dotenv()

JOB_PIPELINE_DIAGNOSTICS_ENABLED = (
    os.getenv("JOB_PIPELINE_DIAGNOSTICS", "").strip().lower()
    in {"1", "true", "yes", "on"}
)
PROVIDER_DISCOVERY_ENABLED = (
    os.getenv("JOB_PROVIDER_DISCOVERY_ENABLED", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)

ADZUNA_APP_ID = os.getenv("ADZUNA_APP_ID")
ADZUNA_APP_KEY = os.getenv("ADZUNA_APP_KEY")

GREENHOUSE_BOARD_TOKENS = [
    token.strip()
    for token in os.getenv("GREENHOUSE_BOARD_TOKENS", "").split(",")
    if token.strip()
]
# These are public board slugs used in Greenhouse endpoint paths.

GREENHOUSE_CACHE = {}
GREENHOUSE_BOARD_CACHE = {}
GREENHOUSE_DETAIL_CACHE = {}

jobs_bp = Blueprint("jobs", __name__)


# Cache Adzuna responses for 5 minutes
ADZUNA_CACHE = {}
CACHE_TTL = 300
MAX_CACHE_ENTRIES = 100
ADZUNA_RESULTS_PER_PAGE = 50
ADZUNA_MAX_PAGES = 1
MAX_GREENHOUSE_DETAIL_REQUESTS = 5
MAX_GREENHOUSE_DETAIL_CACHE_ENTRIES = 500

JOB_FRESHNESS_WINDOWS = (1, 3, 7, 30)

ADZUNA_BROAD_SEARCH_TERMS = (
    "data analyst data scientist applied scientist "
    "python developer machine learning AI ML engineer "
    "business analyst business systems analyst "
    "data engineer analytics engineer BI analyst "
    "product analyst product analytics"
)

RELEVANT_TITLE_TERMS = (
    "data analyst",
    "data scientist",
    "applied scientist",
    "business analyst",
    "business systems analyst",
    "machine learning engineer",
    "ml engineer",
    "m l engineer",
    "ai ml engineer",
    "ai engineer",
    "python developer",
    "python engineer",
    "data engineer",
    "analytics engineer",
    "product analyst",
    "product analytics",
    "bi analyst",
)
SENIOR_TITLE_PATTERN = re.compile(
    r"\b(senior|sr|lead|principal|staff|manager|head|director|architect|vp|avp|svp|evp)\b",
    re.IGNORECASE,
)


def is_entry_level_title(title):
    return not SENIOR_TITLE_PATTERN.search(title or "")


def _minimum_years_required(experience):
    match = re.match(r"^(\d+(?:\.\d+)?)", experience or "")
    return float(match.group(1)) if match else None


def is_entry_level_experience(experience):
    # Unknown values such as "Experience required" are kept,
    # so vague listings are not dropped by mistake.
    minimum = _minimum_years_required(experience)
    return minimum is None or minimum < 2

def filter_entry_level_jobs(jobs, days=1, now=None):
    """
    Apply the same relevance rules to the feed and to email alerts:
    relevant title, entry-level title, entry-level experience,
    and posted within the selected window.
    """
    kept = []
    for job in jobs:
        title = job.get("title")
        if not is_relevant_job_title(title):
            continue
        if not is_entry_level_title(title):
            continue
        if not is_entry_level_experience(job.get("experience")):
            continue
        if not is_job_within_date_range(
            job.get("created"),
            days=days,
            now=now,
        ):
            continue
        kept.append(job)
    return kept


def _score_job(job, profile_skills):
    """
    Score a job 0-100 by the share of its extracted skills the
    user's profile also lists, with a small boost for fresher roles.
    """
    job_skills = {
        skill.strip().lower()
        for skill in (job.get("skills") or [])
        if isinstance(skill, str) and skill.strip()
    }
    wanted = {
        skill.strip().lower()
        for skill in (profile_skills or [])
        if isinstance(skill, str) and skill.strip()
    }
    if not job_skills or not wanted:
        return 0

    score = round(100 * len(job_skills & wanted) / len(job_skills))
    if job.get("experience") == "Fresher":
        score = min(100, score + 10)
    return score


def _log_pipeline_diagnostic(event, **metrics):
    if not JOB_PIPELINE_DIAGNOSTICS_ENABLED:
        return

    fields = _redact_provider_secrets(
        " ".join(
            f"{name}={_redact_provider_secrets(value, field_name=name)}"
            for name, value in metrics.items()
        )
    )
    logger.info(
        "job_pipeline_diagnostics event=%s %s",
        _redact_provider_secrets(event),
        fields,
    )


def _cache_state(cache, key, now):
    cached = cache.get(key)

    if cached is None:
        return "miss"

    if now - cached["timestamp"] >= CACHE_TTL:
        return "expired"

    return "hit"


def _diagnostic_date_status(created, now=None):
    if not created:
        return "missing"

    try:
        posted_date = datetime.fromisoformat(
            created.replace("Z", "+00:00")
        )

        if posted_date.tzinfo is None:
            posted_date = posted_date.replace(tzinfo=timezone.utc)

        current_time = now or datetime.now(timezone.utc)

        if posted_date > current_time:
            return "future"

        return "valid"
    except (ValueError, TypeError, AttributeError):
        return "invalid"


def _job_dedup_key(job):
    core_key = (
        " ".join((job.get("company") or "").lower().split()),
        " ".join((job.get("title") or "").lower().split()),
        " ".join((job.get("location") or "").lower().split()),
    )

    apply_url = (job.get("apply_url") or "").strip()

    if apply_url:
        # Only identical application destinations with matching
        # company, title and location are considered duplicates.
        return (*core_key, "url", apply_url)

    # A missing URL is not evidence that two listings are the same.
    # Use provider identity where available; otherwise keep this
    # individual record distinct.
    provider = (job.get("source") or "").strip().lower()
    provider_id = job.get("id")

    if provider_id is not None and str(provider_id).strip():
        return (*core_key, "provider", provider, str(provider_id).strip())

    return (*core_key, "unidentified", id(job))


def _count_unique_jobs(jobs):
    return len({_job_dedup_key(job) for job in jobs})


def _build_job_diagnostic_counts(jobs, now=None):
    date_status_counts = {
        "missing": 0,
        "invalid": 0,
        "future": 0,
    }
    relevant_jobs = []
    title_rejected = 0

    for job in jobs:
        if is_relevant_job_title(job.get("title")):
            relevant_jobs.append(job)
            date_status = _diagnostic_date_status(
                job.get("created"),
                now=now,
            )
            if date_status in date_status_counts:
                date_status_counts[date_status] += 1
            continue

        title_rejected += 1

    freshness_counts = {}
    for days in JOB_FRESHNESS_WINDOWS:
        fresh_jobs = [
            job
            for job in relevant_jobs
            if is_job_within_date_range(
                job.get("created"),
                days=days,
                now=now,
            )
        ]
        final_count = _count_unique_jobs(fresh_jobs)
        freshness_counts[days] = {
            "passing_freshness": len(fresh_jobs),
            "removed_by_deduplication": len(fresh_jobs) - final_count,
            "final": final_count,
        }

    return {
        "title_relevant": len(relevant_jobs),
        "title_rejected": title_rejected,
        "date_status": date_status_counts,
        "freshness": freshness_counts,
    }


KNOWN_SKILLS = [
    # Programming
    "Python",
    "Java",
    "JavaScript",
    "TypeScript",
    "C++",
    "C#",

    # Data / Analytics
    "SQL",
    "Excel",
    "Power BI",
    "Tableau",
    "Data Analysis",
    "Data Analytics",
    "Data Science",
    "Statistics",
    "Business Analysis",
    "Business Intelligence",
    "Data Visualization",
    "Reporting",
    "Dashboard",
    "ETL",

    # Python / Data Libraries
    "Pandas",
    "NumPy",
    "Matplotlib",
    "Seaborn",
    "Scikit-learn",
    "XGBoost",
    "LightGBM",
    "SciPy",

    # Machine Learning / AI
    "Machine Learning",
    "Deep Learning",
    "Artificial Intelligence",
    "Generative AI",
    "GenAI",
    "NLP",
    "Natural Language Processing",
    "Computer Vision",
    "OpenCV",
    "TensorFlow",
    "PyTorch",
    "LLM",
    "Large Language Models",
    "RAG",

    # Backend / Web
    "Flask",
    "FastAPI",
    "Django",
    "REST API",
    "REST APIs",
    "HTML",
    "CSS",
    "Vue.js",
    "React",
    "Node.js",

    # Databases
    "MySQL",
    "PostgreSQL",
    "SQLite",
    "MongoDB",
    "Redis",

    # Big Data
    "Spark",
    "Hadoop",
    "BigQuery",

    # Cloud / DevOps
    "AWS",
    "Azure",
    "GCP",
    "Docker",
    "Kubernetes",

    # Development Tools
    "Git",
    "GitHub",
    "Jira",
]




def extract_skills(text):
    text = text or ""
    found_skills = []

    # Split into sentence-like sections so a negation in one sentence
    # does not accidentally exclude a skill mentioned in another.
    sections = re.split(r"[\n.!?;]+", text)

    for skill in KNOWN_SKILLS:
        skill_lower = skill.lower()
        pattern = re.compile(
            r"(?<!\w)" + re.escape(skill_lower) + r"(?!\w)",
            re.IGNORECASE,
        )

        skill_is_supported = False

        for section in sections:
            for match in pattern.finditer(section):
                before = section[:match.start()].lower()
                after = section[match.end():].lower()

                # Clear negation immediately before the skill.
                negated_before = re.search(
                    r"\b(?:no|without|lack of)\s+"
                    r"(?:(?:prior|previous|any)\s+)?"
                    r"(?:experience|knowledge|proficiency|skills?)"
                    r"\s+(?:in|with|of)\s*$"
                    r"|\b(?:no|without)\s+$",
                    before,
                )

                # Clear negation or exclusion immediately after the skill.
                negated_after = re.match(
                    r"\s*(?:is\s+)?"
                    r"(?:not\s+(?:required|needed|necessary|mandatory)"
                    r"|is\s+not\s+a\s+requirement"
                    r"|not\s+required"
                    r"|is\s+optional"
                    r"|not\s+needed"
                    r"|not\s+necessary"
                    r"|is\s+not\s+needed"
                    r"|is\s+not\s+necessary"
                    r")\b",
                    after,
                )

                if negated_before or negated_after:
                    continue

                skill_is_supported = True
                break

            if skill_is_supported:
                break

        if skill_is_supported:
            found_skills.append(skill)

    return found_skills



def is_relevant_job_title(title):
    normalized_title = re.sub(
        r"[^a-z0-9]+",
        " ",
        (title or "").lower(),
    ).strip()
    padded_title = f" {normalized_title} "

    return any(
        f" {term} " in padded_title
        for term in RELEVANT_TITLE_TERMS
    )


def is_location_match(requested_location, job_location):
    requested = re.sub(
        r"\b(?:bangalore|bengaluru)\b",
        "bengaluru",
        (requested_location or "").lower(),
    )
    actual = re.sub(
        r"\b(?:bangalore|bengaluru)\b",
        "bengaluru",
        (job_location or "").lower(),
    )

    if (
        re.search(r"\bbengaluru\b", requested)
        and re.search(r"\bbengaluru\b", actual)
    ):
        return True

    return not requested or requested in actual


def is_remote_india_job(job):
    location = (job.get("location") or "").lower()
    india_excluded = re.search(
        r"\b(?:not|excluding|except|outside)\s+(?:in\s+)?india\b"
        r"|\bindia\s+(?:is\s+)?(?:not eligible|excluded|unavailable)\b",
        location,
    )

    return bool(
        re.search(r"\bremote\b", location)
        and re.search(r"\bindia\b", location)
        and not india_excluded
    )


def _get_timed_cache(cache, key):
    cached = cache.get(key)

    if cached is None:
        return None

    if time.monotonic() - cached["timestamp"] >= CACHE_TTL:
        del cache[key]
        return None

    cached["value"] = _redact_provider_secrets(cached["value"])
    return cached["value"]


def _set_timed_cache(cache, key, value, max_entries):
    now = time.monotonic()

    expired_keys = [
        cached_key
        for cached_key, cached_value in cache.items()
        if now - cached_value["timestamp"] >= CACHE_TTL
    ]

    for cached_key in expired_keys:
        del cache[cached_key]

    if key not in cache and len(cache) >= max_entries:
        oldest_key = min(
            cache,
            key=lambda cached_key: cache[cached_key]["timestamp"],
        )
        del cache[oldest_key]

    cache[key] = {
        "timestamp": now,
        "value": value,
    }


def classify_greenhouse_job_type(title, description):
    title_text = re.sub(r"<[^>]*>", " ", (title or "").lower())
    description_text = re.sub(
        r"<[^>]*>",
        " ",
        (description or "").lower(),
    )

    if re.search(r"\b(?:intern(?:ship)?|co[\s-]?op)\b", title_text):
        return "Internship"

    job_types = {
        "fulltime": "Full-time",
        "parttime": "Part-time",
        "contract": "Contract",
        "contractor": "Contract",
        "intern": "Internship",
        "internship": "Internship",
        "coop": "Internship",
    }

    def normalized_job_type(value):
        key = re.sub(r"[^a-z]", "", value.lower())
        return job_types.get(key, "Other")

    employment_type = re.search(
        r"\b(?:employment|job|work)[\s_-]*type\b\s*[:\-]?\s*"
        r"(full[\s-]*time|part[\s-]*time|contract(?:or)?|intern(?:ship)?|"
        r"co[\s-]?op)\b",
        description_text,
    )
    if employment_type:
        return normalized_job_type(employment_type.group(1))

    title_type = re.search(
        r"\b(full[\s-]*time|part[\s-]*time|contract(?:or)?)\b",
        title_text,
    )
    if title_type:
        return normalized_job_type(title_type.group(1))

    description_type = re.search(
        r"\b(full[\s-]*time|part[\s-]*time|contract(?:or)?)\s+"
        r"(?:employment|position|role|job|opportunity)\b"
        r"|\b(?:employment|position|role|job)\s+(?:is|will be)\s+"
        r"(?:a\s+)?(full[\s-]*time|part[\s-]*time|contract(?:or)?)\b",
        description_text,
    )
    if description_type:
        value = next(
            group
            for group in description_type.groups()
            if group is not None
        )
        return normalized_job_type(value)

    return "Other"



def extract_experience(text):
    text = text or ""
    lower_text = text.lower()

    # Ignore preferred-only sentences/clauses, but preserve
    # mandatory experience requirements stated elsewhere.
    preference_pattern = re.compile(
        r"\b(preferred|preferable|desired|nice to have|good to have)\b"
    )

    experience_sentences = re.split(
        r"(?<=[.!?])\s+|[;\n]+",
        lower_text,
    )

    lower_text = " ".join(
        sentence
        for sentence in experience_sentences
        if not preference_pattern.search(sentence)
    )

    # Detect explicit experience ranges.
    range_matches = list(
        re.finditer(
            r"\b(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*"
            r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b",
            lower_text,
        )
    )

    if len(range_matches) > 1:
        return "Not specified"

    if range_matches:
        min_years = float(range_matches[0].group(1))
        max_years = float(range_matches[0].group(2))

        if max_years < min_years:
            return "Not specified"

        if min_years == 0 and max_years <= 1:
            return "Fresher"

        return f"{min_years:g}-{max_years:g} years"

    # Explicit minimum requirements, including 1+ years.
    plus_match = re.search(
        r"\b(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)\b",
        lower_text,
    )

    if plus_match:
        years = float(plus_match.group(1))
        return f"{years:g}+ years"

    # Single mandatory experience requirements.
    single_match = re.search(
        r"(?:minimum|min\.?|at least|"
        r"experience|experienced|"
        r"requires?|required)"
        r"[^.\n]{0,50}?"
        r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b",
        lower_text,
    )

    if single_match:
        years = float(single_match.group(1))

        if years == 0:
            return "Fresher"

        return f"{years:g}+ years"

    # Fresher indicators only when no contradictory numeric
    # experience requirement was found.
    fresher_terms = [
        "fresher",
        "freshers",
        "fresh graduate",
        "fresh graduates",
        "recent graduate",
        "recent graduates",
        "entry-level",
        "entry level",
        "no experience required",
        "without experience",
        "0 years",
        "0.00 years",
    ]

    if any(term in lower_text for term in fresher_terms):
        return "Fresher"

        # Detect explicit qualitative experience requirements.
    qualitative_experience_patterns = [
        r"\bexperienced\s+(?:(?:business|data|product|financial|"
        r"marketing|software|machine learning|ai|analytics)"
        r"\s+and\s+)*(?:(?:business|data|product|financial|"
        r"marketing|software|machine learning|ai|analytics)"
        r"\s+)?(?:analyst|scientist|engineer|developer|"
        r"consultant|specialist|professional)\b",
        r"\b(?:prior|previous|relevant|professional)"
        r"\s+experience\s+(?:is\s+)?"
        r"(?:required|needed|necessary|essential)\b",
        r"\b(?:must have|requires?|requiring)"
        r"\s+(?:prior|previous|relevant|professional)"
        r"\s+experience\b",
    ]

    if any(
        re.search(pattern, lower_text)
        for pattern in qualitative_experience_patterns
    ):
        return "Experience required"

    return "Not specified"


if __name__ == "__main__":
    test_cases = [
        ("Entry-level role, 0-1 years of experience", "Fresher"),
        ("Minimum 2 years of experience required", "2+ years"),
        ("Experience: 3-6 years", "3-6 years"),
        ("Candidates with 5+ years experience", "5+ years"),
        ("Recent graduates welcome", "Fresher"),
        ("We are looking for a data analyst", "Not specified"),
    ]

    skill_test = """
    We are hiring a Data Analyst with Python, SQL, Excel,
    Power BI, Pandas, NumPy, and Machine Learning skills.
    Experience with data visualization and reporting is preferred.
    """

    print("SKILL TEST:", extract_skills(skill_test))

    for description, expected in test_cases:
        actual = extract_experience(description)
        result = "PASS" if actual == expected else "FAIL"

        print(
            f"{result}: {description}\n"
            f"  Expected: {expected} | Actual: {actual}"
        )
        
# Sample job listings for testing
# These are illustrative, not real job openings.
jobs_data = [
    {
        "id": 1,
        "title": "Data Analyst Intern",
        "company": "Tech Solutions",
        "location": "Bengaluru",
        "job_type": "Internship",
        "experience": "Fresher",
        "skills": ["Python", "SQL", "Excel", "Power BI"],
        "match_score": 92,
        "apply_url": "https://example.com/apply/1"
    },
    {
        "id": 2,
        "title": "Machine Learning Intern",
        "company": "AI Innovations",
        "location": "Remote",
        "job_type": "Internship",
        "experience": "Fresher",
        "skills": ["Python", "Machine Learning", "Scikit-learn"],
        "match_score": 87,
        "apply_url": "https://example.com/apply/2"
    },
    {
        "id": 3,
        "title": "Python Developer",
        "company": "Software Labs",
        "location": "Bengaluru",
        "job_type": "Full-time",
        "experience": "0-1 years",
        "skills": ["Python", "Flask", "SQL", "REST API"],
        "match_score": 85,
        "apply_url": "https://example.com/apply/3"
    },
    {
        "id": 4,
        "title": "Business Analyst Intern",
        "company": "Business Analytics Co.",
        "location": "Remote",
        "job_type": "Internship",
        "experience": "Fresher",
        "skills": ["SQL", "Excel", "Data Analysis"],
        "match_score": 80,
        "apply_url": "https://example.com/apply/4"
    }
]



def normalize_contract_type(job):
    contract_time = job.get("contract_time")
    contract_type = job.get("contract_type")

    if contract_time == "full_time":
        return "Full-time"

    if contract_time == "part_time":
        return "Part-time"

    if contract_type == "contract":
        return "Contract"

    if contract_type == "permanent":
        return "Full-time"

    return "Other"

def fetch_adzuna_jobs(keyword="", location=""):
    """
    Fetch jobs from Adzuna and convert them
    into JobPilot's internal job format.
    """

    if not PROVIDER_DISCOVERY_ENABLED:
        return []

    keyword = _redact_provider_text(keyword)
    location = _redact_provider_text(location)
    cache_key = (keyword.strip().lower(), location.strip().lower())
    current_time = time.monotonic()

    cache_status = (
        _cache_state(ADZUNA_CACHE, cache_key, current_time)
        if JOB_PIPELINE_DIAGNOSTICS_ENABLED
        else None
    )
    cached = ADZUNA_CACHE.get(cache_key)

    if cached and current_time - cached["timestamp"] < CACHE_TTL:
        cached_jobs = _redact_provider_secrets(cached["jobs"])
        cached["jobs"], collision_count = (
            _filter_credential_colliding_listings(cached_jobs)
        )
        if collision_count:
            _report_credential_collisions("Adzuna", collision_count)
        print("Returning cached Adzuna jobs")
        _record_provider_outcome(
            "adzuna",
            cached["jobs"],
            search_succeeded=True,
            failure_reasons=(
                ("credential_collision",)
                if collision_count
                else ()
            ),
        )
        _log_pipeline_diagnostic(
            "adzuna_cache",
            cache_state=cache_status,
            normalized_jobs=len(cached["jobs"]),
        )
        return cached["jobs"]

    if not _has_adzuna_credentials():
        _log_pipeline_diagnostic(
            "adzuna_cache",
            cache_state=cache_status,
            normalized_jobs="unavailable",
            provider_result="unavailable",
        )
        return []

    params = {
        "app_id": ADZUNA_APP_ID,
        "app_key": ADZUNA_APP_KEY,
        "results_per_page": ADZUNA_RESULTS_PER_PAGE,
        "content-type": "application/json",
    }

    if keyword:
        params["what"] = keyword
    else:
        params["what_or"] = ADZUNA_BROAD_SEARCH_TERMS

    if location:
        params["where"] = location

    try:
        normalized_jobs = []
        seen_provider_job_ids = set()
        provider_failure_reasons = []
        credential_collision_count = 0

        for page in range(1, ADZUNA_MAX_PAGES + 1):
            url = (
                "https://api.adzuna.com/v1/api/jobs/in/search/"
                f"{page}"
            )
            response = requests.get(
                url,
                params=params,
                timeout=10,
            )
            response.raise_for_status()

            payload = _redact_provider_secrets(response.json())
            if (
                not isinstance(payload, dict)
                or not isinstance(payload.get("results"), list)
            ):
                raise ProviderResponseError

            raw_results = payload["results"]
            results, page_collision_count = (
                _filter_credential_colliding_listings(raw_results)
            )
            credential_collision_count += page_collision_count
            invalid_listings = 0

            for job in results:
                if not _is_valid_adzuna_listing(job):
                    invalid_listings += 1
                    continue

                provider_job_id = str(job["id"]).strip()
                normalized_provider_job_id = (
                    f"adzuna-{provider_job_id}"
                )
                if _is_credential_colliding_provider_id(
                    normalized_provider_job_id
                ):
                    credential_collision_count += 1
                    continue

                if provider_job_id in seen_provider_job_ids:
                    continue
                seen_provider_job_ids.add(provider_job_id)

                company = job.get("company") or {}
                job_location = job.get("location") or {}

                company_name = company.get("display_name")
                if not isinstance(company_name, str) or not company_name.strip():
                   company_name = "Unknown Company"
                else:
                   company_name = company_name.strip()

                location_name = job_location.get("display_name")
                if not isinstance(location_name, str) or not location_name.strip():
                   location_name = "Unknown Location"
                else:
                   location_name = location_name.strip()

                description = job.get("description") or ""
                title = job["title"]
                skills = extract_skills(f"{title} {description}")

                apply_url = _safe_http_url(job.get("redirect_url"))
                salary_min, salary_max = _safe_salary_range(
                   job.get("salary_min"),
                   job.get("salary_max"),
                )

                normalized_jobs.append({
                    "id": normalized_provider_job_id,
                    "title": title,
                    "company": company_name,
                    "location": location_name,
                    "job_type": normalize_contract_type(job),
                    "experience": extract_experience(description),
                    "skills": skills,
                    "match_score": 0,
                    "apply_url": apply_url,
                    "description": job.get("description", ""),
                    "source": "Adzuna",
                    "created": job.get("created"),
                    "salary_min": salary_min,
                    "salary_max": salary_max,
                })

            if invalid_listings:
                provider_failure_reasons.append("malformed_response")
                logger.warning(
                    "Adzuna response contained invalid listings "
                    "(count=%s)",
                    invalid_listings,
                )

            if len(raw_results) != ADZUNA_RESULTS_PER_PAGE:
                break

        if credential_collision_count:
            provider_failure_reasons.append("credential_collision")
            _report_credential_collisions(
                "Adzuna",
                credential_collision_count,
            )

        normalized_jobs = _redact_provider_secrets(normalized_jobs)

        # Remove expired entries before caching new results
        now = time.monotonic()

        expired_keys = [
            key for key, value in ADZUNA_CACHE.items()
            if now - value["timestamp"] >= CACHE_TTL
        ]

        for key in expired_keys:
            del ADZUNA_CACHE[key]

        # Evict the oldest entry when the cache is full
        if cache_key not in ADZUNA_CACHE and len(ADZUNA_CACHE) >= MAX_CACHE_ENTRIES:
            oldest_key = min(
                ADZUNA_CACHE,
                key=lambda key: ADZUNA_CACHE[key]["timestamp"]
            )
            del ADZUNA_CACHE[oldest_key]

        ADZUNA_CACHE[cache_key] = {
             "timestamp": time.monotonic(),
             "jobs": normalized_jobs,
        }

        print("Adzuna jobs cached for 5 minutes")
        _log_pipeline_diagnostic(
            "adzuna_cache",
            cache_state=cache_status,
            normalized_jobs=len(normalized_jobs),
        )
        _record_provider_outcome(
            "adzuna",
            normalized_jobs,
            search_succeeded=True,
            failure_reasons=provider_failure_reasons,
        )

        return normalized_jobs

    except ProviderResponseError:
        logger.warning("Adzuna response had an invalid structure")
        _log_pipeline_diagnostic(
            "adzuna_cache",
            cache_state=cache_status,
            normalized_jobs="unavailable",
            provider_result="invalid_response",
        )
        _record_provider_outcome(
            "adzuna",
            [],
            failure_reasons=("malformed_response",),
        )
        return []
    except (requests.RequestException, ValueError) as error:
        failure_reason = _provider_failure_reason(error)
        logger.warning("Adzuna request failed")
        _log_pipeline_diagnostic(
            "adzuna_cache",
            cache_state=cache_status,
            normalized_jobs="unavailable",
            provider_result=failure_reason,
        )
        _record_provider_outcome(
            "adzuna",
            [],
            failure_reasons=(failure_reason,),
        )
        return []


def fetch_greenhouse_jobs(keyword="", location=""):
    """
    Fetch jobs from configured Greenhouse company boards
    and normalize them into JobPilot's internal format.
    """

    if not PROVIDER_DISCOVERY_ENABLED:
        return []

    keyword = _redact_provider_text(keyword)
    location = _redact_provider_text(location)
    cache_key = (
        keyword.strip().lower(),
        location.strip().lower(),
    )

    current_time = time.monotonic()
    result_cache_status = (
        _cache_state(GREENHOUSE_CACHE, cache_key, current_time)
        if JOB_PIPELINE_DIAGNOSTICS_ENABLED
        else None
    )
    cached = GREENHOUSE_CACHE.get(cache_key)

    if cached and current_time - cached["timestamp"] < CACHE_TTL:
        cached_jobs = _redact_provider_secrets(cached["jobs"])
        cached["jobs"], collision_count = (
            _filter_credential_colliding_listings(cached_jobs)
        )
        if collision_count:
            provider_failure_reasons = ["credential_collision"]
            _report_credential_collisions(
                "Greenhouse",
                collision_count,
            )
        else:
            provider_failure_reasons = []
        print("Returning cached Greenhouse jobs")
        _record_provider_outcome(
            "greenhouse",
            cached["jobs"],
            search_succeeded=True,
            failure_reasons=provider_failure_reasons,
        )
        _log_pipeline_diagnostic(
            "greenhouse_cache",
            result_cache_state="hit",
            normalized_jobs=len(cached["jobs"]),
            raw_listings_by_board="unavailable",
            title_query_counts="unavailable",
            location_counts="unavailable",
            candidates_before_cap="unavailable",
            candidates_after_cap="unavailable",
            detail_date_counts="unavailable",
        )
        return cached["jobs"]

    normalized_jobs = []

    company_names = {
        "sahajsoftware": "Sahaj Software",
        "commerceiq": "CommerceIQ",
        "cloudflare": "Cloudflare",
        "sigmoid": "Sigmoid",
        "gitlab": "GitLab",
        "emergentlabsinc": "Emergent Labs",
    }

    keyword_terms = [
        term.lower()
        for term in keyword.split()
        if term.strip()
    ]

    board_candidates = []
    board_fetch_failures = 0
    provider_failure_reasons = []
    title_query_rejected = 0
    title_query_passed = 0
    location_rejected = 0
    location_passed = 0

    for board_index, board_token in enumerate(
      GREENHOUSE_BOARD_TOKENS[:6],
      start=1,
    ):
        board_label = f"board_{board_index:02d}"
        if _is_credential_colliding_provider_id(board_token):
            provider_failure_reasons.append("credential_collision")
            board_fetch_failures += 1
            _report_credential_collisions(
                "Greenhouse",
                1,
                board=board_label,
            )
            continue

        list_url = (
            f"https://boards-api.greenhouse.io/v1/boards/"
            f"{board_token}/jobs"
        )

        board_cache_status = (
            _cache_state(
                GREENHOUSE_BOARD_CACHE,
                board_token,
                time.monotonic(),
            )
            if JOB_PIPELINE_DIAGNOSTICS_ENABLED
            else None
        )
        board_jobs = _get_timed_cache(
            GREENHOUSE_BOARD_CACHE,
            board_token,
        )
        if board_jobs is not None:
            board_jobs, cached_collision_count = (
                _filter_credential_colliding_listings(board_jobs)
            )
            if cached_collision_count:
                GREENHOUSE_BOARD_CACHE[board_token]["value"] = (
                    board_jobs
                )
                provider_failure_reasons.append(
                    "credential_collision"
                )
                _report_credential_collisions(
                    "Greenhouse",
                    cached_collision_count,
                    board=board_label,
                )

        if board_jobs is None:
            try:
                response = requests.get(
                    list_url,
                    params={"content": "true"},
                    timeout=15,
                )
                response.raise_for_status()
                payload = _redact_provider_secrets(response.json())
                if (
                    not isinstance(payload, dict)
                    or not isinstance(payload.get("jobs"), list)
                ):
                    raise ProviderResponseError

                raw_board_jobs = payload["jobs"]
                filtered_board_jobs, collision_count = (
                    _filter_credential_colliding_listings(
                        raw_board_jobs
                    )
                )
                if collision_count:
                    provider_failure_reasons.append(
                        "credential_collision"
                    )
                    _report_credential_collisions(
                        "Greenhouse",
                        collision_count,
                        board=board_label,
                    )
                board_jobs = [
                    job
                    for job in filtered_board_jobs
                    if _is_valid_greenhouse_listing(job)
                ]
                invalid_listings = (
                    len(filtered_board_jobs) - len(board_jobs)
                )
                if invalid_listings:
                    provider_failure_reasons.append(
                        "malformed_response"
                    )
                    logger.warning(
                        "Greenhouse board contained invalid listings "
                        "(%s, count=%s)",
                        board_label,
                        invalid_listings,
                    )
            except (requests.RequestException, ValueError) as error:
                logger.warning(
                    "Greenhouse board request failed (%s)",
                    board_label,
                )
                board_fetch_failures += 1
                provider_failure_reasons.append(
                    _provider_failure_reason(error)
                )
                _log_pipeline_diagnostic(
                    "greenhouse_board_cache",
                    board=board_label,
                    cache_state=board_cache_status,
                    raw_listings="unavailable",
                    fetch_result="unavailable",
                )
                continue

            _set_timed_cache(
                GREENHOUSE_BOARD_CACHE,
                board_token,
                board_jobs,
                MAX_CACHE_ENTRIES,
            )

        _log_pipeline_diagnostic(
            "greenhouse_board_cache",
            board=board_label,
            cache_state=board_cache_status,
            raw_listings=len(board_jobs),
        )

        matching_jobs = []
        seen_board_job_ids = set()

        for job in board_jobs:
            job_id = str(job.get("id", "")).strip()

            if not job_id or job_id in seen_board_job_ids:
                continue

            seen_board_job_ids.add(job_id)

            title = job.get("title") or ""
            job_location = (
                (job.get("location") or {}).get("name") or ""
            )
            title_lower = title.lower()

            if keyword_terms:
                if not all(term in title_lower for term in keyword_terms):
                    title_query_rejected += 1
                    continue
            elif not is_relevant_job_title(title):
                title_query_rejected += 1
                continue

            title_query_passed += 1

            if (
                not is_location_match(location, job_location)
                and not is_remote_india_job({"location": job_location})
            ):
                location_rejected += 1
                continue

            location_passed += 1

            matching_jobs.append(job)

        board_candidates.append((board_token, matching_jobs))

    detail_candidates = []
    max_candidates_for_board = max(
        (len(jobs) for _, jobs in board_candidates),
        default=0,
    )

    for candidate_index in range(max_candidates_for_board):
        for board_token, jobs in board_candidates:
            if len(detail_candidates) >= MAX_GREENHOUSE_DETAIL_REQUESTS:
                break

            if candidate_index < len(jobs):
                detail_candidates.append(
                    (board_token, jobs[candidate_index])
                )

        if len(detail_candidates) >= MAX_GREENHOUSE_DETAIL_REQUESTS:
            break

    candidate_count_before_cap = sum(
        len(jobs)
        for _, jobs in board_candidates
    )
    detail_requests_failed = 0
    detail_requests_attempted = 0
    details_processed = 0
    missing_publication_dates = 0
    invalid_publication_dates = 0
    future_publication_dates = 0

    for board_token, job in detail_candidates:
        job_id = job.get("id")
        normalized_job_id = f"greenhouse-{board_token}-{job_id}"
        if _is_credential_colliding_provider_id(normalized_job_id):
            provider_failure_reasons.append("credential_collision")
            _report_credential_collisions("Greenhouse", 1)
            continue

        list_url = (
            f"https://boards-api.greenhouse.io/v1/boards/"
            f"{board_token}/jobs"
        )
        detail_url = f"{list_url}/{job_id}"

        detail_cache_key = (board_token, str(job_id))
        details = _get_timed_cache(
            GREENHOUSE_DETAIL_CACHE,
            detail_cache_key,
        )
        if _has_credential_colliding_identifier(details):
            GREENHOUSE_DETAIL_CACHE.pop(detail_cache_key, None)
            details = None
            provider_failure_reasons.append("credential_collision")
            _report_credential_collisions("Greenhouse", 1)

        if details is None:
            detail_requests_attempted += 1
            try:
                detail_response = requests.get(
                    detail_url,
                    timeout=15,
                )
                detail_response.raise_for_status()
                detail_payload = detail_response.json()
                if _has_credential_colliding_identifier(
                    detail_payload
                ):
                    detail_requests_failed += 1
                    provider_failure_reasons.append(
                        "credential_collision"
                    )
                    _report_credential_collisions(
                        "Greenhouse",
                        1,
                    )
                    continue
                details = _redact_provider_secrets(detail_payload)
                if not _is_valid_greenhouse_detail(details):
                    raise ProviderResponseError
            except (requests.RequestException, ValueError) as error:
                logger.warning("Greenhouse job detail request failed")
                detail_requests_failed += 1
                provider_failure_reasons.append(
                    _provider_failure_reason(error)
                )
                continue

            _set_timed_cache(
                GREENHOUSE_DETAIL_CACHE,
                detail_cache_key,
                details,
                MAX_GREENHOUSE_DETAIL_CACHE_ENTRIES,
            )

        # Use original publication date, not last updated date.
        created = details.get("first_published")
        details_processed += 1

        date_status = _diagnostic_date_status(created)

        if JOB_PIPELINE_DIAGNOSTICS_ENABLED:
            if date_status == "missing":
                missing_publication_dates += 1
            elif date_status == "invalid":
                invalid_publication_dates += 1
            elif date_status == "future":
                future_publication_dates += 1

        if date_status != "valid":
            continue

        description = job.get("content") or ""
        full_description = details.get("content") or description
        full_title = details.get("title") or job.get("title") or ""
        location_candidates = (
            (details.get("location") or {}).get("name"),
            (job.get("location") or {}).get("name"),
        )

        full_location = next(
            (
                value.strip()
                for value in location_candidates
                if isinstance(value, str) and value.strip()
            ),
            "Location not specified",
        )

        company_name = company_names.get(board_token)

        if not isinstance(company_name, str) or not company_name.strip():
            company_name = board_token
        else:
            company_name = company_name.strip()
        apply_url = (
            _safe_http_url(details.get("absolute_url"))
            or _safe_http_url(job.get("absolute_url"))
        )
        normalized_jobs.append({
            "id": normalized_job_id,
            "title": full_title,
            "company": company_name,
            "location": full_location,
            "job_type": classify_greenhouse_job_type(
                full_title,
                full_description,
            ),
            "experience": extract_experience(full_description),
            "skills": extract_skills(
                f"{full_title} {full_description}"
            ),
            "match_score": 0,
            "apply_url": apply_url,
            "description": full_description,
            "source": "Greenhouse",
            "created": created,
            "salary_min": None,
            "salary_max": None,
        })

    normalized_jobs = _redact_provider_secrets(normalized_jobs)

    # Remove expired cache entries.
    now = time.monotonic()

    expired_keys = [
        key
        for key, value in GREENHOUSE_CACHE.items()
        if now - value["timestamp"] >= CACHE_TTL
    ]

    for key in expired_keys:
        del GREENHOUSE_CACHE[key]

    all_board_requests_failed = (
        bool(GREENHOUSE_BOARD_TOKENS)
        and board_fetch_failures == len(GREENHOUSE_BOARD_TOKENS)
    )
    all_attempted_detail_requests_failed = (
        detail_requests_attempted > 0
        and detail_requests_failed == detail_requests_attempted
    )
    search_succeeded = not all_board_requests_failed and not (
        all_attempted_detail_requests_failed
        and not normalized_jobs
    )
    result_cacheable = (
        bool(GREENHOUSE_BOARD_TOKENS)
        and board_fetch_failures < len(GREENHOUSE_BOARD_TOKENS)
        and not (
            all_attempted_detail_requests_failed
            and not normalized_jobs
        )
    )
    _record_provider_outcome(
        "greenhouse",
        normalized_jobs,
        search_succeeded=search_succeeded,
        failure_reasons=provider_failure_reasons,
    )

    if result_cacheable:
        # Keep the cache within its configured size.
        if (
            cache_key not in GREENHOUSE_CACHE
            and len(GREENHOUSE_CACHE) >= MAX_CACHE_ENTRIES
        ):
            oldest_key = min(
                GREENHOUSE_CACHE,
                key=lambda key: GREENHOUSE_CACHE[key]["timestamp"],
            )
            del GREENHOUSE_CACHE[oldest_key]

        GREENHOUSE_CACHE[cache_key] = {
            "timestamp": time.monotonic(),
            "jobs": normalized_jobs,
        }

    _log_pipeline_diagnostic(
        "greenhouse_candidates",
        title_filter=(
           "keyword_terms" if keyword_terms else "relevant_titles"
        ),
        title_query_passed=(
           title_query_passed
           if board_fetch_failures == 0
           else "unavailable"
        ),
        title_query_rejected=(
           title_query_rejected
           if board_fetch_failures == 0
           else "unavailable"
        ),
        location_filter="local_match_or_remote_india",
        location_passed=(
           location_passed
           if board_fetch_failures == 0
           else "unavailable"
        ),
        location_rejected=(
           location_rejected
           if board_fetch_failures == 0
           else "unavailable"
        ),
        candidate_coverage=(
           "complete" if board_fetch_failures == 0 else "partial"
        ),
        candidates_before_cap=(
           candidate_count_before_cap
           if board_fetch_failures == 0
           else "unavailable"
        ),
        candidates_after_cap=len(detail_candidates),
        detail_candidate_limit=MAX_GREENHOUSE_DETAIL_REQUESTS,
        board_fetch_failures=board_fetch_failures,
        detail_requests_attempted=detail_requests_attempted,
        detail_requests_failed=detail_requests_failed,
        details_processed=details_processed,
        detail_date_count_scope="selected_detail_candidates",
        detail_missing_publication_dates=(
           missing_publication_dates
           if detail_requests_failed == 0
           else "unavailable"
        ),
        detail_invalid_publication_dates=(
           invalid_publication_dates
           if detail_requests_failed == 0
           else "unavailable"
        ),
        detail_future_publication_dates=(
           future_publication_dates
           if detail_requests_failed == 0
           else "unavailable"
        ),
        normalized_jobs=len(normalized_jobs),
        result_cache_state=result_cache_status,
    )

    if result_cacheable:
        print(
            f"Greenhouse: {len(normalized_jobs)} jobs fetched "
            "and cached for 5 minutes"
        )
    else:
        print("Greenhouse results unavailable; result cache not updated")

    return normalized_jobs



# Get all jobs
@jobs_bp.route("/", methods=["GET"])
@limiter.limit("10 per minute")
def get_jobs():
    if not PROVIDER_DISCOVERY_ENABLED:
        return _provider_discovery_disabled_response(
            "Adzuna + Greenhouse"
        )

    g.job_provider_outcomes = {
        "adzuna": [],
        "greenhouse": [],
    }

    keyword = (request.args.get("keyword") or "").strip()

    location = (request.args.get("location") or "").strip() or "Bengaluru"

    remote_india_location_passed = "not_applicable"
    if keyword:
        adzuna_jobs = fetch_adzuna_jobs(
            keyword=keyword,
            location=location,
        )
        adzuna_primary_jobs = adzuna_jobs
    else:
        adzuna_primary_jobs = list(
            fetch_adzuna_jobs(
                keyword="",
                location=location,
            )
        )
        adzuna_jobs = list(adzuna_primary_jobs)

        if location.lower() != "india":
            remote_india_jobs = fetch_adzuna_jobs(
                keyword="",
                location="India",
            )
            matching_remote_india_jobs = [
                job
                for job in remote_india_jobs
                if is_remote_india_job(job)
            ]
            remote_india_location_passed = len(
                matching_remote_india_jobs
            )
            adzuna_jobs.extend(
                matching_remote_india_jobs
            )

    greenhouse_jobs = fetch_greenhouse_jobs(
       keyword=keyword,
       location=location,
    )

    _log_pipeline_diagnostic(
        "location_source_semantics",
        adzuna_location_filter="provider_query",
        adzuna_primary_query_results=len(adzuna_primary_jobs),
        remote_india_local_matches=remote_india_location_passed,
        greenhouse_location_filter="local_match_before_detail_cap",
    )

    external_jobs = adzuna_jobs + greenhouse_jobs

    print(
        f"Job sources: Adzuna={len(adzuna_jobs)}, "
        f"Greenhouse={len(greenhouse_jobs)}, "
        f"Combined={len(external_jobs)}"
    )

    # Keep only roles relevant to your target careers
    # Job freshness filter: 1, 3, 7, or 30 days
    try:
        days = int(request.args.get("days", 1))
    except (ValueError, TypeError):
        days = 1

    if days not in (1, 3, 7, 30):
        days = 1


    filtered_jobs = filter_entry_level_jobs(external_jobs, days=days)

    # Deduplicate jobs using company, title, and location.
    unique_jobs = {}

    for job in filtered_jobs:
        dedup_key = _job_dedup_key(job)

        existing_job = unique_jobs.get(dedup_key)

        if existing_job is None:
            unique_jobs[dedup_key] = job

        # Prefer Greenhouse because it provides a direct employer
        # application link when the same job exists on both sources.
        elif (
            job.get("source") == "Greenhouse"
            and existing_job.get("source") != "Greenhouse"
        ):
            unique_jobs[dedup_key] = job

    final_jobs = list(unique_jobs.values())
    final_jobs = remove_unreachable_jobs(final_jobs)

    # Score only for signed-in users with a saved profile.
    # Anonymous visitors keep the public feed with match_score 0.
    user = current_authenticated_user()
    if user is not None:
        profile = UserProfile.query.filter_by(user_id=user.id).first()
        if profile is not None and profile.skills:
            for job in final_jobs:
                job["match_score"] = _score_job(job, profile.skills)

    if JOB_PIPELINE_DIAGNOSTICS_ENABLED:
        diagnostic_counts = _build_job_diagnostic_counts(
            external_jobs
        )
        diagnostic_counts["freshness"][days] = {
            "passing_freshness": len(filtered_jobs),
            "removed_by_deduplication": (
                len(filtered_jobs) - len(final_jobs)
            ),
            "final": len(final_jobs),
        }
        diagnostic_fields = {
            "external_jobs": len(external_jobs),
            "title_relevant": diagnostic_counts["title_relevant"],
            "title_rejected": diagnostic_counts["title_rejected"],
            "normalized_missing_publication_dates": (
                diagnostic_counts["date_status"]["missing"]
            ),
            "invalid_publication_dates": (
                diagnostic_counts["date_status"]["invalid"]
            ),
            "future_publication_dates": (
                diagnostic_counts["date_status"]["future"]
            ),
        }
        for window_days, counts in diagnostic_counts["freshness"].items():
            diagnostic_fields[f"fresh_{window_days}d_passing"] = (
                counts["passing_freshness"]
            )
            diagnostic_fields[f"fresh_{window_days}d_dedup_removed"] = (
                counts["removed_by_deduplication"]
            )
            diagnostic_fields[f"fresh_{window_days}d_final"] = (
                counts["final"]
            )
        _log_pipeline_diagnostic(
            "api_filter",
            **diagnostic_fields,
        )

    # Identify the sources contributing to the final results.
    source_names = {
        job.get("source")
        for job in final_jobs
        if job.get("source")
    }

    source_label = " + ".join(
        source
        for source in ("Adzuna", "Greenhouse")
        if source in source_names
    ) or "Adzuna + Greenhouse"

    response_body = {
        "success": True,
        "source": source_label,
        "total": len(final_jobs),
        "jobs": final_jobs,
    }

    response_body["provider_status"] = _provider_status_response()

    if not final_jobs:
        response_body["message"] = (
            "No matching jobs found in the selected time period."
        )

    return jsonify(response_body)


# Get a single job by ID
@jobs_bp.route("/<int:job_id>", methods=["GET"])
def get_job(job_id):
    job = next(
        (job for job in jobs_data if job["id"] == job_id),
        None
    )

    if not job:
        return jsonify({
            "success": False,
            "message": "Job not found"
        }), 404

    return jsonify({
        "success": True,
        "job": job
    })


# Search jobs
@jobs_bp.route("/search", methods=["GET"])
def search_jobs():
    keyword = request.args.get("keyword", "").lower()
    location = request.args.get("location", "").lower()
    job_type = request.args.get("job_type", "").lower()

    filtered_jobs = []

    for job in jobs_data:
        matches_keyword = (
            not keyword
            or keyword in job["title"].lower()
            or keyword in job["company"].lower()
            or any(keyword in skill.lower() for skill in job["skills"])
        )

        matches_location = (
            not location
            or location in job["location"].lower()
        )

        matches_type = (
            not job_type
            or job_type == job["job_type"].lower()
        )

        if matches_keyword and matches_location and matches_type:
            filtered_jobs.append(job)

    return jsonify({
        "success": True,
        "total": len(filtered_jobs),
        "jobs": filtered_jobs
    })


def _provider_discovery_disabled_response(source):
    return jsonify({
        "success": True,
        "source": source,
        "total": 0,
        "jobs": [],
        "discovery_enabled": False,
        "message": (
            "External job-provider discovery is disabled by "
            "JOB_PROVIDER_DISCOVERY_ENABLED."
        ),
    })


@jobs_bp.route("/external", methods=["GET"])
@limiter.limit("10 per minute")
def get_external_jobs():
    if not PROVIDER_DISCOVERY_ENABLED:
        return _provider_discovery_disabled_response("Adzuna")

    g.job_provider_outcomes = {
        "adzuna": [],
        "greenhouse": [],
    }

    keyword = request.args.get("keyword", "data analyst")
    location = request.args.get("location", "Bengaluru")

    jobs = fetch_adzuna_jobs(
        keyword=keyword,
        location=location,
    )

    response_body = {
        "success": True,
        "source": "Adzuna",
        "total": len(jobs),
        "jobs": jobs,
    }
    response_body["provider_status"] = _provider_status_response(
        providers=("adzuna",),
    )

    return jsonify(response_body)