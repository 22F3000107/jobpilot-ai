import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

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
    from app import create_app
    from routes import jobs
    from routes.jobs import fetch_adzuna_jobs, fetch_greenhouse_jobs


class TestAdzunaCredentialRedaction(unittest.TestCase):
    def setUp(self):
        self.app_id = "42"
        self.app_key = "synthetic/ad-zuna+key?x=3&y=4"

    def test_redacts_exact_and_embedded_credentials(self):
        with (
            patch("routes.jobs.ADZUNA_APP_ID", self.app_id),
            patch("routes.jobs.ADZUNA_APP_KEY", self.app_key),
        ):
            self.assertEqual(
                jobs._redact_provider_secrets(self.app_key),
                jobs.PROVIDER_SECRET_REDACTION,
            )
            self.assertEqual(
                jobs._redact_provider_secrets(
                    f"Copied key: '{self.app_key}'."
                ),
                f"Copied key: '{jobs.PROVIDER_SECRET_REDACTION}'.",
            )

    def test_redacts_sensitive_url_parameters_without_touching_other_values(
        self,
    ):
        encoded_key = quote(self.app_key, safe="")
        mixed_case_encoded_key = (
            encoded_key
            .replace("%2F", "%2f")
            .replace("%2B", "%2b")
            .replace("%3F", "%3f")
        )
        url = (
            "https://example.test/jobs/123?"
            f"APP%5fKEY={mixed_case_encoded_key}"
            f"&app-id={self.app_id}&apiKey={encoded_key}"
            "&page=42&campaign=summer"
        )

        with (
            patch("routes.jobs.ADZUNA_APP_ID", self.app_id),
            patch("routes.jobs.ADZUNA_APP_KEY", self.app_key),
        ):
            redacted = jobs._redact_provider_secrets(url)

        self.assertNotIn(mixed_case_encoded_key, redacted)
        self.assertNotIn(encoded_key, redacted)
        self.assertNotIn(f"app-id={self.app_id}", redacted)
        self.assertNotIn(self.app_key, redacted)
        self.assertIn("APP%5fKEY=[REDACTED]", redacted)
        self.assertIn("apiKey=[REDACTED]", redacted)
        self.assertIn("page=42", redacted)
        self.assertIn("campaign=summer", redacted)

    def test_redacts_credential_fields_assignments_and_provider_config(self):
        encoded_key = quote(self.app_key, safe="")
        payload = {
            "app_id": self.app_id,
            "ADZUNA_APP_KEY": encoded_key,
            "metadata": {
                "apiKey": f"Bearer {self.app_key}",
            },
            "description": (
                f'Authorization: "{self.app_key}" '
                f"adzuna_app_key={encoded_key}"
            ),
        }

        with (
            patch("routes.jobs.ADZUNA_APP_ID", self.app_id),
            patch("routes.jobs.ADZUNA_APP_KEY", self.app_key),
        ):
            sanitized = jobs._redact_provider_secrets(payload)

        self.assertEqual(
            sanitized["app_id"],
            jobs.PROVIDER_SECRET_REDACTION,
        )
        self.assertEqual(
            sanitized["ADZUNA_APP_KEY"],
            jobs.PROVIDER_SECRET_REDACTION,
        )
        self.assertEqual(
            sanitized["metadata"]["apiKey"],
            jobs.PROVIDER_SECRET_REDACTION,
        )
        self.assertEqual(
            sanitized["description"],
            "Authorization: \"[REDACTED]\" "
            "adzuna_app_key=[REDACTED]",
        )
        serialized = repr(sanitized)
        self.assertNotIn(self.app_key, serialized)
        self.assertNotIn(encoded_key, serialized)

    def test_preserves_short_substrings_in_ordinary_text(self):
        with (
            patch("routes.jobs.ADZUNA_APP_ID", self.app_id),
            patch("routes.jobs.ADZUNA_APP_KEY", self.app_key),
        ):
            company = jobs._redact_provider_secrets(
                "North 42 Analytics"
            )
            description = jobs._redact_provider_secrets(
                "Work with a team of 42 analysts."
            )
            apply_url = jobs._redact_provider_secrets(
                "https://jobs.example/apply/42?ref=42"
            )
            sensitive_url = jobs._redact_provider_secrets(
                "https://jobs.example/apply?app_id=42&ref=42"
            )
            exact = jobs._redact_provider_secrets(self.app_id)

        self.assertEqual(company, "North 42 Analytics")
        self.assertEqual(description, "Work with a team of 42 analysts.")
        self.assertEqual(apply_url, "https://jobs.example/apply/42?ref=42")
        self.assertEqual(
            sensitive_url,
            "https://jobs.example/apply?app_id=[REDACTED]&ref=42",
        )
        self.assertEqual(exact, jobs.PROVIDER_SECRET_REDACTION)

    def test_preserves_long_credential_fragments_in_ordinary_content_and_ids(
        self,
    ):
        fragment = "synthetic/ad-zuna+key"
        company = f"Northstar {fragment} Analytics"
        description = f"Legacy documentation mentions {fragment}."
        provider_id = f"adzuna-{fragment}"
        apply_url = (
            f"https://jobs.example/{quote(fragment, safe='')}"
            "?campaign=public"
        )

        with patch("routes.jobs.ADZUNA_APP_KEY", self.app_key):
            sanitized = jobs._redact_provider_secrets({
                "company": company,
                "description": description,
                "id": provider_id,
                "apply_url": apply_url,
            })

        self.assertEqual(sanitized["company"], company)
        self.assertEqual(sanitized["description"], description)
        self.assertEqual(sanitized["id"], provider_id)
        self.assertEqual(sanitized["apply_url"], apply_url)

    def test_preserves_unrelated_company_names_and_descriptions(self):
        with patch("routes.jobs.ADZUNA_APP_KEY", self.app_key):
            payload = jobs._redact_provider_secrets({
                "company": {"display_name": "Northstar Analytics"},
                "description": "Analyze sales trends with SQL and Python.",
            })

        self.assertEqual(
            payload["company"]["display_name"],
            "Northstar Analytics",
        )
        self.assertEqual(
            payload["description"],
            "Analyze sales trends with SQL and Python.",
        )

    def test_diagnostics_redact_configured_credentials(self):
        logs = []
        encoded_key = quote(self.app_key, safe="")

        with (
            patch("routes.jobs.ADZUNA_APP_ID", self.app_id),
            patch("routes.jobs.ADZUNA_APP_KEY", self.app_key),
            patch(
                "routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED",
                True,
            ),
            self.assertLogs("routes.jobs", level="INFO") as captured,
        ):
            jobs._log_pipeline_diagnostic(
                "offline_test",
                provider_result=(
                    f"app_id={self.app_id} "
                    f"API_KEY={encoded_key}"
                ),
                app_key=encoded_key,
            )
            logs.extend(captured.output)

        self.assertNotIn("app_id=42", "\n".join(logs))
        self.assertNotIn(self.app_key, "\n".join(logs))
        self.assertNotIn(encoded_key, "\n".join(logs))


class TestProviderDiscoverySafety(unittest.TestCase):
    @staticmethod
    def _restore_cache(cache, previous):
        cache.clear()
        cache.update(previous)

    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "RATELIMIT_STORAGE_URI": "memory://",
        })
        self.client = self.app.test_client()
        for cache in (
            jobs.ADZUNA_CACHE,
            jobs.GREENHOUSE_CACHE,
            jobs.GREENHOUSE_BOARD_CACHE,
            jobs.GREENHOUSE_DETAIL_CACHE,
        ):
            previous = cache.copy()
            self.addCleanup(self._restore_cache, cache, previous)
            cache.clear()

    def test_disabled_discovery_with_empty_cache_makes_no_requests(self):
        with (
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", False),
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=AssertionError("Unexpected provider request"),
            ) as request_get,
        ):
            self.assertEqual(
                fetch_adzuna_jobs("", "Bengaluru"),
                [],
            )
            self.assertEqual(
                fetch_greenhouse_jobs("", "Bengaluru"),
                [],
            )

        request_get.assert_not_called()

    def test_disabled_discovery_with_expired_cache_makes_no_requests(self):
        expired_at = time.monotonic() - jobs.CACHE_TTL - 1
        adzuna_key = ("", "bengaluru")
        greenhouse_key = ("", "bengaluru")
        cached_jobs = [{"id": "stale-cached-job"}]
        jobs.ADZUNA_CACHE[adzuna_key] = {
            "timestamp": expired_at,
            "jobs": cached_jobs,
        }
        jobs.GREENHOUSE_CACHE[greenhouse_key] = {
            "timestamp": expired_at,
            "jobs": cached_jobs,
        }
        jobs.GREENHOUSE_BOARD_CACHE["test-board"] = {
            "timestamp": expired_at,
            "value": {"jobs": []},
        }

        with (
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", False),
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["test-board"],
            ),
            patch(
                "routes.jobs.requests.get",
                side_effect=AssertionError("Unexpected provider request"),
            ) as request_get,
        ):
            self.assertEqual(
                fetch_adzuna_jobs("", "Bengaluru"),
                [],
            )
            self.assertEqual(
                fetch_greenhouse_jobs("", "Bengaluru"),
                [],
            )

        request_get.assert_not_called()
        self.assertIn(adzuna_key, jobs.ADZUNA_CACHE)
        self.assertIn(greenhouse_key, jobs.GREENHOUSE_CACHE)

    def test_disabled_routes_return_explicit_empty_results(self):
        now = time.monotonic()
        jobs.ADZUNA_CACHE[("", "bengaluru")] = {
            "timestamp": now,
            "jobs": [{"id": "cached-adzuna"}],
        }
        jobs.GREENHOUSE_CACHE[("", "bengaluru")] = {
            "timestamp": now,
            "jobs": [{"id": "cached-greenhouse"}],
        }

        with (
            patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", False),
            patch(
                "routes.jobs.requests.get",
                side_effect=AssertionError("Unexpected provider request"),
            ) as request_get,
        ):
            jobs_response = self.client.get("/api/jobs/")
            external_response = self.client.get("/api/jobs/external")

        for response, source in (
            (jobs_response, "Adzuna + Greenhouse"),
            (external_response, "Adzuna"),
        ):
            body = response.get_json()
            self.assertEqual(response.status_code, 200)
            self.assertTrue(body["success"])
            self.assertEqual(body["source"], source)
            self.assertEqual(body["total"], 0)
            self.assertEqual(body["jobs"], [])
            self.assertFalse(body["discovery_enabled"])
            self.assertIn("disabled", body["message"])

        request_get.assert_not_called()

    @patch("routes.jobs.PROVIDER_DISCOVERY_ENABLED", True)
    @patch("routes.jobs.fetch_greenhouse_jobs", return_value=[])
    @patch("routes.jobs.fetch_adzuna_jobs", return_value=[])
    def test_enabled_routes_invoke_mocked_provider_fetchers(
        self,
        fetch_adzuna,
        fetch_greenhouse,
    ):
        self.client.get("/api/jobs/")
        fetch_adzuna.assert_any_call(keyword="", location="Bengaluru")
        fetch_greenhouse.assert_called_once_with(
            keyword="",
            location="Bengaluru",
        )

        self.client.get("/api/jobs/external")
        fetch_adzuna.assert_any_call(
            keyword="data analyst",
            location="Bengaluru",
        )


if __name__ == "__main__":
    unittest.main()
