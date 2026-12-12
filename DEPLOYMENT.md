# Deploy the attendance app to Vercel

The frontend and Flask API use one Vercel project. PostgreSQL stores all accounts,
attendance, Google tokens and uploaded test files. No computer needs to stay on.
Local development still supports SQLite. Existing local data is not uploaded by Git.

## 1. Create an online database

This repository is now linked locally to the existing Neon project
[`steep-brook-77520114`](https://console.neon.tech/app/projects/steep-brook-77520114/)
in organization `org-square-credit-56075503`, on branch `production`.
Its credentials are stored in ignored `.env.local` and the local backend's `.env`.
Use this existing project instead of creating another one. For Vercel, copy its
pooled connection string privately into the production `DATABASE_URL` setting;
local linking does not automatically set Vercel environment variables.

1. Sign in at https://console.neon.tech using your own account.
2. Create a project named `student-attendance`. Choose a region close to your users
   and select the same region for the Vercel function when available.
3. Click **Connect**, enable **Connection pooling**, and copy the PostgreSQL connection
   string. Keep `sslmode=require` (and any other supplied connection parameters).
4. Keep this string private. You will paste it into Vercel as `DATABASE_URL`.

Use a separate database/Neon branch for preview deployments. Do not connect
unreviewed preview code to the production attendance database.

## 2. Generate three secrets

Open your browser developer tools on a trusted page and run this JavaScript in the
Console. It uses your browser's cryptographic random generator, without a website
generating or storing your secrets:

```js
function randomBytes() { return crypto.getRandomValues(new Uint8Array(32)); }
console.log('FLASK_SECRET_KEY=' + Array.from(randomBytes(), b => b.toString(16).padStart(2, '0')).join(''));
console.log('SETUP_TOKEN=' + Array.from(randomBytes(), b => b.toString(16).padStart(2, '0')).join(''));
console.log('TOKEN_ENCRYPTION_KEY=' + btoa(String.fromCharCode(...randomBytes())).replaceAll('+', '-').replaceAll('/', '_'));
```

Save these privately. Keep `FLASK_SECRET_KEY` and `TOKEN_ENCRYPTION_KEY` stable
between deployments. Changing the encryption key makes stored Google tokens unreadable.
Do not use the old example file's keys; those values were previously committed.

## 3. Import GitHub into Vercel

1. Sign in at https://vercel.com with GitHub.
2. Choose **Add New > Project** and import `raja2508200/STUDENT-ATTENDANCE-`.
3. Set **Framework Preset: Other** and **Root Directory: repository root (`./`)**.
   Do not select `frontend` as the root: the API also needs to be deployed.
4. The committed `vercel.json` supplies these settings:
   - Install command: `npm ci --prefix frontend`
   - Build command: `npm run build --prefix frontend`
   - Output directory: `frontend/dist`
5. Add the following **Production** environment variables, then click **Deploy**.

| Name | Value |
| --- | --- |
| `DATABASE_URL` | Pooled connection string copied from Neon |
| `FLASK_SECRET_KEY` | Generated secret |
| `TOKEN_ENCRYPTION_KEY` | Generated Fernet key |
| `SETUP_TOKEN` | Generated one-time setup secret |
| `COOKIE_SECURE` | `true` |
| `FRONTEND_URL` | Your intended production URL, e.g. `https://your-project.vercel.app` |

If the assigned domain differs, update `FRONTEND_URL` in **Settings > Environment
Variables**, then **Redeploy**. Never put secrets in `VITE_` variables or GitHub files.
If a Python version setting is shown, select Python 3.12; `.python-version` also declares it.

## 4. Create your login in the browser

1. Visit `https://YOUR-DOMAIN/api/health`. Expect `{"data":{"status":"ok"}}`.
2. Visit `https://YOUR-DOMAIN/setup.html`.
3. Enter your `SETUP_TOKEN`, your login email and a new password of at least 12 characters.
4. Click **Create account**, then open the main app and sign in.
5. Delete `SETUP_TOKEN` from Vercel environment variables and redeploy.

Setup requires the private token and refuses to create another account once any
account exists. Changing environment variables does not reset an existing password.

## 5. Configure Google Forms (optional)

Manual student entry and attendance do not require Google configuration.

1. In Google Cloud, enable Google Forms API and configure your OAuth consent screen.
2. Create a Web application OAuth client (rotate the previously exposed client secret).
3. Add this exact authorized redirect URI:
   `https://YOUR-DOMAIN/api/google/callback`.
4. Add these Vercel environment variables and redeploy:
   - `GOOGLE_CLIENT_ID`
   - `GOOGLE_CLIENT_SECRET`
   - `GOOGLE_REDIRECT_URI=https://YOUR-DOMAIN/api/google/callback`
5. Sign in to the app and connect your Google account. Add yourself as a Google
   test user if the OAuth app is still in Testing.

For attendance emails, also copy the variable names from `backend/smtp.env.example`
into Vercel and supply your own SMTP credentials. Do not commit them.

## 6. Verify before daily use

Create a batch and a student, mark attendance, sign out, then sign in from another
browser/device and verify the saved records. Upload/download a small test file,
export a report and test Google authorization/email if enabled. Check GitHub's
**Actions > Application checks** for PostgreSQL integration and frontend build results.

Vercel's default function request/response payload limit is 4.5 MB. Test uploads
are limited to 4 MB to leave room for form overhead. Filter large exports into smaller
date ranges; large downloads may require object storage later. Check current plan
quotas in your Vercel and Neon dashboards before relying on a free tier.

## Existing records

A new Neon database starts empty. Keep a backup of `backend/data/classroom.sqlite3`.
Do not assume the cloud account or local data was migrated by deployment. Existing
records require a separate database migration before you switch daily use online.

## Troubleshooting

- Build failure: open Vercel's build log and confirm the repository root is `./`.
- API startup error: check Function Logs, `DATABASE_URL`, SSL parameters and the
  generated `FLASK_SECRET_KEY`; the app intentionally refuses SQLite on Vercel.
- Database connection failure: verify Neon is available and the full pooled URL is correct.
- Setup returns 403: verify `SETUP_TOKEN` is at least 32 characters, matches exactly
  and was included in the deployment's environment.
- Setup returns 409: the database already contains an account; use that account.
- Google redirect error: match the HTTPS callback exactly in Google Cloud and Vercel.
- Login problems: use the production domain consistently, HTTPS, `COOKIE_SECURE=true`
  and a stable `FLASK_SECRET_KEY`.

References: [Vercel Python](https://vercel.com/docs/functions/runtimes/python),
[Vercel limits](https://vercel.com/docs/functions/limitations),
[Neon pooling](https://neon.com/docs/connect/connection-pooling).
