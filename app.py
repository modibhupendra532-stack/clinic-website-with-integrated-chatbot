import json
import os
import secrets
import sqlite3
import urllib.request
import time
from contextlib import contextmanager
from datetime import date
from collections import defaultdict
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, session
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
DATABASE = Path(os.environ.get("DATABASE_PATH") or (
    "/tmp/clinic.db" if os.environ.get("VERCEL") else BASE_DIR / "clinic.db"
))

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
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
            """
        )


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect("/admin/login")
        return view(*args, **kwargs)
    return wrapped


@app.route("/")
def index():
    return render_template("index.html", clinic=CLINIC)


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
    with get_db() as db:
        db.execute(
            """
            INSERT INTO appointments
            (reference, name, mobile, email, preferred_date, preferred_time, concern, message, consent)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                reference,
                str(data["name"]).strip()[:100],
                mobile,
                str(data.get("email", "")).strip()[:160],
                str(preferred),
                str(data["preferred_time"])[:40],
                str(data.get("concern", "")).strip()[:160],
                str(data.get("message", "")).strip()[:1000],
            ),
        )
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
    with get_db() as db:
        db.execute(
            "INSERT INTO enquiries (name, mobile, email, message) VALUES (?, ?, ?, ?)",
            (name[:100], mobile[:20], str(data.get("email", "")).strip()[:160], message[:1000]),
        )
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
    with get_db() as db:
        db.execute("INSERT INTO chat_logs (session_id, role, message) VALUES (?, 'user', ?)", (session_id, message))
        db.execute("INSERT INTO chat_logs (session_id, role, message) VALUES (?, 'assistant', ?)", (session_id, reply))
    response = jsonify({"ok": True, "reply": reply})
    response.set_cookie("smile_session", session_id, httponly=True, samesite="Lax", max_age=86400)
    return response


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        configured_password = os.environ.get("ADMIN_PASSWORD", "")
        if configured_password and password and secrets.compare_digest(password, configured_password):
            session["admin"] = True
            return redirect("/admin")
        error = "Invalid password."
    return render_template("admin_login.html", error=error)


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect("/admin/login")


@app.route("/admin")
@admin_required
def admin_dashboard():
    with get_db() as db:
        appointments = db.execute("SELECT * FROM appointments ORDER BY created_at DESC").fetchall()
        enquiries = db.execute("SELECT * FROM enquiries ORDER BY created_at DESC").fetchall()
    counts = {
        "total": len(appointments),
        "pending": sum(row["status"] == "Pending" for row in appointments),
        "approved": sum(row["status"] == "Approved" for row in appointments),
        "cancelled": sum(row["status"] == "Cancelled" for row in appointments),
    }
    return render_template("admin.html", appointments=appointments, enquiries=enquiries, counts=counts)


@app.route("/api/admin/appointments/<int:appointment_id>", methods=["PATCH"])
@admin_required
def update_appointment(appointment_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("Pending", "Approved", "Cancelled"):
        return jsonify({"ok": False, "error": "Invalid status."}), 400
    with get_db() as db:
        db.execute("UPDATE appointments SET status = ? WHERE id = ?", (status, appointment_id))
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
        "This website collects personal details only when a visitor submits an appointment request or enquiry.",
        "Submitted details are used to respond to the request and may be stored in a database managed by the clinic.",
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


init_db()


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
