"""Account profiles: photo, description, skills, achievements and automatic badges.

Badges and numbers are calculated from the saved attendance and quiz rows each time a profile is
opened. Nobody can type them in, so they always match the real records.
"""

import io
import json
import re
from urllib.parse import urlparse

PHOTO_SIZE = 480
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_PHOTO_PIXELS = 40_000_000
MAX_SKILLS = 12
MAX_AWARDS = 10
LINK_HOSTS = {"github": "github.com", "linkedin": "linkedin.com", "website": ""}

PROFILE_TABLES = """
CREATE TABLE IF NOT EXISTS account_profiles (
    account_id INTEGER PRIMARY KEY,
    headline TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    skills_json TEXT NOT NULL DEFAULT '[]',
    links_json TEXT NOT NULL DEFAULT '{}',
    photo BLOB,
    photo_version INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS account_awards (
    award_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    year INTEGER,
    detail TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE
);
"""


class ProfileError(ValueError):
    """The message is shown to the person who is editing the profile."""


# ---------------------------------------------------------------- Editing

def short_text(value, label, limit, keep_lines=False):
    text = str(value or "").replace("\r\n", "\n").strip()
    text = re.sub(r"[^\S\n]+" if keep_lines else r"\s+", " ", text)
    if len(text) > limit:
        raise ProfileError(f"{label} must be {limit} characters or fewer.")
    return text


def clean_link(kind, value):
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text}"
    parts = urlparse(text)
    host = (parts.hostname or "").lower()
    wanted = LINK_HOSTS[kind]
    if parts.scheme not in ("http", "https") or "." not in host or len(text) > 300 or parts.username:
        raise ProfileError(f"Enter a full web address for {kind.capitalize()}.")
    if wanted and host != wanted and not host.endswith(f".{wanted}"):
        raise ProfileError(f"The {kind.capitalize()} link must be on {wanted}.")
    return text


def clean_profile(body, this_year):
    """Check every field before anything is saved."""
    skills = body.get("skills") or []
    awards = body.get("awards") or []
    links = body.get("links") or {}
    if not isinstance(skills, list) or not isinstance(awards, list) or not isinstance(links, dict):
        raise ProfileError("The profile could not be read. Refresh the page and try again.")
    names = {}
    for skill in skills:
        name = short_text(skill, "Each skill", 30)
        if name:
            names.setdefault(name.casefold(), name)
    if len(names) > MAX_SKILLS:
        raise ProfileError(f"Add up to {MAX_SKILLS} skills.")
    if len(awards) > MAX_AWARDS:
        raise ProfileError(f"Add up to {MAX_AWARDS} achievements.")
    clean_awards = []
    for award in awards:
        award = award if isinstance(award, dict) else {}
        title = short_text(award.get("title"), "Achievement title", 100)
        detail = short_text(award.get("detail"), "Achievement detail", 200)
        year = str(award.get("year") or "").strip()
        if not title:
            raise ProfileError("Every achievement needs a title.")
        if year and not (year.isascii() and year.isdigit() and 1950 <= int(year) <= this_year):
            raise ProfileError(f"The year of “{title}” must be between 1950 and {this_year}.")
        clean_awards.append((title, int(year) if year else None, detail))
    return {
        "headline": short_text(body.get("headline"), "Headline", 100),
        "department": short_text(body.get("department"), "Department", 100),
        "bio": short_text(body.get("bio"), "About", 600, keep_lines=True),
        "skills": list(names.values()),
        "links": {kind: link for kind in LINK_HOSTS if (link := clean_link(kind, links.get(kind)))},
        "awards": clean_awards,
    }


def save_profile(conn, account_id, profile):
    conn.execute("INSERT OR IGNORE INTO account_profiles (account_id) VALUES (?)", (account_id,))
    conn.execute(
        """
        UPDATE account_profiles
        SET headline = ?, department = ?, bio = ?, skills_json = ?, links_json = ?
        WHERE account_id = ?
        """,
        (profile["headline"], profile["department"], profile["bio"],
         json.dumps(profile["skills"]), json.dumps(profile["links"]), account_id),
    )
    conn.execute("DELETE FROM account_awards WHERE account_id = ?", (account_id,))
    conn.executemany(
        "INSERT INTO account_awards (account_id, title, year, detail, position) VALUES (?, ?, ?, ?, ?)",
        [(account_id, *award, position) for position, award in enumerate(profile["awards"], 1)],
    )


def prepare_photo(data):
    """Crop a photo to a square and save it again as a new JPEG.

    Saving it again removes hidden data, such as the place where the photo was taken, and proves
    that the file really is a picture.
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not data:
        raise ProfileError("Choose a photo first.")
    if len(data) > MAX_PHOTO_BYTES:
        raise ProfileError("The photo must be 5 MB or smaller.")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as picture:
            if picture.width * picture.height > MAX_PHOTO_PIXELS:
                raise ProfileError("The photo has too many pixels. Use a smaller one.")
            if min(picture.size) < 100:
                raise ProfileError("The photo is too small. Use one that is at least 100 pixels wide.")
            picture = ImageOps.exif_transpose(picture).convert("RGBA")
            square = ImageOps.fit(picture, (PHOTO_SIZE, PHOTO_SIZE), centering=(0.5, 0.35))
            result = Image.new("RGB", square.size, "white")
            result.paste(square, mask=square.getchannel("A"))
            output = io.BytesIO()
            result.save(output, "JPEG", quality=88)
            return output.getvalue()
    except ProfileError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise ProfileError("This file is not a JPG, PNG or WEBP photo.") from exc


def save_photo(conn, account_id, photo):
    conn.execute("INSERT OR IGNORE INTO account_profiles (account_id) VALUES (?)", (account_id,))
    conn.execute(
        "UPDATE account_profiles SET photo = ?, photo_version = photo_version + 1 WHERE account_id = ?",
        (photo, account_id),
    )


# ---------------------------------------------------------------- Reading

def photo_address(role, user_id, version, has_photo):
    from urllib.parse import quote
    return f"/api/profiles/{role}/{quote(user_id, safe='')}/photo?v={version}" if has_photo else None


def student_photos(conn):
    """Return {student ID: photo address or None} for every student who has an account."""
    return {
        row["user_id"]: photo_address("student", row["user_id"], row["photo_version"], row["has_photo"])
        for row in conn.execute(
            """
            SELECT a.user_id, p.photo_version, p.photo IS NOT NULL AS has_photo
            FROM accounts a LEFT JOIN account_profiles p USING (account_id)
            WHERE a.role = 'student'
            """)
    }


def badge(key, icon, title, rule, value, target):
    return {"key": key, "icon": icon, "title": title, "rule": rule,
            "value": min(value, target), "target": target, "earned": value >= target}


def student_record(conn, student_id, is_expired):
    attended = conn.execute(
        """
        SELECT e.*, a.checked_in_at, s.score, s.total_questions, c.rank_position, c.certificate_id,
               (SELECT COUNT(*) FROM quiz_submissions other WHERE other.event_id = e.event_id) AS players
        FROM event_attendance a
        JOIN events e USING (event_id)
        LEFT JOIN quiz_submissions s ON s.event_id = a.event_id AND s.student_id = a.student_id
        LEFT JOIN certificates c ON c.event_id = a.event_id AND c.student_id = a.student_id
        WHERE a.student_id = ? ORDER BY a.checked_in_at DESC
        """,
        (student_id,),
    ).fetchall()
    topics = [dict(row) for row in conn.execute(
        """
        SELECT sq.title, SUM(a.is_correct) AS correct, COUNT(*) AS total
        FROM quiz_submissions s
        JOIN quiz_answers a USING (submission_id)
        JOIN quiz_questions q USING (question_id)
        JOIN quiz_subquizzes sq USING (subquiz_id)
        WHERE s.student_id = ? GROUP BY sq.title
        ORDER BY 1.0 * SUM(a.is_correct) / COUNT(*) DESC, COUNT(*) DESC
        """,
        (student_id,),
    )]
    quizzes = [row for row in attended if row["score"] is not None]
    # A rank can still change while the quiz is open, and it means little with one or two students.
    ranks = [row["rank_position"] for row in quizzes
             if row["rank_position"] and row["players"] >= 3 and is_expired(row)]
    certificates = sum(row["certificate_id"] is not None for row in attended)
    perfect = sum(row["score"] == row["total_questions"] for row in quizzes)
    strong = sum(topic["total"] >= 3 and topic["correct"] == topic["total"] for topic in topics)
    points = sum(row["total_questions"] for row in quizzes)
    average = round(100 * sum(row["score"] for row in quizzes) / points) if points else None
    stats = [
        {"label": "Events attended", "value": len(attended)},
        {"label": "Quizzes taken", "value": len(quizzes)},
        {"label": "Average score", "value": f"{average}%" if quizzes else "None yet", "private": True},
        {"label": "Certificates", "value": certificates},
    ]
    badges = [
        badge("first-event", "check", "First check-in", "Check in to 1 event", len(attended), 1),
        badge("regular", "calendar-days", "Regular", "Check in to 5 events", len(attended), 5),
        badge("always-there", "flame", "Always there", "Check in to 15 events", len(attended), 15),
        badge("first-quiz", "file-question", "Quiz starter", "Submit 1 quiz", len(quizzes), 1),
        badge("perfect", "target", "Perfect score", "Answer every question of a quiz correctly", perfect, 1),
        badge("topic", "layers", "Topic master", "Get every answer right in a sub-quiz of 3 or more questions",
              strong, 1),
        badge("podium", "medal", "Top three", "Finish in the top 3 of a quiz with 3 or more students",
              sum(rank <= 3 for rank in ranks), 1),
        badge("winner", "crown", "Quiz winner", "Finish first in a quiz with 3 or more students",
              sum(rank == 1 for rank in ranks), 1),
        badge("certificates", "award", "Collector", "Receive 5 certificates", certificates, 5),
    ]
    activity = [
        {"title": row["title"], "event_id": row["event_id"], "time": row["checked_in_at"],
         "text": (f"Scored {row['score']} of {row['total_questions']}" if row["score"] is not None
                  else "Checked in")}
        for row in attended[:6]
    ]
    return stats, badges, activity, topics


def teacher_record(conn, account_id):
    events = conn.execute(
        """
        SELECT e.*, (SELECT COUNT(*) FROM event_attendance a WHERE a.event_id = e.event_id) AS people,
               (SELECT COUNT(*) FROM quiz_questions q WHERE q.event_id = e.event_id) AS questions,
               (SELECT COUNT(*) FROM quiz_subquizzes q WHERE q.event_id = e.event_id) AS subquizzes
        FROM events e WHERE e.created_by = ? ORDER BY e.created_at DESC
        """,
        (account_id,),
    ).fetchall()
    people = sum(row["people"] for row in events)
    questions = sum(row["questions"] for row in events)
    published = sum(row["event_type"] == "quiz" and row["questions_published"] for row in events)
    subquizzes = sum(row["subquizzes"] for row in events)
    stats = [
        {"label": "Events created", "value": len(events)},
        {"label": "Student check-ins", "value": people},
        {"label": "Quizzes published", "value": published},
        {"label": "Questions added", "value": questions},
    ]
    badges = [
        badge("first-event", "calendar-days", "First event", "Create 1 event", len(events), 1),
        badge("organiser", "flame", "Organiser", "Create 10 events", len(events), 10),
        badge("full-house", "users", "Full house", "Reach 50 student check-ins", people, 50),
        badge("quiz-maker", "file-question", "Quiz maker", "Publish 1 quiz", published, 1),
        badge("subquiz", "layers", "Sub-quiz builder", "Build 3 sub-quizzes", subquizzes, 3),
        badge("bank", "list-checks", "Question bank", "Add 50 quiz questions", questions, 50),
    ]
    activity = [
        {"title": row["title"], "event_id": row["event_id"], "time": row["created_at"],
         "text": f"Created, {row['people']} check-in{'' if row['people'] == 1 else 's'}"}
        for row in events[:6]
    ]
    return stats, badges, activity, []


def profile_view(conn, role, user_id, viewer, is_expired):
    """Return a profile, or None. Scores and activity are only for the owner and for teachers."""
    account = conn.execute(
        """
        SELECT a.account_id, a.role, a.user_id, a.full_name, a.created_at, p.headline, p.department,
               p.bio, p.skills_json, p.links_json, p.photo_version, p.photo IS NOT NULL AS has_photo
        FROM accounts a LEFT JOIN account_profiles p USING (account_id)
        WHERE a.role = ? AND a.user_id = ?
        """,
        (role, user_id),
    ).fetchone()
    if account is None:
        return None
    is_owner = viewer["role"] == role and viewer["user_id"] == user_id
    full_view = is_owner or viewer["role"] == "teacher"
    if role == "student":
        stats, badges, activity, topics = student_record(conn, user_id, is_expired)
    else:
        stats, badges, activity, topics = teacher_record(conn, account["account_id"])
    awards = [dict(row) for row in conn.execute(
        "SELECT title, year, detail FROM account_awards WHERE account_id = ? ORDER BY position",
        (account["account_id"],),
    )]
    skills = json.loads(account["skills_json"] or "[]")
    parts = [
        ("Add a photo", account["has_photo"]), ("Write a headline", account["headline"]),
        ("Add your department", account["department"]), ("Describe yourself", account["bio"]),
        ("Add 3 skills", len(skills) >= 3),
    ]
    done = sum(bool(value) for _, value in parts)
    badges.append(badge("profile", "user", "Complete profile",
                        "Add a photo, headline, department, description and 3 skills", done, len(parts)))
    return {
        "role": account["role"], "user_id": account["user_id"], "full_name": account["full_name"],
        "joined": account["created_at"], "headline": account["headline"] or "",
        "department": account["department"] or "", "bio": account["bio"] or "", "skills": skills,
        "links": json.loads(account["links_json"] or "{}"), "awards": awards,
        "photo_url": photo_address(role, user_id, account["photo_version"], account["has_photo"]),
        "stats": [{"label": s["label"], "value": s["value"]} for s in stats
                  if full_view or not s.get("private")],
        "badges": badges,
        "activity": activity if full_view else [],
        "topics": topics if full_view else [],
        "is_owner": is_owner,
        "missing": [label for label, value in parts if not value] if is_owner else [],
    }
