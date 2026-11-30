# Retail Discount Intelligence

Customer segmentation, churn risk and **margin-aware discount targeting** for multi-platform Indian e-commerce
(Flipkart, Amazon, Myntra, Meesho, JioMart), with a Flask web dashboard on top of MS SQL Server.

> **Data is simulated.** There is no public API with real customer-level orders, so a generator produces 2012-today
> orders and a daily feed keeps them current. Platform launch dates and sale windows are approximations.
> Read [Limitations](#limitations) before drawing any business conclusion.

## What it answers

- Who are the **repeat** customers, and on which platform?
- Who buys **only when there is a discount** and who buys at full price?
- Which customers are about to leave, and **is a discount worth giving them** after margin?

## Screenshots

| Overview (dark)                                 | Segments (light)                                 |
| ----------------------------------------------- | ------------------------------------------------ |
| ![Overview](docs/screenshots/overview-dark.png) | ![Segments](docs/screenshots/segments-light.png) |

The site follows the device theme (light or dark) and has a manual toggle. It works on mobile and desktop.

## Main ideas

- **Discount Dependency Score (DDS)** = share of a customer's orders that carried a discount or fell on a sale day.
  Types: `sale_only` (> 0.70), `mixed`, `full_price_loyal` (< 0.30), `insufficient_history` (< 3 orders).
- **Margin-adjusted CLV** = margin per order x orders per year x 2-year lifespan (category margins are assumed).
- **Churn model**: active repeat customers, label = no order in the next 90 days, strict time-based split (no leakage).
  Compared: recency rule, logistic regression, XGBoost with and without discount features, SHAP explanations.
- **Policy simulator**: compares No discount, Blanket, Random, Value-based, Churn-risk, Margin-aware (no DDS) and
  DDS-aware targeting for the same budget, across assumed response strengths (LAMBDA), discount depths and margins.

## Results so far (simulated data, one run - numbers move a little as the daily feed adds orders)

| Check                                                                | Result                                                                                                                                                  |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| DDS type vs hidden true type                                         | about 66% agreement (n = 7,510 customers with 3+ orders)                                                                                                |
| Churn ROC-AUC, test window                                           | rule 0.651, logistic 0.668, XGBoost 0.651, XGBoost + DDS features 0.649                                                                                 |
| Policy simulation (10% discount, 40% margin, 30% budget, LAMBDA 0.5) | main gain comes from **margin-aware targeting**; DDS-aware adds only a little over margin-aware (about INR 14,976 vs 14,670, confidence ranges overlap) |

Honest reading: **DDS did not improve churn prediction here**, and the churn model is only about as good as a simple
recency rule. The useful finding is that blanket discounts lose money and margin-aware targeting does not.
Whether DDS adds value on top needs a real A/B test.

## Features

- Pages: Overview, Segments, Platforms, Discount policy, At-risk customers (admin), Users (admin), Account
- Login for **users** and a separate **admin** login; self-registration (viewer only); password reset by e-mail link
- Downloads: executive PDF, MIS Excel, SQL report Excel (admin)
- AI executive summary (Gemini free tier, optional): written in the background, **every number is checked against the data**
  and the text is rejected if one does not match; the rule-based summary is shown meanwhile
- `daily_job.py`: simulated live feed, features, churn model and segments in one command

## Project layout

```
src/        generate_data, etl, features, churn_model, segment, policy_sim, live_feed, daily_job, create_user
app/        Flask site: app.py, auth.py, analytics.py, services/ (pdf, excel, sql report, summary, mailer), templates/, static/
sql/        01_schema.sql, 04_views.sql, 06_auth_upgrade.sql, 07_auth_fix.sql
reports/    model and policy outputs (created by the scripts)
docs/       screenshots, notes
```

## Quick start (Windows, MS SQL Server 2019+ / Express, ODBC Driver 17 or 18)

```bat
git clone https://github.com/w6381980-cell/retail-discount-intelligence.git
cd retail-discount-intelligence
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
copy .env.example .env
```

1. Edit `.env`: set `DB_SERVER` (the name in the SSMS connect box) and a long random `SECRET_KEY`.
2. In SSMS run `sql\01_schema.sql`, then `sql\04_views.sql`, `sql\06_auth_upgrade.sql`, `sql\07_auth_fix.sql`.
3. Create data and load it:
   ```bat
   python src\generate_data.py --customers 15000
   python src\etl.py
   python src\daily_job.py
   python src\policy_sim.py
   ```
4. Create the first admin: `python src\create_user.py you@example.com admin`
5. Start the site: `python app\app.py` and open http://127.0.0.1:5000 (use the **Admin** tab for the admin).

No database? Try `set DATA_SOURCE=csv` and `python app\app.py` (demo users are printed in the console).

### Run it every day

```bat
schtasks /Create /SC DAILY /ST 02:00 /TN "RetailDI_Daily" /TR "C:\path\to\.venv\Scripts\python.exe C:\path\to\src\daily_job.py"
```

### Optional settings in `.env`

| Setting                                                | Purpose                                                                                                           |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------- |
| `GEMINI_API_KEY`, `GEMINI_MODEL`                       | AI summary (free key from Google AI Studio). Run `python src\test_gemini.py` to find a model that works right now |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | password-reset e-mails (Gmail app password works). Without them the reset link is printed in the terminal         |
| `APP_BASE_URL`                                         | public address used inside reset links when deployed                                                              |
| `REGISTRATION_OPEN`                                    | `0` = only admins create users                                                                                    |

## Security notes

Passwords are stored as salted hashes (scrypt). Forms use CSRF tokens, logins are rate limited, reset links are signed,
expire in 30 minutes and work once, and the reset page does not reveal whether an e-mail exists. Never commit `.env`.
Registration does **not** verify the e-mail address yet.

## Limitations

- All data is simulated; the customer behaviour model is my own assumption, so results describe the simulator, not the market.
- The policy simulation uses an **assumed** discount response and favours low-probability customers by construction.
  Confidence ranges cover only the selected customers.
- Category margins and customer lifespan are assumed values.
- DDS does not improve churn prediction in these experiments.
- No real A/B test, no e-mail verification at sign-up, not yet deployed publicly.

## Roadmap

Uplift modelling with a simulated randomised campaign, calibrated churn probabilities, budget optimisation,
validation on a real coupon dataset, probabilistic CLV (BG/NBD), model-drift page, Docker and CI.

## License

MIT - see [LICENSE](LICENSE).
