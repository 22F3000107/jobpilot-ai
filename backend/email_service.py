import html
import os

import requests


RESEND_EMAILS_URL = "https://api.resend.com/emails"


class EmailServiceError(RuntimeError):
    def __init__(self, message, *, code="resend_error", retryable=True):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def _settings():
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("JOB_ALERT_FROM", "").strip()
    if not api_key or not sender:
        raise EmailServiceError(
            "Resend configuration is incomplete; set "
            "RESEND_API_KEY and JOB_ALERT_FROM.",
            code="configuration_missing",
            retryable=False,
        )
    return api_key, sender


def validate_email_configuration():
    _settings()


def _message_bodies(deliveries):
    text_lines = ["New jobs posted within the last 24 hours:", ""]
    html_jobs = []

    for delivery in deliveries:
        text_lines.extend([
            delivery.title,
            f"Company: {delivery.company}",
            f"Location: {delivery.location or 'Not specified'}",
            f"Posted: {delivery.posted_at}",
            f"Apply: {delivery.apply_url}",
            "",
        ])
        html_jobs.append(
            "<article>"
            f"<h2>{html.escape(delivery.title)}</h2>"
            f"<p><strong>Company:</strong> "
            f"{html.escape(delivery.company)}</p>"
            f"<p><strong>Location:</strong> "
            f"{html.escape(delivery.location or 'Not specified')}</p>"
            f"<p><strong>Posted:</strong> "
            f"{html.escape(delivery.posted_at)}</p>"
            f'<p><a href="{html.escape(delivery.apply_url, quote=True)}">'
            "Apply for this job</a></p>"
            "</article>"
        )

    return (
        "\n".join(text_lines),
        "<!doctype html><html><body>"
        "<p>New jobs posted within the last 24 hours:</p>"
        + "".join(html_jobs)
        + "</body></html>",
    )


def send_job_digest(recipient, deliveries, idempotency_key):
    api_key, sender = _settings()
    text_body, html_body = _message_bodies(deliveries)
    payload = {
        "from": sender,
        "to": [recipient],
        "subject": f"JobPilot AI: {len(deliveries)} new job alerts",
        "text": text_body,
        "html": html_body,
    }

    try:
        response = requests.post(
            RESEND_EMAILS_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Idempotency-Key": idempotency_key,
            },
            json=payload,
            timeout=15,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        status_code = getattr(
            getattr(error, "response", None),
            "status_code",
            None,
        )
        if isinstance(error, requests.Timeout):
            code = "resend_timeout"
            retryable = True
        elif status_code is not None:
            code = "resend_http_error"
            retryable = (
                status_code in {408, 429}
                or status_code >= 500
            )
        else:
            code = "resend_connection_error"
            retryable = True
        status = f" (HTTP {status_code})" if status_code else ""
        raise EmailServiceError(
            f"Resend email delivery failed{status}.",
            code=code,
            retryable=retryable,
        ) from error

    try:
        response_body = response.json()
    except ValueError as error:
        raise EmailServiceError(
            "Resend returned an invalid response.",
            code="resend_invalid_response",
            retryable=True,
        ) from error

    if (
        not isinstance(response_body, dict)
        or not isinstance(response_body.get("id"), str)
        or not response_body["id"].strip()
    ):
        raise EmailServiceError(
            "Resend response did not include a message ID.",
            code="resend_missing_message_id",
            retryable=True,
        )

    return response_body["id"]
