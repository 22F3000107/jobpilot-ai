def normalize_job_id(value):
    if isinstance(value, bool):
        raise ValueError("job_id must be a non-empty string or integer")

    if isinstance(value, int):
        return str(value)

    if isinstance(value, str) and value.strip():
        return value.strip()

    raise ValueError("job_id must be a non-empty string or integer")
