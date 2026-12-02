import os


os.environ.setdefault("LINK_CHECK_ENABLED", "false")

os.environ["JOBPILOT_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite://"
