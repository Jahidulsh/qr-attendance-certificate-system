import os
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

import app as service


class EventWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = service.DB_PATH
        service.DB_PATH = os.path.join(self.temp_dir.name, "test.sqlite")
        service.init_database()
        self.client = service.app.test_client()
        response = self.client.post("/api/auth/register", json={
            "role": "teacher",
            "user_id": "T-100",
            "full_name": "Test Teacher",
            "password": "teacher-pass-123",
        })
        self.assertEqual(response.status_code, 201, response.get_json())

    def tearDown(self):
        service.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def create_event(self, title, event_type):
        response = self.client.post("/api/events", json={
            "title": title,
            "event_date": (date.today() + timedelta(days=1)).isoformat(),
            "end_time": "23:59",
            "event_type": event_type,
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()["event"]["event_id"]

    def create_student_client(self, student_id, full_name):
        client = service.app.test_client()
        response = client.post("/api/auth/register", json={
            "role": "student",
            "user_id": student_id,
            "full_name": full_name,
            "password": "student-pass-123",
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        return client

    def publish_meeting_link(self, event_id, meeting_link="https://meet.example.test/session"):
        saved = self.client.put(
            f"/api/events/{event_id}/meeting-link",
            json={"meeting_link": meeting_link},
        )
        self.assertEqual(saved.status_code, 200, saved.get_json())
        published = self.client.post(
            f"/api/events/{event_id}/meeting-link/publish"
        )
        self.assertEqual(published.status_code, 200, published.get_json())

    def test_registration_login_and_role_protected_pages(self):
        conn = service.get_db()
        account = conn.execute(
            "SELECT password_hash FROM accounts WHERE role = 'teacher' AND user_id = 'T-100'"
        ).fetchone()
        self.assertNotEqual(account["password_hash"], "teacher-pass-123")
        conn.close()

        anonymous = service.app.test_client()
        self.assertEqual(anonymous.get("/api/events").status_code, 401)
        redirect_response = anonymous.get("/teacher.html")
        self.assertEqual(redirect_response.status_code, 302)
        self.assertIn("/login.html?role=teacher", redirect_response.headers["Location"])

        student = self.create_student_client("ST-LOGIN", "Login Student")
        identity = student.get("/api/auth/me").get_json()
        self.assertEqual(identity["role"], "student")
        self.assertEqual(identity["user_id"], "ST-LOGIN")
        self.assertEqual(student.post("/api/events", json={
            "title": "Student cannot create events",
            "event_type": "attendance",
        }).status_code, 403)

        login_client = service.app.test_client()
        invalid = login_client.post("/api/auth/login", json={
            "role": "teacher", "user_id": "T-100", "password": "wrong-password",
        })
        self.assertEqual(invalid.status_code, 401)
        valid = login_client.post("/api/auth/login", json={
            "role": "teacher", "user_id": "t-100", "password": "teacher-pass-123",
        })
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(valid.get_json()["account"]["role"], "teacher")

    def test_version_one_database_migrates_accounts_table(self):
        conn = service.get_db()
        conn.execute("DROP TABLE accounts")
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DROP TABLE events")
        conn.execute(
            """
            CREATE TABLE events (
                event_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                event_date TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK (event_type IN ('attendance', 'quiz')),
                description TEXT NOT NULL DEFAULT '',
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "CREATE UNIQUE INDEX events_title_unique ON events(title COLLATE NOCASE)"
        )
        conn.execute(
            """
            INSERT INTO events (event_id, title, event_date, event_type)
            VALUES ('legacy-quiz', 'Legacy Quiz', ?, 'quiz')
            """,
            (date.today().isoformat(),),
        )
        conn.execute(
            """
            INSERT INTO quiz_questions
                (event_id, question_text, option_a, option_b, option_c, option_d,
                 correct_option, position)
            VALUES ('legacy-quiz', 'Legacy question?', 'A', 'B', 'C', 'D', 'A', 1)
            """
        )
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()

        service.init_database()

        conn = service.get_db()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(accounts)").fetchall()
        }
        event_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(events)").fetchall()
        }
        legacy_quiz_published = conn.execute(
            "SELECT questions_published FROM events WHERE event_id = 'legacy-quiz'"
        ).fetchone()["questions_published"]
        self.assertEqual(version, 6)
        self.assertIn("password_hash", columns)
        self.assertIn("role", columns)
        self.assertIn("user_id", columns)
        self.assertIn("attendance_mode", event_columns)
        self.assertIn("qr_token", event_columns)
        self.assertIn("questions_published", event_columns)
        self.assertIn("meeting_link", event_columns)
        self.assertIn("meeting_link_published", event_columns)
        self.assertIn("end_time", event_columns)
        attendance_columns = {
            row["name"] for row in conn.execute(
                "PRAGMA table_info(event_attendance)"
            ).fetchall()
        }
        conn.close()
        self.assertEqual(legacy_quiz_published, 1)
        self.assertIn("meeting_link_opened_at", attendance_columns)

    def test_event_names_are_unique_without_case_sensitivity(self):
        self.create_event("Annual Seminar", "attendance")
        response = self.client.post("/api/events", json={
            "title": "annual seminar",
            "event_date": (date.today() + timedelta(days=1)).isoformat(),
            "end_time": "23:59",
            "event_type": "attendance",
        })
        self.assertEqual(response.status_code, 409)

    def test_event_end_time_is_required_and_validated(self):
        response = self.client.post("/api/events", json={
            "title": "Missing End Time",
            "event_date": (date.today() + timedelta(days=1)).isoformat(),
            "event_type": "attendance",
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("Event end time is required", response.get_json()["error"])

        response = self.client.post("/api/events", json={
            "title": "Invalid End Time",
            "event_date": (date.today() + timedelta(days=1)).isoformat(),
            "end_time": "25:00",
            "event_type": "attendance",
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("24-hour HH:MM", response.get_json()["error"])

        event_id = self.create_event("Scheduled Seminar", "attendance")
        event = self.client.get(f"/api/events/{event_id}").get_json()
        self.assertEqual(event["end_time"], "23:59")
        self.assertFalse(event["is_expired"])

    def test_event_end_time_closes_checkin_and_quiz_submission(self):
        event_id = self.create_event("Timed Quiz", "quiz")
        student = self.create_student_client("ST-TIMED", "Timed Student")
        conn = service.get_db()
        certificate = service.issue_certificate(
            conn, event_id, "ST-TIMED", "quiz_rank", 1, 1, 1
        )
        conn.execute(
            "UPDATE events SET event_date = ?, end_time = ? WHERE event_id = ?",
            ("2030-06-01", "16:59", event_id),
        )
        conn.commit()
        conn.close()

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                current = cls(2030, 6, 1, 17, 0)
                return current.replace(tzinfo=tz) if tz else current

        with patch.object(service, "datetime", FrozenDateTime):
            event = self.client.get(f"/api/events/{event_id}").get_json()
            self.assertTrue(event["is_expired"])
            checkin = student.post(f"/api/events/{event_id}/attendance", json={
                "student_id": "ST-TIMED",
                "full_name": "Timed Student",
            })
            self.assertEqual(checkin.status_code, 410)
            submission = student.post(
                f"/api/events/{event_id}/quiz/submit",
                json={"student_id": "ST-TIMED", "answers": {}},
            )
            self.assertEqual(submission.status_code, 410)
            certificate_status = student.get(
                f"/api/certificates/by-id/{certificate['certificate_id']}"
            ).get_json()
            self.assertTrue(certificate_status["is_available"])

    def test_quiz_certificate_pdf_fits_on_one_page(self):
        pdf = service.build_certificate_pdf(
            {"title": "Science Quiz", "event_date": "2026-12-22"},
            {"full_name": "Quiz Student"},
            {
                "certificate_type": "quiz_rank",
                "rank_position": 1,
                "certificate_id": "CERT-TEST",
            },
            {"score": 8, "total_questions": 10},
            "https://example.test/certificate",
        )
        self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", pdf)), 1)

    def test_quiz_cannot_be_published_before_questions_are_added(self):
        event_id = self.create_event("Empty Quiz", "quiz")
        response = self.client.post(f"/api/events/{event_id}/questions/publish")
        self.assertEqual(response.status_code, 409)
        self.assertIn("Add at least one question", response.get_json()["error"])

    def test_teacher_question_results_page_is_available(self):
        response = self.client.get("/teacher-quiz-results.html")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Question-by-question answers", response.data)
        teacher_pages = [
            self.client.get("/teacher.html"),
            self.client.get("/teacher-quiz.html"),
            response,
        ]
        for page in teacher_pages:
            self.assertIn(b"teacher-menu-toggle", page.data)
            for label in (
                b"Main page",
                b"Search certificates",
                b"View attendance",
                b"Quiz rankings",
                b"Online meeting links",
                b"Quiz setup",
            ):
                self.assertIn(label, page.data)
            page.close()

        main_page = self.client.get("/teacher.html")
        self.assertIn(b"Quiz question portal", main_page.data)
        self.assertIn(b"Meeting link portal", main_page.data)
        main_page.close()

        student = self.create_student_client("ST-MENU", "Student Menu")
        student_page = student.get("/student.html")
        self.assertIn(b"student-menu-toggle", student_page.data)
        self.assertIn(b"All events", student_page.data)
        self.assertIn(b"Show certificates", student_page.data)
        student_page.close()

        certificate_page = self.client.get("/teacher.html?view=certificates")
        self.assertEqual(certificate_page.status_code, 200)
        self.assertIn(b"teacher-certificate-form", certificate_page.data)
        self.assertIn(b"Search certificates", certificate_page.data)
        certificate_page.close()

        attendance_page = self.client.get("/teacher.html?view=attendance")
        self.assertEqual(attendance_page.status_code, 200)
        self.assertIn(b"attendance-event-search", attendance_page.data)
        self.assertIn(b"attendance-student-search-form", attendance_page.data)
        self.assertNotIn(b"Open student check-in", attendance_page.data)
        attendance_page.close()

        online_links_page = self.client.get("/teacher.html?view=online-links")
        self.assertEqual(online_links_page.status_code, 200)
        self.assertIn(b"teacher-online-links-panel", online_links_page.data)
        self.assertIn(b"online-event-search", online_links_page.data)
        self.assertIn(b"online-event-suggestions", online_links_page.data)
        self.assertIn(b"online-event-select", online_links_page.data)
        self.assertIn(b"Make link available", online_links_page.data)
        online_links_page.close()

        quiz_rankings_page = self.client.get("/teacher.html?view=quiz-rankings")
        self.assertEqual(quiz_rankings_page.status_code, 200)
        self.assertIn(b"teacher-quiz-rankings-panel", quiz_rankings_page.data)
        self.assertIn(b"quiz-event-search", quiz_rankings_page.data)
        quiz_rankings_page.close()

        quiz_setup_page = self.client.get("/teacher-quiz.html")
        self.assertEqual(quiz_setup_page.status_code, 200)
        self.assertIn(b"teacher-menu-toggle", quiz_setup_page.data)
        self.assertIn(b"quiz-event-search", quiz_setup_page.data)
        self.assertIn(b"quiz-event-suggestions", quiz_setup_page.data)
        self.assertIn(b"publish-questions", quiz_setup_page.data)
        self.assertIn(b"cancel-question-edit", quiz_setup_page.data)
        quiz_setup_page.close()

    def test_teacher_can_search_event_attendees_by_student_id(self):
        event_id = self.create_event("Attendance Search Event", "attendance")
        first_student = self.create_student_client("ST-ATTEND-1", "First Attendee")
        second_student = self.create_student_client("ST-ATTEND-2", "Second Attendee")
        for student, student_id, full_name in (
            (first_student, "ST-ATTEND-1", "First Attendee"),
            (second_student, "ST-ATTEND-2", "Second Attendee"),
        ):
            response = student.post(
                f"/api/events/{event_id}/attendance",
                json={"student_id": student_id, "full_name": full_name},
            )
            self.assertEqual(response.status_code, 200)

        attendees = self.client.get(
            f"/api/events/{event_id}/attendance"
        ).get_json()["attendees"]
        self.assertEqual(
            {attendee["student_id"] for attendee in attendees},
            {"ST-ATTEND-1", "ST-ATTEND-2"},
        )
        filtered = self.client.get(
            f"/api/events/{event_id}/attendance?student_id=attend-1"
        ).get_json()["attendees"]
        self.assertEqual([attendee["student_id"] for attendee in filtered], ["ST-ATTEND-1"])
        self.assertEqual(
            self.client.get(
                f"/api/events/{event_id}/attendance?student_id=unknown"
            ).get_json()["attendees"],
            [],
        )
        self.assertEqual(
            first_student.get(f"/api/events/{event_id}/attendance").status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/events/unknown/attendance").status_code,
            404,
        )

    def test_public_page_searches_and_downloads_issued_certificates(self):
        page = self.client.get("/public.html")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Certificate ID", page.data)
        self.assertIn(b"certificate-qr", page.data)
        self.assertIn(b"form.requestSubmit()", page.data)
        page.close()

        event_id = self.create_event("Public Open Day", "attendance")
        student = self.create_student_client("ST-PUBLIC", "Public Student")
        self.publish_meeting_link(event_id)
        student_page = student.get("/student.html")
        self.assertEqual(student_page.status_code, 200)
        self.assertNotIn(b"event-certificate-form", student_page.data)
        self.assertIn(b"all-certificates-form", student_page.data)
        student_page.close()
        attendance = student.post(f"/api/events/{event_id}/attendance", json={
            "student_id": "ST-PUBLIC",
            "full_name": "Public Student",
        })
        self.assertEqual(attendance.status_code, 200)
        self.assertIsNone(attendance.get_json()["certificate"])

        entered_event = student.get(
            f"/api/events/{event_id}/meeting-link/enter",
            follow_redirects=False,
        )
        self.assertEqual(entered_event.status_code, 302)
        self.assertEqual(entered_event.headers["Location"], "https://meet.example.test/session")
        progress = student.get(
            f"/api/events/{event_id}/participants/ST-PUBLIC"
        ).get_json()
        certificate_id = progress["certificate"]["certificate_id"]
        qr_destination = service.app.test_client()
        qr_page = qr_destination.get(
            f"/public.html?certificate_id={certificate_id}"
        )
        self.assertEqual(qr_page.status_code, 200)
        self.assertIn(b"certificate-qr", qr_page.data)
        qr_page.close()

        self.assertEqual(
            student.get(f"/api/certificates/by-id/{certificate_id.lower()}").status_code,
            200,
        )

        public = service.app.test_client()
        lookup = public.get("/api/public/certificates/st-public")
        self.assertEqual(lookup.status_code, 200)
        certificate = lookup.get_json()[0]
        self.assertEqual(certificate["full_name"], "Public Student")
        self.assertFalse(certificate["is_available"])
        by_certificate_id = public.get(
            f"/api/public/certificate/{certificate['certificate_id'].lower()}"
        )
        self.assertEqual(by_certificate_id.status_code, 200)
        self.assertEqual(
            by_certificate_id.get_json()["certificate_id"],
            certificate["certificate_id"],
        )
        self.assertEqual(
            public.get("/api/public/certificate/unknown").status_code,
            404,
        )
        self.assertEqual(
            public.get("/api/certificates/by-id/" + certificate_id).status_code,
            401,
        )
        all_own_certificates = student.get("/api/certificates/ST-PUBLIC")
        self.assertEqual(all_own_certificates.status_code, 200)
        self.assertEqual(len(all_own_certificates.get_json()), 1)
        download_url = (
            f"/api/public/certificates/{certificate['certificate_id']}/download"
        )
        self.assertEqual(public.get(download_url).status_code, 409)

        conn = service.get_db()
        conn.execute(
            "UPDATE events SET event_date = ? WHERE event_id = ?",
            ((date.today() - timedelta(days=1)).isoformat(), event_id),
        )
        conn.commit()
        conn.close()

        lookup = public.get("/api/public/certificates/ST-PUBLIC")
        self.assertTrue(lookup.get_json()[0]["is_available"])
        with patch.object(
            service.renderPDF,
            "draw",
            wraps=service.renderPDF.draw,
        ) as draw_qr:
            download = public.get(download_url, base_url="https://cert.test")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.mimetype, "application/pdf")
        self.assertTrue(download.data.startswith(b"%PDF-"))
        self.assertEqual(draw_qr.call_count, 1)
        qr_drawing = draw_qr.call_args.args[0]
        self.assertEqual(
            qr_drawing.contents[0].value,
            f"https://cert.test/public.html?certificate_id={certificate['certificate_id']}",
        )
        download.close()
        self.assertEqual(
            public.get("/api/public/certificates/unknown/download").status_code,
            404,
        )

    def test_student_certificate_search_covers_all_students_and_certificates(self):
        student = self.create_student_client("ST-MULTI", "Multi Event Student")
        certificate_ids = []
        event_ids = []
        for title in ("First Student Event", "Second Student Event"):
            event_id = self.create_event(title, "attendance")
            event_ids.append(event_id)
            self.publish_meeting_link(
                event_id, f"https://meet.example.test/{len(event_ids)}"
            )
            response = student.post(f"/api/events/{event_id}/attendance", json={
                "student_id": "ST-MULTI",
                "full_name": "Multi Event Student",
            })
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.get_json()["certificate"])
            entered = student.get(
                f"/api/events/{event_id}/meeting-link/enter",
                follow_redirects=False,
            )
            self.assertEqual(entered.status_code, 302)
            progress = student.get(
                f"/api/events/{event_id}/participants/ST-MULTI"
            ).get_json()
            certificate_ids.append(progress["certificate"]["certificate_id"])

        all_certificates = student.get("/api/certificates/ST-MULTI")
        self.assertEqual(all_certificates.status_code, 200)
        self.assertEqual(len(all_certificates.get_json()), 2)

        another_student = self.create_student_client(
            "ST-OTHER", "Another Student"
        )
        other_students_certificates = another_student.get(
            "/api/public/certificates/ST-MULTI"
        )
        self.assertEqual(other_students_certificates.status_code, 200)
        self.assertEqual(len(other_students_certificates.get_json()), 2)
        certificate_by_id = another_student.get(
            f"/api/public/certificate/{certificate_ids[0]}"
        )
        self.assertEqual(certificate_by_id.status_code, 200)
        self.assertEqual(
            certificate_by_id.get_json()["certificate_id"],
            certificate_ids[0],
        )

        self.assertEqual(
            another_student.get(
                f"/api/certificates/by-id/{certificate_ids[0]}"
            ).status_code,
            404,
        )
        self.assertEqual(
            another_student.get("/api/certificates/ST-MULTI").status_code,
            403,
        )

    def test_attendance_creates_one_participant_certificate(self):
        event_id = self.create_event("Open Day", "attendance")
        url = f"/api/events/{event_id}/attendance"
        student = self.create_student_client("ST-100", "A Student")
        first = student.post(url, json={
            "student_id": "ST-100", "full_name": "A Student",
        })
        second = student.post(url, json={
            "student_id": "ST-100", "full_name": "A Student",
        })
        self.assertEqual(first.status_code, 200)
        self.assertIsNone(first.get_json()["certificate"])
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.get_json()["certificate"], None)
        conn = service.get_db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM event_attendance").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM certificates").fetchone()[0], 0)
        conn.close()
        self.publish_meeting_link(event_id)
        entered = student.get(
            f"/api/events/{event_id}/meeting-link/enter",
            follow_redirects=False,
        )
        self.assertEqual(entered.status_code, 302)
        self.assertEqual(entered.headers["Location"], "https://meet.example.test/session")
        state = student.get(
            f"/api/events/{event_id}/participants/ST-100"
        ).get_json()
        self.assertEqual(state["certificate"]["certificate_type"], "participant")
        self.assertTrue(state["meeting_link_opened"])
        self.assertEqual(
            student.get(
                f"/api/events/{event_id}/meeting-link/enter",
                follow_redirects=False,
            ).status_code,
            302,
        )
        conn = service.get_db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM certificates").fetchone()[0], 1)
        conn.close()

    def test_online_attendance_requires_published_link_and_student_entry_for_certificate(self):
        created = self.client.post("/api/events", json={
            "title": "Online Seminar",
            "event_date": (date.today() + timedelta(days=1)).isoformat(),
            "end_time": "23:59",
            "event_type": "online_attendance",
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        event = created.get_json()["event"]
        event_id = event["event_id"]
        self.assertEqual(event["event_type"], "online_attendance")

        student = self.create_student_client("ST-ONLINE", "Online Student")
        listed_event = next(
            item for item in student.get("/api/events").get_json()
            if item["event_id"] == event_id
        )
        self.assertEqual(listed_event["event_type"], "online_attendance")
        self.assertNotIn("meeting_link", listed_event)
        self.assertEqual(
            student.get(
                f"/api/events/{event_id}/meeting-link/enter",
                follow_redirects=False,
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/events/{event_id}/meeting-link",
                json={"meeting_link": "javascript:alert(1)"},
            ).status_code,
            400,
        )

        saved = self.client.put(
            f"/api/events/{event_id}/meeting-link",
            json={"meeting_link": "https://meet.example.test/first"},
        )
        self.assertEqual(saved.status_code, 200, saved.get_json())
        self.assertEqual(
            student.get(f"/api/events/{event_id}").get_json()["meeting_link_published"],
            0,
        )
        self.assertNotIn(
            "meeting_link",
            student.get(f"/api/events/{event_id}").get_json(),
        )
        self.assertEqual(
            student.get(
                f"/api/events/{event_id}/meeting-link/enter",
                follow_redirects=False,
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/events/{event_id}/meeting-link/publish"
            ).status_code,
            200,
        )
        published_student_event = student.get(
            f"/api/events/{event_id}"
        ).get_json()
        self.assertEqual(published_student_event["meeting_link_published"], 1)
        self.assertNotIn("meeting_link", published_student_event)
        self.assertEqual(
            student.get(
                f"/api/events/{event_id}/meeting-link/enter",
                follow_redirects=False,
            ).status_code,
            403,
        )
        checkin = student.post(f"/api/events/{event_id}/attendance", json={
            "student_id": "ST-ONLINE",
            "full_name": "Online Student",
        })
        self.assertEqual(checkin.status_code, 200)
        self.assertIsNone(checkin.get_json()["certificate"])
        entered = student.get(
            f"/api/events/{event_id}/meeting-link/enter",
            follow_redirects=False,
        )
        self.assertEqual(entered.status_code, 302)
        self.assertEqual(entered.headers["Location"], "https://meet.example.test/first")

        edited = self.client.put(
            f"/api/events/{event_id}/meeting-link",
            json={"meeting_link": "https://meet.example.test/updated"},
        )
        self.assertEqual(edited.status_code, 200, edited.get_json())
        self.assertEqual(edited.get_json()["event"]["meeting_link_published"], 1)
        updated_entry = student.get(
            f"/api/events/{event_id}/meeting-link/enter",
            follow_redirects=False,
        )
        self.assertEqual(updated_entry.status_code, 302)
        self.assertEqual(
            updated_entry.headers["Location"],
            "https://meet.example.test/updated",
        )
        self.assertEqual(
            student.get(
                f"/api/certificates/ST-ONLINE?event_id={event_id}"
            ).get_json()[0]["certificate_type"],
            "participant",
        )

    def test_onsite_attendance_requires_teacher_qr_token(self):
        response = self.client.post("/api/events", json={
            "title": "On-site Open Day",
            "event_date": (date.today() + timedelta(days=1)).isoformat(),
            "end_time": "23:59",
            "event_type": "onsite_attendance",
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        event = response.get_json()["event"]
        event_id = event["event_id"]
        qr_token = event["qr_token"]
        self.assertEqual(event["event_type"], "onsite_attendance")
        self.assertIn(f"checkin_token={qr_token}", response.get_json()["checkin_url"])
        teacher_event = next(
            item
            for item in self.client.get("/api/events").get_json()
            if item["event_id"] == event_id
        )
        self.assertEqual(teacher_event["qr_token"], qr_token)

        student = self.create_student_client("ST-ONSITE", "On-site Student")
        listed_event = student.get("/api/events").get_json()[0]
        self.assertEqual(listed_event["event_type"], "onsite_attendance")
        self.assertNotIn("qr_token", listed_event)
        detail = student.get(f"/api/events/{event_id}").get_json()
        self.assertEqual(detail["event_type"], "onsite_attendance")
        self.assertNotIn("qr_token", detail)

        attendance_url = f"/api/events/{event_id}/attendance"
        student_data = {"student_id": "ST-ONSITE", "full_name": "On-site Student"}
        self.assertEqual(student.post(attendance_url, json=student_data).status_code, 403)
        self.assertEqual(
            student.post(
                attendance_url,
                json={**student_data, "checkin_token": "invalid-token"},
            ).status_code,
            403,
        )
        self.assertEqual(
            student.post(
                attendance_url,
                json={**student_data, "checkin_token": qr_token},
            ).status_code,
            200,
        )
        event_page = student.get(f"/student.html?event={event_id}")
        self.assertIn(b"On-site check-in requires the event QR", event_page.data)
        event_page.close()

    def test_expired_event_blocks_new_activity_and_preserves_attendee_progress(self):
        event_id = self.create_event("Expired Quiz", "quiz")
        student = self.create_student_client("ST-EXISTING", "Attended Student")
        new_student = self.create_student_client("ST-NEW", "New Student")
        question_response = self.client.post(
            f"/api/events/{event_id}/questions",
            json={
                "question_text": "Two plus two?",
                "option_a": "3", "option_b": "4", "option_c": "5", "option_d": "6",
                "correct_option": "B",
            },
        )
        self.assertEqual(question_response.status_code, 201)
        attendance = student.post(f"/api/events/{event_id}/attendance", json={
            "student_id": "ST-EXISTING",
            "full_name": "Attended Student",
        })
        self.assertEqual(attendance.status_code, 200)
        publication = self.client.post(f"/api/events/{event_id}/questions/publish")
        self.assertEqual(publication.status_code, 200, publication.get_json())
        question_id = self.client.get(f"/api/events/{event_id}/questions").get_json()[0]["question_id"]
        submission = student.post(f"/api/events/{event_id}/quiz/submit", json={
            "student_id": "ST-EXISTING",
            "answers": {str(question_id): "B"},
        })
        self.assertEqual(submission.status_code, 201)
        certificate_url = (
            f"/api/events/{event_id}/participants/ST-EXISTING/certificate"
        )
        self.assertEqual(student.get(certificate_url).status_code, 409)
        self.assertEqual(
            new_student.get(
                f"/api/events/{event_id}/participants/ST-EXISTING"
            ).status_code,
            403,
        )
        self.assertEqual(new_student.get(certificate_url).status_code, 409)

        conn = service.get_db()
        conn.execute(
            "UPDATE events SET event_date = ? WHERE event_id = ?",
            ((date.today() - timedelta(days=1)).isoformat(), event_id),
        )
        conn.commit()
        conn.close()

        event = self.client.get(f"/api/events/{event_id}").get_json()
        self.assertTrue(event["is_expired"])
        closed_checkin = new_student.post(f"/api/events/{event_id}/attendance", json={
            "student_id": "ST-NEW",
            "full_name": "New Student",
        })
        self.assertEqual(closed_checkin.status_code, 410)
        self.assertEqual(
            new_student.get(
                f"/api/events/{event_id}/participants/ST-NEW/certificate"
            ).status_code,
            404,
        )
        late_submission = student.post(f"/api/events/{event_id}/quiz/submit", json={
            "student_id": "ST-EXISTING",
            "answers": {str(question_id): "B"},
        })
        self.assertEqual(late_submission.status_code, 410)

        progress = student.get(
            f"/api/events/{event_id}/participants/ST-EXISTING"
        ).get_json()
        self.assertTrue(progress["checked_in"])
        self.assertEqual(progress["submission"]["score"], 1)
        self.assertEqual(progress["certificate"]["rank_position"], 1)
        shared_progress_response = new_student.get(
            f"/api/events/{event_id}/participants/ST-EXISTING"
        )
        self.assertEqual(shared_progress_response.status_code, 200)
        shared_progress = shared_progress_response.get_json()
        self.assertTrue(shared_progress["checked_in"])
        self.assertEqual(shared_progress["submission"]["score"], 1)
        self.assertEqual(shared_progress["certificate"]["rank_position"], 1)
        certificate = student.get(certificate_url)
        self.assertEqual(certificate.status_code, 200)
        self.assertEqual(certificate.mimetype, "application/pdf")
        self.assertTrue(certificate.data.startswith(b"%PDF-"))
        self.assertTrue(certificate.headers["Content-Disposition"].endswith(".pdf"))
        certificate.close()
        shared_certificate = new_student.get(certificate_url)
        self.assertEqual(shared_certificate.status_code, 200)
        self.assertEqual(shared_certificate.mimetype, "application/pdf")
        self.assertTrue(shared_certificate.data.startswith(b"%PDF-"))
        shared_certificate.close()

    def test_quiz_is_scored_ranked_and_saved_as_certificate_data(self):
        event_id = self.create_event("Science Quiz", "quiz")
        students = {
            student_id: self.create_student_client(student_id, full_name)
            for student_id, full_name in (
                ("ST-1", "First"),
                ("ST-2", "Second"),
                ("ST-NO-CHECKIN", "Not Checked In"),
            )
        }
        question_url = f"/api/events/{event_id}/questions"
        questions = [
            {
                "question_text": "Two plus two?",
                "option_a": "3", "option_b": "4", "option_c": "5", "option_d": "6",
                "correct_option": "B",
            },
            {
                "question_text": "Capital of France?",
                "option_a": "Rome", "option_b": "Berlin", "option_c": "Paris", "option_d": "Madrid",
                "correct_option": "C",
            },
        ]
        for question in questions:
            response = self.client.post(question_url, json=question)
            self.assertEqual(response.status_code, 201, response.get_json())

        for student_id, full_name in (("ST-1", "First"), ("ST-2", "Second")):
            response = students[student_id].post(f"/api/events/{event_id}/attendance", json={
                "student_id": student_id, "full_name": full_name,
            })
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.get_json()["certificate"])
            self.assertEqual(
                students[student_id].get(
                    f"/api/certificates/{student_id}?event_id={event_id}"
                ).get_json(),
                [],
            )

        self.assertEqual(students["ST-1"].get(question_url).status_code, 409)
        teacher_questions = self.client.get(question_url).get_json()
        question_to_edit = teacher_questions[0]
        update = self.client.put(
            f"{question_url}/{question_to_edit['question_id']}",
            json={
                "question_text": "What is two plus two?",
                "option_a": "3", "option_b": "4", "option_c": "5", "option_d": "6",
                "correct_option": "B",
            },
        )
        self.assertEqual(update.status_code, 200)
        unpublished_submission = students["ST-1"].post(
            f"/api/events/{event_id}/quiz/submit",
            json={
                "student_id": "ST-1",
                "answers": {
                    str(question["question_id"]): "A"
                    for question in teacher_questions
                },
            },
        )
        self.assertEqual(unpublished_submission.status_code, 409)
        publication = self.client.post(f"{question_url}/publish")
        self.assertEqual(publication.status_code, 200, publication.get_json())
        self.assertEqual(
            self.client.post(
                question_url,
                json={
                    "question_text": "Too late",
                    "option_a": "A", "option_b": "B", "option_c": "C", "option_d": "D",
                    "correct_option": "A",
                },
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"{question_url}/{question_to_edit['question_id']}",
                json={
                    "question_text": "Edit after publish",
                    "option_a": "3", "option_b": "4", "option_c": "5", "option_d": "6",
                    "correct_option": "B",
                },
            ).status_code,
            409,
        )
        public_questions = students["ST-1"].get(question_url).get_json()
        self.assertEqual(len(public_questions), 2)
        self.assertNotIn("correct_option", public_questions[0])
        question_ids = [question["question_id"] for question in public_questions]

        def submit(student_id, choices):
            return students[student_id].post(
                f"/api/events/{event_id}/quiz/submit",
                json={
                    "student_id": student_id,
                    "answers": {
                        str(question_ids[0]): choices[0],
                        str(question_ids[1]): choices[1],
                    },
                },
            )

        no_checkin_submission = submit("ST-NO-CHECKIN", ["A", "C"])
        self.assertEqual(no_checkin_submission.status_code, 403)
        self.assertEqual(
            students["ST-NO-CHECKIN"].get(
                f"/api/certificates/ST-NO-CHECKIN?event_id={event_id}"
            ).get_json(),
            [],
        )
        lower = submit("ST-1", ["A", "C"])
        locked_question = self.client.post(question_url, json={
            "question_text": "Added too late",
            "option_a": "A", "option_b": "B", "option_c": "C", "option_d": "D",
            "correct_option": "A",
        })
        self.assertEqual(locked_question.status_code, 409)
        best = submit("ST-2", ["B", "C"])
        self.assertEqual(best.status_code, 201, best.get_json())
        self.assertEqual(lower.status_code, 201, lower.get_json())
        self.assertEqual(best.get_json()["correct_answers"], 2)
        self.assertEqual(best.get_json()["rank"], 1)
        self.assertEqual(lower.get_json()["correct_answers"], 1)
        self.assertEqual(best.get_json()["certificate"]["certificate_type"], "quiz_rank")
        lower_certificate = students["ST-1"].get(
            f"/api/certificates/ST-1?event_id={event_id}"
        ).get_json()[0]
        self.assertEqual(lower_certificate["rank_position"], 2)

        duplicate = submit("ST-1", ["B", "C"])
        self.assertEqual(duplicate.status_code, 409)
        results = self.client.get(f"/api/events/{event_id}/results").get_json()
        self.assertEqual(len(results["quiz_results"]), 2)
        self.assertEqual(results["quiz_results"][0]["student_id"], "ST-2")
        self.assertEqual(len(results["question_results"]), 2)
        self.assertEqual(results["question_results"][0]["correct_option"], "B")
        answers = results["question_results"][0]["answers"]
        self.assertEqual(
            [(answer["student_id"], answer["selected_option"], answer["is_correct"])
             for answer in answers],
            [("ST-1", "A", False), ("ST-2", "B", True)],
        )


if __name__ == "__main__":
    unittest.main()
