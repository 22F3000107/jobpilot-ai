import io
import logging
import unittest
import uuid
from contextlib import redirect_stdout
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from urllib.parse import quote

import requests

import test_bootstrap

_TEST_IMPORT_ENV = {
    "JOBPILOT_ENV": "development",
    "DATABASE_URL": "sqlite://",
    "ADZUNA_APP_ID": "",
    "ADZUNA_APP_KEY": "",
    "GREENHOUSE_BOARD_TOKENS": "",
    "JOB_PROVIDER_DISCOVERY_ENABLED": "false",
}


def _test_import_getenv(name, default=None):
    return _TEST_IMPORT_ENV.get(name, default)


with (
    patch("dotenv.load_dotenv", return_value=None),
    patch("os.getenv", side_effect=_test_import_getenv),
):
    from app import app
    from routes import jobs
    from routes.jobs import fetch_adzuna_jobs, fetch_greenhouse_jobs


class TestProviderResponseValidation(unittest.TestCase):
    @staticmethod
    def _restore_cache(cache, previous):
        cache.clear()
        cache.update(previous)

    def setUp(self):
        self.provider_discovery_enabled = (
            jobs.PROVIDER_DISCOVERY_ENABLED
        )
        self.addCleanup(
            setattr,
            jobs,
            "PROVIDER_DISCOVERY_ENABLED",
            self.provider_discovery_enabled,
        )
        for cache in (
            jobs.ADZUNA_CACHE,
            jobs.GREENHOUSE_CACHE,
            jobs.GREENHOUSE_BOARD_CACHE,
            jobs.GREENHOUSE_DETAIL_CACHE,
        ):
            previous = cache.copy()
            self.addCleanup(self._restore_cache, cache, previous)
            cache.clear()
        jobs.PROVIDER_DISCOVERY_ENABLED = True
        self.client = app.test_client()
        self.client.environ_base["REMOTE_ADDR"] = f"test-{uuid.uuid4()}"

    def make_response(self, payload):
        response = Mock()
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        return response

    def make_adzuna_listing(self, job_id="job-123"):
        return {
            "id": job_id,
            "title": "Data Analyst",
            "company": {"display_name": "Example Co"},
            "location": {"display_name": "Bengaluru, India"},
            "description": "Analyze data with SQL.",
            "created": datetime.now(timezone.utc).isoformat(),
            "redirect_url": "https://example.test/jobs/123",
        }

    def make_greenhouse_listing(self, job_id=123):
        return {
            "id": job_id,
            "title": "Data Analyst",
            "location": {"name": "Bengaluru, India"},
            "content": "Analyze data with SQL.",
            "absolute_url": "https://example.test/jobs/123",
        }

    def make_greenhouse_detail(self):
        return {
            "title": "Data Analyst",
            "location": {"name": "Bengaluru, India"},
            "first_published": datetime.now(timezone.utc).isoformat(),
            "content": "Analyze data with SQL.",
            "absolute_url": "https://example.test/jobs/123",
        }

    def test_adzuna_rejects_malformed_response_structures(self):
        malformed_payloads = (
            [],
            {},
            {"results": None},
            {"results": "not-a-list"},
        )

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
        ):
            for payload in malformed_payloads:
                with self.subTest(payload=payload):
                    response = self.make_response(payload)
                    with patch(
                        "routes.jobs.requests.get",
                        return_value=response,
                    ):
                        self.assertEqual(
                            fetch_adzuna_jobs(
                                "data analyst",
                                "Bengaluru",
                            ),
                            [],
                        )

                    self.assertNotIn(
                        ("data analyst", "bengaluru"),
                        jobs.ADZUNA_CACHE,
                    )

    def test_adzuna_rejects_invalid_listing_entries_and_ids(self):
        invalid_listings = [
            None,
            [],
            {},
            {"id": None, "title": "Data Analyst"},
            {"title": "Data Analyst"},
            {"id": "", "title": "Data Analyst"},
            {"id": "  ", "title": "Data Analyst"},
            {"id": True, "title": "Data Analyst"},
            {"id": 0, "title": "Data Analyst"},
            {"id": -4, "title": "Data Analyst"},
            {"id": 12.5, "title": "Data Analyst"},
            {"id": ["bad"], "title": "Data Analyst"},
            {"id": "bad-title", "title": []},
            {
                "id": "bad-company",
                "title": "Data Analyst",
                "company": [],
            },
            {
                "id": "bad-company-name",
                "title": "Data Analyst",
                "company": {"display_name": []},
            },
        ]
        payload = {
            "results": invalid_listings
            + [self.make_adzuna_listing("  valid-job-1  ")],
        }

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
            patch(
                "routes.jobs.requests.get",
                return_value=self.make_response(payload),
            ),
        ):
            result = fetch_adzuna_jobs("data analyst", "Bengaluru")

        self.assertEqual([job["id"] for job in result], [
            "adzuna-valid-job-1",
        ])
        self.assertNotIn("adzuna-None", [job["id"] for job in result])

    def test_adzuna_preserves_valid_redirect_url(self):
        redirect_url = "https://example.test/jobs/123"
        listing = self.make_adzuna_listing()
        listing["redirect_url"] = redirect_url

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
            patch(
                "routes.jobs.requests.get",
                return_value=self.make_response({"results": [listing]}),
            ),
        ):
            result = fetch_adzuna_jobs("valid redirect", "Bengaluru")

        self.assertEqual(result[0]["apply_url"], redirect_url)

    def test_adzuna_missing_or_unsafe_redirect_url_is_empty(self):
        for redirect_url in (
            None,
            "javascript:alert(1)",
            "https://example.test:invalid/apply",
            "https://bad host.example/apply",
        ):
            with self.subTest(redirect_url=redirect_url):
                jobs.ADZUNA_CACHE.clear()
                listing = self.make_adzuna_listing()
                listing["redirect_url"] = redirect_url

                with (
                    patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
                    patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
                    patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
                    patch(
                        "routes.jobs.requests.get",
                        return_value=self.make_response({
                            "results": [listing],
                        }),
                    ),
                ):
                    result = fetch_adzuna_jobs(
                        "missing or unsafe redirect",
                        "Bengaluru",
                    )

                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["apply_url"], "")

    def test_missing_configuration_is_reported_without_requesting_providers(self):
        with (
            patch("routes.jobs.ADZUNA_APP_ID", "   "),
            patch("routes.jobs.ADZUNA_APP_KEY", ""),
            patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
            patch(
                "routes.jobs.requests.get",
                side_effect=AssertionError("Unexpected provider request"),
            ) as request_get,
        ):
            jobs_response = self.client.get(
                "/api/jobs/?keyword=Data%20Analyst"
            )
            adzuna_response = self.client.get(
                "/api/jobs/external?keyword=Data%20Analyst"
            )

        expected_status = {
            "adzuna": {
                "status": "unavailable",
                "reason": "missing_credentials",
            },
            "greenhouse": {
                "status": "unavailable",
                "reason": "missing_board_configuration",
            },
        }
        self.assertEqual(jobs_response.status_code, 200)
        self.assertEqual(
            jobs_response.get_json()["provider_status"],
            expected_status,
        )
        self.assertEqual(adzuna_response.status_code, 200)
        self.assertEqual(
            adzuna_response.get_json()["provider_status"],
            {"adzuna": expected_status["adzuna"]},
        )
        self.assertNotIn("test-id", jobs_response.get_data(as_text=True))
        request_get.assert_not_called()

    def test_adzuna_credentials_are_not_in_logs_or_api_response(self):
        app_id = "test-credential-id-secret"
        app_key = "test-credential-key-secret"
        response = self.make_response({
            "results": [self.make_adzuna_listing()],
        })
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.INFO)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", app_id),
                patch("routes.jobs.ADZUNA_APP_KEY", app_key),
                patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
                patch(
                    "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                    True,
                ),
                patch(
                    "routes.jobs.requests.get",
                    return_value=response,
                ) as request_get,
                redirect_stdout(output),
            ):
                api_response = self.client.get(
                    "/api/jobs/?keyword=Data%20Analyst&days=7"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        response_body = api_response.get_data(as_text=True)
        log_output = logs.getvalue() + output.getvalue()
        for secret in (app_id, app_key):
            self.assertNotIn(secret, response_body)
            self.assertNotIn(secret, log_output)

        self.assertEqual(api_response.status_code, 200)
        self.assertEqual(
            api_response.get_json()["jobs"][0]["id"],
            "adzuna-job-123",
        )
        request_params = request_get.call_args.kwargs["params"]
        self.assertEqual(request_params["app_id"], app_id)
        self.assertEqual(request_params["app_key"], app_key)

    def test_adzuna_credentials_are_redacted_from_jobs_cache_and_diagnostics(
        self,
    ):
        app_id = "42"
        app_key = "synthetic/ad-zuna+key?x=3&y=5"
        listing = self.make_adzuna_listing()
        listing.update({
            "title": "Data Analyst",
            "company": {
                "display_name": "North 42 Analytics",
            },
            "location": {
                "display_name": "Bengaluru 42, India",
            },
            "description": (
                "Work with a team of 42 analysts. "
                f'API_KEY="{app_key}".'
            ),
            "redirect_url": (
                "https://example.test/jobs/123?"
                f"app-id={app_id}&APP%5fKEY={quote(app_key, safe='')}"
                "&page=42&campaign=summer"
            ),
            "credentials": {"app_key": app_key},
        })
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.INFO)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", app_id),
                patch("routes.jobs.ADZUNA_APP_KEY", app_key),
                patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
                patch(
                    "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                    True,
                ),
                patch(
                    "routes.jobs.requests.get",
                    return_value=self.make_response({
                        "results": [listing],
                    }),
                ) as request_get,
                redirect_stdout(output),
            ):
                api_response = self.client.get(
                    "/api/jobs/external?keyword=Data%20Analyst"
                )
                cached_response = self.client.get(
                    "/api/jobs/external?keyword=Data%20Analyst"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        body = api_response.get_json()
        job = body["jobs"][0]
        response_text = api_response.get_data(as_text=True)
        cached_text = cached_response.get_data(as_text=True)
        cache_output = repr(jobs.ADZUNA_CACHE)
        log_output = logs.getvalue() + output.getvalue()
        self.assertEqual(api_response.status_code, 200)
        self.assertEqual(job["title"], "Data Analyst")
        self.assertEqual(job["id"], "adzuna-job-123")
        self.assertEqual(job["company"], "North 42 Analytics")
        self.assertEqual(job["location"], "Bengaluru 42, India")
        self.assertIn("team of 42 analysts", job["description"])
        self.assertIn(
            f'API_KEY="{jobs.PROVIDER_SECRET_REDACTION}"',
            job["description"],
        )
        self.assertIn(
            f"app-id={jobs.PROVIDER_SECRET_REDACTION}",
            job["apply_url"],
        )
        self.assertIn(
            f"APP%5fKEY={jobs.PROVIDER_SECRET_REDACTION}",
            job["apply_url"],
        )
        self.assertIn("page=42", job["apply_url"])
        self.assertIn("campaign=summer", job["apply_url"])
        self.assertNotIn("app-id=42", job["apply_url"])
        self.assertEqual(request_get.call_count, 1)
        for text in (response_text, cached_text, cache_output, log_output):
            self.assertNotIn(app_key, text)
            self.assertNotIn(quote(app_key, safe=""), text)
            self.assertNotIn("app-id=42", text)

    def test_adzuna_credential_used_as_search_term_is_not_cached_or_sent(
        self,
    ):
        app_id = "42"
        app_key = "synthetic/ad-zuna+key?x=3&y=5"
        response = self.make_response({"results": []})

        with (
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True),
            patch("routes.jobs.ADZUNA_APP_ID", app_id),
            patch("routes.jobs.ADZUNA_APP_KEY", app_key),
            patch(
                "routes.jobs.requests.get",
                return_value=response,
            ) as request_get,
        ):
            result = fetch_adzuna_jobs(
                keyword=app_key,
                location="Bengaluru",
            )

        request_params = request_get.call_args.kwargs["params"]
        self.assertEqual(result, [])
        self.assertEqual(
            request_params["what"],
            jobs.PROVIDER_SECRET_REDACTION,
        )
        self.assertIn(
            (jobs.PROVIDER_SECRET_REDACTION.lower(), "bengaluru"),
            jobs.ADZUNA_CACHE,
        )
        self.assertNotIn(app_key, repr(jobs.ADZUNA_CACHE))

    def test_adzuna_rejects_ids_colliding_with_configured_credentials(self):
        app_id = "synthetic-adzuna-app-id-85c1"
        app_key = "synthetic/ad-zuna+key?x=3&y=5"
        copied_identifier = self.make_adzuna_listing(
            "safe-job-with-copied-identifier"
        )
        copied_identifier["provider_job_id"] = app_key
        payload = {
            "results": [
                self.make_adzuna_listing(app_key),
                self.make_adzuna_listing(quote(app_key, safe="")),
                self.make_adzuna_listing(
                    f"job-prefix-{app_key}-suffix"
                ),
                self.make_adzuna_listing(app_id),
                copied_identifier,
                self.make_adzuna_listing("safe-job-123"),
            ],
        }
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.INFO)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", app_id),
                patch("routes.jobs.ADZUNA_APP_KEY", app_key),
                patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
                patch(
                    "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                    True,
                ),
                patch(
                    "routes.jobs.requests.get",
                    return_value=self.make_response(payload),
                ) as request_get,
                redirect_stdout(output),
            ):
                response = self.client.get(
                    "/api/jobs/external?keyword=Data%20Analyst"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        body = response.get_json()
        response_text = response.get_data(as_text=True)
        cache_output = repr(jobs.ADZUNA_CACHE)
        log_output = logs.getvalue() + output.getvalue()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [job["id"] for job in body["jobs"]],
            ["adzuna-safe-job-123"],
        )
        self.assertEqual(
            body["provider_status"]["adzuna"],
            {
                "status": "partial_failure",
                "reason": "credential_collision",
            },
        )
        self.assertIn("credential_collision", log_output)
        self.assertEqual(request_get.call_count, 1)
        for value in (app_id, app_key):
            self.assertNotIn(value, response_text)
            self.assertNotIn(value, cache_output)
            self.assertNotIn(value, log_output)

    def test_greenhouse_redacts_adzuna_credentials_from_api_and_caches(
        self,
    ):
        app_id = "42"
        app_key = "synthetic/ad-zuna+key?x=3&y=5"
        board_response = self.make_response({
            "jobs": [{
                "id": "job-987",
                "title": "Data Analyst",
                "location": {"name": "Bengaluru, India"},
                "content": (
                    "Work with 42 analysts. "
                    "Legacy note: synthetic-ad-zuna key."
                ),
                "absolute_url": (
                    "https://example.test/jobs/123?"
                    f"APP%5fKEY={quote(app_key, safe='')}"
                    f"&app-id={app_id}&campaign=42"
                ),
            }],
        })
        detail_response = self.make_response({
            "title": "Data Analyst",
            "location": {"name": "Bengaluru, India"},
            "first_published": datetime.now(timezone.utc).isoformat(),
            "content": (
                "Work with 42 analysts. "
                f'API_KEY="{app_key}".'
            ),
            "absolute_url": (
                "https://example.test/jobs/123?"
                f"appKey={quote(app_key, safe='')}"
                f"&app_id={app_id}&campaign=42"
            ),
        })
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.INFO)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", app_id),
                patch("routes.jobs.ADZUNA_APP_KEY", app_key),
                patch(
                    "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                    ["test-board"],
                ),
                patch(
                    "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                    True,
                ),
                patch(
                    "routes.jobs.requests.get",
                    side_effect=[
                        self.make_response({"results": []}),
                        board_response,
                        detail_response,
                    ],
                ) as request_get,
                redirect_stdout(output),
            ):
                api_response = self.client.get(
                    "/api/jobs/?keyword=Data%20Analyst&days=7"
                )
                cached_response = self.client.get(
                    "/api/jobs/?keyword=Data%20Analyst&days=7"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        body = api_response.get_json()
        job = body["jobs"][0]
        response_text = api_response.get_data(as_text=True)
        cached_text = cached_response.get_data(as_text=True)
        cache_output = repr((
            jobs.GREENHOUSE_CACHE,
            jobs.GREENHOUSE_BOARD_CACHE,
            jobs.GREENHOUSE_DETAIL_CACHE,
        ))
        log_output = logs.getvalue() + output.getvalue()
        self.assertEqual(api_response.status_code, 200)
        self.assertEqual(job["source"], "Greenhouse")
        self.assertEqual(job["company"], "test-board")
        self.assertEqual(job["id"], "greenhouse-test-board-job-987")
        self.assertEqual(job["title"], "Data Analyst")
        self.assertIn("42 analysts", job["description"])
        self.assertIn(
            f'API_KEY="{jobs.PROVIDER_SECRET_REDACTION}"',
            job["description"],
        )
        self.assertIn(
            f"appKey={jobs.PROVIDER_SECRET_REDACTION}",
            job["apply_url"],
        )
        self.assertIn("campaign=42", job["apply_url"])
        self.assertNotIn("app_id=42", job["apply_url"])
        self.assertIn(
            "Legacy note: synthetic-ad-zuna key.",
            repr(jobs.GREENHOUSE_BOARD_CACHE),
        )
        self.assertEqual(request_get.call_count, 3)
        self.assertEqual(
            request_get.call_args_list[2].args[0],
            (
                "https://boards-api.greenhouse.io/v1/boards/"
                "test-board/jobs/job-987"
            ),
        )
        for text in (
            response_text,
            cached_text,
            cache_output,
            log_output,
        ):
            self.assertNotIn(app_key, text)
            self.assertNotIn(quote(app_key, safe=""), text)
            self.assertNotIn("app_id=42", text)

    def test_greenhouse_rejects_colliding_job_ids_before_detail_requests(
        self,
    ):
        app_id = "synthetic-adzuna-app-id-71d2"
        app_key = "synthetic-greenhouse-id-credential"
        safe_job_id = "greenhouse-job-987"
        board_response = self.make_response({
            "jobs": [
                self.make_greenhouse_listing(app_key),
                self.make_greenhouse_listing(safe_job_id),
            ],
        })
        detail_response = self.make_response(
            self.make_greenhouse_detail()
        )
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.INFO)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", app_id),
                patch("routes.jobs.ADZUNA_APP_KEY", app_key),
                patch(
                    "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                    ["test-public-board"],
                ),
                patch(
                    "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                    True,
                ),
                patch(
                    "routes.jobs.requests.get",
                    side_effect=[
                        self.make_response({"results": []}),
                        board_response,
                        detail_response,
                    ],
                ) as request_get,
                redirect_stdout(output),
            ):
                response = self.client.get(
                    "/api/jobs/?keyword=Data%20Analyst&days=7"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        body = response.get_json()
        response_text = response.get_data(as_text=True)
        cache_output = repr((
            jobs.GREENHOUSE_CACHE,
            jobs.GREENHOUSE_BOARD_CACHE,
            jobs.GREENHOUSE_DETAIL_CACHE,
        ))
        log_output = logs.getvalue() + output.getvalue()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [job["id"] for job in body["jobs"]],
            [f"greenhouse-test-public-board-{safe_job_id}"],
        )
        self.assertEqual(
            body["provider_status"]["greenhouse"],
            {
                "status": "partial_failure",
                "reason": "credential_collision",
            },
        )
        self.assertIn("credential_collision", log_output)
        self.assertEqual(request_get.call_count, 3)
        self.assertEqual(
            request_get.call_args_list[2].args[0],
            (
                "https://boards-api.greenhouse.io/v1/boards/"
                f"test-public-board/jobs/{safe_job_id}"
            ),
        )
        for value in (app_id, app_key):
            self.assertNotIn(value, response_text)
            self.assertNotIn(value, cache_output)
            self.assertNotIn(value, log_output)

    def test_greenhouse_does_not_cache_colliding_detail_identifiers(self):
        app_id = "synthetic-adzuna-app-id-54b3"
        app_key = "synthetic-greenhouse-detail-credential"
        detail_payload = self.make_greenhouse_detail()
        detail_payload["provider_job_id"] = app_key
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.INFO)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", app_id),
                patch("routes.jobs.ADZUNA_APP_KEY", app_key),
                patch(
                    "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                    ["test-public-board"],
                ),
                patch(
                    "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                    True,
                ),
                patch(
                    "routes.jobs.requests.get",
                    side_effect=[
                        self.make_response({"results": []}),
                        self.make_response({
                            "jobs": [
                                self.make_greenhouse_listing(
                                    "safe-greenhouse-job"
                                ),
                            ],
                        }),
                        self.make_response(detail_payload),
                    ],
                ) as request_get,
                redirect_stdout(output),
            ):
                response = self.client.get(
                    "/api/jobs/?keyword=Data%20Analyst&days=7"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        body_text = response.get_data(as_text=True)
        cache_output = repr((
            jobs.GREENHOUSE_CACHE,
            jobs.GREENHOUSE_BOARD_CACHE,
            jobs.GREENHOUSE_DETAIL_CACHE,
        ))
        log_output = logs.getvalue() + output.getvalue()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["jobs"], [])
        self.assertEqual(
            response.get_json()["provider_status"]["greenhouse"],
            {
                "status": "failed",
                "reason": "credential_collision",
            },
        )
        self.assertEqual(request_get.call_count, 3)
        self.assertEqual(jobs.GREENHOUSE_DETAIL_CACHE, {})
        self.assertIn("credential_collision", log_output)
        for value in (app_id, app_key):
            self.assertNotIn(value, body_text)
            self.assertNotIn(value, cache_output)
            self.assertNotIn(value, log_output)

    def test_adzuna_success_is_preserved_when_greenhouse_fails(self):
        adzuna_response = self.make_response({
            "results": [self.make_adzuna_listing()],
        })

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    adzuna_response,
                    requests.Timeout("sensitive timeout detail"),
                ],
            ),
        ):
            response = self.client.get(
                "/api/jobs/?keyword=Data%20Analyst&days=1"
            )

        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(body["jobs"]), 1)
        self.assertEqual(
            body["provider_status"],
            {
                "adzuna": {
                    "status": "success",
                    "reason": "results_available",
                },
                "greenhouse": {
                    "status": "failed",
                    "reason": "timeout",
                },
            },
        )

    def test_greenhouse_success_is_preserved_when_adzuna_fails(self):
        board_response = self.make_response({
            "jobs": [self.make_greenhouse_listing()],
        })
        detail_response = self.make_response(
            self.make_greenhouse_detail()
        )

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    requests.HTTPError("sensitive response content"),
                    board_response,
                    detail_response,
                ],
            ),
        ):
            response = self.client.get(
                "/api/jobs/?keyword=Data%20Analyst&days=1"
            )

        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [job["source"] for job in body["jobs"]],
            ["Greenhouse"],
        )
        self.assertEqual(
            body["provider_status"],
            {
                "adzuna": {
                    "status": "failed",
                    "reason": "http_error",
                },
                "greenhouse": {
                    "status": "success",
                    "reason": "results_available",
                },
            },
        )

    def test_both_provider_failures_are_reported_without_sensitive_details(self):
        secret_details = "API_KEY=mock-secret HTTP response body"
        logs = io.StringIO()
        output = io.StringIO()
        handler = logging.StreamHandler(logs)
        provider_logger = logging.getLogger("routes.jobs")
        original_log_level = provider_logger.level
        provider_logger.setLevel(logging.WARNING)
        provider_logger.addHandler(handler)

        try:
            with (
                patch("routes.jobs.ADZUNA_APP_ID", "test-id-secret"),
                patch("routes.jobs.ADZUNA_APP_KEY", "test-key-secret"),
                patch(
                    "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                    ["test-board"],
                ),
                patch(
                    "routes.jobs.requests.get",
                    side_effect=[
                        requests.HTTPError(secret_details),
                        requests.Timeout(secret_details),
                    ],
                ),
                redirect_stdout(output),
            ):
                response = self.client.get(
                    "/api/jobs/?keyword=Data%20Analyst&days=1"
                )
        finally:
            provider_logger.removeHandler(handler)
            provider_logger.setLevel(original_log_level)

        body_text = response.get_data(as_text=True)
        log_output = logs.getvalue() + output.getvalue()
        self.assertEqual(response.status_code, 200)
        for secret in (
            "test-id-secret",
            "test-key-secret",
            secret_details,
        ):
            self.assertNotIn(secret, body_text)
            self.assertNotIn(secret, log_output)

        body = response.get_json()
        self.assertEqual(body["jobs"], [])
        self.assertEqual(
            {
                provider: body["provider_status"][provider]["status"]
                for provider in ("adzuna", "greenhouse")
            },
            {
                "adzuna": "failed",
                "greenhouse": "failed",
            },
        )
        self.assertEqual(
            body["provider_status"]["adzuna"]["reason"],
            "http_error",
        )
        self.assertEqual(
            body["provider_status"]["greenhouse"]["reason"],
            "timeout",
        )

    def test_successful_empty_provider_searches_are_reported(self):
        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    self.make_response({"results": []}),
                    self.make_response({"jobs": []}),
                ],
            ),
        ):
            response = self.client.get(
                "/api/jobs/?keyword=Data%20Analyst&days=1"
            )

        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["jobs"], [])
        self.assertEqual(body["message"], (
            "No matching jobs found in the selected time period."
        ))
        self.assertEqual(
            body["provider_status"],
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

    def test_one_missing_provider_configuration_does_not_hide_other_results(self):
        adzuna_response = self.make_response({
            "results": [self.make_adzuna_listing()],
        })

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.GREENHOUSE_BOARD_TOKENS", []),
            patch(
                "routes.jobs.requests.get",
                return_value=adzuna_response,
            ),
        ):
            response = self.client.get(
                "/api/jobs/?keyword=Data%20Analyst&days=1"
            )

        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(body["jobs"]), 1)
        self.assertEqual(
            body["provider_status"]["adzuna"]["status"],
            "success",
        )
        self.assertEqual(
            body["provider_status"]["greenhouse"],
            {
                "status": "unavailable",
                "reason": "missing_board_configuration",
            },
        )

    def test_malformed_provider_responses_are_reported_safely(self):
        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    self.make_response([]),
                    self.make_response([]),
                ],
            ),
        ):
            response = self.client.get(
                "/api/jobs/?keyword=Data%20Analyst&days=1"
            )

        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["jobs"], [])
        for provider in ("adzuna", "greenhouse"):
            self.assertEqual(
                body["provider_status"][provider],
                {
                    "status": "failed",
                    "reason": "malformed_response",
                },
            )

    def test_greenhouse_rejects_malformed_board_response_structures(self):
        malformed_payloads = (
            [],
            {},
            {"jobs": None},
            {"jobs": "not-a-list"},
        )

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["test-board"],
        ):
            for payload in malformed_payloads:
                with self.subTest(payload=payload):
                    for cache in (
                        jobs.GREENHOUSE_CACHE,
                        jobs.GREENHOUSE_BOARD_CACHE,
                        jobs.GREENHOUSE_DETAIL_CACHE,
                    ):
                        cache.clear()
                    with patch(
                        "routes.jobs.requests.get",
                        return_value=self.make_response(payload),
                    ):
                        self.assertEqual(
                            fetch_greenhouse_jobs("", "Bengaluru"),
                            [],
                        )
                    self.assertNotIn(
                        ("", "bengaluru"),
                        jobs.GREENHOUSE_CACHE,
                    )
                    self.assertNotIn(
                        "test-board",
                        jobs.GREENHOUSE_BOARD_CACHE,
                    )

    def test_greenhouse_skips_malformed_listings_and_details(self):
        listing = self.make_greenhouse_listing()
        board_response = self.make_response({
            "jobs": [
                None,
                {"id": None, "title": "Data Analyst"},
                listing,
            ],
        })
        detail_response = self.make_response(
            self.make_greenhouse_detail()
        )

        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[board_response, detail_response],
            ),
        ):
            result = fetch_greenhouse_jobs("", "Bengaluru")

        self.assertEqual(len(result), 1)
        self.assertEqual(
            result[0]["id"],
            "greenhouse-test-board-123",
        )

        malformed_details = (
            [],
            {"location": "not-a-mapping"},
            {"title": []},
            {"content": {}},
            {"absolute_url": 123},
            {"first_published": 123},
        )
        for details in malformed_details:
            with self.subTest(details=details):
                for cache in (
                    jobs.GREENHOUSE_CACHE,
                    jobs.GREENHOUSE_BOARD_CACHE,
                    jobs.GREENHOUSE_DETAIL_CACHE,
                ):
                    cache.clear()
                board_response = self.make_response({
                    "jobs": [listing],
                })
                with (
                    patch(
                        "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                        ["test-board"],
                    ),
                    patch(
                        "routes.jobs.requests.get",
                        side_effect=[
                            board_response,
                            self.make_response(details),
                        ],
                    ),
                ):
                    self.assertEqual(
                        fetch_greenhouse_jobs("", "Bengaluru"),
                        [],
                    )
                self.assertNotIn(
                    ("test-board", "123"),
                    jobs.GREENHOUSE_DETAIL_CACHE,
                )

    def test_greenhouse_preserves_absolute_application_url(self):
        absolute_url = "https://example.test/jobs/123"

        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    self.make_response({
                        "jobs": [self.make_greenhouse_listing()],
                    }),
                    self.make_response({
                        **self.make_greenhouse_detail(),
                        "absolute_url": absolute_url,
                    }),
                ],
            ),
        ):
            result = fetch_greenhouse_jobs("", "Bengaluru")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["apply_url"], absolute_url)

    def test_all_greenhouse_boards_failing_does_not_cache_result(self):
        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["board-one", "board-two"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=requests.RequestException(
                    "synthetic provider failure"
                ),
            ),
        ):
            self.assertEqual(
                fetch_greenhouse_jobs("data analyst", "Bengaluru"),
                [],
            )

        self.assertNotIn(
            ("data analyst", "bengaluru"),
            jobs.GREENHOUSE_CACHE,
        )

    def test_all_greenhouse_detail_requests_failing_does_not_cache_result(self):
        board_response = self.make_response({
            "jobs": [self.make_greenhouse_listing()],
        })

        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    board_response,
                    requests.RequestException("synthetic detail failure"),
                ],
            ),
        ):
            self.assertEqual(
                fetch_greenhouse_jobs("data analyst", "Bengaluru"),
                [],
            )

        self.assertIn("test-board", jobs.GREENHOUSE_BOARD_CACHE)
        self.assertNotIn(
            ("data analyst", "bengaluru"),
            jobs.GREENHOUSE_CACHE,
        )

    def test_partial_greenhouse_detail_failure_caches_successful_jobs(self):
        first_listing = self.make_greenhouse_listing(123)
        second_listing = self.make_greenhouse_listing(124)
        board_response = self.make_response({
            "jobs": [first_listing, second_listing],
        })
        detail_response = self.make_response(
            self.make_greenhouse_detail()
        )

        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    board_response,
                    detail_response,
                    requests.RequestException("synthetic detail failure"),
                ],
            ),
        ):
            result = fetch_greenhouse_jobs(
                "data analyst",
                "Bengaluru",
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["id"], "greenhouse-test-board-123")
        self.assertEqual(
            jobs.GREENHOUSE_CACHE[
                ("data analyst", "bengaluru")
            ]["jobs"],
            result,
        )

    def test_successful_empty_greenhouse_result_remains_cacheable(self):
        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                return_value=self.make_response({"jobs": []}),
            ),
        ):
            self.assertEqual(
                fetch_greenhouse_jobs("data analyst", "Bengaluru"),
                [],
            )

        self.assertIn(
            ("data analyst", "bengaluru"),
            jobs.GREENHOUSE_CACHE,
        )

    def test_partial_greenhouse_success_and_legitimate_empty_are_cached(self):
        empty_success = self.make_response({"jobs": []})

        with (
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["board-one", "board-two"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=[
                    requests.RequestException("synthetic failure"),
                    empty_success,
                ],
            ),
        ):
            self.assertEqual(
                fetch_greenhouse_jobs("data analyst", "Bengaluru"),
                [],
            )

        self.assertIn(
            ("data analyst", "bengaluru"),
            jobs.GREENHOUSE_CACHE,
        )
        self.assertIn("board-two", jobs.GREENHOUSE_BOARD_CACHE)


if __name__ == "__main__":
    unittest.main()
