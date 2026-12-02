
import os
import unittest
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, Mock

import test_bootstrap

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ADZUNA_APP_ID"] = ""
os.environ["ADZUNA_APP_KEY"] = ""
os.environ["GREENHOUSE_BOARD_TOKENS"] = ""
os.environ["JOB_PROVIDER_DISCOVERY_ENABLED"] = "false"

from app import app
from routes.jobs import (
    _job_dedup_key,
    classify_greenhouse_job_type,
    fetch_greenhouse_jobs,
)

class TestGreenhouseIntegration(unittest.TestCase):

    def setUp(self):
        self.client = app.test_client()

        # Prevent cached results from affecting individual tests.
        from routes import jobs
        self.provider_discovery_enabled = (
            jobs.PROVIDER_DISCOVERY_ENABLED
        )
        jobs.PROVIDER_DISCOVERY_ENABLED = True
        jobs.GREENHOUSE_CACHE.clear()
        jobs.GREENHOUSE_BOARD_CACHE.clear()
        jobs.GREENHOUSE_DETAIL_CACHE.clear()
        jobs.ADZUNA_CACHE.clear()

    def tearDown(self):
        from routes import jobs
        jobs.PROVIDER_DISCOVERY_ENABLED = (
            self.provider_discovery_enabled
        )

    def test_greenhouse_job_type_classification(self):
        test_cases = [
            ("Data Scientist Intern", "", "Internship"),
            ("Machine Learning Internship", "", "Internship"),
            ("Summer Intern", "", "Internship"),
            ("Data Engineer Co-op", "", "Internship"),
            (
                "Data Scientist",
                "Employment Type: Full-time",
                "Full-time",
            ),
            (
                "Data Analyst",
                "Employment Type: Part-time",
                "Part-time",
            ),
            (
                "Data Engineer",
                "This is a contract role.",
                "Contract",
            ),
            (
                "Data Analyst",
                "Experience working with interns is preferred.",
                "Other",
            ),
            (
                "Data Scientist",
                "Employment Type: Full-time. You will mentor interns.",
                "Full-time",
            ),
            (
                "Data Scientist (Full-time)",
                "You will mentor interns.",
                "Full-time",
            ),
        ]

        for title, description, expected in test_cases:
            with self.subTest(title=title, description=description):
                self.assertEqual(
                    classify_greenhouse_job_type(title, description),
                    expected,
                )

    @patch("routes.jobs.requests.get")
    def test_greenhouse_normalized_job_uses_classified_job_type(
        self,
        mock_get,
    ):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [{
                "id": 110,
                "title": "Data Scientist Intern",
                "location": {"name": "Bengaluru, India"},
                "content": "Build data science models.",
            }]
        }
        list_response.raise_for_status.return_value = None

        detail_response = Mock()
        detail_response.json.return_value = {
            "title": "Data Scientist Intern",
            "location": {"name": "Bengaluru, India"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Build data science models.",
        }
        detail_response.raise_for_status.return_value = None
        mock_get.side_effect = [list_response, detail_response]

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["job_type"], "Internship")

    @patch("routes.jobs.requests.get")
    def test_broad_search_fetches_details_only_for_relevant_titles(
        self,
        mock_get,
    ):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [
                {
                    "id": 101,
                    "title": "Product Analyst",
                    "location": {"name": "Bengaluru, India"},
                    "content": "Analyze product metrics.",
                },
                {
                    "id": 102,
                    "title": "Marketing Associate",
                    "location": {"name": "Bengaluru, India"},
                    "content": "Plan marketing campaigns.",
                },
                {
                    "id": 103,
                    "title": "ML Engineer",
                    "location": {"name": "Remote, India"},
                    "content": "Build machine learning systems.",
                },
            ]
        }
        list_response.raise_for_status.return_value = None

        product_detail = Mock()
        product_detail.json.return_value = {
            "id": 101,
            "title": "Product Analyst",
            "location": {"name": "Bengaluru, India"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Analyze product metrics.",
        }
        product_detail.raise_for_status.return_value = None

        ml_detail = Mock()
        ml_detail.json.return_value = {
            "id": 103,
            "title": "ML Engineer",
            "location": {"name": "Remote, India"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Build machine learning systems.",
        }
        ml_detail.raise_for_status.return_value = None

        mock_get.side_effect = [
            list_response,
            product_detail,
            ml_detail,
        ]

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(jobs), 2)
        self.assertEqual(
            {job["title"] for job in jobs},
            {"Product Analyst", "ML Engineer"},
        )
        self.assertEqual(mock_get.call_count, 3)

    @patch("routes.jobs.requests.get")
    def test_duplicate_board_job_ids_trigger_only_one_detail_request(
        self,
        mock_get,
    ):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [
                {
                    "id": 301,
                    "title": "Product Analyst",
                    "location": {"name": "Bengaluru, India"},
                    "content": "Analyze product metrics.",
                },
                {
                    "id": 301,
                    "title": "Product Analyst",
                    "location": {"name": "Bengaluru, India"},
                    "content": "Duplicate listing.",
                },
            ]
        }
        list_response.raise_for_status.return_value = None

        detail_response = Mock()
        detail_response.json.return_value = {
            "id": 301,
            "title": "Product Analyst",
            "location": {"name": "Bengaluru, India"},
            "first_published": "2026-11-28T10:00:00Z",
            "content": "Analyze product metrics.",
        }
        detail_response.raise_for_status.return_value = None

        mock_get.side_effect = [
            list_response,
            detail_response,
        ]

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["id"], "greenhouse-testcompany-301")
        self.assertEqual(mock_get.call_count, 2)


    @patch("routes.jobs.requests.get")
    def test_blank_detail_location_uses_board_location(self, mock_get):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [{
                "id": 401,
                "title": "Product Analyst",
                "location": {"name": "Bengaluru, India"},
                "content": "Analyze product metrics.",
            }]
        }
        list_response.raise_for_status.return_value = None

        detail_response = Mock()
        detail_response.json.return_value = {
            "id": 401,
            "title": "Product Analyst",
            "location": {"name": "   "},
            "first_published": "2026-11-28T10:00:00Z",
            "content": "Analyze product metrics.",
        }
        detail_response.raise_for_status.return_value = None

        mock_get.side_effect = [list_response, detail_response]

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            result = fetch_greenhouse_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["location"], "Bengaluru, India")
        self.assertEqual(result[0]["company"], "testcompany")

    @patch("routes.jobs.requests.get")
    def test_blank_locations_use_location_fallback(self, mock_get):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [{
                "id": 402,
                "title": "Product Analyst",
                "location": {"name": "   "},
                "content": "Analyze product metrics.",
            }]
        }
        list_response.raise_for_status.return_value = None

        detail_response = Mock()
        detail_response.json.return_value = {
            "id": 402,
            "title": "Product Analyst",
            "location": {"name": ""},
            "first_published": "2026-11-28T10:00:00Z",
            "content": "Analyze product metrics.",
        }
        detail_response.raise_for_status.return_value = None

        mock_get.side_effect = [list_response, detail_response]

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            result = fetch_greenhouse_jobs(
                keyword="",
                location="",
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(
            result[0]["location"],
            "Location not specified",
        )
        self.assertEqual(result[0]["company"], "testcompany")

    @patch("routes.jobs.requests.get")
    def test_raw_board_cache_is_reused_across_keywords(self, mock_get):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [
                {
                    "id": 201,
                    "title": "Data Scientist",
                    "location": {"name": "Bengaluru"},
                    "content": "Build models.",
                },
                {
                    "id": 202,
                    "title": "Product Analyst",
                    "location": {"name": "Bengaluru"},
                    "content": "Analyze product metrics.",
                },
            ]
        }
        list_response.raise_for_status.return_value = None

        data_scientist_detail = Mock()
        data_scientist_detail.json.return_value = {
            "title": "Data Scientist",
            "location": {"name": "Bengaluru"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Build models.",
            "absolute_url": "https://example.com/data-scientist",
        }
        data_scientist_detail.raise_for_status.return_value = None

        product_analyst_detail = Mock()
        product_analyst_detail.json.return_value = {
            "title": "Product Analyst",
            "location": {"name": "Bengaluru"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Analyze product metrics.",
            "absolute_url": "https://example.com/product-analyst",
        }
        product_analyst_detail.raise_for_status.return_value = None

        mock_get.side_effect = [
            list_response,
            data_scientist_detail,
            product_analyst_detail,
        ]

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["testcompany"],
            ),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            data_scientist_jobs = fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )
            product_analyst_jobs = fetch_greenhouse_jobs(
                keyword="product analyst",
                location="Bengaluru",
            )

        self.assertEqual(len(data_scientist_jobs), 1)
        self.assertEqual(len(product_analyst_jobs), 1)
        self.assertEqual(mock_get.call_count, 3)
        self.assertTrue(
            mock_get.call_args_list[0].args[0].endswith("/jobs")
        )
        self.assertEqual(
            data_scientist_jobs[0]["created"],
            "2026-11-24T10:00:00Z",
        )
        self.assertEqual(
            data_scientist_jobs[0]["apply_url"],
            "https://example.com/data-scientist",
        )
        output = "\n".join(diagnostics.output)
        self.assertIn("board=board_01 cache_state=miss", output)
        self.assertIn("board=board_01 cache_state=hit", output)
        self.assertNotIn("testcompany", output)

    @patch("routes.jobs.requests.get")
    def test_detail_requests_are_bounded(self, mock_get):
        from routes import jobs

        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [
                {
                    "id": 301,
                    "title": "Data Analyst",
                    "location": {"name": "Bengaluru"},
                },
                {
                    "id": 302,
                    "title": "ML Engineer",
                    "location": {"name": "Bengaluru"},
                },
                {
                    "id": 303,
                    "title": "Product Analyst",
                    "location": {"name": "Bengaluru"},
                },
            ]
        }
        list_response.raise_for_status.return_value = None

        detail_response = Mock()
        detail_response.json.return_value = {
            "title": "Data Analyst",
            "location": {"name": "Bengaluru"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Analyze data.",
        }
        detail_response.raise_for_status.return_value = None
        mock_get.side_effect = [list_response, detail_response]

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["sensitive-board-token"],
            ),
            patch(
                "routes.jobs.MAX_GREENHOUSE_DETAIL_REQUESTS",
                1,
            ),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            jobs_found = fetch_greenhouse_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(jobs_found), 1)
        self.assertEqual(mock_get.call_count, 2)
        output = "\n".join(diagnostics.output)
        self.assertIn("board=board_01", output)
        self.assertIn("raw_listings=3", output)
        self.assertIn("candidates_before_cap=3", output)
        self.assertIn("candidates_after_cap=1", output)
        self.assertNotIn("sensitive-board-token", output)






    @patch("routes.jobs.requests.get")
    def test_greenhouse_cache_hit_marks_skipped_stages_unavailable(
        self,
        mock_get,
    ):
        from routes import jobs

        jobs.GREENHOUSE_CACHE[("", "bengaluru")] = {
            "timestamp": time.monotonic(),
            "jobs": [],
        }

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["sensitive-board-token"],
            ),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            result = fetch_greenhouse_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(result, [])
        mock_get.assert_not_called()
        output = "\n".join(diagnostics.output)
        self.assertIn("result_cache_state=hit", output)
        self.assertIn("normalized_jobs=0", output)
        self.assertIn("raw_listings_by_board=unavailable", output)
        self.assertIn("candidates_before_cap=unavailable", output)
        self.assertIn("candidates_after_cap=unavailable", output)
        self.assertNotIn("sensitive-board-token", output)

    @patch("routes.jobs.requests.get")
    def test_greenhouse_diagnostics_count_missing_invalid_and_future_dates(
        self,
        mock_get,
    ):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [
                {
                    "id": 401,
                    "title": "Data Analyst",
                    "location": {"name": "Bengaluru"},
                },
                {
                    "id": 402,
                    "title": "Data Scientist",
                    "location": {"name": "Bengaluru"},
                },
                {
                    "id": 403,
                    "title": "Product Analyst",
                    "location": {"name": "Bengaluru"},
                },
            ]
        }
        list_response.raise_for_status.return_value = None

        missing_date = Mock()
        missing_date.json.return_value = {
            "title": "Data Analyst",
            "location": {"name": "Bengaluru"},
        }
        missing_date.raise_for_status.return_value = None

        invalid_date = Mock()
        invalid_date.json.return_value = {
            "title": "Data Scientist",
            "location": {"name": "Bengaluru"},
            "first_published": "not-a-date",
        }
        invalid_date.raise_for_status.return_value = None

        future_date = Mock()
        future_date.json.return_value = {
            "title": "Product Analyst",
            "location": {"name": "Bengaluru"},
            "first_published": (
                datetime.now(timezone.utc) + timedelta(days=1)
            ).isoformat(),
        }
        future_date.raise_for_status.return_value = None
        mock_get.side_effect = [
            list_response,
            missing_date,
            invalid_date,
            future_date,
        ]

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["sensitive-board-token"],
            ),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            result = fetch_greenhouse_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(result, [])
        self.assertEqual(mock_get.call_count, 4)
        output = "\n".join(diagnostics.output)
        self.assertIn("detail_missing_publication_dates=1", output)
        self.assertIn("detail_invalid_publication_dates=1", output)
        self.assertIn("detail_future_publication_dates=1", output)
        self.assertNotIn("sensitive-board-token", output)

    @patch("routes.jobs.requests.get")
    def test_raw_board_cache_expiration_refetches_board(self, mock_get):
        from routes import jobs

        jobs.GREENHOUSE_BOARD_CACHE["testcompany"] = {
            "timestamp": time.monotonic() - jobs.CACHE_TTL - 1,
            "value": [],
        }
        response = Mock()
        response.json.return_value = {"jobs": []}
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch(
                "routes.jobs.GREENHOUSE_BOARD_TOKENS",
                ["testcompany"],
            ),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )

        mock_get.assert_called_once()
        output = "\n".join(diagnostics.output)
        self.assertIn("board=board_01 cache_state=expired", output)

    @patch("routes.jobs.requests.get")
    def test_greenhouse_job_normalization(self, mock_get):
        list_response = Mock()
        list_response.json.return_value = {
            "jobs": [{
                "id": 12345,
                "title": "Data Scientist",
                "location": {"name": "Bengaluru, Karnataka, India"},
                "content": "Python, Machine Learning",
                "absolute_url": "https://example.com/job/12345",
            }]
        }
        list_response.raise_for_status.return_value = None

        detail_response = Mock()
        detail_response.json.return_value = {
            "id": 12345,
            "title": "Data Scientist",
            "location": {"name": "Bengaluru, Karnataka, India"},
            "first_published": "2026-11-24T10:00:00Z",
            "content": "Python and Machine Learning experience required.",
            "absolute_url": "https://example.com/job/12345",
        }
        detail_response.raise_for_status.return_value = None

        mock_get.side_effect = [list_response, detail_response]

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )

        self.assertEqual(len(jobs), 1)

        job = jobs[0]
        self.assertEqual(job["title"], "Data Scientist")
        self.assertEqual(job["company"], "testcompany")
        self.assertEqual(job["source"], "Greenhouse")
        self.assertEqual(job["created"], "2026-11-24T10:00:00Z")
        self.assertEqual(
            job["apply_url"],
            "https://example.com/job/12345",
        )
        self.assertIsNone(job["salary_min"])
        self.assertIsNone(job["salary_max"])

    @patch("routes.jobs.requests.get")
    def test_remote_non_india_job_is_excluded(self, mock_get):
        response = Mock()
        response.json.return_value = {
            "jobs": [{
                "id": 200,
                "title": "Data Scientist",
                "location": {"name": "Remote, Canada"},
            }]
        }
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )

        self.assertEqual(jobs, [])
        self.assertEqual(mock_get.call_count, 1)

    @patch("routes.jobs.fetch_greenhouse_jobs")
    @patch("routes.jobs.fetch_adzuna_jobs")
    def test_duplicate_prefers_greenhouse(
        self,
        mock_adzuna,
        mock_greenhouse,
    ):
        adzuna_job = {
            "id": "adzuna-1",
            "title": "Data Scientist",
            "company": "Sigmoid",
            "location": "Bengaluru, Karnataka",
            "source": "Adzuna",
            "created": "2026-11-24T10:00:00Z",
            "apply_url": "https://example.com/job/1",
        }

        greenhouse_job = {
            "id": "greenhouse-1",
            "title": "Data Scientist",
            "company": "Sigmoid",
            "location": "Bengaluru, Karnataka",
            "source": "Greenhouse",
            "created": "2026-11-24T10:00:00Z",
            "apply_url": "https://example.com/job/1",
        }

        mock_adzuna.return_value = [adzuna_job]
        mock_greenhouse.return_value = [greenhouse_job]

        response = self.client.get(
            "/api/jobs/?keyword=data%20scientist"
            "&location=Bengaluru&days=30"
        )

        data = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["jobs"][0]["source"], "Greenhouse")
        self.assertEqual(data["source"], "Greenhouse")

    def test_different_application_urls_are_not_deduplicated(self):
      adzuna_job = {
        "id": "adzuna-101",
        "source": "Adzuna",
        "company": "Example Company",
        "title": "Data Analyst",
        "location": "Bengaluru",
        "apply_url": "https://example.com/jobs/101",
    }
      greenhouse_job = {
        "id": "greenhouse-board-202",
        "source": "Greenhouse",
        "company": "Example Company",
        "title": "Data Analyst",
        "location": "Bengaluru",
        "apply_url": "https://example.com/jobs/202",
    }

      self.assertNotEqual(
        _job_dedup_key(adzuna_job),
        _job_dedup_key(greenhouse_job),
    )

    @patch("routes.jobs.requests.get")
    def test_greenhouse_api_failure_returns_empty_list(self, mock_get):
        import requests

        mock_get.side_effect = requests.RequestException(
            "Simulated API failure"
        )

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )

        self.assertEqual(jobs, [])

    @patch("routes.jobs.requests.get")
    def test_malformed_json_returns_empty_list(self, mock_get):
        response = Mock()
        response.json.side_effect = ValueError("Invalid JSON")
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with patch(
            "routes.jobs.GREENHOUSE_BOARD_TOKENS",
            ["testcompany"],
        ):
            jobs = fetch_greenhouse_jobs(
                keyword="data scientist",
                location="Bengaluru",
            )

        self.assertEqual(jobs, [])


if __name__ == "__main__":
    unittest.main()
