"""
app.py - Retail Discount Intelligence website (Flask).

    python app/app.py                        # SQL Server (needs the tables filled, and a user: src/create_user.py)
    set DATA_SOURCE=csv && python app/app.py # CSV test mode, demo users printed in the console
Open http://127.0.0.1:5000  (from a phone on the same Wi-Fi: http://<your-PC-IP>:5000 with HOST=0.0.0.0)
"""
import os
import secrets
import sys
from datetime import date
from functools import wraps
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(APP_DIR))

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from flask import (Flask, Response, abort, flash, redirect, render_template, request,
                   send_file, session, url_for)

import analytics
import auth
from config import SECRET_KEY
from services import excel_mis, mailer, pdf_report, sql_report
from services.summary import generate_summary, summary_source

app = Flask(__name__, root_path=str(APP_DIR))
if SECRET_KEY in ("", "change-me"):
    SECRET_KEY = secrets.token_hex(32)
    print("[warning] SECRET_KEY not set in .env - using a random one (logins reset on restart).")
app.secret_key = SECRET_KEY
if os.getenv("BEHIND_PROXY", "0") == "1":      # hosted behind a TLS proxy (Render, Azure, ...): trust its headers
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("HTTPS", "0") == "1",
                  PERMANENT_SESSION_LIFETIME=8 * 3600)


# ---------- helpers ----------
@app.template_filter("dt")
def fmt_dt(x, fmt="%d %b %Y %H:%M"):
    if not x:
        return "never"
    return x.strftime(fmt) if hasattr(x, "strftime") else str(x)[:19]


@app.template_filter("inr")
def inr(x):
    return f"{x:,.0f}"


def login_required(role=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if "user" not in session:
                return redirect(url_for("login", next=request.path))
            if role and session.get("role") != role:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


@app.before_request
def csrf_protect():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST" and not secrets.compare_digest(request.form.get("csrf", ""), session["csrf"]):
        abort(400)


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Cache-Control"] = "no-store"
    return resp


REGISTRATION_OPEN = os.getenv("REGISTRATION_OPEN", "1") != "0"
RESET_MINUTES = 30


@app.context_processor
def inject():
    return {"registration_open": REGISTRATION_OPEN and auth.managed(),
            "user": session.get("user"), "role": session.get("role"), "csrf": session.get("csrf", ""),
            "endpoint": request.endpoint, "source": analytics.DATA_SOURCE}


@app.errorhandler(403)
def forbidden(e):
    return render_template("message.html", title="Not allowed", text="This page is only for admin users."), 403


@app.errorhandler(RuntimeError)
def data_not_ready(e):
    return render_template("message.html", title="Data not ready", text=str(e)), 503


def base():
    return analytics.load_base()


# ---------- auth ----------
def _login(role, template):
    """Shared by the User tab (role='viewer') and the Admin tab (role='admin')."""
    if request.method == "POST":
        ip = request.remote_addr or "?"
        if auth.too_many_failures(ip):
            return render_template(template, error="Too many attempts. Try again in a few minutes."), 429
        u = auth.verify(request.form.get("email"), request.form.get("password"))
        if u and u["role"] != role:        # right password, wrong door
            auth.log_event(u["email"], ip, "login_wrong_portal")
            msg = ("This is an admin account. Please use the Admin tab." if u["role"] == "admin"
                   else "This account is not an admin account. Please use the User tab.")
            return render_template(template, error=msg), 403
        if u:
            auth.clear_failures(ip)
            session.clear()
            session.permanent = True
            session["user"], session["role"], session["csrf"] = u["email"], u["role"], secrets.token_hex(16)
            auth.record_login(u["email"])
            auth.log_event(u["email"], ip, "login_ok")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("overview"))
        auth.note_failure(ip)
        auth.log_event(request.form.get("email"), ip, "login_fail")
        return render_template(template, error="Wrong email or password."), 401
    return render_template(template, error=None)


@app.route("/login", methods=["GET", "POST"])
def login():
    return _login("viewer", "login.html")


@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    return _login("admin", "admin_login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if not (REGISTRATION_OPEN and auth.managed()):
        return render_template("auth_message.html", title="Registration is closed",
                               text="Ask an administrator to create your account."), 403
    if request.method == "POST":
        ip = request.remote_addr or "?"
        email = (request.form.get("email") or "").strip().lower()
        pw = request.form.get("password") or ""
        if auth.rate_limited("register", ip, 5, 3600):
            return render_template("register.html", error="Too many sign-ups from this address. Try later.",
                                   email=email), 429
        if pw != request.form.get("again"):
            return render_template("register.html", error="The two passwords differ.", email=email), 400
        err = auth.create_user(email, pw, "viewer")
        if err:
            return render_template("register.html", error=err, email=email), 400
        auth.log_event(email, ip, "user_registered")
        flash("Account created. Please log in.", "ok")
        return redirect(url_for("login"))
    return render_template("register.html", error=None, email="")


def _reset_serializer():
    return URLSafeTimedSerializer(app.secret_key, salt="password-reset")


def _hash_tag(user):
    import hashlib
    return hashlib.sha256(user["hash"].encode()).hexdigest()[:12]


@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    if not auth.managed():
        return render_template("auth_message.html", title="Not available",
                               text="Password reset needs SQL Server mode (demo mode has fixed users)."), 200
    sent = False
    if request.method == "POST":
        ip = request.remote_addr or "?"
        if auth.rate_limited("forgot", ip, 5, 3600):
            return render_template("forgot.html", sent=False, error="Too many requests. Try again later."), 429
        email = (request.form.get("email") or "").strip().lower()
        u = auth.get_user(email)
        if u:                                   # same answer whether or not the email exists
            token = _reset_serializer().dumps({"e": u["email"], "h": _hash_tag(u)})
            base_url = os.getenv("APP_BASE_URL", "").rstrip("/") or request.host_url.rstrip("/")
            link = f"{base_url}{url_for('reset', token=token)}"
            text = (f"Hello,\n\nUse this link to choose a new password (valid {RESET_MINUTES} minutes, one use):\n"
                    f"{link}\n\nIf you did not ask for this, ignore this email - your password stays the same.\n")
            html = (f"<p>Hello,</p><p><a href=\"{link}\" style=\"background:#0d9488;color:#fff;padding:10px 16px;"
                    f"border-radius:8px;text-decoration:none\">Choose a new password</a></p>"
                    f"<p>The link is valid for {RESET_MINUTES} minutes and works once.</p>"
                    f"<p>If you did not ask for this, ignore this email - your password stays the same.</p>")
            mailer.send(u["email"], "Reset your password - Retail Discount Intelligence", text, html)
            auth.log_event(u["email"], ip, "reset_requested")
        sent = True
    return render_template("forgot.html", sent=sent, error=None)


@app.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    bad = lambda: (render_template("auth_message.html", title="Link expired",
                                   text="This reset link is invalid, expired or already used. Ask for a new one."), 400)
    if not auth.managed():
        return bad()
    try:
        data = _reset_serializer().loads(token, max_age=RESET_MINUTES * 60)
    except (BadSignature, SignatureExpired):
        return bad()
    u = auth.get_user(data.get("e"))
    if not u or _hash_tag(u) != data.get("h"):        # the password changed since: link already used
        return bad()
    if request.method == "POST":
        if request.form.get("new") != request.form.get("again"):
            return render_template("reset.html", email=u["email"], error="The two passwords differ."), 400
        err = auth.set_password(u["email"], request.form.get("new"))
        if err:
            return render_template("reset.html", email=u["email"], error=err), 400
        auth.log_event(u["email"], request.remote_addr, "password_reset_by_email")
        flash("Password changed. Please log in.", "ok")
        return redirect(url_for("admin_login" if u["role"] == "admin" else "login"))
    return render_template("reset.html", email=u["email"], error=None)


@app.route("/logout", methods=["POST"])
def logout():
    auth.log_event(session.get("user"), request.remote_addr, "logout")
    session.clear()
    return redirect(url_for("login"))


@app.route("/account", methods=["GET", "POST"])
@login_required()
def account():
    msg = err = None
    if request.method == "POST":
        if not auth.managed():
            err = "Demo mode: passwords cannot be changed."
        elif not auth.verify(session["user"], request.form.get("current")):
            err = "Current password is wrong."
        elif request.form.get("new") != request.form.get("again"):
            err = "The two new passwords differ."
        else:
            err = auth.set_password(session["user"], request.form.get("new"))
            if not err:
                auth.log_event(session["user"], request.remote_addr, "password_changed")
                msg = "Password changed."
    return render_template("account.html", msg=msg, err=err)


@app.route("/admin/users", methods=["GET", "POST"])
@login_required(role="admin")
def users():
    msg = err = None
    if not auth.managed():
        return render_template("message.html", title="Users",
                               text="User management needs SQL Server mode (DATA_SOURCE=sql)."), 200
    if request.method == "POST":
        act, target = request.form.get("action"), (request.form.get("email") or "").strip().lower()
        me, ip = session["user"], request.remote_addr
        if act == "create":
            err = auth.create_user(target, request.form.get("password"), request.form.get("role"))
            if not err:
                msg = f"Created {target}."
                auth.log_event(me, ip, f"user_created:{target}")
        elif act == "role":
            err = auth.set_role(target, request.form.get("role"))
            if not err:
                msg = f"Role of {target} updated."
                auth.log_event(me, ip, f"role_changed:{target}")
        elif act == "reset":
            err = auth.set_password(target, request.form.get("password"))
            if not err:
                msg = f"Password of {target} reset."
                auth.log_event(me, ip, f"password_reset:{target}")
        elif act == "delete":
            err = auth.delete_user(target, me)
            if not err:
                msg = f"Deleted {target}."
                auth.log_event(me, ip, f"user_deleted:{target}")
        else:
            err = "Unknown action."
    return render_template("users.html", rows=auth.list_users(), events=auth.recent_events(25),
                           msg=msg, err=err)


@app.route("/healthz")
def healthz():
    """For the hosting platform's health check: no login, no database."""
    return {"status": "ok"}


@app.route("/")
def index():
    return redirect(url_for("overview"))


# ---------- pages ----------
@app.route("/overview")
@login_required()
def overview():
    d = base()
    k, seg, plat = analytics.kpis(d), analytics.segment_summary(d), analytics.platform_table(d)
    cross = analytics.cross_platform_pct(d)
    cards = [("Customers", f"{k['customers']:,}", ""), ("Orders", f"{k['orders']:,}", ""),
             ("Revenue", f"Rs. {k['revenue']/1e7:.2f} Cr", ""), ("Average order", f"Rs. {k['aov']:,.0f}", ""),
             ("Repeat customers", f"{k['repeat_rate_pct']:.0f}%", "bought 2+ times"),
             ("Discounted orders", f"{k['discount_order_pct']:.0f}%", f"Rs. {k['discount_total']:,.0f} given"),
             ("Negative margin CLV", f"{k['negative_clv_pct']:.0f}%", "of customers"),
             ("At-risk", f"{k['at_risk']:,}", f"{k['at_risk_pct']:.0f}% of active repeat")]
    return render_template("overview.html", cards=cards, k=k,
                           summary=generate_summary(k, seg, plat, cross), summary_source=summary_source(),
                           monthly=analytics.jr(analytics.monthly_revenue(d)),
                           seg=analytics.jr(seg), dds=analytics.jr(analytics.dds_mix(d)))


@app.route("/segments")
@login_required()
def segments():
    d = base()
    seg = analytics.segment_summary(d)
    return render_template("segments.html", rows=analytics.jr(seg), actions=analytics.SEGMENT_ACTIONS)


@app.route("/platforms")
@login_required()
def platforms():
    d = base()
    return render_template("platforms.html", rows=analytics.jr(analytics.platform_table(d)),
                           cross=analytics.cross_platform_pct(d))


@app.route("/at-risk")
@login_required(role="admin")
def at_risk():
    return render_template("at_risk.html", rows=analytics.jr(analytics.at_risk_list(base(), 100)))


@app.route("/policy")
@login_required()
def policy():
    p = analytics.policy_table()
    chart = (ROOT / "reports" / "output" / "policy_sensitivity.png").exists()
    return render_template("policy.html", rows=None if p is None else analytics.jr(p), chart=chart)


@app.route("/policy-chart.png")
@login_required()
def policy_chart():
    f = ROOT / "reports" / "output" / "policy_sensitivity.png"
    if not f.exists():
        abort(404)
    return send_file(f, mimetype="image/png")


# ---------- downloads ----------
def _bundle():
    d = base()
    k, seg, plat = analytics.kpis(d), analytics.segment_summary(d), analytics.platform_table(d)
    summary = generate_summary(k, seg, plat, analytics.cross_platform_pct(d))
    return d, k, seg, plat, summary


def _file(data, name, mime):
    return Response(data, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.route("/download/dashboard.pdf")
@login_required()
def dl_pdf():
    d, k, seg, plat, summary = _bundle()
    pdf = pdf_report.build_pdf(k, seg, plat, analytics.monthly_revenue(d), summary)
    return _file(pdf, f"executive_dashboard_{date.today()}.pdf", "application/pdf")


@app.route("/download/mis.xlsx")
@login_required()
def dl_mis():
    d, k, seg, plat, summary = _bundle()
    x = excel_mis.build_mis(k, seg, plat, analytics.monthly_revenue(d), analytics.at_risk_list(d, 200),
                            analytics.policy_table(), summary)
    return _file(x, f"MIS_executive_{date.today()}.xlsx",
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/download/sql-report.xlsx")
@login_required(role="admin")
def dl_sql():
    return _file(sql_report.build_sql_report(), f"SQL_report_{date.today()}.xlsx",
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _warm():
    """Load the data and start the AI summary while the server is starting, so the first visitor is fast."""
    try:
        d = analytics.load_base()
        k, seg, plat = analytics.kpis(d), analytics.segment_summary(d), analytics.platform_table(d)
        generate_summary(k, seg, plat, analytics.cross_platform_pct(d))
        print("[ready] data loaded.")
    except Exception as e:
        print(f"[warm-up skipped] {type(e).__name__}: {e}")


if __name__ != "__main__" and os.getenv("WARM_ON_IMPORT", "0") == "1":     # gunicorn / hosting
    import threading
    threading.Thread(target=_warm, daemon=True).start()

if __name__ == "__main__":
    import threading
    threading.Thread(target=_warm, daemon=True).start()
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5000")),
            debug=os.getenv("FLASK_DEBUG", "0") == "1")
