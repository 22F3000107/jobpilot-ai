from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify


demo_bp = Blueprint("demo", __name__)


def _demo_jobs():
    now = datetime.now(timezone.utc)
    return [
        {
            "id": "demo-analytics-001",
            "title": "Junior Data Analyst",
            "company": "Northstar Analytics",
            "location": "Bengaluru, India",
            "job_type": "Full-time",
            "experience": "Entry level",
            "skills": ["SQL", "Python", "Data Visualization"],
            "match_score": 91,
            "apply_url": "https://example.test/jobs/demo-analytics-001",
            "description": "A fictional role for the public portfolio demo.",
            "source": "Demo",
            "created": (now - timedelta(hours=4)).isoformat(),
            "salary_min": None,
            "salary_max": None,
        },
        {
            "id": "demo-python-002",
            "title": "Associate Business Intelligence Analyst",
            "company": "SampleWorks",
            "location": "Remote, India",
            "job_type": "Full-time",
            "experience": "Entry level",
            "skills": ["Python", "SQL", "Power BI"],
            "match_score": 84,
            "apply_url": "https://example.test/jobs/demo-python-002",
            "description": "A fictional remote role for demonstration.",
            "source": "Demo",
            "created": (now - timedelta(hours=12)).isoformat(),
            "salary_min": None,
            "salary_max": None,
        },
        {
            "id": "demo-ml-003",
            "title": "Data Operations Associate",
            "company": "Example Labs",
            "location": "Bengaluru, India",
            "job_type": "Full-time",
            "experience": "Entry level",
            "skills": ["Python", "Excel", "Data Quality"],
            "match_score": 78,
            "apply_url": "https://example.test/jobs/demo-ml-003",
            "description": "Synthetic listing; not a real vacancy.",
            "source": "Demo",
            "created": (now - timedelta(hours=20)).isoformat(),
            "salary_min": None,
            "salary_max": None,
        },
    ]


@demo_bp.route("/jobs/", methods=["GET"])
def get_demo_jobs():
    return jsonify(_demo_jobs()), 200


@demo_bp.route("/profile/", methods=["GET"])
def get_demo_profile():
    return jsonify({
        "id": 0,
        "full_name": "Demo User",
        "email": "demo@example.test",
        "education": "Data Science Student",
        "skills": ["Python", "SQL", "Machine Learning", "Flask"],
        "preferred_roles": ["Data Analyst", "Business Intelligence Analyst"],
        "preferred_locations": ["Bengaluru", "Remote"],
        "experience_level": "Fresher",
    }), 200


@demo_bp.route("/saved-jobs/", methods=["GET"])
def get_demo_saved_jobs():
    job = _demo_jobs()[0]
    return jsonify([{
        "id": 0,
        "job_id": job["id"],
        "title": job["title"],
        "company": job["company"],
        "location": job["location"],
        "job_type": job["job_type"],
        "skills": job["skills"],
        "match_score": job["match_score"],
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }]), 200


@demo_bp.route("/applications/", methods=["GET"])
def get_demo_applications():
    job = _demo_jobs()[1]
    return jsonify([{
        "id": 0,
        "job_id": job["id"],
        "title": job["title"],
        "company": job["company"],
        "location": job["location"],
        "job_type": job["job_type"],
        "status": "Interview",
        "applied_at": (
            datetime.now(timezone.utc) - timedelta(days=2)
        ).isoformat(),
        "notes": "Synthetic demo note.",
        "follow_up_date": None,
        "apply_url": job["apply_url"],
    }]), 200
