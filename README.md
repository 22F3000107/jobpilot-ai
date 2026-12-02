# 🚀 JobPilot AI

### AI-Inspired Job Discovery & Application Tracking Platform

[🌐 Live Demo](https://jobpilot-ai-flax.vercel.app) · [💻 GitHub Repository](https://github.com/22F3000107/jobpilot-ai)

JobPilot AI is a full-stack job discovery and application tracking platform built with **Vue.js, Flask, and Python**.

It helps job seekers discover relevant opportunities, evaluate job matches, manage saved jobs, and track applications through a centralized dashboard.

The platform integrates the **Adzuna Jobs API** for external job listings and uses a rule-based matching system to evaluate opportunities against a candidate's profile.

## ✨ Key Features

- **Job Discovery:** Search external job listings using keywords, locations, and posting dates. The backend also supports broad discovery across data, analytics, Python, and AI/ML roles when called without a keyword.
- **Job Matching:** Evaluate opportunities using skills, role relevance, location, and experience.
- **Match Breakdown:** Understand how different factors contribute to a job's match score.
- **Advanced Filtering:** Filter by job type, minimum match score, posting age, and remote preference.
- **Career Profile:** Manage skills, education, preferred roles, locations, and experience level.
- **Saved Jobs:** Organize interesting opportunities for later review.
- **Application Tracker:** Track applications, statuses, and progress.
- **Dashboard Analytics:** View application statistics, interview counts, and follow-up reminders.
- **Public Demo Mode:** Explore the application without modifying demo data.

## 🛠️ Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | Vue 3, JavaScript, Bootstrap 5 |
| Build Tool | Vite |
| API Client | Axios |
| Backend | Python, Flask |
| Database | SQLAlchemy, SQLite |
| PostgreSQL Support | psycopg |
| External APIs | Adzuna Jobs API, configured Greenhouse company boards |
| API Protection | Flask-Limiter |
| Frontend Hosting | Vercel |
| Backend Hosting | Render |
| Version Control | Git, GitHub |

## 🏗️ Architecture

```text
             JobPilot AI
                  |
          Vue 3 Frontend
             (Vercel)
                  |
             Axios HTTP
                  |
             Flask API
              (Render)
                  |
       +----------+----------+
       |          |          |
   Job Search   Profile   Application
      API         API       Tracker
       |          |          |
Adzuna + Greenhouse APIs   SQLAlchemy Database
```


The frontend communicates with the Flask REST API, which handles job discovery, profile management, saved jobs, and application tracking.



## 📁 Project Structure


```text
jobpilot-ai/
├── backend/
│   ├── app.py
│   ├── config.py
│   ├── extensions.py
│   ├── models.py
│   ├── requirements.txt
│   └── routes/
├── frontend/
│   ├── src/
│   ├── public/
│   ├── package.json
│   └── vite.config.js
├── .gitignore
└── README.md
```

## ⚙️ Local Development

### Prerequisites

- Python 3
- Node.js and npm
- Git
- Adzuna API credentials when external provider discovery is enabled

### 1. Clone the repository


```bash
git clone https://github.com/22F3000107/jobpilot-ai.git
cd jobpilot-ai
```


### 2. Set up the backend


```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```


Create a `.env` file or export the required environment variables:


```dotenv
ADZUNA_APP_ID=your_adzuna_app_id
ADZUNA_APP_KEY=your_adzuna_app_key
GREENHOUSE_BOARD_TOKENS=
JOB_PROVIDER_DISCOVERY_ENABLED=false
JOBPILOT_ENV=development
DATABASE_URL=sqlite:///jobpilot.db
FRONTEND_URL=http://localhost:5173
DEMO_MODE=false
RATELIMIT_STORAGE_URI=memory://
```

External provider discovery is disabled by default. With
`JOB_PROVIDER_DISCOVERY_ENABLED=false`, `/api/jobs/` and
`/api/jobs/external` return an empty result with
`discovery_enabled: false`; provider caches are not read and no provider
requests are made. To enable Adzuna and configured Greenhouse board discovery,
set `JOB_PROVIDER_DISCOVERY_ENABLED=true` and configure the required provider
credentials and `GREENHOUSE_BOARD_TOKENS`. The setting is read when the
backend process starts.

When discovery is enabled, jobs responses include a `provider_status` entry
for each provider. Statuses distinguish successful searches
(`success`/`success_empty`), missing configuration (`unavailable`), and
provider failures (`failed`/`partial_failure`). Safe failure reasons include
`timeout`, `http_error`, `malformed_response`, and `request_error`; credential
values and exception details are never included. Results from a successful
provider are retained if another provider fails. Malformed provider payloads
are rejected safely, and Greenhouse results are not cached when all configured
board requests fail or every attempted detail request fails without yielding
jobs.

The application does not create database tables during import or ordinary
startup. For a new, empty database only, explicitly initialize the schema from
the backend directory:

```bash
flask --app app init-db
```

This command creates missing tables; it does not migrate existing tables.
Existing databases must be upgraded using the reviewed migration procedure
below. Then start the API as usual:

```bash
python app.py
```

The API will run at:

`http://127.0.0.1:5000`

Health endpoint:

`http://127.0.0.1:5000/api/health`

In production, set `JOBPILOT_ENV=production` and provide a valid PostgreSQL
`DATABASE_URL`. Production startup fails with a sanitized error if the setting
is missing, is not a PostgreSQL URL, or the database cannot be reached. Do not
use SQLite as a production fallback. The application does not run schema
migrations at startup.

`GET /api/health` is a liveness check and does not depend on database
availability. `GET /api/ready` is a readiness check; it returns HTTP 200 only
when the database is reachable and the required application tables exist,
otherwise it returns HTTP 503 with no internal database details. Both checks
are read-only and do not load or modify authentication sessions.

Before deploying, configure `JOBPILOT_ENV=production` and `DATABASE_URL` in
the hosting environment, apply the documented PostgreSQL migrations
explicitly, then verify `/api/health` returns 200 and `/api/ready` returns 200.
Never infer that production database configuration is correct from local tests.

### Provider job ID schema migration

Saved-job and application provider IDs are stored as text. Existing numeric IDs
are preserved as decimal strings, while provider-prefixed IDs remain distinct.
The migration is explicit and is not run by application startup.

For SQLite, first back up the database, then run a read-only preflight:

```bash
cd backend
python -m migrations.migrate_job_ids_sqlite /absolute/path/to/jobpilot.db
```

Apply it only after reviewing the preflight and ensuring the backend is not
using that database:

```bash
python -m migrations.migrate_job_ids_sqlite /absolute/path/to/jobpilot.db --apply
```

The migration aborts without changing data if canonical duplicate IDs or
unsupported foreign-key references are found. Leading and trailing whitespace
is normalized using the same rules as the application; collisions after
normalization and IDs that normalize to empty values abort without changing
rows. For PostgreSQL, review and run
`backend/migrations/20261128_job_id_text.postgresql.sql` in a transaction after
backing up the database. This is the second migration in the PostgreSQL
sequence below; on an existing database, apply it only if inspection confirms
it is missing. Do not apply either migration to a production database until
its preflight has been reviewed.

### 3. Set up the frontend

Open another terminal:


```bash
cd jobpilot-ai/frontend
npm ci
```


The Vite development server proxies the fixed `/api/*` path to the local
Flask backend. No frontend API URL or demo-mode environment variable is
required.

Start the frontend:


```bash
npm run dev
```


Open the local URL displayed by Vite, usually:

`http://localhost:5173`

## 🔌 API Endpoints

| Endpoint                        | Purpose                 |
| ------------------------------- | ----------------------- |
| `GET /api/health`               | Database-independent liveness check |
| `GET /api/ready`                | Database and schema readiness check |
| `GET /api/jobs/`                | Search job listings     |
| `GET /api/profile/`             | Retrieve career profile |
| `POST /api/profile/`            | Save career profile     |
| `GET /api/saved-jobs/`          | Retrieve saved jobs     |
| `POST /api/saved-jobs/`         | Save a job              |
| `DELETE /api/saved-jobs/<id>`   | Remove a saved job      |
| `GET /api/applications/`        | Retrieve applications   |
| `POST /api/applications/`       | Create an application   |
| `PATCH /api/applications/<id>`  | Update an application   |
| `DELETE /api/applications/<id>` | Delete an application   |

## 🔒 Public Demo Mode

The public portfolio demo uses synthetic data from read-only `/api/demo/*`
endpoints. These endpoints do not query private profile, saved-job,
application, or session tables.

Visitors can explore job listings, match scores, dashboard statistics, and profile sections without modifying application data.

Profile, saved-job, and application endpoints are private and require an
authenticated server-side session regardless of `DEMO_MODE`. The frontend
uses the public demo until a private session is established. `DEMO_MODE` does
not authorize private API routes or control the separate scheduled alert
service; alerts require the explicit `JOB_ALERTS_ENABLED=true` setting.

The public demo is intended for portfolio demonstration rather than personal multi-user account management.

## Private Account Authentication

The private application supports one provisioned account and has no public
registration or password-reset endpoint. Login uses a random opaque,
revocable session ID stored server-side in the database. The browser receives
only an `HttpOnly`, `Secure`, `SameSite=Lax` cookie; unsafe API requests also
require a CSRF token returned by `/api/auth/me`. Sessions expire after eight
hours.

The Vercel configuration proxies only the fixed `/api/*` path to the
documented Render backend. Local Vite development proxies `/api/*` to
`http://127.0.0.1:5000`.

The schema migrations are explicit and are not run at startup. To continue
using an existing local SQLite database, back it up and then apply the
authentication schema, provision account ID 1, and apply the SQLite ownership
migration:

```bash
cd backend
python -m migrations.create_auth_tables_sqlite /absolute/path/to/jobpilot.db --apply
flask --app app provision-account
python -m migrations.migrate_private_ownership_sqlite \
  /absolute/path/to/jobpilot.db --apply
```

The provisioning command prompts for the password without echoing it, stores
a scrypt password hash, and refuses to create a second account. The SQLite
ownership migration is unnecessary when the local database is only a
read-only source for the PostgreSQL data migration. Do not run `init-db`
against existing data as a substitute for explicit migrations.

## PostgreSQL Schema and Local Data Migration

The PostgreSQL schema is built by explicit SQL migrations. On a new empty
database, apply these files in order:

1. `backend/migrations/20261127_core_schema.postgresql.sql`
2. `backend/migrations/20261128_job_id_text.postgresql.sql`
3. `backend/migrations/20261201_job_alert_deliveries.postgresql.sql`
4. `backend/migrations/20261202_auth_sessions.postgresql.sql`
5. `backend/migrations/20261202_private_data_ownership.postgresql.sql`
6. `backend/migrations/20261203_job_alert_leases.postgresql.sql`

For an existing PostgreSQL database, inspect its installed schema and apply
only migrations confirmed to be missing. The ownership migration assigns
legacy private rows to account ID 1, creates user-scoped uniqueness and foreign
keys, and revokes all existing server sessions once on its first application,
including when the session ownership column already exists. This one-time
effect logs users out; a migration marker prevents later reruns from revoking
newer sessions. When legacy rows exist, provision the account after the
authentication migration and before applying ownership.
For an empty database, apply the full sequence first, then provision the
account. Do not serve the new backend schema until the required migrations
have completed.

The SQLite-to-PostgreSQL utility opens the source SQLite file read-only. It
does not load `.env` files or use the application's `DATABASE_URL`; it reads
only the dedicated `JOBPILOT_MIGRATION_DATABASE_URL` variable. The target
must already have the migrations applied and an active user with ID 1. By
default, remote targets are rejected. Dry-run is the default:

```sh
cd backend
python -m migrations.migrate_sqlite_to_postgresql \
  /absolute/path/to/jobpilot.db \
  --target-database jobpilot_private
```

After reviewing the count-only dry-run and backing up the target, an operator
can apply to a local disposable PostgreSQL database with:

```sh
python -m migrations.migrate_sqlite_to_postgresql \
  /absolute/path/to/jobpilot.db \
  --target-database jobpilot_private \
  --confirm-target-database jobpilot_private \
  --apply
```

The utility preserves primary IDs, JSON values, timestamps, nullable values,
and optional job-alert delivery records; assigns private rows to user ID 1;
checks duplicate IDs and job IDs; verifies already-migrated rows on repeat
runs; and resets PostgreSQL ID sequences. It never migrates sessions or login
rate-limit counters or account credentials; provision the PostgreSQL account
separately. A failed operation rolls back the target transaction; after a
committed migration, rollback requires restoring the pre-migration
PostgreSQL backup. The source SQLite file is never changed.

To keep using an existing SQLite database with the updated backend, first
back it up, apply the authentication schema, provision account ID 1, and
review the explicit ownership migration in
`backend/migrations/migrate_private_ownership_sqlite.py`. That script is not
needed when SQLite is only the read-only migration source.

The web backend and future Cron Job must use the same PostgreSQL
`DATABASE_URL`. The Cron Job must not run `init-db`; schema changes remain
explicit. `DEMO_MODE=true` controls the public web demo; it does not disable
or enable scheduled email alerts. The alert command is controlled separately
by `JOB_ALERTS_ENABLED`: leave it unset or false on the web service, and set
it to true only on the separate Cron service when email delivery is
intentionally enabled. See the Email Job Alerts section below for its schedule
and remaining configuration.

## PostgreSQL API Integration Tests

PostgreSQL API and migration integration tests use only the dedicated local
`jobpilot_api_test` database. Verify that database does not already exist
before creating it; the test suite never creates, drops, or recreates a
database. Apply the six PostgreSQL schema migrations above, in order, to its
`public` schema and provision one synthetic active account with ID 1. The public
schema must have no profiles, saved jobs, applications, alert deliveries,
sessions, or rate-limit rows.

Set `JOBPILOT_TEST_POSTGRES_URL` to a URL pinned to `127.0.0.1` and
`jobpilot_api_test`, then run from `backend`:

```sh
env -u DATABASE_URL PYTHON_DOTENV_DISABLED=1 \
  JOBPILOT_TEST_POSTGRES_URL=postgresql+psycopg://127.0.0.1/jobpilot_api_test \
  venv/bin/python -m unittest discover -s tests \
  -p 'test_postgresql_*integration.py'
```

The API tests create a unique schema per test, apply the migrations there,
and seed only synthetic records. All application connections, including
server-session operations, use that schema. Cleanup drops only the generated
test schema after checking the database and schema identity. The migration
integration tests use their own generated schemas in the same dedicated
database. Neither suite targets `jobpilot_test_phase2` or relies on rollback
of application commits for isolation.

## 🌍 Deployment

Frontend: Vercel

[https://jobpilot-ai-flax.vercel.app](https://jobpilot-ai-flax.vercel.app?utm_source=chatgpt.com)

Backend: Render

[https://jobpilot-ai-ivm3.onrender.com](https://jobpilot-ai-ivm3.onrender.com?utm_source=chatgpt.com)

The backend uses Gunicorn for production serving. The Render free-tier service may take additional time to respond after inactivity.

## Email Job Alerts

Job alerts are sent by a separate Render Cron Job, not by a Gunicorn web
worker. Configure the cron schedule as `0 */2 * * *` (UTC) and run this
command from the `backend` directory:

```sh
flask --app app send-job-alerts
```

The scheduled service must use the same persistent database as the backend
and configure these environment variables in Render:

- `JOB_ALERTS_ENABLED=true`
- `JOB_PROVIDER_DISCOVERY_ENABLED=true`
- `JOB_ALERT_RECIPIENT` with the single configured recipient address
- `JOB_ALERT_FROM` with a verified Resend sender address
- `RESEND_API_KEY` as a secret

Keep `DEMO_MODE=true` on the public web service. The Cron Job uses the
independent `JOB_ALERTS_ENABLED=true` policy and sends only to the explicitly
configured recipient for the active private account; it does not read or
modify public demo data. Do not copy `JOB_ALERTS_ENABLED=true` to services
where scheduled email is not intended.

The command fails closed when alerts, provider discovery, or required Resend
settings are unavailable. It reuses the supported provider fetchers and
reports provider status: successful empty results are distinct from failures,
partial provider results are retained, and a run fails if every configured
provider fails. It filters to jobs posted within the last 24 hours and skips
listings without a safe application URL.

Delivery states are `queued`, `claimed`, `accepted`, `failed`, and
`delivered`. A Resend response records provider acceptance, not confirmed
delivery; `delivered` is reserved for a future verified delivery-event
integration and is not currently set. Claims use PostgreSQL row locks and a
120-second lease. Expired claims can be retried, failed requests use the same
stable Resend idempotency key with exponential backoff capped at one hour,
and permanent Resend HTTP errors remain failed for operator review. Only
sanitized failure codes are stored; message bodies, credentials, and
recipient addresses are not written to logs.

Existing SQLite deployments must apply the migration before running the
scheduled command:

```sh
cd backend
python -m migrations.create_job_alert_deliveries_sqlite \
  /path/to/existing/jobpilot.db --apply
```

PostgreSQL deployments must apply the six migrations in the order listed in
the PostgreSQL Schema and Local Data Migration section above. The alert lease
migration, `backend/migrations/20261203_job_alert_leases.postgresql.sql`, is
the sixth migration and must follow the private-data ownership migration.
Existing databases must be inspected first; apply only migrations confirmed
to be missing. The ownership migration revokes existing server sessions once
on its first application; later reruns do not revoke newer sessions. The lease
migration adds retry/status tracking and converts legacy `pending` and `sent`
records to `queued` and `accepted`. Delivery records remain user-associated
and deduplicated by `(user_id, recipient, job_id)`. The feature adds no
frontend API changes.

## 🔮 Future Improvements

- Personalized job recommendations
- Resume-to-job matching
- Application reminders and notifications
- More job data sources
- Improved matching and ranking algorithms

## 👨‍💻 Developer

Deepak Kumar

BS in Data Science and Applications — IIT Madras

[GitHub](https://github.com/22F3000107?utm_source=chatgpt.com) · [Live Project](https://jobpilot-ai-flax.vercel.app?utm_source=chatgpt.com)
