# PocketPilot

A student-focused money dashboard for tracking a monthly budget, expenses, and savings.

## Run locally

The local app uses the Python standard library and SQLite. It is intended for one person on one computer.

```powershell
python server.py
```

Open <http://127.0.0.1:8000>. Local data is stored in `data/pocketpilot.sqlite3` and is excluded from Git. Do not expose this local server to the public internet.

## Hosted setup: Vercel + Render + PostgreSQL

The frontend is a static site on Vercel. The authenticated Python API runs on Render and stores data in PostgreSQL. Supabase is not used.

### 1. Push the project to GitHub

Push the latest project commits to the `main` branch so Vercel and Render can import the updated repository.

### 2. Create the Vercel frontend

Import the GitHub repository as a Vercel project. `vercel.json` configures the static output and build command. The first deployment can be made without `BACKEND_URL`; the site will show a setup message until the API is connected.

### 3. Create PostgreSQL

Create a PostgreSQL database with a managed provider such as Neon. Copy its connection string and keep it private.

### 4. Deploy the API on Render

Create a Render Blueprint from the same GitHub repository using `render.yaml`. Set the prompted variables:

- `DATABASE_URL`: the PostgreSQL connection string.
- `FRONTEND_ORIGIN`: the exact production Vercel origin, such as `https://your-project.vercel.app` (no trailing slash).

Render deploys `api_server.py` and checks `/health`. The API initializes its tables on startup. Keep PostgreSQL separate from the Render service filesystem so data survives service restarts and redeploys.

### 5. Connect Vercel to the API

In Vercel project settings, add `BACKEND_URL` with the Render service's HTTPS origin, for example `https://your-api.onrender.com`. Redeploy the frontend. The Vercel origin in Render's `FRONTEND_ORIGIN` must exactly match the deployed site origin.

### Notes

- Users create accounts with an email and a password of at least 10 characters. Passwords are stored as salted PBKDF2 hashes; sessions expire after 30 days and are revoked when users sign out.
- Each budget, expense, and savings contribution is scoped to the signed-in account.
- Email verification and password-reset emails are not configured. Users who forget their password cannot recover their account through the app.
- A free Render web service may sleep when idle and take longer to answer its first request. Check the database provider's current limits and pricing before creating a database.
- Never commit database connection strings, user credentials, or deployment secrets.

## Local API

The development server in `server.py` provides:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/state` | Load the local budget, expenses, and savings |
| `POST` | `/api/transactions` | Add a local expense |
| `PUT` | `/api/budget` | Update the local allowance and savings goal |
| `POST` | `/api/savings` | Add a local savings contribution |

`api_server.py` is the hosted PostgreSQL API and requires `DATABASE_URL` and `FRONTEND_ORIGIN`.
