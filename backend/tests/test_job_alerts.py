import os
import unittest
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import test_bootstrap
import requests

with patch("dotenv.load_dotenv", return_value=None):
    from app import create_app
    from email_service import EmailServiceError, send_job_digest
    from job_alerts import JobAlertError, jobs_route, run_job_alerts
    from models import JobAlertDelivery, User, db


class TestJobAlerts(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "RATELIMIT_STORAGE_URI": "memory://",
            "DEMO_MODE": False,
        })
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()
        db.session.add(
            User(
                id=1,
                email="owner@example.test",
                password_hash="test-hash",
            )
        )
        db.session.commit()
        self.environment = patch.dict(os.environ, {
            "JOB_ALERTS_ENABLED": "true",
            "JOB_ALERT_RECIPIENT": "alerts@example.test",
            "RESEND_API_KEY": "test-resend-key",
            "JOB_ALERT_FROM": "JobPilot <alerts@example.test>",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    @staticmethod
    def make_job(
        job_id="adzuna-job-1",
        hours_ago=2,
        apply_url="https://example.test/jobs/1",
    ):
        return {
            "id": job_id,
            "title": "Data Analyst",
            "company": "Example Co",
            "location": "Bengaluru, India",
            "created": (
                datetime.now(timezone.utc)
                - timedelta(hours=hours_ago)
            ).isoformat(),
            "apply_url": apply_url,
            "source": "Adzuna",
        }

    @contextmanager
    def _provider_patches(
        self,
        jobs,
        greenhouse_jobs=(),
        *,
        adzuna_failure=None,
        greenhouse_failure=None,
    ):
        def adzuna_fetch(keyword="", location=""):
            result = (
                list(jobs)
                if location == "Bengaluru" and not adzuna_failure
                else []
            )
            jobs_route._record_provider_outcome(
                "adzuna",
                result,
                search_succeeded=not adzuna_failure,
                failure_reasons=(
                    (adzuna_failure,) if adzuna_failure else ()
                ),
            )
            return result

        def greenhouse_fetch(keyword="", location=""):
            result = (
                list(greenhouse_jobs)
                if not greenhouse_failure
                else []
            )
            jobs_route._record_provider_outcome(
                "greenhouse",
                result,
                search_succeeded=not greenhouse_failure,
                failure_reasons=(
                    (greenhouse_failure,)
                    if greenhouse_failure
                    else ()
                ),
            )
            return result

        with ExitStack() as stack:
            stack.enter_context(
                patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True)
            )
            stack.enter_context(patch("routes.jobs.ADZUNA_APP_ID", "test-id"))
            stack.enter_context(patch("routes.jobs.ADZUNA_APP_KEY", "test-key"))
            stack.enter_context(
                patch(
                    "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                    ["test-board"],
                )
            )
            adzuna_mock = stack.enter_context(
                patch(
                    "job_alerts.jobs_route.fetch_adzuna_jobs",
                    side_effect=adzuna_fetch,
                )
            )
            greenhouse_mock = stack.enter_context(
                patch(
                    "job_alerts.jobs_route.fetch_greenhouse_jobs",
                    side_effect=greenhouse_fetch,
                )
            )
            yield adzuna_mock, greenhouse_mock

    def test_accepted_job_is_not_alerted_again_on_later_runs(self):
        job = self.make_job()

        with (
            self._provider_patches([job]),
            patch(
                "job_alerts.send_job_digest",
                return_value="resend-message-1",
            ) as send_digest,
        ):
            first_result = run_job_alerts()
            second_result = run_job_alerts()

        self.assertEqual(first_result["accepted"], 1)
        self.assertEqual(first_result["claimed"], 1)
        self.assertEqual(second_result["accepted"], 0)
        send_digest.assert_called_once()
        delivery = JobAlertDelivery.query.one()
        self.assertEqual(delivery.status, "accepted")
        self.assertEqual(delivery.provider_message_id, "resend-message-1")
        self.assertIsNotNone(delivery.accepted_at)
        self.assertIsNone(delivery.claim_token)
        self.assertIsNone(delivery.lease_expires_at)

    def test_digest_includes_jobs_from_both_supported_providers(self):
        adzuna_job = self.make_job()
        greenhouse_job = self.make_job(
            job_id="greenhouse-board-job-2",
            apply_url="https://example.test/jobs/2",
        )
        greenhouse_job["title"] = "Analytics Engineer"
        greenhouse_job["source"] = "Greenhouse"
        with (
            self._provider_patches([adzuna_job], [greenhouse_job]),
            patch(
                "job_alerts.send_job_digest",
                return_value="resend-message-4",
            ) as send_digest,
        ):
            result = run_job_alerts()

        self.assertEqual(result["accepted"], 2)
        self.assertEqual(
            result["provider_status"]["adzuna"]["status"],
            "success",
        )
        self.assertEqual(
            result["provider_status"]["greenhouse"]["status"],
            "success",
        )
        deliveries = send_digest.call_args.args[1]
        self.assertEqual(
            {delivery.job_id for delivery in deliveries},
            {"adzuna-job-1", "greenhouse-board-job-2"},
        )

    def test_invalid_application_url_is_skipped_without_sending(self):
        jobs = [
            self.make_job(
                job_id="adzuna-missing-url",
                apply_url="",
            ),
            self.make_job(
                job_id="adzuna-unsafe-url",
                apply_url="javascript:alert(1)",
            ),
        ]
        with (
            self._provider_patches(jobs),
            patch("job_alerts.send_job_digest") as send_digest,
        ):
            result = run_job_alerts()

        self.assertEqual(result["skipped_invalid_url"], 2)
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(JobAlertDelivery.query.count(), 0)
        send_digest.assert_not_called()

    def test_jobs_older_than_24_hours_are_not_queued(self):
        job = self.make_job(hours_ago=25)
        with (
            self._provider_patches([job]),
            patch("job_alerts.send_job_digest") as send_digest,
        ):
            result = run_job_alerts()

        self.assertEqual(result["discovered"], 0)
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(JobAlertDelivery.query.count(), 0)
        send_digest.assert_not_called()

    def test_successful_empty_provider_results_are_reported(self):
        with (
            self._provider_patches([]),
            patch("job_alerts.send_job_digest") as send_digest,
        ):
            result = run_job_alerts()

        self.assertEqual(result["discovered"], 0)
        self.assertEqual(result["queued"], 0)
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(
            result["provider_status"],
            {
                "adzuna": {
                    "status": "success_empty",
                    "reason": "no_results",
                },
                "greenhouse": {
                    "status": "success_empty",
                    "reason": "no_results",
                },
            },
        )
        send_digest.assert_not_called()

    def test_all_configured_provider_failures_are_reported(self):
        with (
            self._provider_patches(
                [],
                adzuna_failure="timeout",
                greenhouse_failure="http_error",
            ),
            patch("job_alerts.send_job_digest") as send_digest,
        ):
            with self.assertRaisesRegex(
                JobAlertError,
                "All configured job providers failed",
            ):
                run_job_alerts()

        self.assertEqual(JobAlertDelivery.query.count(), 0)
        send_digest.assert_not_called()

    def test_unconfigured_providers_do_not_report_a_successful_empty_run(self):
        with (
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True),
            patch("routes.jobs.ADZUNA_APP_ID", ""),
            patch("routes.jobs.ADZUNA_APP_KEY", ""),
            patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
            patch("job_alerts.send_job_digest") as send_digest,
        ):
            with self.assertRaisesRegex(
                JobAlertError,
                "No job providers are configured",
            ):
                run_job_alerts()

        self.assertEqual(JobAlertDelivery.query.count(), 0)
        send_digest.assert_not_called()

    def test_partial_provider_failure_sends_successful_provider_results(self):
        greenhouse_job = self.make_job(
            job_id="greenhouse-partial-result",
        )
        greenhouse_job["source"] = "Greenhouse"
        with (
            self._provider_patches(
                [],
                [greenhouse_job],
                adzuna_failure="timeout",
            ),
            patch(
                "job_alerts.send_job_digest",
                return_value="resend-message-partial",
            ) as send_digest,
        ):
            result = run_job_alerts()

        self.assertEqual(result["accepted"], 1)
        self.assertEqual(
            result["provider_status"]["adzuna"]["status"],
            "failed",
        )
        self.assertEqual(
            result["provider_status"]["greenhouse"]["status"],
            "success",
        )
        self.assertEqual(
            send_digest.call_args.args[1][0].job_id,
            "greenhouse-partial-result",
        )

    def test_failed_delivery_retries_with_same_batch_idempotency_key(self):
        job = self.make_job()
        with (
            self._provider_patches([job]) as provider_fetchers,
            patch(
                "job_alerts.send_job_digest",
                side_effect=[
                    EmailServiceError(
                        "temporary delivery failure",
                        code="resend_timeout",
                        retryable=True,
                    ),
                    "resend-message-2",
                ],
            ) as send_digest,
        ):
            with self.assertRaises(JobAlertError):
                run_job_alerts()
            first_key = send_digest.call_args.args[2]
            delivery = JobAlertDelivery.query.one()
            self.assertEqual(delivery.status, "failed")
            self.assertEqual(delivery.last_error, "resend_timeout")
            self.assertEqual(delivery.attempt_count, 1)
            self.assertIsNotNone(delivery.next_attempt_at)
            delivery.next_attempt_at = (
                datetime.now(timezone.utc).replace(tzinfo=None)
                - timedelta(seconds=1)
            )
            db.session.commit()

            result = run_job_alerts()
            second_key = send_digest.call_args.args[2]

        self.assertEqual(result["accepted"], 1)
        self.assertEqual(first_key, second_key)
        self.assertEqual(send_digest.call_count, 2)
        self.assertEqual(provider_fetchers[0].call_count, 2)
        delivery = JobAlertDelivery.query.one()
        self.assertEqual(delivery.status, "accepted")
        self.assertEqual(delivery.attempt_count, 2)

    def test_expired_lease_is_reclaimed_with_same_idempotency_key(self):
        expired_at = (
            datetime.now(timezone.utc).replace(tzinfo=None)
            - timedelta(seconds=1)
        )
        delivery = JobAlertDelivery(
            user_id=1,
            recipient="alerts@example.test",
            job_id="expired-lease-job",
            title="Data Analyst",
            company="Example Co",
            posted_at="2026-12-01T10:00:00+00:00",
            apply_url="https://example.test/jobs/expired",
            status="claimed",
            batch_id="stable-expired-batch",
            claim_token="stale-claim-token",
            lease_expires_at=expired_at,
            attempt_count=1,
        )
        db.session.add(delivery)
        db.session.commit()

        with (
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True),
            patch(
                "job_alerts.send_job_digest",
                return_value="resend-message-expired",
            ) as send_digest,
        ):
            result = run_job_alerts()

        self.assertEqual(result["accepted"], 1)
        self.assertEqual(
            send_digest.call_args.args[2],
            "stable-expired-batch",
        )
        delivery = JobAlertDelivery.query.one()
        self.assertEqual(delivery.status, "accepted")
        self.assertEqual(delivery.attempt_count, 2)
        self.assertIsNone(delivery.claim_token)

    def test_permanent_resend_error_is_failed_without_automatic_retry(self):
        job = self.make_job()
        with (
            self._provider_patches([job]),
            patch(
                "job_alerts.send_job_digest",
                side_effect=EmailServiceError(
                    "permanent sender error",
                    code="resend_http_error",
                    retryable=False,
                ),
            ) as send_digest,
        ):
            with self.assertRaisesRegex(
                JobAlertError,
                "Automatic retry is disabled",
            ):
                run_job_alerts()

            second_result = run_job_alerts()

        delivery = JobAlertDelivery.query.one()
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.last_error, "resend_http_error")
        self.assertIsNone(delivery.next_attempt_at)
        self.assertIsNone(delivery.claim_token)
        self.assertEqual(second_result["claimed"], 0)
        send_digest.assert_called_once()

    def test_demo_mode_keeps_public_data_synthetic_and_alerts_explicit(self):
        self.app.config["DEMO_MODE"] = True
        with (
            self._provider_patches([self.make_job()]),
            patch(
                "job_alerts.send_job_digest",
                return_value="resend-message-demo-policy",
            ),
        ):
            result = run_job_alerts()

        self.assertEqual(result["accepted"], 1)
        demo_jobs = self.app.test_client().get("/api/demo/jobs/").get_json()
        self.assertTrue(all(job["source"] == "Demo" for job in demo_jobs))
        self.assertEqual(JobAlertDelivery.query.count(), 1)

        with patch.dict(os.environ, {"JOB_ALERTS_ENABLED": "false"}):
            with self.assertRaisesRegex(JobAlertError, "disabled"):
                run_job_alerts()

    def test_resend_request_is_mocked_and_uses_stable_idempotency_key(self):
        delivery = JobAlertDelivery(
            user_id=1,
            title="<Analyst>",
            company="Example & Co",
            location="Bengaluru",
            posted_at="2026-12-01T10:00:00+00:00",
            apply_url="https://example.test/jobs/1",
        )
        response = Mock()
        response.json.return_value = {"id": "resend-message-3"}

        with patch(
            "email_service.requests.post",
            return_value=response,
        ) as post:
            message_id = send_job_digest(
                "alerts@example.test",
                [delivery],
                "stable-batch-id",
            )

        self.assertEqual(message_id, "resend-message-3")
        post.assert_called_once()
        request = post.call_args.kwargs
        self.assertEqual(
            request["headers"]["Idempotency-Key"],
            "stable-batch-id",
        )
        self.assertIn("&lt;Analyst&gt;", request["json"]["html"])
        self.assertIn(
            "https://example.test/jobs/1",
            request["json"]["text"],
        )

    def test_resend_timeout_and_http_error_are_classified_safely(self):
        with patch(
            "email_service.requests.post",
            side_effect=requests.Timeout("private timeout detail"),
        ):
            with self.assertRaises(EmailServiceError) as timeout_error:
                send_job_digest(
                    "alerts@example.test",
                    [],
                    "stable-timeout-key",
                )

        self.assertEqual(timeout_error.exception.code, "resend_timeout")
        self.assertTrue(timeout_error.exception.retryable)
        self.assertNotIn(
            "private timeout detail",
            str(timeout_error.exception),
        )

        error_response = Mock(status_code=400)
        http_error = requests.HTTPError(
            "private response body",
            response=error_response,
        )
        with patch(
            "email_service.requests.post",
            side_effect=http_error,
        ):
            with self.assertRaises(EmailServiceError) as response_error:
                send_job_digest(
                    "alerts@example.test",
                    [],
                    "stable-http-error-key",
                )

        self.assertEqual(
            response_error.exception.code,
            "resend_http_error",
        )
        self.assertFalse(response_error.exception.retryable)
        self.assertNotIn(
            "private response body",
            str(response_error.exception),
        )

    def test_claimed_delivery_transitions_to_accepted_after_resend_accepts(self):
        job = self.make_job()

        def accept_after_claim(recipient, deliveries, idempotency_key):
            delivery = JobAlertDelivery.query.one()
            self.assertEqual(delivery.status, "claimed")
            self.assertIsNotNone(delivery.claim_token)
            self.assertIsNotNone(delivery.lease_expires_at)
            self.assertEqual(delivery.attempt_count, 1)
            return "resend-message-transition"

        with (
            self._provider_patches([job]),
            patch(
                "job_alerts.send_job_digest",
                side_effect=accept_after_claim,
            ),
        ):
            result = run_job_alerts()

        delivery = JobAlertDelivery.query.one()
        self.assertEqual(delivery.status, "accepted")
        self.assertEqual(result["accepted"], 1)
        self.assertIsNotNone(delivery.accepted_at)
        self.assertIsNone(delivery.delivered_at)

    def test_rank_alert_jobs_puts_best_match_first(self):
        from job_alerts import _rank_alert_jobs

        jobs = [
           {"id": "a", "skills": ["Excel"], "experience": "Fresher"},
           {"id": "b", "skills": ["Python", "SQL"], "experience": "Experience required"},
           {"id": "c", "skills": ["Python", "Spark"], "experience": "Experience required"},
        ]
        ranked = _rank_alert_jobs(jobs, ["python", "sql"])
        assert [job["id"] for job in ranked] == ["b", "c", "a"]
        assert ranked[0]["match_score"] == 100




if __name__ == "__main__":
    unittest.main()
