import json
import os
import secrets
import sqlite3
import urllib.request
import time
from contextlib import contextmanager
from datetime import date, datetime, timezone
from collections import defaultdict
from functools import wraps
from pathlib import Path

import firebase_admin
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for
from firebase_admin import credentials, db as firebase_database
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
DATABASE = Path(os.environ.get("DATABASE_PATH") or (
    "/tmp/clinic.db" if os.environ.get("VERCEL") else BASE_DIR / "clinic.db"
))
FIREBASE_DATABASE_URL = os.environ.get("FIREBASE_DATABASE_URL", "").strip()
firebase_app = None
if FIREBASE_DATABASE_URL:
    service_account_json = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
    if service_account_json:
        firebase_credential = credentials.Certificate(json.loads(service_account_json))
    elif os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        firebase_credential = credentials.Certificate(os.environ["GOOGLE_APPLICATION_CREDENTIALS"])
    else:
        firebase_credential = credentials.ApplicationDefault()
    firebase_app = firebase_admin.initialize_app(
        firebase_credential,
        {"databaseURL": FIREBASE_DATABASE_URL},
    )

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("VERCEL") or os.environ.get("COOKIE_SECURE") == "1"),
)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

WHATSAPP_NUMBER = "919893272948"
CLINIC = {
    "name": "Dr. Leena Srivastava",
    "phone": "+91 98932 72948",
    "address": "130, 134–136, Anand Bazar, Khajrana Main Road, Baikunth Dham, Indore, Madhya Pradesh 452018, India",
    "rating": "4.9",
    "review_count": 151,
}
request_limits = defaultdict(list)
DUMMY_PASSWORD_HASH = generate_password_hash("not-a-real-user-password")


def is_rate_limited(key, limit=20, window_seconds=60):
    now = time.time()
    recent = [timestamp for timestamp in request_limits[key] if now - timestamp < window_seconds]
    request_limits[key] = recent
    if len(recent) >= limit:
        return True
    recent.append(now)
    return False


@contextmanager
def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db():
    with get_db() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                mobile TEXT NOT NULL,
                email TEXT,
                preferred_date TEXT NOT NULL,
                preferred_time TEXT NOT NULL,
                concern TEXT,
                message TEXT,
                status TEXT NOT NULL DEFAULT 'Pending',
                consent INTEGER NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS enquiries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                mobile TEXT NOT NULL,
                email TEXT,
                message TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS chat_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'patient'
                    CHECK (role IN ('patient', 'staff', 'admin')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS sign_in_activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS clinic_devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                location TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Active'
                    CHECK (status IN ('Active', 'Maintenance', 'Retired')),
                usage_hours REAL NOT NULL DEFAULT 0 CHECK (usage_hours >= 0),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_by INTEGER REFERENCES users(id)
            );
            """
        )
        admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if admin_email and admin_password:
            if len(admin_password) < 16:
                raise ValueError("ADMIN_PASSWORD must be at least 16 characters to create the initial admin.")
            existing_admin = db.execute(
                "SELECT id, role FROM users WHERE email = ?",
                (admin_email,),
            ).fetchone()
            if not existing_admin:
                db.execute(
                    "INSERT OR IGNORE INTO users (name, email, password_hash, role) VALUES (?, ?, ?, 'admin')",
                    (
                        os.environ.get("ADMIN_NAME", "Clinic Administrator").strip()[:100],
                        admin_email,
                        generate_password_hash(admin_password),
                    ),
                )
                existing_admin = db.execute(
                    "SELECT id, role FROM users WHERE email = ?",
                    (admin_email,),
                ).fetchone()
            if not existing_admin or existing_admin["role"] != "admin":
                raise ValueError(
                    "ADMIN_EMAIL belongs to a non-admin account. Choose an unused email for initial admin setup."
                )


def save_appointment(data, reference):
    values = (
        reference,
        str(data["name"]).strip()[:100],
        "".join(ch for ch in str(data["mobile"]) if ch.isdigit()),
        str(data.get("email", "")).strip()[:160],
        str(date.fromisoformat(str(data["preferred_date"]))),
        str(data["preferred_time"])[:40],
        str(data.get("concern", "")).strip()[:160],
        str(data.get("message", "")).strip()[:1000],
    )
    if firebase_app:
        record = {
            "reference": values[0],
            "name": values[1],
            "mobile": values[2],
            "email": values[3],
            "preferred_date": values[4],
            "preferred_time": values[5],
            "concern": values[6],
            "message": values[7],
            "status": "Pending",
            "consent": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return firebase_database.reference("appointments", app=firebase_app).push(record).key
    with get_db() as db:
        cursor = db.execute(
            """
            INSERT INTO appointments
            (reference, name, mobile, email, preferred_date, preferred_time, concern, message, consent)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            values,
        )
        return str(cursor.lastrowid)


def save_enquiry(name, mobile, email, message):
    values = (name[:100], mobile[:20], email[:160], message[:1000])
    if firebase_app:
        firebase_database.reference("enquiries", app=firebase_app).push({
            "name": values[0],
            "mobile": values[1],
            "email": values[2],
            "message": values[3],
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return
    with get_db() as db:
        db.execute(
            "INSERT INTO enquiries (name, mobile, email, message) VALUES (?, ?, ?, ?)",
            values,
        )


def save_chat_logs(session_id, user_message, assistant_message):
    if firebase_app:
        ref = firebase_database.reference("chat_logs", app=firebase_app)
        user_key = ref.push().key
        assistant_key = ref.push().key
        created_at = datetime.now(timezone.utc).isoformat()
        ref.update({
            user_key: {
                "session_id": session_id,
                "role": "user",
                "message": user_message,
                "created_at": created_at,
            },
            assistant_key: {
                "session_id": session_id,
                "role": "assistant",
                "message": assistant_message,
                "created_at": created_at,
            },
        })
        return
    with get_db() as db:
        db.execute(
            "INSERT INTO chat_logs (session_id, role, message) VALUES (?, 'user', ?)",
            (session_id, user_message),
        )
        db.execute(
            "INSERT INTO chat_logs (session_id, role, message) VALUES (?, 'assistant', ?)",
            (session_id, assistant_message),
        )


def get_admin_records():
    if firebase_app:
        appointments_data = firebase_database.reference("appointments", app=firebase_app).get()
        enquiries_data = firebase_database.reference("enquiries", app=firebase_app).get()
        if appointments_data is None:
            appointments_data = {}
        if enquiries_data is None:
            enquiries_data = {}
        if not isinstance(appointments_data, dict) or not isinstance(enquiries_data, dict):
            raise ValueError("Firebase appointment and enquiry data must be objects.")
        if any(not isinstance(record, dict) for record in appointments_data.values()):
            raise ValueError("Firebase appointment records must be objects.")
        if any(not isinstance(record, dict) for record in enquiries_data.values()):
            raise ValueError("Firebase enquiry records must be objects.")
        appointments = [
            {"id": key, **record}
            for key, record in appointments_data.items()
        ]
        enquiries = list(enquiries_data.values())
        appointments.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        enquiries.sort(key=lambda row: row.get("created_at", ""), reverse=True)
        return appointments, enquiries
    with get_db() as db:
        appointments = db.execute("SELECT * FROM appointments ORDER BY created_at DESC").fetchall()
        enquiries = db.execute("SELECT * FROM enquiries ORDER BY created_at DESC").fetchall()
    return appointments, enquiries


def set_appointment_status(appointment_id, status):
    if firebase_app:
        firebase_database.reference(
            "appointments/" + appointment_id,
            app=firebase_app,
        ).update({"status": status})
        return
    with get_db() as db:
        db.execute(
            "UPDATE appointments SET status = ? WHERE id = ?",
            (status, appointment_id),
        )


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    with get_db() as db:
        user = db.execute(
            "SELECT id, name, email, role, is_active, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not user or not user["is_active"]:
        session.clear()
        return None
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not get_current_user():
            return redirect(url_for("sign_in", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def staff_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            return redirect(url_for("sign_in", next=request.path))
        if user["role"] not in ("staff", "admin"):
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            return redirect(url_for("sign_in", next=request.path))
        if user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@app.context_processor
def inject_current_user():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]
    return {"current_user": get_current_user, "csrf_token": csrf_token}


@app.before_request
def enforce_form_csrf():
    protected_endpoints = {
        "sign_up", "sign_in", "sign_out", "update_user",
        "create_device", "update_device",
    }
    if request.method == "POST" and request.endpoint in protected_endpoints:
        supplied = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(supplied, expected):
            abort(400)


@app.route("/")
def index():
    return render_template("index.html", clinic=CLINIC)


@app.route("/signup", methods=["GET", "POST"])
def sign_up():
    if get_current_user():
        return redirect(url_for("account"))
    if request.method == "POST":
        if is_rate_limited("signup:" + str(request.remote_addr), 5, 3600):
            flash("Too many signup attempts. Please try again later.", "error")
            return render_template("auth.html", mode="signup"), 429
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")
        if not name or len(name) > 100:
            flash("Enter your name (up to 100 characters).", "error")
        elif len(email) > 254 or "@" not in email or any(ch.isspace() for ch in email):
            flash("Enter a valid email address.", "error")
        elif len(password) < 12:
            flash("Use a password with at least 12 characters.", "error")
        elif len(password) > 1024:
            flash("Use a password no longer than 1024 characters.", "error")
        elif password != confirmation:
            flash("The passwords do not match.", "error")
        else:
            try:
                with get_db() as db:
                    db.execute(
                        "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, 'patient')",
                        (name, email, generate_password_hash(password)),
                    )
            except sqlite3.IntegrityError:
                flash("An account with that email already exists.", "error")
            else:
                flash("Your patient account is ready. Sign in to continue.", "success")
                return redirect(url_for("sign_in"))
    return render_template("auth.html", mode="signup")


@app.route("/signin", methods=["GET", "POST"])
def sign_in():
    if get_current_user():
        return redirect(url_for("account"))
    if request.method == "POST":
        if is_rate_limited("signin:" + str(request.remote_addr), 10, 900):
            flash("Too many sign-in attempts. Please try again later.", "error")
            return render_template("auth.html", mode="signin"), 429
        email = request.form.get("email", "").strip().lower()[:254]
        password = request.form.get("password", "")[:1024]
        with get_db() as db:
            user = db.execute(
                "SELECT id, password_hash, is_active FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            password_ok = check_password_hash(
                user["password_hash"] if user else DUMMY_PASSWORD_HASH,
                password,
            )
            if user and user["is_active"] and password_ok:
                db.execute("INSERT INTO sign_in_activity (user_id) VALUES (?)", (user["id"],))
                session.clear()
                session["user_id"] = user["id"]
                destination = request.form.get("next", "") or request.args.get("next", "")
                if destination.startswith("/") and not destination.startswith("//"):
                    return redirect(destination)
                return redirect(url_for("account"))
        flash("Email or password is incorrect.", "error")
    return render_template("auth.html", mode="signin")


@app.route("/signout", methods=["POST"])
def sign_out():
    session.clear()
    return redirect(url_for("index"))


@app.route("/account")
@login_required
def account():
    return render_template("account.html", user=get_current_user())


@app.route("/api/appointments", methods=["POST"])
def create_appointment():
    if is_rate_limited("appointment:" + request.remote_addr, 10, 60):
        return jsonify({"ok": False, "error": "Too many requests. Please try again shortly."}), 429
    data = request.get_json(silent=True) or {}
    required = ("name", "mobile", "preferred_date", "preferred_time")
    if any(not str(data.get(field, "")).strip() for field in required):
        return jsonify({"ok": False, "error": "Please complete all required fields."}), 400

    mobile = "".join(ch for ch in str(data["mobile"]) if ch.isdigit())
    if mobile.startswith("91") and len(mobile) == 12:
        mobile = mobile[2:]
    if len(mobile) != 10 or not mobile[0] in "6789":
        return jsonify({"ok": False, "error": "Please enter a valid Indian mobile number."}), 400

    try:
        preferred = date.fromisoformat(str(data["preferred_date"]))
    except ValueError:
        return jsonify({"ok": False, "error": "Please enter a valid date."}), 400
    if preferred < date.today():
        return jsonify({"ok": False, "error": "The preferred date cannot be in the past."}), 400
    if not data.get("consent"):
        return jsonify({"ok": False, "error": "Consent is required before submitting personal details."}), 400

    reference = "LS-" + secrets.token_hex(4).upper()
    data["mobile"] = mobile
    save_appointment(data, reference)
    return jsonify({
        "ok": True,
        "reference": reference,
        "status": "Pending",
        "message": "Your request has been received. The clinic must confirm availability.",
    }), 201


@app.route("/api/enquiries", methods=["POST"])
def create_enquiry():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    mobile = str(data.get("mobile", "")).strip()
    message = str(data.get("message", "")).strip()
    if not name or not mobile or not message:
        return jsonify({"ok": False, "error": "Name, mobile number and message are required."}), 400
    save_enquiry(name, mobile, str(data.get("email", "")).strip(), message)
    return jsonify({"ok": True, "message": "Thank you. Your enquiry has been recorded."}), 201


def fallback_chat(message):
    text = message.lower()
    if any(word in text for word in ("timing", "hours", "open", "कितने बजे")):
        return "Clinic timings are currently shown as an editable placeholder. Please verify the schedule with the clinic. You can call +91 98932 72948 or continue on WhatsApp."
    if any(word in text for word in ("location", "address", "map", "where", "कहाँ")):
        return "The clinic is at 130, 134–136, Anand Bazar, Khajrana Main Road, Baikunth Dham, Indore, Madhya Pradesh 452018."
    if any(word in text for word in ("appointment", "booking", "book", "नियत")):
        return "I can help you prepare an appointment request. Use the appointment form and submit your preferred date and time. Requests remain pending until the clinic confirms availability."
    if any(word in text for word in ("hello", "hi", "namaste", "नमस्ते")):
        return "Hello! Welcome to Dr. Leena Srivastava's Dental Clinic. How can I help you?"
    if any(word in text for word in ("service", "treatment", "service")):
        return "You can review proposed service categories on this website. Availability of any treatment should be confirmed directly with the clinic."
    if any(word in text for word in ("toothache", "pain", "swelling", "bleeding")):
        return "I am sorry you are uncomfortable. I cannot diagnose or prescribe medicines. Please arrange a dental assessment promptly. Seek immediate emergency medical care for severe facial swelling, or trouble breathing or swallowing."
    return "I can help with clinic location, proposed services, appointment requests, FAQs, and connecting you with the clinic. I am an informational assistant, not a doctor."


def llm_chat(message):
    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        return None
    system_prompt = (
        "You are Smile Assistant for Dr. Leena Srivastava's Dental Clinic in Indore. "
        "Use only clinic-approved information. Never diagnose, prescribe medicines or dosages, "
        "guarantee outcomes, or replace a dentist. Encourage prompt professional assessment for symptoms "
        "and emergency medical care for severe facial swelling with breathing or swallowing difficulty. "
        f"Clinic details: {json.dumps(CLINIC)}."
    )
    payload = json.dumps({
        "model": os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": message},
        ],
        "temperature": 0.3,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=payload,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))
        return result["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


@app.route("/api/chat", methods=["POST"])
def chat():
    if is_rate_limited("chat:" + request.remote_addr, 30, 60):
        return jsonify({"ok": False, "error": "Too many messages. Please try again shortly."}), 429
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()[:1000]
    if not message:
        return jsonify({"ok": False, "error": "Please enter a message."}), 400
    session_id = str(data.get("session_id") or request.cookies.get("smile_session") or secrets.token_hex(8))
    reply = llm_chat(message) or fallback_chat(message)
    save_chat_logs(session_id, message, reply)
    response = jsonify({"ok": True, "reply": reply})
    response.set_cookie("smile_session", session_id, httponly=True, samesite="Lax", max_age=86400)
    return response


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    return redirect(url_for("sign_in"))


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("sign_in"))


@app.route("/admin")
@staff_required
def admin_dashboard():
    appointments, enquiries = get_admin_records()
    counts = {
        "total": len(appointments),
        "pending": sum(row["status"] == "Pending" for row in appointments),
        "approved": sum(row["status"] == "Approved" for row in appointments),
        "cancelled": sum(row["status"] == "Cancelled" for row in appointments),
    }
    user = get_current_user()
    devices = users = sign_ins = None
    if user["role"] == "admin":
        with get_db() as db:
            devices = db.execute(
                "SELECT * FROM clinic_devices ORDER BY name COLLATE NOCASE"
            ).fetchall()
            users = db.execute(
                "SELECT id, name, email, role, is_active, created_at FROM users ORDER BY created_at DESC"
            ).fetchall()
            sign_ins = db.execute(
                """
                SELECT users.name, users.email, sign_in_activity.created_at
                FROM sign_in_activity
                JOIN users ON users.id = sign_in_activity.user_id
                ORDER BY sign_in_activity.created_at DESC
                LIMIT 100
                """
            ).fetchall()
    return render_template(
        "admin.html",
        appointments=appointments,
        enquiries=enquiries,
        counts=counts,
        user=user,
        devices=devices,
        users=users,
        sign_ins=sign_ins,
    )


@app.route("/admin/users/<int:user_id>", methods=["POST"])
@admin_required
def update_user(user_id):
    role = request.form.get("role", "")
    is_active = 1 if request.form.get("is_active") == "on" else 0
    current = get_current_user()
    if role not in ("patient", "staff", "admin"):
        flash("Choose a valid user role.", "error")
        return redirect(url_for("admin_dashboard"))
    if user_id == current["id"]:
        flash("You cannot change your own role or active status.", "error")
        return redirect(url_for("admin_dashboard"))
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        target = db.execute(
            "SELECT id, role, is_active FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not target:
            flash("That account no longer exists.", "error")
        elif target["role"] == "admin" and target["is_active"] and (
            role != "admin" or not is_active
        ):
            active_admins = db.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1"
            ).fetchone()[0]
            if active_admins <= 1:
                flash("The last active admin cannot be demoted or deactivated.", "error")
            else:
                db.execute(
                    "UPDATE users SET role = ?, is_active = ? WHERE id = ?",
                    (role, is_active, user_id),
                )
                flash("Account access updated.", "success")
        else:
            db.execute(
                "UPDATE users SET role = ?, is_active = ? WHERE id = ?",
                (role, is_active, user_id),
            )
            flash("Account access updated.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/devices", methods=["POST"])
@admin_required
def create_device():
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    location = request.form.get("location", "").strip()
    status = request.form.get("status", "Active")
    try:
        usage_hours = float(request.form.get("usage_hours", "0"))
    except ValueError:
        usage_hours = -1
    if (
        not name or len(name) > 100 or not category or len(category) > 80
        or not location or len(location) > 120
        or status not in ("Active", "Maintenance", "Retired")
        or not 0 <= usage_hours <= 1000000
    ):
        flash("Check the device details and enter valid usage hours.", "error")
    else:
        with get_db() as db:
            db.execute(
                """
                INSERT INTO clinic_devices (name, category, location, status, usage_hours, updated_by)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, category, location, status, usage_hours, get_current_user()["id"]),
            )
        flash("Device added to inventory.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/devices/<int:device_id>", methods=["POST"])
@admin_required
def update_device(device_id):
    status = request.form.get("status", "")
    try:
        usage_hours = float(request.form.get("usage_hours", ""))
    except ValueError:
        usage_hours = -1
    if status not in ("Active", "Maintenance", "Retired") or not 0 <= usage_hours <= 1000000:
        flash("Choose a valid device status and non-negative usage hours.", "error")
    else:
        with get_db() as db:
            cursor = db.execute(
                """
                UPDATE clinic_devices
                SET status = ?, usage_hours = ?, updated_at = CURRENT_TIMESTAMP, updated_by = ?
                WHERE id = ?
                """,
                (status, usage_hours, get_current_user()["id"], device_id),
            )
        flash(
            "Device usage updated." if cursor.rowcount else "That device no longer exists.",
            "success" if cursor.rowcount else "error",
        )
    return redirect(url_for("admin_dashboard"))


@app.route("/api/admin/appointments/<string:appointment_id>", methods=["PATCH"])
@staff_required
def update_appointment(appointment_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("Pending", "Approved", "Cancelled"):
        return jsonify({"ok": False, "error": "Invalid status."}), 400
    set_appointment_status(appointment_id, status)
    return jsonify({"ok": True})


@app.route("/robots.txt")
def robots():
    return "User-agent: *\nAllow: /\n", 200, {"Content-Type": "text/plain"}


@app.route("/sitemap.xml")
def sitemap():
    return '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>/</loc></url></urlset>', 200, {"Content-Type": "application/xml"}


@app.route("/privacy")
def privacy():
    return render_template("legal.html", title="Privacy Policy", heading="Privacy Policy", body=[
        "This website collects account details when a patient registers or signs in, and personal details when a visitor submits an appointment request or enquiry.",
        "Submitted details are used to respond to the request and may be stored in a database managed by the clinic.",
        "Clinic administrators can review account roles, sign-in timestamps, and manually recorded equipment status and usage hours.",
        "Chat transcripts may be stored for operational support only with an appropriate notice and consent. The clinic should configure retention and deletion procedures before launch.",
        "Do not submit urgent medical information or sensitive health information through this website.",
    ])


@app.route("/terms")
def terms():
    return render_template("legal.html", title="Terms and Conditions", heading="Terms and Conditions", body=[
        "Appointment submissions are requests and do not create a confirmed booking until the clinic confirms availability.",
        "The Smile Assistant is an informational service and is not a doctor or a substitute for professional dental care.",
        "Service categories are proposed placeholders and must be confirmed by the clinic before publication.",
        "Emergency symptoms, especially breathing or swallowing difficulty with severe facial swelling, require immediate professional emergency care.",
    ])


@app.errorhandler(firebase_admin.exceptions.FirebaseError)
def handle_firebase_error(error):
    app.logger.error("Firebase Realtime Database operation failed: %s", error)
    return jsonify({
        "ok": False,
        "error": "The clinic database is temporarily unavailable. Please try again shortly.",
    }), 503


init_db()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
