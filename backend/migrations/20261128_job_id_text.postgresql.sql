BEGIN;

-- Match Python's str.strip() behavior in normalize_job_id().
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM saved_jobs
        WHERE btrim(
            job_id::text,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        ) = ''
    ) THEN
        RAISE EXCEPTION
            'saved_jobs contains an invalid empty job_id';
    END IF;

    IF EXISTS (
        SELECT btrim(
            job_id::text,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        )
        FROM saved_jobs
        GROUP BY btrim(
            job_id::text,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        )
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION
            'saved_jobs contains job_id values that collide after normalization';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM applications
        WHERE btrim(
            job_id::text,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        ) = ''
    ) THEN
        RAISE EXCEPTION
            'applications contains an invalid empty job_id';
    END IF;

    IF EXISTS (
        SELECT btrim(
            job_id::text,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        )
        FROM applications
        GROUP BY btrim(
            job_id::text,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        )
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION
            'applications contains job_id values that collide after normalization';
    END IF;
END;
$$;

ALTER TABLE saved_jobs
    ALTER COLUMN job_id TYPE TEXT USING job_id::text;
ALTER TABLE applications
    ALTER COLUMN job_id TYPE TEXT USING job_id::text;

UPDATE saved_jobs
SET job_id = btrim(
    job_id,
    U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
);
UPDATE applications
SET job_id = btrim(
    job_id,
    U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_jobs_job_id
    ON saved_jobs (job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_applications_job_id
    ON applications (job_id);

COMMIT;
