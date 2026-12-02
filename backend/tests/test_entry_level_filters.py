import unittest
from datetime import datetime, timedelta, timezone

from routes.jobs import (
    filter_entry_level_jobs,
    is_entry_level_experience,
    is_entry_level_title,
)


class EntryLevelFilterTests(unittest.TestCase):
    def test_rejects_senior_titles(self):
        self.assertFalse(is_entry_level_title("Senior Data Scientist"))
        self.assertFalse(is_entry_level_title("Sr. Data Analyst"))
        self.assertFalse(is_entry_level_title("Lead ML Engineer"))

    def test_keeps_entry_level_titles(self):
        self.assertTrue(is_entry_level_title("Data Analyst Intern"))
        self.assertTrue(is_entry_level_title("Junior Data Scientist"))
        self.assertTrue(is_entry_level_title("Python Developer"))

    def test_rejects_avp_and_vp_titles(self):
        self.assertFalse(is_entry_level_title("AVP-Product Analyst- Digital Assets"))
        self.assertFalse(is_entry_level_title("VP of Data"))
        self.assertTrue(is_entry_level_title("Data Analyst Intern"))

    def test_experience_thresholds(self):
        self.assertFalse(is_entry_level_experience("3-6 years"))
        self.assertFalse(is_entry_level_experience("2+ years"))
        self.assertTrue(is_entry_level_experience("Fresher"))
        self.assertTrue(is_entry_level_experience("0-1 years"))
        self.assertTrue(is_entry_level_experience("Experience required"))
        self.assertTrue(is_entry_level_experience(None))

    def test_filter_drops_senior_and_stale_jobs(self):
        now = datetime.now(timezone.utc)
        fresh = (now - timedelta(hours=2)).isoformat()
        stale = (now - timedelta(days=10)).isoformat()
        jobs = [
            {"title": "Data Analyst Intern", "experience": "Fresher", "created": fresh},
            {"title": "Senior Data Scientist", "experience": "Fresher", "created": fresh},
            {"title": "Data Scientist", "experience": "3-6 years", "created": fresh},
            {"title": "Data Analyst", "experience": "Fresher", "created": stale},
        ]
        kept = filter_entry_level_jobs(jobs, days=1, now=now)
        self.assertEqual([j["title"] for j in kept], ["Data Analyst Intern"])

    def test_score_job_uses_skill_overlap(self):
        from routes.jobs import _score_job

        job = {
            "skills": ["Python", "SQL", "Spark", "Tableau"],
            "experience": "Experience required",
        }
        self.assertEqual(_score_job(job, ["python", "sql"]), 50)

    def test_score_job_boosts_fresher_and_handles_empty(self):
        from routes.jobs import _score_job

        job = {"skills": ["Python", "SQL"], "experience": "Fresher"}
        self.assertEqual(_score_job(job, ["Python", "SQL"]), 100)
        self.assertEqual(_score_job({"skills": []}, ["Python"]), 0)
        self.assertEqual(_score_job(job, []), 0)
        


if __name__ == "__main__":
    unittest.main()