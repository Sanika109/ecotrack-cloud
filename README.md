# EcoTrack Cloud

A multi-tenant campus sustainability SaaS demo built with Flask, PostgreSQL and Bootstrap. It tracks water, electricity and waste records; supports environmental complaints, QR-based public reporting, threshold alerts, role-based administration and a seven-day dashboard.

## Features
- Institution workspace creation: the registering user becomes that institution's administrator.
- Tenant-scoped records, complaints, alerts and QR locations.
- Roles: `admin` and `student` (the initial registration creates an admin).
- Resource records: water (litres), energy (kWh), waste (kg).
- Demonstration threshold alerts and transparent sustainability score.
- QR location pages that can accept reports without requiring a login.
- PostgreSQL in production; SQLite fallback for local quick-start.
- Railway-ready Dockerfile, health endpoint and Gunicorn start command.

## Local setup on Windows / VS Code

1. Install Python 3.12+ and Git. PostgreSQL is optional for the first local run because the default local database is SQLite.
2. Open this folder in VS Code and open Terminal > New Terminal.
3. Create and activate a virtual environment:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and activate again.
4. Install packages:

   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```
5. Copy `.env.example` to `.env`. For a local quick-start, keep `AUTO_CREATE_DB=1`, set a unique `SECRET_KEY`, and leave `DATABASE_URL` commented out to use the SQLite fallback (`sqlite:///ecotrack_local.db`).
6. Run:

   ```powershell
   python app.py
   ```
7. Open `http://127.0.0.1:5000`, register an institution and log in. The first user for a new institution is its administrator.

## Use local PostgreSQL instead of SQLite

Create a database named `ecotrack`, then set in `.env`:

```env
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/ecotrack
AUTO_CREATE_DB=1
```

Restart the app. Do not commit `.env` or real credentials to GitHub.

## Railway deployment

1. Push this project to a GitHub repository.
2. In Railway, create a new project and deploy the GitHub repository. The included Dockerfile is used to build the web service.
3. Add a PostgreSQL service to the same Railway project.
4. In the web service's Variables, add:
   - `SECRET_KEY`: a long random secret (do not use the development default).
   - `DATABASE_URL`: reference the PostgreSQL service's `DATABASE_URL` variable using Railway's variable-reference picker.
   - `AUTO_CREATE_DB=1` for the first deployment only, to create tables automatically.
5. Deploy. Generate a public domain for the web service in Railway's Networking settings.
6. Open `https://YOUR-DOMAIN/health`; expect `{"status":"ok","database":"connected"}`.
7. Register your institution through the public website. After confirming the database is initialized, set `AUTO_CREATE_DB=0` and redeploy. For future schema changes, use Flask-Migrate (see below).

### Database migrations

For a production project, use migrations rather than relying on `create_all`:

```bash
flask --app app db init
flask --app app db migrate -m "initial schema"
flask --app app db upgrade
```

Commit the generated `migrations/` folder. Run `flask --app app db upgrade` as a release/deploy command after future schema changes. Do not delete a production database to fix migration issues.

## Important demo limitations / before real-world use

- Thresholds and the sustainability-score formula are illustrative constants in `app.py`; they are not official environmental standards. Calibrate per institution and document units/periods.
- The score currently uses today's records and illustrative daily targets. It is a demonstration metric, not a certified sustainability rating.
- Add CSRF protection, email verification, password reset, rate limiting, audit logging, stronger admin invitation/approval flows, backups and privacy notices before public production use.
- The QR report endpoint is intentionally public; protect it with rate limiting and moderation in a real deployment.
- Add automated tests and security review before handling real student or institutional data.

## Main routes
- `/` landing page
- `/register`, `/login`, `/logout`
- `/dashboard`
- `/records`
- `/complaints`
- `/locations` (admin)
- `/qr/<code>` public QR report page
- `/alerts`
- `/health`
