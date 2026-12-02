BEGIN;

CREATE TABLE IF NOT EXISTS job_alert_deliveries (
    id SERIAL PRIMARY KEY,
    recipient VARCHAR(320) NOT NULL,
    job_id TEXT NOT NULL,
    title VARCHAR(200) NOT NULL,
    company VARCHAR(200) NOT NULL,
    location VARCHAR(200),
    posted_at TEXT NOT NULL,
    apply_url TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    batch_id VARCHAR(36),
    provider_message_id VARCHAR(255),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMP WITHOUT TIME ZONE,
    CONSTRAINT uq_job_alert_recipient_job
        UNIQUE (recipient, job_id)
);

CREATE INDEX IF NOT EXISTS ix_job_alert_deliveries_recipient_status_batch
    ON job_alert_deliveries (recipient, status, batch_id);

COMMIT;
