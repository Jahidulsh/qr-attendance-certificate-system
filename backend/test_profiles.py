import io
import unittest
from unittest import mock

from PIL import Image

import app as service
import profiles
import test_app


def picture(size=(300, 200), kind="PNG", **options):
    data = io.BytesIO()
    Image.new("RGB", size, "teal").save(data, kind, **options)
    return data.getvalue()


class ProfileTests(unittest.TestCase):
    setUp = test_app.EventWorkflowTests.setUp
    tearDown = test_app.EventWorkflowTests.tearDown
    create_event = test_app.EventWorkflowTests.create_event
    create_student_client = test_app.EventWorkflowTests.create_student_client

    def send_photo(self, client, data):
        return client.post("/api/profile/photo", data={"photo": (io.BytesIO(data), "me.png")})

    def test_profile_is_saved_and_cleaned(self):
        student = self.create_student_client("ST-1", "Rahim Uddin")
        body = {
            "headline": "  CSE   student ", "department": "CSE", "bio": "Line one\nLine two",
            "skills": ["Python", "python", " Figma ", ""],
            "links": {"github": "github.com/rahim", "linkedin": "", "website": "https://rahim.example"},
            "awards": [{"title": "Contest winner", "year": "2025", "detail": "BUBT"}, {"title": "Course", "year": ""}],
        }
        self.assertEqual(student.put("/api/profile", json=body).status_code, 200)
        saved = student.get("/api/profiles/student/st-1").get_json()
        self.assertEqual(saved["headline"], "CSE student")
        self.assertEqual(saved["bio"], "Line one\nLine two")
        self.assertEqual(saved["skills"], ["Python", "Figma"])
        self.assertEqual(saved["links"], {"github": "https://github.com/rahim", "website": "https://rahim.example"})
        self.assertEqual([a["title"] for a in saved["awards"]], ["Contest winner", "Course"])
        self.assertEqual(saved["missing"], ["Add a photo", "Add 3 skills"])

    def test_wrong_profile_values_are_refused(self):
        student = self.create_student_client("ST-1", "Rahim Uddin")
        for body in (
            {"headline": "x" * 101}, {"bio": "x" * 601}, {"skills": "Python"}, {"skills": [f"s{n}" for n in range(13)]},
            {"links": {"website": "javascript:alert(1)"}}, {"links": {"github": "https://evil.example/github.com"}},
            {"links": {"linkedin": "https://linkedin.com.evil.example"}},
            {"awards": [{"title": ""}]}, {"awards": [{"title": "A", "year": "3000"}]}, {"awards": [{"title": "A", "year": "²"}]},
            {"awards": [{"title": "A"}] * 11},
        ):
            with self.subTest(body):
                self.assertEqual(student.put("/api/profile", json=body).status_code, 400)
        self.assertEqual(service.app.test_client().put("/api/profile", json={}).status_code, 401)

    def test_photo_is_made_square_and_can_be_removed(self):
        student = self.create_student_client("ST-1", "Rahim Uddin")
        exif = Image.Exif()
        exif[0x010E] = "secret place"
        self.assertEqual(self.send_photo(student, picture(kind="JPEG", exif=exif)).status_code, 200)
        address = student.get("/api/auth/me").get_json()["photo_url"]
        photo = student.get(address)
        self.assertEqual(photo.mimetype, "image/jpeg")
        self.assertNotIn(b"secret place", photo.data)
        self.assertEqual(Image.open(io.BytesIO(photo.data)).size, (profiles.PHOTO_SIZE, profiles.PHOTO_SIZE))
        self.assertEqual(service.app.test_client().get(address).status_code, 401)

        self.assertEqual(self.send_photo(student, picture()).status_code, 200)
        self.assertNotEqual(student.get("/api/auth/me").get_json()["photo_url"], address)
        self.assertEqual(student.delete("/api/profile/photo").status_code, 200)
        self.assertIsNone(student.get("/api/auth/me").get_json()["photo_url"])
        self.assertEqual(student.get(address).status_code, 404)

    def test_files_that_are_not_photos_are_refused(self):
        student = self.create_student_client("ST-1", "Rahim Uddin")
        for data in (b"", b"<script>alert(1)</script>", b"<svg/>", picture()[:60], picture((50, 50)), picture(kind="GIF")):
            with self.subTest(data[:12]):
                self.assertEqual(self.send_photo(student, data).status_code, 400)
        with mock.patch.object(profiles, "MAX_PHOTO_PIXELS", 1000):
            self.assertEqual(self.send_photo(student, picture()).status_code, 400)

    def test_badges_follow_the_real_records(self):
        event_id = self.create_event("Badge Quiz", "quiz")
        url = f"/api/events/{event_id}"
        self.client.post(f"{url}/questions", json={
            "question_text": "2 + 2?", "option_a": "3", "option_b": "4", "option_c": "5", "option_d": "6", "correct_option": "B"})
        self.client.post(f"{url}/questions/publish")
        students = {}
        for number, choice in enumerate("BBAA", 1):
            code = f"ST-{number}"
            students[code] = client = self.create_student_client(code, f"Student {number}")
            client.post(f"{url}/attendance", json={"student_id": code, "full_name": f"Student {number}"})
            question = client.get(f"{url}/questions").get_json()[0]["question_id"]
            client.post(f"{url}/quiz/submit", json={"student_id": code, "answers": {str(question): choice}})

        def earned(client, code):
            return {b["key"] for b in client.get(f"/api/profiles/student/{code}").get_json()["badges"] if b["earned"]}

        # The ranking can still change while the quiz is open.
        self.assertEqual(earned(students["ST-1"], "ST-1"), {"first-event", "first-quiz", "perfect"})
        with mock.patch.object(service, "event_is_expired", return_value=True):
            self.assertEqual(earned(students["ST-1"], "ST-1"), {"first-event", "first-quiz", "perfect", "podium", "winner"})
            self.assertEqual(earned(students["ST-4"], "ST-4"), {"first-event", "first-quiz", "podium"})

        teacher = self.client.get("/api/profiles/teacher/T-100").get_json()
        self.assertEqual([s["value"] for s in teacher["stats"]], [1, 4, 1, 1])
        self.assertEqual({b["key"] for b in teacher["badges"] if b["earned"]}, {"first-event", "quiz-maker"})

    def test_classmates_do_not_see_scores_or_activity(self):
        one = self.create_student_client("ST-1", "Student One")
        two = self.create_student_client("ST-2", "Student Two")
        event_id = self.create_event("Open Day", "attendance")
        one.post(f"/api/events/{event_id}/attendance", json={"student_id": "ST-1", "full_name": "Student One"})
        labels = lambda client: [s["label"] for s in client.get("/api/profiles/student/ST-1").get_json()["stats"]]
        self.assertIn("Average score", labels(one))
        self.assertIn("Average score", labels(self.client))
        self.assertNotIn("Average score", labels(two))
        seen = two.get("/api/profiles/student/ST-1").get_json()
        self.assertEqual((seen["activity"], seen["topics"], seen["is_owner"], seen["missing"]), ([], [], False, []))
        self.assertEqual(len(one.get("/api/profiles/student/ST-1").get_json()["activity"]), 1)
        self.assertEqual(two.get("/api/profiles/student/NOBODY").status_code, 404)

    def test_pages_and_lists_link_to_profiles(self):
        anonymous = service.app.test_client()
        self.assertIn("/login.html?next=%2Fprofile.html", anonymous.get("/profile.html").headers["Location"])
        student = self.create_student_client("ST-1", "Student One")
        page = student.get("/profile.html")
        self.assertEqual(page.status_code, 200)
        page.close()
        event_id = self.create_event("Open Day", "attendance")
        student.post(f"/api/events/{event_id}/attendance", json={"student_id": "ST-1", "full_name": "Student One"})
        row = self.client.get(f"/api/events/{event_id}/attendance").get_json()["attendees"][0]
        self.assertTrue(row["has_account"])
        self.assertIsNone(row["photo_url"])
        event = student.get("/api/events").get_json()[0]
        self.assertTrue(event["checked_in"])
        self.assertNotIn("created_by", event)


if __name__ == "__main__":
    unittest.main()
