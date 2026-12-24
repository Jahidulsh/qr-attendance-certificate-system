#!/usr/bin/env python3
"""Event attendance, quiz ranking, and database-backed certificates."""

import os
import io
import hmac
import secrets
import sqlite3
import uuid
from datetime import date, datetime, time
from html import escape
from functools import wraps
from urllib.parse import urlencode, urlsplit

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from flask import (
    Flask,
    jsonify,
    redirect,
    request,
    send_file,
    send_from_directory,
    session,
)
from flask_cors import CORS
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
FRONTEND_DIR = os.path.join(ROOT_DIR, "frontend")
SCHEMA_PATH = os.path.join(ROOT_DIR, "database", "schema.sql")
DB_PATH = os.environ.get(
    "SDP_DB_PATH", os.path.join(ROOT_DIR, "database", "sdp_attendance.db")
)


def get_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_database():
    """Replace the legacy demo schema once, then use the event schema."""
    conn = get_db()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        conn.executescript(
            """
            DROP TABLE IF EXISTS certificates;
            DROP TABLE IF EXISTS attendance_records;
            DROP TABLE IF EXISTS quiz_answers;
            DROP TABLE IF EXISTS quiz_submissions;
            DROP TABLE IF EXISTS questions;
            DROP TABLE IF EXISTS quiz_questions;
            DROP TABLE IF EXISTS event_attendance;
            DROP TABLE IF EXISTS sessions;
            DROP TABLE IF EXISTS students;
            DROP TABLE IF EXISTS events;
            DROP TABLE IF EXISTS otp_verifications;
            DROP TABLE IF EXISTS email_outbox_logs;
            DROP TABLE IF EXISTS firewall_audit_logs;
            DROP TABLE IF EXISTS firewall_rules;
            DROP TABLE IF EXISTS users;
            """
        )
        with open(SCHEMA_PATH, encoding="utf-8") as schema_file:
            conn.executescript(schema_file.read())
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    if version < 2:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                account_id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL CHECK (role IN ('teacher', 'student')),
                user_id TEXT NOT NULL,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (role, user_id)
            )
            """
        )
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
    if version < 3:
        event_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(events)")
        }
        if "attendance_mode" not in event_columns:
            conn.execute(
                """
                ALTER TABLE events
                ADD COLUMN attendance_mode TEXT NOT NULL DEFAULT 'open'
                    CHECK (attendance_mode IN ('open', 'onsite'))
                """
            )
        if "qr_token" not in event_columns:
            conn.execute("ALTER TABLE events ADD COLUMN qr_token TEXT")
        conn.execute("PRAGMA user_version = 3")
        conn.commit()
    if version < 4:
        event_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(events)")
        }
        if "questions_published" not in event_columns:
            conn.execute(
                """
                ALTER TABLE events
                ADD COLUMN questions_published INTEGER NOT NULL DEFAULT 0
                    CHECK (questions_published IN (0, 1))
                """
            )
            conn.execute(
                """
                UPDATE events
                SET questions_published = 1
                WHERE event_type = 'quiz'
                  AND EXISTS (
                      SELECT 1 FROM quiz_questions
                      WHERE quiz_questions.event_id = events.event_id
                  )
                """
            )
        conn.execute("PRAGMA user_version = 4")
        conn.commit()
    if version < 5:
        event_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(events)")
        }
        if "meeting_link" not in event_columns:
            conn.execute("ALTER TABLE events ADD COLUMN meeting_link TEXT")
        if "meeting_link_published" not in event_columns:
            conn.execute(
                """
                ALTER TABLE events
                ADD COLUMN meeting_link_published INTEGER NOT NULL DEFAULT 0
                    CHECK (meeting_link_published IN (0, 1))
                """
            )
        attendance_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(event_attendance)")
        }
        if "meeting_link_opened_at" not in attendance_columns:
            conn.execute(
                "ALTER TABLE event_attendance ADD COLUMN meeting_link_opened_at DATETIME"
            )
        conn.execute("PRAGMA user_version = 5")
        conn.commit()
    if version < 6:
        event_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(events)")
        }
        if "end_time" not in event_columns:
            conn.execute("ALTER TABLE events ADD COLUMN end_time TEXT")
        conn.execute("PRAGMA user_version = 6")
        conn.commit()
    conn.close()


def row_dict(row):
    return dict(row) if row is not None else None


def certificate_event_date(value):
    try:
        return date.fromisoformat(value).strftime("%B %d, %Y")
    except ValueError:
        return value


def draw_certificate_frame(pdf_canvas, document):
    page_width, page_height = document.pagesize
    pdf_canvas.saveState()
    pdf_canvas.setFillColor(colors.HexColor("#fffdf7"))
    pdf_canvas.rect(0, 0, page_width, page_height, fill=1, stroke=0)
    pdf_canvas.setStrokeColor(colors.HexColor("#a67c32"))
    pdf_canvas.setLineWidth(4)
    pdf_canvas.rect(15 * mm, 15 * mm, page_width - 30 * mm, page_height - 30 * mm)
    pdf_canvas.setStrokeColor(colors.HexColor("#d9c89f"))
    pdf_canvas.setLineWidth(1)
    pdf_canvas.rect(19 * mm, 19 * mm, page_width - 38 * mm, page_height - 38 * mm)
    pdf_canvas.restoreState()


def draw_certificate_qr(pdf_canvas, verification_url):
    qr_code = QrCodeWidget(verification_url)
    x1, y1, x2, y2 = qr_code.getBounds()
    qr_size = 26 * mm
    scale_x = qr_size / (x2 - x1)
    scale_y = qr_size / (y2 - y1)
    drawing = Drawing(
        qr_size,
        qr_size,
        transform=[scale_x, 0, 0, scale_y, -x1 * scale_x, -y1 * scale_y],
    )
    drawing.add(qr_code)
    page_width, _ = landscape(A4)
    renderPDF.draw(drawing, pdf_canvas, (page_width - qr_size) / 2, 22 * mm)


def draw_certificate_page(pdf_canvas, document, verification_url):
    draw_certificate_frame(pdf_canvas, document)
    draw_certificate_qr(pdf_canvas, verification_url)


def build_certificate_pdf(event, student, certificate, submission, verification_url):
    participation_type = certificate["certificate_type"] == "participant"
    quiz_certificate = certificate["certificate_type"] == "quiz_rank"
    title = "CERTIFICATE OF PARTICIPATION" if participation_type else "CERTIFICATE OF ACHIEVEMENT"
    recognition = (
        "for participating in"
        if participation_type else "for completing the quiz at"
    )
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=28 * mm,
        rightMargin=28 * mm,
        topMargin=(24 if quiz_certificate else 30) * mm,
        bottomMargin=52 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    heading_style = ParagraphStyle(
        "CertificateHeading",
        parent=styles["Title"],
        fontName="Times-Bold",
        fontSize=25,
        leading=32,
        textColor=colors.HexColor("#173b2d"),
        alignment=TA_CENTER,
        spaceAfter=12 * mm,
    )
    body_style = ParagraphStyle(
        "CertificateBody",
        parent=styles["Normal"],
        fontName="Times-Roman",
        fontSize=15,
        leading=22,
        textColor=colors.HexColor("#46554c"),
        alignment=TA_CENTER,
        spaceAfter=5 * mm,
    )
    name_style = ParagraphStyle(
        "CertificateName",
        parent=body_style,
        fontName="Times-Bold",
        fontSize=30,
        leading=36,
        textColor=colors.HexColor("#173b2d"),
        spaceAfter=6 * mm,
    )
    event_style = ParagraphStyle(
        "CertificateEvent",
        parent=name_style,
        fontSize=22,
        leading=28,
    )
    small_style = ParagraphStyle(
        "CertificateDetails",
        parent=body_style,
        fontName="Helvetica",
        fontSize=10,
        leading=14,
        spaceAfter=2 * mm,
    )
    elements = [
        Spacer(1, 3 * mm),
        Paragraph(escape(title), heading_style),
        Paragraph("This certificate is proudly presented to", body_style),
        Paragraph(escape(student["full_name"]), name_style),
        Paragraph(escape(recognition), body_style),
        Paragraph(escape(event["title"]), event_style),
        Paragraph(
            f"Event date: {escape(certificate_event_date(event['event_date']))}",
            body_style,
        ),
    ]
    if submission:
        standing = (
            f"Quiz score: {submission['score']} / {submission['total_questions']}"
        )
        if certificate["certificate_type"] == "quiz_rank":
            standing += f" · Final rank: #{certificate['rank_position']}"
        elements.append(Paragraph(escape(standing), body_style))
    elements.append(Spacer(1, (4 if quiz_certificate else 10) * mm))
    elements.append(Paragraph(
        f"Certificate ID: {escape(certificate['certificate_id'])}",
        small_style,
    ))
    document.build(
        elements,
        onFirstPage=lambda pdf_canvas, doc: draw_certificate_page(
            pdf_canvas, doc, verification_url
        ),
        onLaterPages=lambda pdf_canvas, doc: draw_certificate_page(
            pdf_canvas, doc, verification_url
        ),
    )
    return buffer.getvalue()


def error(message, status):
    return jsonify({"error": message}), status


def authenticated(*roles):
    def decorator(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            account = session.get("account")
            if not account:
                return error("Please sign in to continue.", 401)
            if roles and account.get("role") not in roles:
                return error("You do not have permission to perform this action.", 403)
            return function(*args, **kwargs)

        return wrapped

    return decorator


def portal_page(role, filename):
    account = session.get("account")
    if account and account.get("role") == role:
        return send_from_directory(FRONTEND_DIR, filename)
    next_path = request.full_path.rstrip("?")
    query = urlencode({"role": role, "next": next_path})
    return redirect(f"/login.html?{query}")


def valid_text(value, label, max_length):
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} is required.")
    if len(text) > max_length:
        raise ValueError(f"{label} must be {max_length} characters or fewer.")
    return text


def valid_event_end_time(value):
    end_time = valid_text(value, "Event end time", 5)
    try:
        parsed_time = datetime.strptime(end_time, "%H:%M").time()
    except ValueError as exc:
        raise ValueError("Event end time must use 24-hour HH:MM format.") from exc
    if parsed_time.strftime("%H:%M") != end_time:
        raise ValueError("Event end time must use 24-hour HH:MM format.")
    return end_time


def valid_meeting_link(value):
    meeting_link = valid_text(value, "Meeting link", 2048)
    if "\\" in meeting_link or any(
        character.isspace() or ord(character) < 32 or ord(character) == 127
        for character in meeting_link
    ):
        raise ValueError("Enter a valid HTTP or HTTPS meeting link.")
    try:
        parsed_link = urlsplit(meeting_link)
        hostname = parsed_link.hostname
        valid_port = parsed_link.port is None or 0 <= parsed_link.port <= 65535
    except ValueError as exc:
        raise ValueError("Enter a valid HTTP or HTTPS meeting link.") from exc
    if (
        parsed_link.scheme.lower() not in {"http", "https"}
        or not parsed_link.netloc
        or not hostname
        or not valid_port
        or parsed_link.username
        or parsed_link.password
    ):
        raise ValueError("Enter a valid HTTP or HTTPS meeting link.")
    return meeting_link


def get_event(conn, event_id):
    return conn.execute(
        "SELECT * FROM events WHERE event_id = ?", (event_id,)
    ).fetchone()


def event_is_expired(event):
    end_time = event["end_time"] if "end_time" in event.keys() else None
    if end_time:
        event_end = datetime.combine(
            date.fromisoformat(event["event_date"]),
            time.fromisoformat(end_time),
        )
        return datetime.now() >= event_end
    return event["event_date"] < date.today().isoformat()


def event_summary(conn, event, include_qr_token=False, include_meeting_link=False):
    data = dict(event)
    if data.get("event_type") == "attendance":
        data["event_type"] = (
            "onsite_attendance"
            if data.get("attendance_mode") == "onsite"
            else "online_attendance"
        )
    if include_qr_token and data.get("attendance_mode") == "onsite":
        data["qr_token"] = event["qr_token"]
    else:
        data.pop("qr_token", None)
    if not include_meeting_link:
        data.pop("meeting_link", None)
    data["is_expired"] = event_is_expired(event)
    data["attendance_count"] = conn.execute(
        "SELECT COUNT(*) FROM event_attendance WHERE event_id = ?",
        (event["event_id"],),
    ).fetchone()[0]
    score = conn.execute(
        "SELECT COALESCE(SUM(score), 0) FROM quiz_submissions WHERE event_id = ?",
        (event["event_id"],),
    ).fetchone()[0]
    data["correct_answers_total"] = score
    data["question_count"] = conn.execute(
        "SELECT COUNT(*) FROM quiz_questions WHERE event_id = ?",
        (event["event_id"],),
    ).fetchone()[0]
    return data


def issue_certificate(conn, event_id, student_id, certificate_type,
                      correct_answers=None, total_questions=None, rank_position=None):
    existing = conn.execute(
        "SELECT * FROM certificates WHERE event_id = ? AND student_id = ?",
        (event_id, student_id),
    ).fetchone()
    if existing:
        return dict(existing)
    certificate_id = f"CERT-{uuid.uuid4().hex[:12].upper()}"
    conn.execute(
        """
        INSERT INTO certificates
            (certificate_id, event_id, student_id, certificate_type,
             correct_answers, total_questions, rank_position)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (certificate_id, event_id, student_id, certificate_type,
         correct_answers, total_questions, rank_position),
    )
    return row_dict(conn.execute(
        "SELECT * FROM certificates WHERE certificate_id = ?", (certificate_id,)
    ).fetchone())


def question_for_student(row):
    return {
        "question_id": row["question_id"],
        "question_text": row["question_text"],
        "options": {
            "A": row["option_a"],
            "B": row["option_b"],
            "C": row["option_c"],
            "D": row["option_d"],
        },
        "position": row["position"],
    }


def question_fields_from_body(body):
    question = valid_text(body.get("question_text"), "Question", 500)
    options = {
        "A": valid_text(body.get("option_a"), "Choice A", 250),
        "B": valid_text(body.get("option_b"), "Choice B", 250),
        "C": valid_text(body.get("option_c"), "Choice C", 250),
        "D": valid_text(body.get("option_d"), "Choice D", 250),
    }
    correct = valid_text(body.get("correct_option"), "Correct choice", 1).upper()
    if correct not in options:
        raise ValueError("Correct choice must be A, B, C, or D.")
    return question, options, correct


app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true",
)
CORS(app)


@app.route("/")
def home():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/teacher")
@app.route("/teacher.html")
@app.route("/dashboard")
@app.route("/dashboard.html")
def teacher_page():
    return portal_page("teacher", "teacher.html")


@app.route("/student")
@app.route("/student.html")
def student_page():
    return portal_page("student", "student.html")


@app.route("/public")
@app.route("/public.html")
def public_page():
    return send_from_directory(FRONTEND_DIR, "public.html")


@app.route("/teacher/quiz")
@app.route("/teacher-quiz.html")
def teacher_quiz_page():
    return portal_page("teacher", "teacher-quiz.html")


@app.route("/teacher-quiz-results.html")
def teacher_quiz_results_page():
    return portal_page("teacher", "teacher-quiz-results.html")


@app.route("/login")
@app.route("/login.html")
def login_page():
    return send_from_directory(FRONTEND_DIR, "login.html")


@app.post("/api/auth/register")
def register_account():
    body = request.get_json(silent=True) or {}
    role = str(body.get("role") or "").strip().lower()
    if role not in {"teacher", "student"}:
        return error("Account type must be teacher or student.", 400)
    try:
        full_name = valid_text(body.get("full_name"), "Full name", 120)
        user_id = valid_text(
            body.get("user_id"),
            "Student ID" if role == "student" else "Teacher UID",
            40,
        ).upper()
    except ValueError as exc:
        return error(str(exc), 400)
    password = body.get("password")
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        return error("Password must be between 8 and 128 characters.", 400)

    conn = get_db()
    if role == "student":
        existing_student = conn.execute(
            "SELECT full_name FROM students WHERE student_id = ?", (user_id,)
        ).fetchone()
        if existing_student and existing_student["full_name"].casefold() != full_name.casefold():
            conn.close()
            return error("This student ID is already registered with a different name.", 409)
        conn.execute(
            "INSERT OR IGNORE INTO students (student_id, full_name) VALUES (?, ?)",
            (user_id, full_name),
        )
    try:
        conn.execute(
            """
            INSERT INTO accounts (role, user_id, full_name, password_hash)
            VALUES (?, ?, ?, ?)
            """,
            (role, user_id, full_name, generate_password_hash(password)),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        conn.close()
        return error("An account with this ID already exists for this account type.", 409)

    account = {"role": role, "user_id": user_id, "full_name": full_name}
    session.clear()
    session["account"] = account
    conn.close()
    return jsonify({"message": "Account created.", "account": account}), 201


@app.post("/api/auth/login")
def login_account():
    body = request.get_json(silent=True) or {}
    role = str(body.get("role") or "").strip().lower()
    if role not in {"teacher", "student"}:
        return error("Account type must be teacher or student.", 400)
    try:
        user_id = valid_text(body.get("user_id"), "ID or UID", 40).upper()
    except ValueError as exc:
        return error(str(exc), 400)
    password = body.get("password")
    if not isinstance(password, str) or not password:
        return error("ID or UID and password are required.", 400)

    conn = get_db()
    account = conn.execute(
        "SELECT role, user_id, full_name, password_hash FROM accounts "
        "WHERE role = ? AND user_id = ?",
        (role, user_id),
    ).fetchone()
    conn.close()
    if account is None or not check_password_hash(account["password_hash"], password):
        return error("ID or UID or password is incorrect.", 401)

    public_account = {
        "role": account["role"],
        "user_id": account["user_id"],
        "full_name": account["full_name"],
    }
    session.clear()
    session["account"] = public_account
    return jsonify({"message": "Signed in.", "account": public_account})


@app.get("/api/auth/me")
@authenticated("teacher", "student")
def current_account():
    return jsonify(session["account"])


@app.post("/api/auth/logout")
def logout_account():
    session.clear()
    return jsonify({"message": "Signed out."})


@app.get("/api/system/status")
def system_status():
    conn = get_db()
    event_count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    student_count = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    conn.close()
    return jsonify({"status": "online", "events": event_count, "students": student_count})


@app.get("/api/events")
@authenticated("teacher", "student")
def list_events():
    conn = get_db()
    rows = conn.execute("SELECT * FROM events ORDER BY created_at DESC").fetchall()
    include_qr_token = session["account"]["role"] == "teacher"
    events = [
        event_summary(
            conn,
            row,
            include_qr_token=include_qr_token,
            include_meeting_link=include_qr_token,
        )
        for row in rows
    ]
    conn.close()
    return jsonify(events)


@app.post("/api/events")
@authenticated("teacher")
def create_event():
    body = request.get_json(silent=True) or {}
    try:
        title = valid_text(body.get("title"), "Event name", 150)
        event_date = valid_text(body.get("event_date") or date.today().isoformat(),
                                "Event date", 10)
        try:
            parsed_event_date = date.fromisoformat(event_date)
        except ValueError as exc:
            raise ValueError("Event date must use YYYY-MM-DD format.") from exc
        if parsed_event_date.isoformat() != event_date:
            return error("Event date must use YYYY-MM-DD format.", 400)
        end_time = valid_event_end_time(body.get("end_time"))
        event_type = valid_text(body.get("event_type"), "Event type", 20).lower()
        description = str(body.get("description") or "").strip()
        if event_type not in {
            "attendance", "online_attendance", "onsite_attendance", "quiz"
        }:
            return error(
                "Event type must be online attendance, on-site attendance, or quiz.",
                400,
            )
        if len(description) > 500:
            return error("Description must be 500 characters or fewer.", 400)
    except ValueError as exc:
        return error(str(exc), 400)

    attendance_mode = "onsite" if event_type == "onsite_attendance" else "open"
    stored_event_type = "quiz" if event_type == "quiz" else "attendance"
    qr_token = secrets.token_urlsafe(32) if attendance_mode == "onsite" else None
    event_id = uuid.uuid4().hex
    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO events
                (event_id, title, event_date, end_time, event_type, attendance_mode,
                 qr_token, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                title,
                event_date,
                end_time,
                stored_event_type,
                attendance_mode,
                qr_token,
                description,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return error("An event with this name already exists.", 409)
    event = event_summary(
        conn,
        get_event(conn, event_id),
        include_qr_token=True,
        include_meeting_link=True,
    )
    conn.close()
    checkin_url = f"/student.html?event={event_id}"
    if qr_token:
        checkin_url += f"&checkin_token={qr_token}"
    return jsonify({"event": event, "checkin_url": checkin_url}), 201


@app.get("/api/events/<event_id>")
@authenticated("teacher", "student")
def get_event_route(event_id):
    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    summary = event_summary(
        conn,
        event,
        include_qr_token=session["account"]["role"] == "teacher",
        include_meeting_link=session["account"]["role"] == "teacher",
    )
    conn.close()
    return jsonify(summary)


@app.put("/api/events/<event_id>/meeting-link")
@authenticated("teacher")
def update_event_meeting_link(event_id):
    body = request.get_json(silent=True) or {}
    try:
        meeting_link = valid_meeting_link(body.get("meeting_link"))
    except ValueError as exc:
        return error(str(exc), 400)

    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "attendance" or event["attendance_mode"] != "open":
        conn.close()
        return error("Meeting links can only be set for online attendance events.", 400)
    conn.execute(
        "UPDATE events SET meeting_link = ? WHERE event_id = ?",
        (meeting_link, event_id),
    )
    conn.commit()
    updated_event = get_event(conn, event_id)
    result = event_summary(conn, updated_event, include_meeting_link=True)
    conn.close()
    return jsonify({"message": "Meeting link saved.", "event": result})


@app.post("/api/events/<event_id>/meeting-link/publish")
@authenticated("teacher")
def publish_event_meeting_link(event_id):
    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "attendance" or event["attendance_mode"] != "open":
        conn.close()
        return error("Meeting links can only be published for online attendance events.", 400)
    if not event["meeting_link"]:
        conn.close()
        return error("Save a meeting link before making it available.", 409)
    if event["meeting_link_published"]:
        conn.close()
        return error("This meeting link is already available to students.", 409)
    conn.execute(
        "UPDATE events SET meeting_link_published = 1 WHERE event_id = ?",
        (event_id,),
    )
    conn.commit()
    updated_event = get_event(conn, event_id)
    result = event_summary(conn, updated_event, include_meeting_link=True)
    conn.close()
    return jsonify({"message": "Meeting link is now available to students.", "event": result})


@app.get("/api/events/<event_id>/meeting-link/enter")
@authenticated("student")
def enter_online_event(event_id):
    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "attendance" or event["attendance_mode"] != "open":
        conn.close()
        return error("This event does not have an online meeting link.", 400)
    if event_is_expired(event):
        conn.close()
        return error("This event has expired. Meeting access is closed.", 410)
    if not event["meeting_link"] or not event["meeting_link_published"]:
        conn.close()
        return error("The teacher has not made the meeting link available yet.", 409)

    student_id = session["account"]["user_id"]
    attendance = conn.execute(
        """
        SELECT 1 FROM event_attendance
        WHERE event_id = ? AND student_id = ?
        """,
        (event_id, student_id),
    ).fetchone()
    if attendance is None:
        conn.close()
        return error("Check in before entering the online event.", 403)

    conn.execute(
        """
        UPDATE event_attendance
        SET meeting_link_opened_at = COALESCE(meeting_link_opened_at, CURRENT_TIMESTAMP)
        WHERE event_id = ? AND student_id = ?
        """,
        (event_id, student_id),
    )
    issue_certificate(conn, event_id, student_id, "participant")
    conn.commit()
    meeting_link = event["meeting_link"]
    conn.close()
    return redirect(meeting_link)


@app.post("/api/events/<event_id>/questions")
@authenticated("teacher")
def add_question(event_id):
    body = request.get_json(silent=True) or {}
    try:
        question, options, correct = question_fields_from_body(body)
    except ValueError as exc:
        return error(str(exc), 400)

    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "quiz":
        conn.close()
        return error("Questions can only be added to quiz events.", 400)
    if event["questions_published"]:
        conn.close()
        return error("Quiz questions cannot be changed after they are available to students.", 409)
    submissions = conn.execute(
        "SELECT COUNT(*) FROM quiz_submissions WHERE event_id = ?", (event_id,)
    ).fetchone()[0]
    if submissions:
        conn.close()
        return error("Quiz questions cannot be changed after submissions begin.", 409)
    position = conn.execute(
        "SELECT COUNT(*) FROM quiz_questions WHERE event_id = ?", (event_id,)
    ).fetchone()[0] + 1
    conn.execute(
        """
        INSERT INTO quiz_questions
            (event_id, question_text, option_a, option_b, option_c, option_d,
             correct_option, position)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (event_id, question, options["A"], options["B"], options["C"],
         options["D"], correct, position),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Question saved.", "position": position}), 201


@app.put("/api/events/<event_id>/questions/<int:question_id>")
@authenticated("teacher")
def update_question(event_id, question_id):
    body = request.get_json(silent=True) or {}
    try:
        question, options, correct = question_fields_from_body(body)
    except ValueError as exc:
        return error(str(exc), 400)

    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "quiz":
        conn.close()
        return error("Questions can only be changed for quiz events.", 400)
    if event["questions_published"]:
        conn.close()
        return error("Quiz questions cannot be changed after they are available to students.", 409)
    submissions = conn.execute(
        "SELECT COUNT(*) FROM quiz_submissions WHERE event_id = ?", (event_id,)
    ).fetchone()[0]
    if submissions:
        conn.close()
        return error("Quiz questions cannot be changed after submissions begin.", 409)
    cursor = conn.execute(
        """
        UPDATE quiz_questions
        SET question_text = ?, option_a = ?, option_b = ?, option_c = ?,
            option_d = ?, correct_option = ?
        WHERE event_id = ? AND question_id = ?
        """,
        (
            question,
            options["A"],
            options["B"],
            options["C"],
            options["D"],
            correct,
            event_id,
            question_id,
        ),
    )
    if cursor.rowcount == 0:
        conn.close()
        return error("Question not found for this event.", 404)
    conn.commit()
    conn.close()
    return jsonify({"message": "Question updated."})


@app.post("/api/events/<event_id>/questions/publish")
@authenticated("teacher")
def publish_questions(event_id):
    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "quiz":
        conn.close()
        return error("Only quiz events have publishable questions.", 400)
    if event["questions_published"]:
        conn.close()
        return error("Quiz questions are already available and cannot be turned off.", 409)
    question_count = conn.execute(
        "SELECT COUNT(*) FROM quiz_questions WHERE event_id = ?", (event_id,)
    ).fetchone()[0]
    if question_count == 0:
        conn.close()
        return error("Add at least one question before making the quiz available.", 409)
    conn.execute(
        "UPDATE events SET questions_published = 1 WHERE event_id = ?",
        (event_id,),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Quiz questions are now available.", "published": True})


@app.get("/api/events/<event_id>/questions")
@authenticated("teacher", "student")
def list_questions(event_id):
    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event["event_type"] != "quiz":
        conn.close()
        return error("Questions are only available for quiz events.", 400)
    if (
        session["account"]["role"] == "student"
        and not event["questions_published"]
    ):
        conn.close()
        return error("Quiz questions are not available yet.", 409)
    rows = conn.execute(
        """
        SELECT * FROM quiz_questions WHERE event_id = ?
        ORDER BY position, question_id
        """,
        (event_id,),
    ).fetchall()
    conn.close()
    if session["account"]["role"] == "teacher":
        return jsonify([dict(row) for row in rows])
    return jsonify([question_for_student(row) for row in rows])


@app.post("/api/events/<event_id>/attendance")
@authenticated("student")
def check_in(event_id):
    body = request.get_json(silent=True) or {}
    try:
        student_id = valid_text(body.get("student_id"), "Student ID", 40).upper()
        full_name = valid_text(body.get("full_name"), "Full name", 120)
    except ValueError as exc:
        return error(str(exc), 400)

    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event_is_expired(event):
        conn.close()
        return error("This event has expired. Check-in is closed.", 410)
    if event["attendance_mode"] == "onsite":
        checkin_token = str(body.get("checkin_token") or "")
        expected_token = event["qr_token"]
        if not expected_token or not hmac.compare_digest(
            checkin_token, expected_token
        ):
            conn.close()
            return error("Scan the teacher's QR code to check in to this event.", 403)
    account = session["account"]
    if student_id != account["user_id"] or full_name.casefold() != account["full_name"].casefold():
        conn.close()
        return error("Check-in must use your signed-in student account details.", 403)
    existing_student = conn.execute(
        "SELECT full_name FROM students WHERE student_id = ?", (student_id,)
    ).fetchone()
    if existing_student and existing_student["full_name"].casefold() != full_name.casefold():
        conn.close()
        return error("This student ID is already registered with a different name.", 409)
    conn.execute(
        "INSERT OR IGNORE INTO students (student_id, full_name) VALUES (?, ?)",
        (student_id, full_name),
    )
    conn.execute(
        "INSERT OR IGNORE INTO event_attendance (event_id, student_id) VALUES (?, ?)",
        (event_id, student_id),
    )
    certificate = None
    if event["event_type"] == "attendance" and event["attendance_mode"] == "onsite":
        certificate = issue_certificate(
            conn, event_id, student_id, "participant"
        )
    conn.commit()
    checked_in = conn.execute(
        "SELECT checked_in_at FROM event_attendance WHERE event_id = ? AND student_id = ?",
        (event_id, student_id),
    ).fetchone()
    conn.close()
    return jsonify({
        "message": f"Attendance confirmed for {event['title']}.",
        "event_type": (
            "onsite_attendance"
            if event["attendance_mode"] == "onsite"
            else "online_attendance"
            if event["event_type"] == "attendance"
            else event["event_type"]
        ),
        "student_id": student_id,
        "full_name": full_name,
        "checked_in_at": checked_in["checked_in_at"],
        "certificate": certificate,
    })


@app.get("/api/events/<event_id>/attendance")
@authenticated("teacher")
def list_event_attendance(event_id):
    student_id = request.args.get("student_id", "").strip()
    if len(student_id) > 40:
        return error("Student ID search must be 40 characters or fewer.", 400)

    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)

    query = """
        SELECT s.student_id, s.full_name, a.checked_in_at
        FROM event_attendance a
        JOIN students s USING (student_id)
        WHERE a.event_id = ?
    """
    params = [event_id]
    if student_id:
        query += " AND instr(upper(s.student_id), upper(?)) > 0"
        params.append(student_id)
    query += " ORDER BY a.checked_in_at DESC, s.student_id"
    attendees = conn.execute(query, params).fetchall()
    conn.close()
    return jsonify({"attendees": [dict(row) for row in attendees]})


@app.get("/api/events/<event_id>/participants/<student_id>")
@authenticated("student")
def participant_status(event_id, student_id):
    student_id = student_id.upper()
    conn = get_db()
    if student_id != session["account"]["user_id"]:
        event = get_event(conn, event_id)
        if event is None:
            conn.close()
            return error("Event not found.", 404)
        if not event_is_expired(event):
            conn.close()
            return error("You can only view another attendee's progress after the event ends.", 403)
    attendance = conn.execute(
        """
        SELECT a.checked_in_at, a.meeting_link_opened_at, s.full_name
        FROM event_attendance a JOIN students s USING (student_id)
        WHERE a.event_id = ? AND a.student_id = ?
        """,
        (event_id, student_id.upper()),
    ).fetchone()
    if attendance is None:
        conn.close()
        return jsonify({"checked_in": False})
    submission = conn.execute(
        """
        SELECT score, total_questions, submitted_at FROM quiz_submissions
        WHERE event_id = ? AND student_id = ?
        """,
        (event_id, student_id.upper()),
    ).fetchone()
    certificate = conn.execute(
        """
        SELECT * FROM certificates WHERE event_id = ? AND student_id = ?
        """,
        (event_id, student_id.upper()),
    ).fetchone()
    conn.close()
    return jsonify({
        "checked_in": True,
        "full_name": attendance["full_name"],
        "checked_in_at": attendance["checked_in_at"],
        "meeting_link_opened": bool(attendance["meeting_link_opened_at"]),
        "meeting_link_opened_at": attendance["meeting_link_opened_at"],
        "submission": row_dict(submission),
        "certificate": row_dict(certificate),
    })


@app.get("/api/events/<event_id>/participants/<student_id>/certificate")
@authenticated("student")
def download_participant_certificate(event_id, student_id):
    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if not event_is_expired(event):
        conn.close()
        return error("The certificate is available after the event ends.", 409)

    attendance = conn.execute(
        """
        SELECT s.student_id, s.full_name
        FROM event_attendance a
        JOIN students s USING (student_id)
        WHERE a.event_id = ? AND a.student_id = ?
        """,
        (event_id, student_id.upper()),
    ).fetchone()
    if attendance is None:
        conn.close()
        return error("No attendance record was found for this student.", 404)

    certificate = conn.execute(
        "SELECT * FROM certificates WHERE event_id = ? AND student_id = ?",
        (event_id, student_id.upper()),
    ).fetchone()
    if certificate is None:
        conn.close()
        return error("A certificate is not available for this event.", 409)
    submission = conn.execute(
        """
        SELECT score, total_questions FROM quiz_submissions
        WHERE event_id = ? AND student_id = ?
        """,
        (event_id, student_id.upper()),
    ).fetchone()
    certificate_pdf = build_certificate_pdf(
        event,
        attendance,
        certificate,
        submission,
        f"{request.url_root.rstrip('/')}/public.html?"
        f"{urlencode({'certificate_id': certificate['certificate_id']})}",
    )
    certificate_id = certificate["certificate_id"]
    conn.close()
    return send_file(
        io.BytesIO(certificate_pdf),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{certificate_id}.pdf",
    )


@app.post("/api/events/<event_id>/quiz/submit")
@authenticated("student")
def submit_quiz(event_id):
    body = request.get_json(silent=True) or {}
    student_id = str(body.get("student_id") or "").strip().upper()
    answers = body.get("answers")
    if not student_id or not isinstance(answers, dict):
        return error("Student ID and answers are required.", 400)
    if student_id != session["account"]["user_id"]:
        return error("You can only submit a quiz for your signed-in student account.", 403)

    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    if event_is_expired(event):
        conn.close()
        return error("This event has expired. Quiz submissions are closed.", 410)
    if not event["questions_published"]:
        conn.close()
        return error("Quiz questions are not available yet.", 409)
    attendance = conn.execute(
        "SELECT 1 FROM event_attendance WHERE event_id = ? AND student_id = ?",
        (event_id, student_id),
    ).fetchone()
    if attendance is None:
        conn.close()
        return error("Check in to this event before submitting the quiz.", 403)
    questions = conn.execute(
        "SELECT * FROM quiz_questions WHERE event_id = ? ORDER BY position, question_id",
        (event_id,),
    ).fetchall()
    if not questions:
        conn.close()
        return error("The teacher has not added any quiz questions yet.", 400)
    try:
        normalized_answers = {int(key): str(value).strip().upper() for key, value in answers.items()}
    except (TypeError, ValueError):
        conn.close()
        return error("Answers must map question IDs to choices A, B, C, or D.", 400)
    valid_ids = {row["question_id"] for row in questions}
    if set(normalized_answers) != valid_ids or any(
        choice not in {"A", "B", "C", "D"} for choice in normalized_answers.values()
    ):
        conn.close()
        return error("Answer every question using one of choices A, B, C, or D.", 400)
    prior = conn.execute(
        "SELECT 1 FROM quiz_submissions WHERE event_id = ? AND student_id = ?",
        (event_id, student_id),
    ).fetchone()
    if prior:
        conn.close()
        return error("This student has already submitted the quiz.", 409)

    score = sum(normalized_answers[row["question_id"]] == row["correct_option"]
                for row in questions)
    total = len(questions)
    try:
        cursor = conn.execute(
            """
            INSERT INTO quiz_submissions (event_id, student_id, score, total_questions)
            VALUES (?, ?, ?, ?)
            """,
            (event_id, student_id, score, total),
        )
    except sqlite3.IntegrityError:
        conn.close()
        return error("This student has already submitted the quiz.", 409)
    submission_id = cursor.lastrowid
    conn.executemany(
        """
        INSERT INTO quiz_answers (submission_id, question_id, selected_option, is_correct)
        VALUES (?, ?, ?, ?)
        """,
        [
            (submission_id, row["question_id"], normalized_answers[row["question_id"]],
             int(normalized_answers[row["question_id"]] == row["correct_option"]))
            for row in questions
        ],
    )
    rank = conn.execute(
        """
        SELECT COUNT(*) + 1 FROM quiz_submissions
        WHERE event_id = ? AND score > ?
        """,
        (event_id, score),
    ).fetchone()[0]
    certificate = issue_certificate(
        conn, event_id, student_id, "quiz_rank", score, total, rank
    )
    conn.execute(
        """
        UPDATE certificates
        SET rank_position = (
            SELECT COUNT(*) + 1
            FROM quiz_submissions better
            WHERE better.event_id = certificates.event_id
              AND better.score > certificates.correct_answers
        )
        WHERE event_id = ? AND certificate_type = 'quiz_rank'
        """,
        (event_id,),
    )
    certificate = row_dict(conn.execute(
        "SELECT * FROM certificates WHERE event_id = ? AND student_id = ?",
        (event_id, student_id),
    ).fetchone())
    rank = certificate["rank_position"]
    conn.commit()
    conn.close()
    return jsonify({
        "message": "Quiz submitted.",
        "correct_answers": score,
        "total_questions": total,
        "rank": rank,
        "certificate": certificate,
    }), 201


@app.get("/api/events/<event_id>/results")
@authenticated("teacher")
def event_results(event_id):
    conn = get_db()
    event = get_event(conn, event_id)
    if event is None:
        conn.close()
        return error("Event not found.", 404)
    results = conn.execute(
        """
        SELECT s.student_id, s.full_name, q.score, q.total_questions, q.submitted_at,
               (SELECT COUNT(*) + 1 FROM quiz_submissions better
                WHERE better.event_id = q.event_id AND better.score > q.score) AS rank
        FROM quiz_submissions q JOIN students s USING (student_id)
        WHERE q.event_id = ?
        ORDER BY q.score DESC, q.submitted_at, s.full_name COLLATE NOCASE
        """,
        (event_id,),
    ).fetchall()
    questions = conn.execute(
        """
        SELECT question_id, question_text, correct_option, position
        FROM quiz_questions
        WHERE event_id = ?
        ORDER BY position, question_id
        """,
        (event_id,),
    ).fetchall()
    answers = conn.execute(
        """
        SELECT q.question_id, s.student_id, s.full_name,
               a.selected_option, a.is_correct
        FROM quiz_submissions submission
        JOIN students s USING (student_id)
        JOIN quiz_answers a USING (submission_id)
        JOIN quiz_questions q USING (question_id)
        WHERE submission.event_id = ?
        ORDER BY s.full_name COLLATE NOCASE, s.student_id
        """,
        (event_id,),
    ).fetchall()
    answers_by_question = {question["question_id"]: [] for question in questions}
    for answer in answers:
        answers_by_question[answer["question_id"]].append({
            "student_id": answer["student_id"],
            "full_name": answer["full_name"],
            "selected_option": answer["selected_option"],
            "is_correct": bool(answer["is_correct"]),
        })
    conn.close()
    return jsonify({
        "quiz_results": [dict(row) for row in results],
        "question_results": [
            {
                **dict(question),
                "answers": answers_by_question[question["question_id"]],
            }
            for question in questions
        ],
    })


@app.get("/api/certificates/<student_id>")
@authenticated("student")
def list_certificates(student_id):
    if student_id.upper() != session["account"]["user_id"]:
        return error("You can only view your own certificates.", 403)
    event_id = request.args.get("event_id")
    conn = get_db()
    if event_id:
        rows = conn.execute(
            """
            SELECT c.*, e.title AS event_title, e.event_date, e.end_time, s.full_name
            FROM certificates c
            JOIN events e USING (event_id)
            JOIN students s USING (student_id)
            WHERE c.student_id = ? AND c.event_id = ?
            """,
            (student_id.upper(), event_id),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT c.*, e.title AS event_title, e.event_date, e.end_time, s.full_name
            FROM certificates c
            JOIN events e USING (event_id)
            JOIN students s USING (student_id)
            WHERE c.student_id = ? ORDER BY c.issued_at DESC
            """,
            (student_id.upper(),),
        ).fetchall()
    conn.close()
    certificates = []
    for row in rows:
        certificate = dict(row)
        certificate["is_available"] = event_is_expired(certificate)
        certificates.append(certificate)
    return jsonify(certificates)


@app.get("/api/certificates/by-id/<certificate_id>")
@authenticated("student")
def get_own_certificate(certificate_id):
    conn = get_db()
    certificate = conn.execute(
        """
        SELECT c.*, e.title AS event_title, e.event_date, e.end_time, s.full_name
        FROM certificates c
        JOIN events e USING (event_id)
        JOIN students s USING (student_id)
        WHERE c.certificate_id = ? AND c.student_id = ?
        """,
        (certificate_id.strip().upper(), session["account"]["user_id"]),
    ).fetchone()
    conn.close()
    if certificate is None:
        return error("Certificate not found for your account.", 404)
    result = dict(certificate)
    result["is_available"] = event_is_expired(result)
    return jsonify(result)


@app.get("/api/public/certificates/<student_id>")
def public_list_certificates(student_id):
    conn = get_db()
    rows = conn.execute(
        """
        SELECT c.certificate_id, c.certificate_type, c.rank_position,
               e.title AS event_title, e.event_date, e.end_time, s.full_name
        FROM certificates c
        JOIN events e USING (event_id)
        JOIN students s USING (student_id)
        WHERE c.student_id = ?
        ORDER BY c.issued_at DESC
        """,
        (student_id.strip().upper(),),
    ).fetchall()
    certificates = []
    for row in rows:
        certificate = dict(row)
        certificate["is_available"] = event_is_expired(certificate)
        certificates.append(certificate)
    conn.close()
    return jsonify(certificates)


@app.get("/api/public/certificate/<certificate_id>")
def public_get_certificate(certificate_id):
    conn = get_db()
    certificate = conn.execute(
        """
        SELECT c.certificate_id, c.certificate_type, c.rank_position,
               e.title AS event_title, e.event_date, e.end_time, s.full_name
        FROM certificates c
        JOIN events e USING (event_id)
        JOIN students s USING (student_id)
        WHERE c.certificate_id = ?
        """,
        (certificate_id.strip().upper(),),
    ).fetchone()
    conn.close()
    if certificate is None:
        return error("Certificate not found.", 404)
    result = dict(certificate)
    result["is_available"] = event_is_expired(result)
    return jsonify(result)


@app.get("/api/public/certificates/<certificate_id>/download")
def download_public_certificate(certificate_id):
    conn = get_db()
    row = conn.execute(
        """
        SELECT c.*, e.event_id, s.student_id, s.full_name
        FROM certificates c
        JOIN events e USING (event_id)
        JOIN students s USING (student_id)
        WHERE c.certificate_id = ?
        """,
        (certificate_id,),
    ).fetchone()
    if row is None:
        conn.close()
        return error("Certificate not found.", 404)

    event = get_event(conn, row["event_id"])
    if not event_is_expired(event):
        conn.close()
        return error("The certificate is available after the event ends.", 409)

    submission = conn.execute(
        """
        SELECT score, total_questions FROM quiz_submissions
        WHERE event_id = ? AND student_id = ?
        """,
        (row["event_id"], row["student_id"]),
    ).fetchone()
    certificate_pdf = build_certificate_pdf(
        event,
        row,
        row,
        submission,
        f"{request.url_root.rstrip('/')}/public.html?"
        f"{urlencode({'certificate_id': row['certificate_id']})}",
    )
    conn.close()
    return send_file(
        io.BytesIO(certificate_pdf),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{row['certificate_id']}.pdf",
    )


init_database()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=True)
