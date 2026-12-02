# Free online deployment: Neon (database) + Render (website)

Everything here is free. Neon and Render do not show a payment page on their free plan,
but if any sign-up step asks for a card, STOP and do not enter one.

## 1. Neon database

1. neon.com -> sign up (GitHub or Google login) -> Create project (name: retail-di, region: nearest, e.g. Singapore).
2. Dashboard -> **Connect** -> copy the connection string (`postgresql://user:password@...neon.tech/neondb?sslmode=require`).
3. On your PC put it in `.env` (never on GitHub, never in chat):
   `DB_URL=postgresql://...`

## 2. Fill the Neon database from your PC (once)

```
.venv\Scripts\activate
pip install -r requirements.txt
python src\db.py                                   # must print: Connected to database ... PostgreSQL
python src\run_sql.py sql\postgres\01_schema.sql sql\postgres\02_views.sql
python src\etl.py                                  # loads CSV -> Neon
python src\features.py
python src\churn_model.py
python src\segment.py
python src\create_user.py                          # your admin login
```

Check in the Neon **Tables** page that `orders`, `customers`, `customer_features` have rows.

## 3. Website on Render

1. render.com -> sign up with GitHub -> New -> **Web Service** -> pick the repo `retail-discount-intelligence`.
2. Language/Runtime: **Docker**. Instance type: **Free**.
3. Environment variables:
   - `DB_URL` = the Neon string
   - `SECRET_KEY` = a long random text
   - `GEMINI_API_KEY`, `GEMINI_MODEL` (optional)
   - `APP_BASE_URL` = the https address Render gives you (add after first deploy)
   - `REGISTRATION_OPEN` = 1
   - `SMTP_*` (optional; Gmail app password) for the reset e-mail
4. Deploy. First build takes a few minutes. Health check path: `/healthz`.

## What to expect (free tiers)

- Render free: sleeps after 15 min idle, the next visit takes about 1 minute to wake.
- Neon free: sleeps after 5 min idle, wakes in a few seconds.
- Data stays; nothing expires on these two plans (limits can change, re-check their pages).
- The daily live feed still runs from your PC: `python src\daily_job.py` (writes to Neon), then the site shows new numbers within DATA_TTL_SECONDS.
