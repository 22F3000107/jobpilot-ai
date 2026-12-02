import os
import unittest
from datetime import datetime, timedelta, timezone
import time
from unittest.mock import Mock, call, patch

import test_bootstrap

from routes.jobs import (
    _build_job_diagnostic_counts,
    _safe_http_url,
    _safe_salary_range,
    extract_experience,
    extract_skills,
    fetch_adzuna_jobs,
    is_location_match,
    is_relevant_job_title,
    is_remote_india_job,
)

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ADZUNA_APP_ID"] = ""
os.environ["ADZUNA_APP_KEY"] = ""
os.environ["GREENHOUSE_BOARD_TOKENS"] = ""
os.environ["JOB_PROVIDER_DISCOVERY_ENABLED"] = "false"
os.environ["LINK_CHECK_ENABLED"] = "false"

from app import create_app
from routes import jobs
from routes.jobs import (
    _build_job_diagnostic_counts,
    fetch_adzuna_jobs,
    is_location_match,
    is_relevant_job_title,
    is_remote_india_job,
)


class TestBroadJobDiscovery(unittest.TestCase):
    def setUp(self):
        self._link_check_was = jobs.LINK_CHECK_ENABLED
        jobs.LINK_CHECK_ENABLED = False
        self.provider_discovery_enabled = (
            jobs.PROVIDER_DISCOVERY_ENABLED
        )
        jobs.PROVIDER_DISCOVERY_ENABLED = True

        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "RATELIMIT_STORAGE_URI": "memory://",
        })
        self.client = self.app.test_client()

        jobs.ADZUNA_CACHE.clear()
        jobs.GREENHOUSE_CACHE.clear()
        jobs.GREENHOUSE_BOARD_CACHE.clear()
        jobs.GREENHOUSE_DETAIL_CACHE.clear()

    def tearDown(self):
        jobs.LINK_CHECK_ENABLED = self._link_check_was
        jobs.PROVIDER_DISCOVERY_ENABLED = (
            self.provider_discovery_enabled
        )

    def test_public_feed_never_returns_demo_links(self):
        with patch.object(jobs, "fetch_adzuna_jobs", return_value=[]), \
             patch.object(jobs, "fetch_greenhouse_jobs", return_value=[]):
            response = self.client.get("/api/jobs/")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn("example.test", body)
        self.assertNotIn("demo-analytics-001", body)

    def make_job(self, title, location, created):
        return {
            "id": f"{title}-{location}",
            "title": title,
            "company": "Example Co",
            "location": location,
            "source": "Adzuna",
            "created": created,
        }

    def test_feed_drops_job_with_gone_apply_link(self):
        jobs.LINK_CHECK_ENABLED = True
        from datetime import datetime, timezone

        jobs.LINK_CHECK_CACHE.clear()
        job = {
            "id": "gone-1",
            "title": "Data Analyst Intern",
            "company": "Acme",
            "location": "Bengaluru, India",
            "job_type": "Internship",
            "experience": "Fresher",
            "skills": ["SQL"],
            "match_score": 0,
            "apply_url": "https://example.com/gone",
            "description": "",
            "source": "Adzuna",
            "created": datetime.now(timezone.utc).isoformat(),
            "salary_min": None,
            "salary_max": None,
        }
        with patch.object(jobs, "fetch_adzuna_jobs", return_value=[job]), \
             patch.object(jobs, "fetch_greenhouse_jobs", return_value=[]), \
             patch.object(jobs.requests, "head", return_value=Mock(status_code=404)):
            response = self.client.get("/api/jobs/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["jobs"], [])

    def test_dead_links_are_removed(self):
        jobs.LINK_CHECK_ENABLED = True
        jobs.LINK_CHECK_CACHE.clear()
        dead = Mock(status_code=404)
        live = Mock(status_code=200)
        with patch.object(jobs.requests, "head", side_effect=[dead, live]):
            kept = jobs.remove_unreachable_jobs([
                {"apply_url": "https://example.com/gone"},
                {"apply_url": "https://example.com/open"},
            ])
        self.assertEqual(
            [j["apply_url"] for j in kept],
            ["https://example.com/open"],
        )

    def test_network_failure_keeps_job(self):
        jobs.LINK_CHECK_ENABLED = True
        import requests as req

        jobs.LINK_CHECK_CACHE.clear()
        with patch.object(jobs.requests, "head", side_effect=req.Timeout):
            kept = jobs.remove_unreachable_jobs([
                {"apply_url": "https://example.com/slow"},
            ])
        self.assertEqual(len(kept), 1)

    def test_bot_blocked_head_falls_back_to_get(self):
        jobs.LINK_CHECK_ENABLED = True
        jobs.LINK_CHECK_CACHE.clear()
        with patch.object(
            jobs.requests, "head", return_value=Mock(status_code=403)
        ), patch.object(
            jobs.requests, "get", return_value=Mock(status_code=200)
        ) as get:
            kept = jobs.remove_unreachable_jobs([
                {"apply_url": "https://example.com/blocked"},
            ])
        get.assert_called_once()
        self.assertEqual(len(kept), 1)

    def make_adzuna_result(self, provider_job_id):
        return {
            "id": provider_job_id,
            "title": "Data Analyst",
            "company": {"display_name": "Example Co"},
            "location": {"display_name": "Bengaluru, India"},
            "description": "",
        }

    def make_adzuna_response(self, results):
        response = Mock()
        response.json.return_value = {"results": results}
        response.raise_for_status.return_value = None
        return response


    @patch("routes.jobs.requests.get")
    def test_adzuna_normalizes_missing_and_blank_company_and_location(
        self,
        mock_get,
    ):
        cases = [
            ({}, {}, "Unknown Company", "Unknown Location"),
            (
                {"display_name": None},
                {"display_name": None},
                "Unknown Company",
                "Unknown Location",
            ),
            (
                {"display_name": ""},
                {"display_name": ""},
                "Unknown Company",
                "Unknown Location",
            ),
            (
                {"display_name": "   "},
                {"display_name": "   "},
                "Unknown Company",
                "Unknown Location",
            ),
            (
                {"display_name": "  Example Co  "},
                {"display_name": "  Bengaluru, India  "},
                "Example Co",
                "Bengaluru, India",
            ),
            (None, None, "Unknown Company", "Unknown Location"),
        ]

        results = []

        for index, (company, location, _, _) in enumerate(cases):
            job = self.make_adzuna_result(f"fallback-{index}")

            if company is None:
                job.pop("company")
            else:
                job["company"] = company

            if location is None:
                job.pop("location")
            else:
                job["location"] = location

            results.append(job)

        mock_get.return_value = self.make_adzuna_response(results)

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
        ):
            normalized = fetch_adzuna_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(normalized), len(cases))

        for job, (_, _, expected_company, expected_location) in zip(
            normalized,
            cases,
        ):
            with self.subTest(job_id=job["id"]):
                self.assertEqual(job["company"], expected_company)
                self.assertEqual(job["location"], expected_location)

        mock_get.assert_called_once()

    def test_test_app_uses_disposable_in_memory_database(self):
        self.assertEqual(
            self.app.config["SQLALCHEMY_DATABASE_URI"],
            "sqlite://",
        )

    def test_title_filter_covers_requested_role_families(self):
        titles = (
            "Data Analyst",
            "Junior Data Scientist",
            "Senior Python Developer",
            "AI/ML Engineer",
            "ML Engineer",
            "AI Engineer",
            "Machine Learning Engineer",
            "Business Analyst",
            "Data Engineer",
            "Associate Product Analyst",
            "Applied Scientist",
            "Analytics Engineer",
            "BI Analyst",
            "Product Analytics Associate",
        )

        for title in titles:
            with self.subTest(title=title):
                self.assertTrue(is_relevant_job_title(title))

        self.assertFalse(is_relevant_job_title("Marketing Associate"))
        self.assertFalse(is_relevant_job_title("HTML Engineer"))
        self.assertFalse(is_relevant_job_title("Business Development Analyst"))
        self.assertFalse(is_relevant_job_title("Software Engineer"))
        self.assertFalse(is_relevant_job_title("Generic Analyst"))
        self.assertFalse(is_relevant_job_title("Marketing Analyst"))

    def test_bengaluru_and_bangalore_are_equivalent(self):
        self.assertTrue(
            is_location_match(
                "Bengaluru",
                "Bangalore, Karnataka, India",
            )
        )
        self.assertTrue(
            is_location_match(
                "Bangalore, India",
                "Bengaluru, Karnataka",
            )
        )
        self.assertFalse(
            is_location_match("Bengaluru", "Hyderabad, India")
        )

    def test_remote_india_requires_explicit_location_evidence(self):
        self.assertTrue(
            is_remote_india_job({"location": "Remote - India"})
        )
        self.assertTrue(
            is_remote_india_job({"location": "India (Remote)"})
        )
        self.assertFalse(
            is_remote_india_job({"location": "Remote, Worldwide"})
        )
        self.assertFalse(
            is_remote_india_job({"location": "Remote, United States"})
        )
        self.assertFalse(
            is_remote_india_job(
                {"location": "Remote Worldwide, India not eligible"}
            )
        )

    def test_diagnostic_counts_cover_date_windows_and_deduplication(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)

        def dated_job(title, company, created, apply_url=None):
          return {
            "title": title,
            "company": company,
            "location": "Bengaluru",
            "created": created,
            "apply_url": apply_url,
        }

        counts = _build_job_diagnostic_counts(
        [
            dated_job(
                "Data Analyst",
                "Example Co",
                (now - timedelta(hours=2)).isoformat(),
                "https://example.com/jobs/data-analyst",
            ),
            dated_job(
                "Data Analyst",
                "Example Co",
                (now - timedelta(hours=25)).isoformat(),
                "https://example.com/jobs/data-analyst",
            ),
            dated_job(
                "Python Developer",
                "Second Co",
                (now - timedelta(days=2)).isoformat(),
            ),
            dated_job(
                "Product Analyst",
                "Third Co",
                (now - timedelta(days=8)).isoformat(),
            ),
            dated_job(
                "AI Engineer",
                "Fourth Co",
                (now + timedelta(hours=1)).isoformat(),
            ),
            dated_job("Data Scientist", "Fifth Co", None),
            dated_job("Data Scientist", "Sixth Co", "not-a-date"),
            dated_job(
                "Marketing Associate",
                "Seventh Co",
                (now - timedelta(hours=1)).isoformat(),
            ),
        ],
        now=now,
    )

        self.assertEqual(counts["title_relevant"], 7)
        self.assertEqual(counts["title_rejected"], 1)
        self.assertEqual(
           counts["date_status"],
           {"missing": 1, "invalid": 1, "future": 1},
    )
        self.assertEqual(
           counts["freshness"],
        {
            1: {
                "passing_freshness": 1,
                "removed_by_deduplication": 0,
                "final": 1,
            },
            3: {
                "passing_freshness": 3,
                "removed_by_deduplication": 1,
                "final": 2,
            },
            7: {
                "passing_freshness": 3,
                "removed_by_deduplication": 1,
                "final": 2,
            },
            30: {
                "passing_freshness": 4,
                "removed_by_deduplication": 1,
                "final": 3,
            },
        },
    )
    


    
    @patch("routes.jobs.requests.get")
    def test_adzuna_diagnostics_distinguish_miss_hit_and_expired(
        self,
        mock_get,
    ):
        response = Mock()
        response.json.return_value = {"results": []}
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            fetch_adzuna_jobs(keyword="", location="Bengaluru")
            fetch_adzuna_jobs(keyword="", location="Bengaluru")
            jobs.ADZUNA_CACHE[("", "bengaluru")]["timestamp"] = (
                time.monotonic() - jobs.CACHE_TTL - 1
            )
            fetch_adzuna_jobs(keyword="", location="Bengaluru")

        self.assertEqual(mock_get.call_count, 2)
        output = "\n".join(diagnostics.output)
        self.assertIn("cache_state=miss", output)
        self.assertIn("cache_state=hit", output)
        self.assertIn("cache_state=expired", output)
        self.assertIn("normalized_jobs=0", output)

    @patch("routes.jobs.requests.get")
    def test_adzuna_diagnostics_mark_missing_credentials_unavailable(
        self,
        mock_get,
    ):
        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            patch("routes.jobs.ADZUNA_APP_ID", None),
            patch("routes.jobs.ADZUNA_APP_KEY", None),
            self.assertLogs("routes.jobs", level="INFO") as diagnostics,
        ):
            result = fetch_adzuna_jobs(keyword="", location="Bengaluru")

        self.assertEqual(result, [])
        mock_get.assert_not_called()
        output = "\n".join(diagnostics.output)
        self.assertIn("cache_state=miss", output)
        self.assertIn("normalized_jobs=unavailable", output)
        self.assertIn("provider_result=unavailable", output)

    @patch("routes.jobs.fetch_greenhouse_jobs", return_value=[])
    @patch("routes.jobs.fetch_adzuna_jobs")
    def test_empty_keyword_searches_bengaluru_and_remote_india(
        self,
        mock_adzuna,
        _mock_greenhouse,
    ):
        created = (
            datetime.now(timezone.utc) - timedelta(days=2)
        ).isoformat()
        bengaluru_job = self.make_job(
            "Data Analyst",
            "Bengaluru, India",
            created,
        )
        remote_india_job = self.make_job(
            "Product Analyst",
            "Remote, India",
            created,
        )
        other_india_job = self.make_job(
            "Business Analyst",
            "Mumbai, India",
            created,
        )

        def search(keyword, location):
            if location == "Bengaluru":
                return [bengaluru_job]
            if location == "India":
                return [remote_india_job, other_india_job]
            return []

        mock_adzuna.side_effect = search

        response = self.client.get(
            "/api/jobs/",
            query_string={"days": "7"},
        )

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["total"], 2)
        self.assertEqual(
            {job["title"] for job in data["jobs"]},
            {"Data Analyst", "Product Analyst"},
        )
        self.assertEqual(
            mock_adzuna.call_args_list,
            [
                call(keyword="", location="Bengaluru"),
                call(keyword="", location="India"),
            ],
        )

    @patch("routes.jobs.fetch_greenhouse_jobs", return_value=[])
    @patch("routes.jobs.fetch_adzuna_jobs")
    def test_targeted_keyword_uses_single_adzuna_search(
        self,
        mock_adzuna,
        _mock_greenhouse,
    ):
        created = (
            datetime.now(timezone.utc) - timedelta(days=2)
        ).isoformat()
        mock_adzuna.return_value = [
            self.make_job(
                "Python Developer",
                "Bengaluru, India",
                created,
            )
        ]

        response = self.client.get(
            "/api/jobs/",
            query_string={
                "keyword": "python developer",
                "location": "Bengaluru",
                "days": "7",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["total"], 1)
        mock_adzuna.assert_called_once_with(
            keyword="python developer",
            location="Bengaluru",
        )

    @patch("routes.jobs.fetch_greenhouse_jobs", return_value=[])
    @patch("routes.jobs.fetch_adzuna_jobs")
    def test_search_defaults_to_last_24_hours(
        self,
        mock_adzuna,
        _mock_greenhouse,
    ):
        created = (
            datetime.now(timezone.utc) - timedelta(days=2)
        ).isoformat()
        mock_adzuna.return_value = [
            self.make_job(
                "Python Developer",
                "Bengaluru, India",
                created,
            )
        ]

        response = self.client.get(
            "/api/jobs/",
            query_string={
                "keyword": "python developer",
                "location": "Bengaluru",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["total"], 0)

    @patch("routes.jobs.fetch_greenhouse_jobs", return_value=[])
    @patch("routes.jobs.fetch_adzuna_jobs")
    def test_diagnostic_mode_does_not_change_api_response(
        self,
        mock_adzuna,
        _mock_greenhouse,
    ):
        created = (
            datetime.now(timezone.utc) - timedelta(hours=2)
        ).isoformat()
        mock_adzuna.return_value = [
            self.make_job(
                "Data Analyst",
                "Bengaluru, India",
                created,
            )
        ]
        query = {
            "keyword": "",
            "location": "Bengaluru",
            "days": "1",
        }

        with patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", False):
            response_without_diagnostics = self.client.get(
                "/api/jobs/",
                query_string=query,
            )

        with (
            patch("routes.jobs.JOB_PIPELINE_DIAGNOSTICS_ENABLED", True),
            self.assertLogs("routes.jobs", level="INFO"),
        ):
            response_with_diagnostics = self.client.get(
                "/api/jobs/",
                query_string=query,
            )

        self.assertEqual(response_without_diagnostics.status_code, 200)
        self.assertEqual(response_with_diagnostics.status_code, 200)
        self.assertEqual(
            response_without_diagnostics.get_json(),
            response_with_diagnostics.get_json(),
        )

    @patch("routes.jobs.requests.get")
    def test_adzuna_paginates_two_full_pages_and_reuses_cache(
        self,
        mock_get,
    ):
        page_one = [
            self.make_adzuna_result(f"page-one-{index}")
            for index in range(50)
        ]
        page_two = [
            self.make_adzuna_result(f"page-two-{index}")
            for index in range(50)
        ]
        mock_get.side_effect = [
            self.make_adzuna_response(page_one),
            self.make_adzuna_response(page_two),
        ]

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.ADZUNA_MAX_PAGES", 2),
        ):
            first_result = fetch_adzuna_jobs(
                keyword="",
                location="Bengaluru",
            )
            cached_result = fetch_adzuna_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(first_result), 100)
        self.assertEqual(cached_result, first_result)
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(
            [
                call.args[0].rsplit("/", 1)[-1]
                for call in mock_get.call_args_list
            ],
            ["1", "2"],
        )
        for request_call in mock_get.call_args_list:
            params = request_call.kwargs["params"]
            self.assertIn("what_or", params)
            self.assertNotIn("what", params)
            self.assertEqual(params["results_per_page"], 50)

    @patch("routes.jobs.requests.get")
    def test_adzuna_stops_after_short_second_page(self, mock_get):
        page_one = [
            self.make_adzuna_result(f"page-one-{index}")
            for index in range(50)
        ]
        page_two = [
            self.make_adzuna_result(f"page-two-{index}")
            for index in range(7)
        ]
        mock_get.side_effect = [
            self.make_adzuna_response(page_one),
            self.make_adzuna_response(page_two),
        ]

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.ADZUNA_MAX_PAGES", 2),
        ):
            result = fetch_adzuna_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(result), 57)
        self.assertEqual(mock_get.call_count, 2)
        self.assertTrue(
            mock_get.call_args_list[1].args[0].endswith("/search/2")
        )

    @patch("routes.jobs.requests.get")
    def test_adzuna_short_first_page_does_not_request_second_page(
        self,
        mock_get,
    ):
        mock_get.return_value = self.make_adzuna_response(
            [
                self.make_adzuna_result(f"page-one-{index}")
                for index in range(49)
            ]
        )

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
        ):
            result = fetch_adzuna_jobs(
                keyword="",
                location="Bengaluru",
            )

        self.assertEqual(len(result), 49)
        mock_get.assert_called_once()
        self.assertTrue(
            mock_get.call_args.args[0].endswith("/search/1")
        )

    @patch("routes.jobs.requests.get")
    def test_adzuna_deduplicates_provider_ids_across_pages(self, mock_get):
        page_one = [
            self.make_adzuna_result(f"job-{index}")
            for index in range(50)
        ]
        page_two = [
            self.make_adzuna_result(f"job-{index}")
            for index in range(49, 99)
        ]
        mock_get.side_effect = [
            self.make_adzuna_response(page_one),
            self.make_adzuna_response(page_two),
        ]

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.ADZUNA_MAX_PAGES", 2),
        ):
            result = fetch_adzuna_jobs(
                keyword="",
                location="Bengaluru",
            )

        result_ids = [job["id"] for job in result]
        self.assertEqual(len(result), 99)
        self.assertEqual(result_ids.count("adzuna-job-49"), 1)
        self.assertEqual(mock_get.call_count, 2)

    @patch("routes.jobs.requests.get")
    def test_adzuna_targeted_query_keeps_what_parameter(self, mock_get):
        page_one = [
            self.make_adzuna_result(f"page-one-{index}")
            for index in range(50)
        ]
        page_two = [
            self.make_adzuna_result(f"page-two-{index}")
            for index in range(3)
        ]
        mock_get.side_effect = [
            self.make_adzuna_response(page_one),
            self.make_adzuna_response(page_two),
        ]

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
            patch("routes.jobs.ADZUNA_MAX_PAGES", 2),
        ):
            result = fetch_adzuna_jobs(
                keyword="python developer",
                location="Bengaluru",
            )

        self.assertEqual(len(result), 53)
        self.assertEqual(mock_get.call_count, 2)
        for request_call in mock_get.call_args_list:
            params = request_call.kwargs["params"]
            self.assertEqual(params["what"], "python developer")
            self.assertEqual(params["where"], "Bengaluru")
            self.assertNotIn("what_or", params)
            self.assertEqual(params["results_per_page"], 50)

    @patch("routes.jobs.requests.get")
    def test_adzuna_cache_expiration_refetches_results(self, mock_get):
        response = Mock()
        response.json.return_value = {"results": []}
        response.raise_for_status.return_value = None
        mock_get.return_value = response
        jobs.ADZUNA_CACHE[("", "bengaluru")] = {
            "timestamp": time.monotonic() - jobs.CACHE_TTL - 1,
            "jobs": [],
        }

        with (
            patch("routes.jobs.ADZUNA_APP_ID", "test-id"),
            patch("routes.jobs.ADZUNA_APP_KEY", "test-key"),
        ):
            fetch_adzuna_jobs(keyword="", location="Bengaluru")

        mock_get.assert_called_once()

class TestExperienceExtraction(unittest.TestCase):
    def test_qualitative_experience_requirements(self):
        cases = [
            (
                "Experienced Business and Data analyst",
                "Experience required",
            ),
            (
                "Previous professional experience required",
                "Experience required",
            ),
            (
                "Relevant experience is necessary",
                "Experience required",
            ),
            (
                "Experienced team of analysts",
                "Not specified",
            ),
            (
                "2 years of experience preferred",
                "Not specified",
            ),
        ]

        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_experience(text), expected)
    def test_fresher_and_zero_to_one_year_requirements(self):
        cases = [
            ("Fresher", "Fresher"),
            ("No experience required", "Fresher"),
            ("0-1 years of experience", "Fresher"),
        ]

        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_experience(text), expected)

    def test_one_year_mandatory_requirement_is_not_fresher(self):
        cases = [
            ("Minimum 1 year of experience", "1+ years"),
            ("At least 1 year experience", "1+ years"),
            ("1+ years of experience", "1+ years"),
        ]

        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_experience(text), expected)

    def test_preferred_experience_is_not_mandatory(self):
        self.assertEqual(
            extract_experience("2 years of experience preferred"),
            "Not specified",
        )


    def test_mandatory_experience_is_preserved_when_other_sentences_are_preferred(self):
        cases = [
            (
                "Minimum 2 years of experience required. "
                "Python and SQL experience preferred.",
                "2+ years",
            ),
            (
                "0-1 years of experience required. SQL preferred.",
                "Fresher",
            ),
            (
                "Minimum 2 years of experience required. "
                "5 years preferred.",
                "2+ years",
            ),
        ]

        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_experience(text), expected)

    def test_reversed_and_multiple_ranges_are_not_trusted(self):
        for text in [
            "3-1 years of experience",
            "0-1 years or 3-5 years",
        ]:
            with self.subTest(text=text):
                self.assertEqual(extract_experience(text), "Not specified")


class TestSkillExtraction(unittest.TestCase):

    def test_extracts_skills_from_normal_job_description(self):
        result = extract_skills(
            "Required: Python, SQL and Machine Learning."
        )

        self.assertIn("Python", result)
        self.assertIn("SQL", result)
        self.assertIn("Machine Learning", result)

    def test_excludes_explicitly_negated_skills(self):
        result = extract_skills(
            "Python is not required. "
            "No experience with SQL is needed."
        )

        self.assertNotIn("Python", result)
        self.assertNotIn("SQL", result)

    def test_keeps_skills_mentioned_as_preferred(self):
        result = extract_skills(
            "Preferred: Python and SQL. "
            "Knowledge of Docker is nice to have."
        )

        self.assertIn("Python", result)
        self.assertIn("SQL", result)
        self.assertIn("Docker", result)

    def test_negation_does_not_remove_another_skill(self):
        result = extract_skills(
            "Python is not required. SQL is required."
        )

        self.assertNotIn("Python", result)
        self.assertIn("SQL", result)

    def test_does_not_match_partial_skill_names(self):
        result = extract_skills(
            "The role uses Pythonista tooling."
        )

        self.assertNotIn("Python", result)

class TestProviderSanitization(unittest.TestCase):

    def test_accepts_valid_http_urls(self):
        urls = [
            "https://example.com/jobs/123",
            "http://example.com/apply",
        ]

        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(_safe_http_url(url), url)

    def test_rejects_unsafe_or_invalid_urls(self):
        urls = [
            "",
            None,
            "/jobs/123",
            "javascript:alert(1)",
            "ftp://example.com/job",
            "https://user:pass@example.com/job",
            "not-a-url",
        ]

        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(_safe_http_url(url), "")

    def test_accepts_valid_salary_ranges(self):
        self.assertEqual(
            _safe_salary_range(10000, 20000),
            (10000, 20000),
        )
        self.assertEqual(
            _safe_salary_range(None, 20000),
            (None, 20000),
        )
        self.assertEqual(
            _safe_salary_range(10000, None),
            (10000, None),
        )
        self.assertEqual(
            _safe_salary_range(None, None),
            (None, None),
        )

    def test_rejects_invalid_salary_ranges(self):
        invalid_ranges = [
            (-1, 20000),
            (10000, -1),
            (30000, 20000),
            ("10000", 20000),
            (True, 20000),
            (float("inf"), 20000),
            (float("nan"), 20000),
        ]

        for salary_min, salary_max in invalid_ranges:
            with self.subTest(
                salary_min=salary_min,
                salary_max=salary_max,
            ):
                self.assertEqual(
                    _safe_salary_range(salary_min, salary_max),
                    (None, None),
                )

if __name__ == "__main__":
    unittest.main()
