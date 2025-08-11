import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Flask, render_template, request, redirect, url_for, flash, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from email.utils import formataddr

import pandas as pd
from io import BytesIO
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.lib.units import cm

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
import smtplib, ssl
from email.mime.multipart import MIMEMultipart
from email.mime_text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

# --- App setup ---
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret")
db_url = os.getenv("DATABASE_URL", "sqlite:///local.db")
app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"

ROLES = ("dipendente", "socio", "admin")

# --- Models ---
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), default="dipendente", nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active_user = db.Column(db.Boolean, default=True)

    def get_id(self):
        return str(self.id)

class Corrispettivo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.Date, nullable=False, index=True)
    contanti_cassa = db.Column(db.Numeric(10,2), default=0)
    pos_cassa = db.Column(db.Numeric(10,2), default=0)
    contanti_apex = db.Column(db.Numeric(10,2), default=0)
    pos_apex = db.Column(db.Numeric(10,2), default=0)
    contanti_crea = db.Column(db.Numeric(10,2), default=0)
    pos_crea = db.Column(db.Numeric(10,2), default=0)
    tot_fattura = db.Column(db.Numeric(10,2), default=0)
    note = db.Column(db.Text, default="")
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# --- Auth ---
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- Utils ---
def parse_decimal(value):
    try:
        s = str(value).replace(",", ".").strip()
        return round(float(s), 2)
    except:
        return 0.0

def is_socio_or_admin():
    return current_user.is_authenticated and current_user.role in ("socio", "admin")

def is_admin():
    return current_user.is_authenticated and current_user.role == "admin"

def rome_today():
    return datetime.now(ZoneInfo("Europe/Rome")).date()

# Auto create DB tables
@app.before_request
def ensure_db():
    try:
        db.create_all()
    except Exception as e:
        app.logger.warning(f"DB init skipped: {e}")

# --- Routes ---
@app.route("/")
@login_required
def index():
    last = Corrispettivo.query.order_by(Corrispettivo.data.desc()).limit(14).all()
    dfrom = rome_today() - timedelta(days=30)
    recs = Corrispettivo.query.filter(Corrispettivo.data >= dfrom).all()
    total_30 = sum([float(r.contanti_cassa or 0)+float(r.pos_cassa or 0)+float(r.contanti_apex or 0)+float(r.pos_apex or 0)+float(r.contanti_crea or 0)+float(r.pos_crea or 0)+float(r.tot_fattura or 0) for r in recs])
    return render_template("index.html", last=last, total_30=total_30)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email","").strip().lower()
        password = request.form.get("password","")
        u = User.query.filter_by(email=email).first()
        if u and check_password_hash(u.password_hash, password) and u.is_active_user:
            login_user(u)
            return redirect(url_for("index"))
        flash("Credenziali non valide.", "danger")
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

@app.route("/nuovo", methods=["GET","POST"])
@login_required
def nuovo():
    if request.method == "POST":
        data = request.form.get("data")
        if not data:
            flash("Data obbligatoria", "danger")
            return redirect(url_for("nuovo"))
        r = Corrispettivo(
            data = datetime.strptime(data, "%Y-%m-%d").date(),
            contanti_cassa = parse_decimal(request.form.get("contanti_cassa")),
            pos_cassa = parse_decimal(request.form.get("pos_cassa")),
            contanti_apex = parse_decimal(request.form.get("contanti_apex")),
            pos_apex = parse_decimal(request.form.get("pos_apex")),
            contanti_crea = parse_decimal(request.form.get("contanti_crea")),
            pos_crea = parse_decimal(request.form.get("pos_crea")),
            tot_fattura = parse_decimal(request.form.get("tot_fattura")),
            note = request.form.get("note","").strip(),
            created_by = current_user.id
        )
        db.session.add(r)
        db.session.commit()
        flash("Registrazione salvata.", "success")
        return redirect(url_for("index"))
    return render_template("nuovo.html", today=rome_today())

@app.route("/lista")
@login_required
def lista():
    start = request.args.get("start")
    end = request.args.get("end")
    q = Corrispettivo.query
    if start:
        q = q.filter(Corrispettivo.data >= datetime.strptime(start, "%Y-%m-%d").date())
    if end:
        q = q.filter(Corrispettivo.data <= datetime.strptime(end, "%Y-%m-%d").date())
    recs = q.order_by(Corrispettivo.data.desc()).all()
    return render_template("lista.html", recs=recs, start=start, end=end)

@app.route("/stats")
@login_required
def stats():
    recs = Corrispettivo.query.order_by(Corrispettivo.data.asc()).all()
    df = pd.DataFrame([{
        "data": r.data,
        "totale": float(r.contanti_cassa or 0)+float(r.pos_cassa or 0)+float(r.contanti_apex or 0)+float(r.pos_apex or 0)+float(r.contanti_crea or 0)+float(r.pos_crea or 0)+float(r.tot_fattura or 0)
    } for r in recs])
    weekly = []
    monthly = []
    if not df.empty:
        df["data"] = pd.to_datetime(df["data"])
        df["week"] = df["data"].dt.to_period("W").apply(lambda r: r.start_time.date())
        df["month"] = df["data"].dt.to_period("M").apply(lambda r: r.start_time.date())
        w = df.groupby("week")["totale"].sum().reset_index().sort_values("week", ascending=False)
        m = df.groupby("month")["totale"].sum().reset_index().sort_values("month", ascending=False)
        weekly = list(w.itertuples(index=False, name=None))
        monthly = list(m.itertuples(index=False, name=None))
    return render_template("stats.html", weekly=weekly, monthly=monthly)

@app.route("/export/excel")
@login_required
def export_excel():
    start = request.args.get("start")
    end = request.args.get("end")
    q = Corrispettivo.query
    if start:
        q = q.filter(Corrispettivo.data >= datetime.strptime(start, "%Y-%m-%d").date())
    if end:
        q = q.filter(Corrispettivo.data <= datetime.strptime(end, "%Y-%m-%d").date())
    recs = q.order_by(Corrispettivo.data.asc()).all()
    df = pd.DataFrame([{
        "Data": r.data.isoformat(),
        "Tot Contanti (cassa autom)": float(r.contanti_cassa or 0),
        "Totale POS (cassa autom)": float(r.pos_cassa or 0),
        "Tot Contanti (Apex)": float(r.contanti_apex or 0),
        "Tot POS (Apex)": float(r.pos_apex or 0),
        "Tot Contanti (Crea)": float(r.contanti_crea or 0),
        "Tot POS (Crea)": float(r.pos_crea or 0),
        "Tot Fattura": float(r.tot_fattura or 0),
        "Note": r.note or ""
    } for r in recs])
    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df.to_excel(writer, index=False, sheet_name="Corrispettivi")
    output.seek(0)
    return send_file(output, as_attachment=True, download_name="corrispettivi.xlsx")

@app.route("/export/pdf")
@login_required
def export_pdf():
    start = request.args.get("start")
    end = request.args.get("end")
    q = Corrispettivo.query
    if start:
        q = q.filter(Corrispettivo.data >= datetime.strptime(start, "%Y-%m-%d").date())
    if end:
        q = q.filter(Corrispettivo.data <= datetime.strptime(end, "%Y-%m-%d").date())
    recs = q.order_by(Corrispettivo.data.asc()).all()

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=landscape(A4))
    width, height = landscape(A4)

    c.setFont("Helvetica-Bold", 14)
    c.drawString(2*cm, height-1.5*cm, "Registro Corrispettivi")
    c.setFont("Helvetica", 10)
    c.drawString(2*cm, height-2.2*cm, f"Intervallo: {start or '-'} → {end or '-'}")

    y = height-3.2*cm
    headers = ["Data", "Cont Cassa", "POS Cassa", "Cont Apex", "POS Apex", "Cont Crea", "POS Crea", "Fattura", "Note"]
    colw = [3*cm, 2.5*cm, 2.5*cm, 2.5*cm, 2.5*cm, 2.5*cm, 2.5*cm, 2.5*cm, 10*cm]

    x = 1*cm
    c.setFont("Helvetica-Bold", 9)
    for i, h in enumerate(headers):
        c.drawString(x, y, h)
        x += colw[i]
    y -= 0.6*cm
    c.setFont("Helvetica", 9)

    total = 0.0
    for r in recs:
        x = 1*cm
        row = [
            r.data.isoformat(),
            f"{float(r.contanti_cassa or 0):.2f}",
            f"{float(r.pos_cassa or 0):.2f}",
            f"{float(r.contanti_apex or 0):.2f}",
            f"{float(r.pos_apex or 0):.2f}",
            f"{float(r.contanti_crea or 0):.2f}",
            f"{float(r.pos_crea or 0):.2f}",
            f"{float(r.tot_fattura or 0):.2f}",
            (r.note or "")[:80]
        ]
        total += sum([float(r.contanti_cassa or 0), float(r.pos_cassa or 0), float(r.contanti_apex or 0), float(r.pos_apex or 0), float(r.contanti_crea or 0), float(r.pos_crea or 0), float(r.tot_fattura or 0)])
        if y < 2*cm:
            c.showPage()
            y = height-2*cm
        for i, val in enumerate(row):
            c.drawString(x, y, str(val))
            x += colw[i]
        y -= 0.5*cm

    y -= 0.5*cm
    c.setFont("Helvetica-Bold", 10)
    c.drawString(1*cm, y, f"Totale complessivo: {total:.2f} €")

    c.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name="corrispettivi.pdf")

# --- Users admin ---
@app.route("/utenti")
@login_required
def utenti():
    if not is_admin():
        flash("Solo admin.", "warning")
        return redirect(url_for("index"))
    users = User.query.order_by(User.role.desc(), User.email.asc()).all()
    return render_template("utenti.html", users=users)

@app.route("/utenti/nuovo", methods=["POST"])
@login_required
def utenti_nuovo():
    if not is_admin(): return ("", 403)
    email = request.form["email"].strip().lower()
    name = request.form["name"].strip()
    role = request.form["role"]
    pw = request.form["password"]
    if role not in ROLES:
        role = "dipendente"
    if User.query.filter_by(email=email).first():
        flash("Email già presente", "danger")
        return redirect(url_for("utenti"))
    u = User(email=email, name=name, role=role, password_hash=generate_password_hash(pw))
    db.session.add(u)
    db.session.commit()
    flash("Utente creato.", "success")
    return redirect(url_for("utenti"))

@app.route("/utenti/toggle/<int:uid>")
@login_required
def utenti_toggle(uid):
    if not is_admin(): return ("", 403)
    u = User.query.get_or_404(uid)
    u.is_active_user = not u.is_active_user
    db.session.commit()
    return redirect(url_for("utenti"))

@app.route("/settings")
@login_required
def settings():
    if not is_admin():
        flash("Solo admin.", "warning")
        return redirect(url_for("index"))
    return render_template("settings.html",
        mail_from=os.getenv("MAIL_FROM",""),
        mail_user=os.getenv("MAIL_USERNAME",""),
        schedule=os.getenv("REPORT_SCHEDULE_CRON","0 8 * * *"))

# --- Email reports ---
def get_soci_emails():
    soci = User.query.filter(User.role.in_(["socio","admin"]), User.is_active_user==True).all()
    return [u.email for u in soci]

def render_report_html(start=None, end=None):
    q = Corrispettivo.query
    if start: q = q.filter(Corrispettivo.data >= start)
    if end: q = q.filter(Corrispettivo.data <= end)
    recs = q.order_by(Corrispettivo.data.asc()).all()
    total = sum([float(r.contanti_cassa or 0)+float(r.pos_cassa or 0)+float(r.contanti_apex or 0)+float(r.pos_apex or 0)+float(r.contanti_crea or 0)+float(r.pos_crea or 0)+float(r.tot_fattura or 0) for r in recs])
    html = render_template("email_report.html", recs=recs, start=start, end=end, total=total)
    return html

def send_mail(subject, html_body, attachments=None, to=None):
    user = os.getenv("MAIL_USERNAME")
    pwd = os.getenv("MAIL_PASSWORD")
    mail_from = os.getenv("MAIL_FROM", user)
    if not user or not pwd or not mail_from:
        app.logger.warning("Mail env vars missing; skip send.")
        return False

    if to is None:
        to = get_soci_emails()

    msg = MIMEMultipart()
    msg["From"] = formataddr(("Monza Kart Reports", mail_from))
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject

    msg.attach(MIMEText(html_body, "html", "utf-8"))

    for att in attachments or []:
        part = MIMEBase("application", "octet-stream")
        part.set_payload(att["data"].getvalue())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{att["filename"]}"')
        msg.attach(part)

    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx) as server:
        server.login(user, pwd)
        server.sendmail(mail_from, to, msg.as_string())

    return True

@app.route("/report/send")
@login_required
def manual_send_report():
    if not is_socio_or_admin():
        return ("", 403)
    today = rome_today()
    start = today - timedelta(days=1)
    html = render_report_html(start=start, end=today)
    q = Corrispettivo.query.filter(Corrispettivo.data >= start, Corrispettivo.data <= today).order_by(Corrispettivo.data.asc()).all()
    df = pd.DataFrame([{
        "Data": r.data.isoformat(),
        "Tot Contanti (cassa autom)": float(r.contanti_cassa or 0),
        "Totale POS (cassa autom)": float(r.pos_cassa or 0),
        "Tot Contanti (Apex)": float(r.contanti_apex or 0),
        "Tot POS (Apex)": float(r.pos_apex or 0),
        "Tot Contanti (Crea)": float(r.contanti_crea or 0),
        "Tot POS (Crea)": float(r.pos_crea or 0),
        "Tot Fattura": float(r.tot_fattura or 0),
        "Note": r.note or ""
    } for r in q])
    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df.to_excel(writer, index=False, sheet_name="Corrispettivi")
    output.seek(0)

    sent = send_mail(subject=f"Report Corrispettivi {start.isoformat()} → {today.isoformat()}",
                     html_body=html,
                     attachments=[{"filename":"corrispettivi.xlsx","data":output}])
    flash("Email inviata." if sent else "Invio email non configurato.", "info")
    return redirect(url_for("stats"))

# --- Scheduler ---
scheduler = BackgroundScheduler(timezone="Europe/Rome", daemon=True)
cronexp = os.getenv("REPORT_SCHEDULE_CRON")
if cronexp:
    try:
        minute, hour, dom, mon, dow = cronexp.split()
        trigger = CronTrigger(minute=minute, hour=hour, day=dom, month=mon, day_of_week=dow)
        def daily_job():
            with app.app_context():
                today = rome_today()
                start = today - timedelta(days=1)
                html = render_report_html(start=start, end=today)
                q = Corrispettivo.query.filter(Corrispettivo.data >= start, Corrispettivo.data <= today).order_by(Corrispettivo.data.asc()).all()
                df = pd.DataFrame([{
                    "Data": r.data.isoformat(),
                    "Tot Contanti (cassa autom)": float(r.contanti_cassa or 0),
                    "Totale POS (cassa autom)": float(r.pos_cassa or 0),
                    "Tot Contanti (Apex)": float(r.contanti_apex or 0),
                    "Tot POS (Apex)": float(r.pos_apex or 0),
                    "Tot Contanti (Crea)": float(r.contanti_crea or 0),
                    "Tot POS (Crea)": float(r.pos_crea or 0),
                    "Tot Fattura": float(r.tot_fattura or 0),
                    "Note": r.note or ""
                } for r in q])
                output = BytesIO()
                with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                    df.to_excel(writer, index=False, sheet_name="Corrispettivi")
                output.seek(0)
                send_mail(subject=f"Report Corrispettivi {start.isoformat()} → {today.isoformat()}",
                          html_body=html,
                          attachments=[{"filename":"corrispettivi.xlsx","data":output}])
        scheduler.add_job(daily_job, trigger, id="daily_report", replace_existing=True)
        scheduler.start()
    except Exception as e:
        print("Scheduler not started:", e)

# --- CLI init ---
@app.cli.command("init-db")
def init_db():
    db.create_all()
    print("Database creato.")

@app.cli.command("seed-users")
def seed_users():
    seed = [
        ("roberto@monzakart.it", "Roberto", "socio", "ChangeMe!"),
        ("bianchigabriele4@gmail.com", "Gabriele", "dipendente", "ChangeMe!"),
        ("mihailstati0899@gmail.com", "Mihail", "dipendente", "ChangeMe!"),
        ("admin@monzakart.it", "Admin", "admin", "Admin123!")
    ]
    for email, name, role, pw in seed:
        if not User.query.filter_by(email=email).first():
            u = User(email=email, name=name, role=role, password_hash=generate_password_hash(pw))
            db.session.add(u)
    db.session.commit()
    print("Utenti di esempio creati. Ricorda di cambiare le password!")