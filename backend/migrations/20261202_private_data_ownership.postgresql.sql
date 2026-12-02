BEGIN;

DO $$
BEGIN
    IF (
        EXISTS (SELECT 1 FROM user_profiles)
        OR EXISTS (SELECT 1 FROM saved_jobs)
        OR EXISTS (SELECT 1 FROM applications)
        OR EXISTS (SELECT 1 FROM job_alert_deliveries)
    ) AND NOT EXISTS (SELECT 1 FROM users WHERE id = 1) THEN
        RAISE EXCEPTION
            'Provision the single private user before assigning existing records';
    END IF;
END;
$$;

ALTER TABLE user_profiles
    ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE saved_jobs
    ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE applications
    ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS user_id INTEGER;

UPDATE user_profiles SET user_id = 1 WHERE user_id IS NULL;
UPDATE saved_jobs SET user_id = 1 WHERE user_id IS NULL;
UPDATE applications SET user_id = 1 WHERE user_id IS NULL;
UPDATE job_alert_deliveries SET user_id = 1 WHERE user_id IS NULL;

ALTER TABLE server_sessions
    ADD COLUMN IF NOT EXISTS user_id INTEGER;

CREATE TABLE IF NOT EXISTS jobpilot_migration_markers (
    migration_name VARCHAR(128) PRIMARY KEY,
    applied_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM jobpilot_migration_markers
        WHERE migration_name = '20261202_private_data_ownership_sessions_revoked'
    ) THEN
        DELETE FROM server_sessions;
        INSERT INTO jobpilot_migration_markers (migration_name)
        VALUES ('20261202_private_data_ownership_sessions_revoked');
    END IF;
END;
$$;

ALTER TABLE user_profiles ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE saved_jobs ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE applications ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE job_alert_deliveries ALTER COLUMN user_id SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_user_profiles_user_id_users'
          AND conrelid = 'user_profiles'::regclass
    ) THEN
        ALTER TABLE user_profiles
            ADD CONSTRAINT fk_user_profiles_user_id_users
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_saved_jobs_user_id_users'
          AND conrelid = 'saved_jobs'::regclass
    ) THEN
        ALTER TABLE saved_jobs
            ADD CONSTRAINT fk_saved_jobs_user_id_users
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_applications_user_id_users'
          AND conrelid = 'applications'::regclass
    ) THEN
        ALTER TABLE applications
            ADD CONSTRAINT fk_applications_user_id_users
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_job_alert_deliveries_user_id_users'
          AND conrelid = 'job_alert_deliveries'::regclass
    ) THEN
        ALTER TABLE job_alert_deliveries
            ADD CONSTRAINT fk_job_alert_deliveries_user_id_users
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_server_sessions_user_id_users'
          AND conrelid = 'server_sessions'::regclass
    ) THEN
        ALTER TABLE server_sessions
            ADD CONSTRAINT fk_server_sessions_user_id_users
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
    END IF;
END;
$$;

DROP INDEX IF EXISTS uq_saved_jobs_job_id;
DROP INDEX IF EXISTS uq_applications_job_id;
ALTER TABLE job_alert_deliveries
    DROP CONSTRAINT IF EXISTS uq_job_alert_recipient_job;
DROP INDEX IF EXISTS
    ix_job_alert_deliveries_recipient_status_batch;

CREATE UNIQUE INDEX IF NOT EXISTS uq_user_profiles_user_id
    ON user_profiles (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_jobs_user_job
    ON saved_jobs (user_id, job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_applications_user_job
    ON applications (user_id, job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_alert_user_job
    ON job_alert_deliveries (user_id, recipient, job_id);
CREATE INDEX IF NOT EXISTS ix_server_sessions_user_id
    ON server_sessions (user_id);
CREATE INDEX IF NOT EXISTS ix_job_alert_deliveries_user_status_batch
    ON job_alert_deliveries (user_id, status, batch_id);

COMMIT;
