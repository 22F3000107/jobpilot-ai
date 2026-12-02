BEGIN;

CREATE TABLE IF NOT EXISTS user_profiles (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    education VARCHAR(250),
    skills JSON,
    preferred_roles JSON,
    preferred_locations JSON,
    experience_level VARCHAR(100),
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS saved_jobs (
    id SERIAL PRIMARY KEY,
    job_id BIGINT NOT NULL,
    title VARCHAR(200) NOT NULL,
    company VARCHAR(200) NOT NULL,
    location VARCHAR(200),
    job_type VARCHAR(100),
    skills JSON,
    match_score INTEGER DEFAULT 0,
    saved_at TIMESTAMP WITHOUT TIME ZONE
);

CREATE TABLE IF NOT EXISTS applications (
    id SERIAL PRIMARY KEY,
    job_id BIGINT NOT NULL,
    title VARCHAR(200) NOT NULL,
    company VARCHAR(200) NOT NULL,
    location VARCHAR(200),
    job_type VARCHAR(100),
    status VARCHAR(50) NOT NULL DEFAULT 'Applied',
    applied_at TIMESTAMP WITHOUT TIME ZONE,
    notes TEXT,
    follow_up_date DATE,
    apply_url VARCHAR(500)
);

COMMIT;
