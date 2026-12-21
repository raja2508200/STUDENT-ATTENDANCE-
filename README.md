# Scheduled tests and question papers

- In admin **Tests**, create a test with its assigned batch, calendar date and exact release time in **Asia/Kolkata (IST)**. Upload PDF question papers directly in the Create Test form, or add more PDFs to an existing test; multiple selection and more than 20 files are supported, with 4 MB per file. Files upload individually. Papers can contain more than 20 questions within that size limit.
- Question-paper cards show every scheduled test for the current batch. Select another batch using the current batch selector. **Change schedule** updates the release date/time. Tests with submitted test-day attendance cannot be rescheduled.
- Student **Tests** displays only tests assigned to their batch and enrollment dates. Before release, it displays the test title and exact schedule. Paper names, IDs, sizes and downloads are withheld by the server. At release, the page refreshes automatically and exposes the downloadable papers; direct download URLs enforce the same server time and batch checks.
- Example: **21 December 2026, 3:00 PM IST** releases at **09:30 UTC**. Existing tests without a time use midnight IST on their saved scheduled date. Legacy API clients that omit the time also default to midnight; the admin form requires an explicit time.

# Student workspace and batch notes

- Admin **Logout** is available in the top right corner.
- Students have separate **Reports**, **Tests**, **Notes**, **Homework**, and **Attendance requests** pages, with a batch selector for their enrolled batches.
- **Reports** shows finalized attendance, present/absent totals, attendance percentage, covered topics and request status. Approved requests appear as Present.
- **Notes** shows all notes uploaded for the selected student batch, including notes not yet selected on a class register. Notes from other batches and other students' homework remain private.
- **Homework** accepts daily uploads in any supported file format, up to 20 selected files with 3 MB per file. Each upload records the batch and homework date. Students may upload homework for a present day or a day without finalized attendance. Uploading homework does not send an attendance request.
- **Attendance requests** lists only finalized class dates marked Absent. The student sees the homework uploaded for the same batch/date and clicks **Send request** to attach those files. Required homework must be uploaded first. Requests appear in the admin's Attendance requests page for review; approval marks that student Present for the requested class date.
- Admin **Notes** supports upload, rename, replacement and deletion. In **Attendance**, select the covered notes and whether homework is required. Reports and Excel/CSV exports retain the saved topic names and filenames even after notes are replaced or deleted.

# Database student portal update

The default workflow uses the database; Google authorization is no longer needed for registration or the student portal. Legacy Google integration endpoints remain for compatibility.

- Admin: create a batch, add students in Students or import an `.xlsx` workbook in Learning. Required headers are `fullName`, `email`, `mobileNumber`; format mobile numbers as text. Imports are atomic, with a maximum of 1000 rows.
- Students use the same sign-in page: email as username and their saved mobile number as password. Existing active students can sign in immediately. Use the same mobile number when enrolling an email in multiple batches. Admin credentials take priority if an email is shared with an admin account.
- Students see their current batches, assigned tests, notes, questions, homework, their submissions, and attendance. They upload homework or select a test when uploading an answer.
- Admin uploads and downloads materials in Learning, edits file titles, deletes files, reviews submissions and approves/rejects attendance requests. Replace a question file by deleting it and uploading the revised file.
- Approval marks the student Present. On a new class day, complete the remaining marks and save the Attendance register to include that day in finalized reports. Existing submitted attendance is corrected with an audit entry.
- Files are stored in the database, limited to 3 MB each for this workflow. Batch deletion removes its learning files and requests.

For the existing Vercel deployment, retain its `DATABASE_URL`, `FLASK_SECRET_KEY`, and cookie/origin settings. Deploy the updated repository using the existing Vercel project. New document collections and indexes initialize automatically; existing records remain. Back up the hosted database before production deployment. This local update does not itself publish to GitHub or Vercel.

The older setup and feature documentation follows; Google configuration applies only to the legacy integration.

# Classroom — Student Attendance & Test Management

React 19 / Vite / Tailwind dashboard, Flask REST API, SQLite for local use or hosted PostgreSQL for Vercel, real Google Forms API, Recharts, and Pandas/OpenPyXL reports. A new database starts empty. No mock data or fallback storage is used by the application.

## Online hosting with Vercel

Follow [DEPLOYMENT.md](DEPLOYMENT.md) to deploy the React frontend and Flask API
with persistent hosted PostgreSQL and create the first account in your browser.
`DATABASE_URL` selects PostgreSQL; local development continues to use SQLite by default.

## Windows setup

Requires Python 3.11+ and Node 22+. Storage uses Python's built-in SQLite; no database server is needed. The file defaults to `backend/data/classroom.sqlite3`, configurable with `SQLITE_PATH` in `backend/.env`. Relative paths are resolved from the backend directory.

First-time setup in PowerShell:

```powershell
Set-Location -LiteralPath 'D:\R&D'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set `FLASK_SECRET_KEY` and `TOKEN_ENCRYPTION_KEY` in `backend/.env` to the generated values. Keep both stable between restarts. Set `ADMIN_EMAIL=admin` and `ADMIN_PASSWORD=123456` for the requested local login. Run account setup once; editing environment credentials later does not change an existing account's password.

```powershell
Set-Location -LiteralPath 'D:\R&D\backend'
..\.venv\Scripts\python.exe manage.py
..\.venv\Scripts\python.exe run.py
```

Keep that terminal running. Open a second terminal:

```powershell
Set-Location -LiteralPath 'D:\R&D\frontend'
npm install
npm run dev
```

After first-time setup, double-click `start.bat` in the project root to launch both servers in separate terminal windows. Press Ctrl+C in each window to stop them.

Open **http://localhost:5173** and sign in. Vite proxies `/api` to `127.0.0.1:5000`. An `ECONNREFUSED` proxy error means the backend is not listening: start `run.py` and check its terminal for errors. `/api/health` checks SQLite connectivity.

SQLite starts with a new database; existing MongoDB records are not imported. Back up the SQLite file with SQLite's backup tools or stop the app before copying its database files.

## Google Cloud configuration — trainer authorization required

1. Create/select a Google Cloud project and enable **Google Forms API** in APIs & Services.
2. Configure Google Auth Platform / OAuth consent screen. Choose your organization audience or External, add your trainer as a test user while the app is in Testing, and provide the required app/support information.
3. Add these scopes: `https://www.googleapis.com/auth/forms.body` and `https://www.googleapis.com/auth/forms.responses.readonly`. The app requests no Drive-wide access. Public distribution may require Google verification for the requested scopes.
4. Create an OAuth client of type **Web application**. Add the exact authorized redirect URI `http://localhost:5000/api/google/callback`. Production needs its own HTTPS URI.
5. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` in `backend/.env`; restart Flask.
6. In **Registration Form**, click **Connect Google account** and authorize the trainer's own Google account. Offline consent is requested; refresh credentials are encrypted using Fernet in `google_connections`, never returned to React.
7. Select a batch and click **Create registration form**. The backend calls `forms.create`, adds three required questions with `forms.batchUpdate`, persists returned question IDs, and calls `forms.setPublishSettings` with both publication and accepting-responses enabled.
8. Open **Edit form & access** and verify Google responder permissions. Publishing does not override Workspace policy or responder access rules. Test the responder link with an intended student's account before sharing.
9. Submit a registration and click **Sync now**. Every response page is fetched. The original Google response ID makes repeated imports idempotent even after a batch transfer. Duplicate/invalid submissions are shown in the review table and are never silently merged. Open Students and review the matching email/mobile. Either correct the existing record or Google submission and sync again, or resolve the review by explicitly linking an existing student or ignoring the response with a required reason. Resolutions are audited and skipped by future syncs.

Creation failures retain the actual Google form ID/edit URL with `setup_failed` status. Inspect the form and correct Google setup before creating another. No fake form or successful-sync fallback exists. Sync errors retain imported records and display reconnection guidance. Testing-mode Google grants may expire according to Google's policies; reconnect when required. Automatic polling is intentionally not enabled; use manual sync.

Google reference: [Publishing forms and responder access](https://developers.google.com/workspace/forms/api/guides/publish-form), [setPublishSettings](https://developers.google.com/workspace/forms/api/reference/rest/v1/forms/setPublishSettings).

## Implemented workflow

- Trainer login, signed HttpOnly session cookie, CSRF tokens for writes/login, restricted CORS, persistent login attempt limits, trainer/admin authorization, security headers.
- Multiple batches, student search and pagination, manual registration/editing, activation/deactivation, student histories, and effective-today batch transfers.
- Unique per-batch normalized email/mobile; conflicts return HTTP 409 with an explicit review message. Google imports also preserve a unique response identity.
- Attendance begins unmarked. Saved dates reload their marks. Every eligible student must be marked before bulk upsert. Corrections require confirmation and a reason and create an audit record. Per-day leases serialize writes; abandoned leases expire in 60 seconds. Marks, audit entries and submission metadata commit together in a SQLite transaction.
- Holidays/non-class days are separate calendar entries and cannot receive attendance. Submitted days cannot be converted to non-class days through the API.
- Unlimited tests per batch, completion matrix, completion timestamps and notes, default not-completed state, enrollment-based test eligibility, independent of attendance. Optional marks obtained, maximum marks, and feedback can be saved per student and test.
- Dashboard, configurable low-attendance threshold (75% default), four chart types, daily and student reports, today/week/month/custom range, batch/student filters.
- Filtered Excel exports with Students, Daily Attendance, Absent Students, Test Status, Summary worksheets. CSV exports use a ZIP containing the equivalent five CSVs. Formula-like strings are escaped to prevent spreadsheet formula execution.
- Student profile attendance/test history and latest 100 audit entries in Settings. No historical records are deleted on deactivation.

## Calculation rules

Attendance dates are strict `YYYY-MM-DD` strings in Asia/Kolkata. Timestamps are UTC ISO strings; the UI displays IST. Google response enrollment dates come from the submission timestamp in IST. Enrollment histories use inclusive start / exclusive end intervals. Transfers become effective today and keep previous batch history. Deactivation excludes the learner from new entry; existing marks remain eligible for historical reports. No backdated enrollment edits or batch transfers are allowed.

Eligible class days in a student report are submitted class dates intersecting that student's historical enrollment. Planned/unsubmitted dates do not become absences. Attendance percentage is `present / marked eligible days * 100`. Missing marks are reported separately; a zero denominator displays **N/A**. Test percentage is `completed assigned tests / assigned tests * 100`, with N/A for no assignments. Report date filters apply to attendance dates and test scheduled dates; test completion is the **current state**, not a historical as-of snapshot.

## Tests and build

### Run with Docker

Install and start Docker Desktop with Linux containers enabled. Keep your existing `backend/.env`; Compose passes its settings to the backend at runtime. Environment files, credentials, the local email test script, and database files are excluded from image build contexts. Stop the existing backend/frontend processes before starting containers to free ports 5000 and 5173 and avoid writing to the same database from both setups.

From the repository root:

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

Open `http://localhost:5173`. The frontend serves the built React application through Nginx and forwards `/api` to Flask running under Waitress. The existing `http://localhost:5000/api/google/callback` OAuth redirect continues to work locally. Keep `FRONTEND_URL=http://localhost:5173` and `COOKIE_SECURE=false` for local HTTP.

SQLite is retained for this setup; Docker does not require switching to an external database. `backend/data` is mounted into the backend, so existing students, attendance, test files, and accounts remain available and survive rebuilds or `docker compose down`. Back up this folder with the backend stopped. On a Linux host, this folder must be writable by container UID 10001. The database is not included in the image: moving to another machine requires copying its data separately.

For a fresh empty database, set `ADMIN_EMAIL` and a strong `ADMIN_PASSWORD` in `backend/.env`, then explicitly create the trainer account:

```powershell
docker compose exec backend python manage.py
```

Existing accounts do not need this step. To stop the application:

```powershell
docker compose down
```

After changing environment variables, run `docker compose up -d --force-recreate backend`; rebuild with `docker compose up --build -d` after code changes. Public hosting additionally requires a domain/HTTPS, matching `FRONTEND_URL` and Google OAuth redirect settings, and `COOKIE_SECURE=true`. These containers run on a Docker-capable host; this configuration does not deploy containers to Vercel.

### Automatic attendance email

Copy the settings from `backend/smtp.env.example` into `backend/.env`, set the SMTP password locally, and restart the backend. Gmail SMTP uses a Google App Password with two-step verification enabled. Never put your normal account password into source files or chat.

After the first successful attendance submission for a batch/date, the backend sends one plain-text email to all active students enrolled in that batch on that date, listing absent students by name and asking them to review missed content and attend the next class. The date is stated explicitly, including for backdated submissions. Recipient addresses are hidden from other students. No email is sent when everyone is present.

Attendance saves before contacting SMTP. The response includes `emailNotification.status`: `sent` (accepted by SMTP, not a guarantee of inbox delivery), `partial`, `failed`, `not_configured`, `no_absences`, or `no_recipients`. Status is also persisted on the class-day record. Sending uses STARTTLS and a 20-second socket timeout. Corrections do not send again. Failed, partial, or interrupted attempts are not automatically retried, since SMTP may already have accepted some recipients; check your sender account before manually following up. A process interruption before the send attempt may require manual follow-up as well.

Tests exercise the real SQLite storage, including file persistence, uniqueness across connections, and attendance rollback on failure. Google API calls are mocked in tests.

```powershell
Set-Location -LiteralPath 'D:\R&D'
.\.venv\Scripts\python.exe -m pytest backend/tests -q
Set-Location frontend
npm run build
```

Tests use isolated SQLite databases and never call a real Google account or modify the application's local database.

## API layout

All business routes require a trainer session. Success: `{"data": ...}`. Errors: `{"error":{"message":"..."}}`. Validation 422, duplicate 409, authentication 401, CSRF/authorization 403, database failures 503, Google failures 502.

| Area | Routes |
| --- | --- |
| Auth | GET `/api/auth/csrf`, POST `/api/auth/login`, GET `/api/auth/me`, POST `/api/auth/logout` |
| Batches | GET / POST `/api/batches` |
| Students | GET / POST `/api/students`, GET / PATCH `/api/students/:id` |
| Google | POST `/api/google/connect`, GET `/api/google/callback`, GET `/api/google/forms`, POST `/api/google/forms/create`, POST `/api/google/forms/:id/sync` |
| Attendance | GET / PUT `/api/attendance`, GET `/api/attendance/summary`, PUT `/api/class-days` |
| Tests | GET / POST `/api/tests`, GET `/api/tests/matrix`, PUT `/api/tests/:testId/students/:studentId` |
| Reports | GET `/api/reports/daily`, `/api/reports/students`, `/api/reports/overview`, `/api/reports/export` |
| Settings | GET / PATCH `/api/settings`, GET `/api/audit` |

`students` accepts `batchId`, `status`, `search`, `page`, `limit` (max 500). Attendance uses `batchId` and `date`. Reports use `batchId`, `studentId`, `start`, `end`; export also uses `format=xlsx|csv`. Duplicate response resolution uses POST `/api/google/forms/:formId/reviews/:responseId/resolve` with `action`, `reason`, and `studentId` for linking. Additional collections: encrypted `google_connections`, audited `google_response_reviews` and login rate-limit `login_attempts`.

## Production deployment and verification limits

This repository contains the application, not a configured deployment. Before live use, configure SQLite file permissions and backups, configure Google credentials and trainer consent, and test end to end with real Google and SQLite. Unit/API tests cannot certify real OAuth, responder access, or SQLite behavior under infrastructure failures. Browser interaction testing requires a browser environment.

Serve `frontend/dist` with an HTTPS reverse proxy and forward `/api` to Flask/Waitress on the same site. Set `FRONTEND_URL` to the exact HTTPS frontend origin and `COOKIE_SECURE=true`; set a stable secret and encryption key through your host's secret manager. Use a production WSGI server instead of Flask's development server for deployment.

```powershell
Set-Location -LiteralPath 'D:\R&D\backend'
..\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:5000 run:app
```

SQLite unique indexes enforce record identity and duplicate checks. Attendance marks, audit entries, and submission metadata commit in one SQLite transaction. SQLite serializes writers with a busy timeout. Search and reports currently load documents into memory, so this storage is intended for modest classroom datasets. No password-reset or account-management screen is included.

## Test files and test-day attendance

In Tests, select a file under a test and click Save file. Multiple files up to 10 MB each are stored in the SQLite database and can be downloaded by signed-in trainers. Include the database in backups to retain files.

For test-day attendance, mark students Completed in Tests first. In Attendance choose the scheduled date, choose Test day, select a test scheduled for that batch and date, and click Save day type. Only completed students appear; other students are excluded from that day in attendance reports. Submit Present/Absent marks normally. The participant list is preserved at submission, so later completion changes do not rewrite historical attendance. Submitted dates cannot change day type.

In Tests, click Marks & feedback beside a student/test to enter a score and feedback. Reports shows a Student test details table when a student is selected, using the selected date range; Excel and CSV Test Status exports include the same marks and feedback. Missing scores display as Not entered; a score of zero is retained.
