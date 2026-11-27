# PocketPilot

A friendly money dashboard for student life. Track everyday expenses, set a monthly allowance, and build savings one contribution at a time.

## Run locally

Requires Python 3.10 or later. No Python packages are needed.

```powershell
python server.py
```

Open <http://127.0.0.1:8000>. Press `Ctrl+C` to stop the server. Local data is stored in `data/pocketpilot.sqlite3` and is excluded from Git.

Local mode is for one person on one computer. It has no sign-in and must not be exposed to the public internet.

## Deploy to Netlify or Vercel with Supabase

The hosted site uses Supabase Authentication and a cloud PostgreSQL database. Each signed-in user can access only their own rows; row-level security is defined in `supabase/schema.sql`.

1. Create a Supabase project.
2. In the Supabase SQL Editor, run the contents of [`supabase/schema.sql`](supabase/schema.sql).
3. Import the GitHub repository as a new project in Netlify and/or Vercel. The checked-in configuration builds the static site from `static/`.
4. In each host's project settings, add these environment variables for the production deployment (and previews if needed):
   - `SUPABASE_URL` — the project URL from Supabase.
   - `SUPABASE_ANON_KEY` — the public/anon key from Supabase.
5. In Supabase Authentication settings, set the Site URL to your preferred production URL and add both deployed site URLs to the allowed redirect URLs.
6. Deploy. Netlify and Vercel run `scripts/write_config.py` to generate `static/config.js` from the environment variables. That generated file is ignored by Git.

The anon key is designed for browser use and is protected by the database policies. **Never put a Supabase service-role key in the browser or either host's build variables.** Keep email confirmation enabled if you want to verify new accounts.

The repository does not contain Supabase credentials. If both variables are unset, the site deploys to a setup-required screen; its account, budget, and savings features remain unavailable until Supabase is configured. If only one variable is set, the build fails with a clear error.

## What it does

- Shows monthly allowance, spending, money remaining, and savings.
- Records expenses and groups this month’s spending by category.
- Shows a seven-day spending snapshot.
- Tracks savings contributions separately from expenses.

## Local API

These endpoints are used only by the local Python server. The deployed frontend reads and writes through Supabase.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/state` | Load the local budget, expenses, and savings |
| `POST` | `/api/transactions` | Add a local expense |
| `PUT` | `/api/budget` | Update the local allowance and savings goal |
| `POST` | `/api/savings` | Add a local savings contribution |
