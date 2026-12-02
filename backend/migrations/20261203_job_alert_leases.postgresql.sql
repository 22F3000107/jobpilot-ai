BEGIN;

ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS claim_token VARCHAR(36);
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMP WITHOUT TIME ZONE;
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS next_attempt_at TIMESTAMP WITHOUT TIME ZONE;
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS last_error VARCHAR(64);
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS accepted_at TIMESTAMP WITHOUT TIME ZONE;
ALTER TABLE job_alert_deliveries
    ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMP WITHOUT TIME ZONE;

UPDATE job_alert_deliveries
SET status = 'queued'
WHERE status = 'pending';

UPDATE job_alert_deliveries
SET status = 'accepted',
    accepted_at = COALESCE(accepted_at, sent_at)
WHERE status = 'sent';

ALTER TABLE job_alert_deliveries
    ALTER COLUMN status SET DEFAULT 'queued';

CREATE INDEX IF NOT EXISTS ix_job_alert_deliveries_retry
    ON job_alert_deliveries (
        user_id,
        recipient,
        status,
        next_attempt_at,
        lease_expires_at,
        created_at
    );

COMMIT;
