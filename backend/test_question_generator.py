import io
import json
import os
import re
import unittest
import zipfile
from unittest import mock

import app as service
import question_generator as generator
import test_app

LECTURE = """# Transport Layer
TCP is a connection-oriented protocol that guarantees ordered and reliable delivery.
UDP is a connectionless protocol that sends datagrams without checking whether they arrive.
Flow control prevents a fast sender from overwhelming a slow receiver.
Congestion control reduces the sending rate when the network is overloaded.
A port number identifies the process that should receive the data.
A socket is the combination of an IP address and a port number.
HTTPS uses port 443 by default.
# Cryptography
Encryption is the process of converting readable data into an unreadable form.
A hash function converts input of any length into a fixed-length value.
A digital signature proves who sent a message and shows that it was not changed.
AES is a symmetric cipher that works on blocks of 128 bits.
RSA is an asymmetric algorithm that relies on the difficulty of factoring large numbers.
A certificate authority is a trusted organisation that issues digital certificates.
# Attacks
Phishing is a trick that persuades people to reveal passwords or personal data.
Malware is any software that is written to damage or control a computer.
Ransomware encrypts the files of a victim and demands payment for the key.
SQL injection is an attack that inserts database commands into the input fields of a website.
Cross-site scripting runs hostile code in the browser of another visitor.
A firewall is a security system that filters traffic according to a set of rules.
"""


def lecture_topics():
    return generator.build_topics(generator.read_plain_text(LECTURE))


class MaterialTests(unittest.TestCase):
    def test_headings_become_topics_and_no_sentence_is_lost(self):
        topics = lecture_topics()
        self.assertEqual([t["title"] for t in topics], ["Transport Layer", "Cryptography", "Attacks"])
        self.assertEqual(sum(len(t["sentences"]) for t in topics), 19)

    def test_text_without_headings_is_still_split(self):
        text = "\n".join(line for line in LECTURE.splitlines() if not line.startswith("#")) * 2
        self.assertGreater(len(generator.build_topics(generator.read_plain_text(text))), 1)

    def test_broken_words_are_joined_only_when_the_word_is_known(self):
        pages = generator.read_plain_text("Network security matters.\nNet w ork security uses plan b here.")
        text = generator.repair_broken_words(pages)[0]["lines"][1]["text"]
        self.assertEqual(text, "Network security uses plan b here.")

    def test_powerpoint_titles_become_topics(self):
        def slide(title, lines):
            space = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                     'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
            body = "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in lines)
            return (f'<p:sld {space}><p:sp><p:nvPr><p:ph type="title"/></p:nvPr><a:p><a:r><a:t>{title}'
                    f"</a:t></a:r></a:p></p:sp><p:sp>{body}</p:sp></p:sld>")

        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for number, part in enumerate(LECTURE.strip("# \n").split("\n# "), 1):
                title, *lines = part.strip().splitlines()
                archive.writestr(f"ppt/slides/slide{number}.xml", slide(title, lines))
        topics = generator.build_topics(generator.read_material("lecture.pptx", data.getvalue()))
        self.assertEqual([t["title"] for t in topics], ["Transport Layer", "Cryptography", "Attacks"])

    def test_bad_files_give_a_clear_error(self):
        for name, data in (("a.pdf", b"%PDF-broken"), ("a.pptx", b"PKbroken"), ("a.exe", b"MZ"), ("a.txt", b"short")):
            with self.subTest(name), self.assertRaises(generator.MaterialError):
                generator.read_material(name, data)


class QuestionCheckTests(unittest.TestCase):
    def setUp(self):
        self.topic = lecture_topics()[1]
        self.good = {
            "question_text": "What does a hash function do?",
            "options": ["Makes a fixed-length value", "Hides a password", "Opens a port", "Sends a packet"],
            "correct": "Makes a fixed-length value",
            "source_text": "A hash function converts input of any length into a fixed-length value.",
        }

    def reason(self, earlier=(), **changes):
        return generator.check_question({**self.good, **changes}, self.topic, list(earlier))

    def test_good_question_passes(self):
        self.assertIsNone(self.reason())

    def test_each_problem_is_rejected(self):
        options = self.good["options"]
        cases = {
            "options are not different": {"options": [*options[:3], "opens a PORT"]},
            "uses all or none of the above": {"options": [*options[:3], "All of the above"]},
            "no matching sentence in the material": {"source_text": "Hash functions were invented on the Moon."},
            "answer is not supported by the material": {
                "options": ["Bakes bread quickly", *options[1:]], "correct": "Bakes bread quickly"},
            "question gives away the answer": {"question_text": "What makes a fixed-length value, and how?"},
            "another option may also be correct": {"options": [*options[:3], "Converts input"]},
        }
        for reason, changes in cases.items():
            with self.subTest(reason):
                self.assertEqual(self.reason(**changes), reason)
        self.assertEqual(self.reason(earlier=["What does the hash function do?"]), "same as another question")


class GeneratorTests(unittest.TestCase):
    def test_built_in_questions_are_correct_and_different(self):
        topics, earlier = lecture_topics(), []
        for difficulty in ("easy", "medium", "hard"):
            for topic in topics:
                questions, report = generator.generate_questions(topic, topics, 3, difficulty, earlier, seed=4)
                self.assertGreaterEqual(len(questions), 2, report)
                source = {s["text"] for s in topic["sentences"]}
                for question in questions:
                    self.assertIn(question["source_text"], source)
                    options = [question[f"option_{letter}"] for letter in "abcd"]
                    self.assertEqual(len(set(options)), 4)
                    answer = question[f"option_{question['correct_option'].lower()}"]
                    self.assertIn(generator.normal(answer), generator.normal(question["source_text"]))
                earlier += [q["question_text"] for q in questions]
        self.assertEqual(len(earlier), len(set(earlier)))

    def test_wrong_percentages_stay_possible(self):
        for seed in range(20):
            options = generator.wrong_numbers("97.8", generator.random.Random(seed), 100)
            self.assertEqual(len(options), 3)
            self.assertTrue(all(0 < float(option) <= 100 for option in options), options)

    def test_teacher_keywords_find_the_right_sentences(self):
        topic = generator.topic_from_keywords(lecture_topics(), "Signing", "signature certificate hash")
        text = " ".join(s["text"] for s in topic["sentences"])
        self.assertIn("digital signature", text)
        self.assertNotIn("Phishing", text)
        with self.assertRaises(generator.MaterialError):
            generator.topic_from_keywords(lecture_topics(), "Cooking", "rice oven")

    def gemini(self, second_check):
        evidence = "A hash function converts input of any length into a fixed-length value."
        items = [
            {"question": "What does a hash function produce?", "correct_answer": "A fixed-length value",
             "wrong_answers": ["A public key", "A user name", "A web page"], "evidence": evidence},
            {"question": "Who invented hashing?", "correct_answer": "Alice",
             "wrong_answers": ["Bob", "Carol", "Dave"], "evidence": "Alice invented hashing in 1950."},
        ]

        def reply(prompt, _key, _model, timeout=60):
            if "Return only JSON: {\"answers\"" in prompt:
                letters = re.findall(r"^([A-D])\. A fixed-length value$", prompt, re.M)
                return {"answers": letters if second_check else ["X"] * len(letters)}
            return {"questions": items}

        topics = lecture_topics()
        with mock.patch.object(generator, "call_gemini", side_effect=reply):
            return generator.generate_questions(topics[1], topics, 2, "medium", seed=1, api_key="k", model="m")

    def test_gemini_question_without_real_evidence_is_rejected(self):
        questions, report = self.gemini(second_check=True)
        self.assertEqual([q["question_text"] for q in questions], ["What does a hash function produce?"])
        self.assertEqual(report["rejected"], {"no matching sentence in the material": 1})

    def test_gemini_question_that_fails_the_second_check_is_rejected(self):
        questions, report = self.gemini(second_check=False)
        self.assertEqual(questions, [])
        self.assertEqual(report["rejected"]["second check gave a different answer"], 1)

    def test_gemini_request_format(self):
        answer = {"candidates": [{"content": {"parts": [{"text": '{"questions": []}'}]}}]}
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(answer).encode()
        with mock.patch.object(generator.urllib.request, "urlopen", return_value=response) as opened:
            self.assertEqual(generator.call_gemini("hello", "secret", "some-model"), {"questions": []})
        request = opened.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/models/some-model:generateContent"))
        self.assertNotIn("secret", request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), "secret")


class QuestionGeneratorRouteTests(unittest.TestCase):
    setUp = test_app.EventWorkflowTests.setUp
    tearDown = test_app.EventWorkflowTests.tearDown
    create_event = test_app.EventWorkflowTests.create_event
    create_student_client = test_app.EventWorkflowTests.create_student_client

    def prepare(self, title="Generated Quiz", count=2):
        event_id = self.create_event(title, "quiz")
        url = f"/api/events/{event_id}"
        material = self.client.post(f"{url}/material", data={
            "file": (io.BytesIO(LECTURE.encode()), "lecture.txt")})
        self.assertEqual(material.status_code, 201, material.get_json())
        chosen = [{"topic_id": t["topic_id"], "count": count} for t in material.get_json()["topics"][:2]]
        created = self.client.post(f"{url}/question-drafts", json={
            "subquizzes": chosen, "difficulty": "medium", "engine": "built-in"})
        self.assertEqual(created.status_code, 201, created.get_json())
        return url, chosen

    def test_draft_to_subquiz_score_and_review(self):
        url, _ = self.prepare()
        drafts = self.client.get(f"{url}/question-drafts").get_json()["drafts"]
        self.assertEqual(len(drafts), 4)
        self.assertEqual(self.client.get(f"{url}/questions").get_json(), [])

        first = drafts[0]
        edited = {key: first[key] for key in first if key.startswith("option_") or key == "correct_option"}
        self.assertEqual(self.client.put(f"{url}/question-drafts/{first['draft_id']}", json={
            **edited, "question_text": "Edited question?"}).status_code, 200)
        added = self.client.post(f"{url}/question-drafts/approve", json={
            "draft_ids": [draft["draft_id"] for draft in drafts]})
        self.assertEqual(added.get_json()["added"], 4)
        self.assertEqual(self.client.get(f"{url}/question-drafts").get_json()["drafts"], [])
        questions = self.client.get(f"{url}/questions").get_json()
        self.assertEqual({q["subquiz"] for q in questions}, {"Transport Layer", "Cryptography"})
        self.assertIn("Edited question?", [q["question_text"] for q in questions])
        self.assertEqual(self.client.post(f"{url}/questions/publish").status_code, 200)

        student = self.create_student_client("ST-GEN", "Generated Student")
        shown = student.get(f"{url}/questions").get_json()
        self.assertEqual(set(shown[0]), {"question_id", "question_text", "options", "position", "subquiz"})
        self.assertEqual(student.post(f"{url}/attendance", json={
            "student_id": "ST-GEN", "full_name": "Generated Student"}).status_code, 200)
        right = {str(q["question_id"]): q["correct_option"] for q in questions if q["subquiz"] == "Transport Layer"}
        wrong = {str(q["question_id"]): "A" if q["correct_option"] != "A" else "B"
                 for q in questions if q["subquiz"] == "Cryptography"}
        self.assertEqual(student.post(f"{url}/quiz/submit", json={
            "student_id": "ST-GEN", "answers": {**right, **wrong}}).status_code, 201)

        review = student.get(f"{url}/quiz/review").get_json()
        self.assertEqual(review["subquizzes"], [
            {"title": "Transport Layer", "correct": 2, "total": 2},
            {"title": "Cryptography", "correct": 0, "total": 2}])
        self.assertEqual(review["answers"], [], "Answers must stay hidden while the quiz is open")
        with mock.patch.object(service, "event_is_expired", return_value=True):
            answers = student.get(f"{url}/quiz/review").get_json()["answers"]
        self.assertEqual(len(answers), 4)
        self.assertTrue(answers[0]["explanation"])

        results = self.client.get(f"{url}/results").get_json()["subquiz_results"]
        self.assertEqual([(r["title"], r["questions"], r["answers"], r["correct"]) for r in results],
                         [("Transport Layer", 2, 2, 2), ("Cryptography", 2, 2, 0)])
        self.assertEqual(self.client.post(f"{url}/material", data={"text": LECTURE}).status_code, 409)

    def test_students_cannot_use_the_generator(self):
        url, chosen = self.prepare("Protected Quiz")
        student = self.create_student_client("ST-NO", "Curious Student")
        self.assertIn(student.get(f"{url}/question-drafts").status_code, (401, 403))
        self.assertIn(student.post(f"{url}/material", data={"text": LECTURE}).status_code, (401, 403))
        self.assertIn(student.post(f"{url}/question-drafts", json={}).status_code, (401, 403))
        page = student.get("/teacher-question-generator.html")
        self.assertNotIn(b"material-form", page.data)
        page.close()
        self.assertEqual(student.get(f"{url}/quiz/review").status_code, 404)
        page = self.client.get("/teacher-question-generator.html")
        self.assertIn(b"material-form", page.data)
        page.close()

    def test_wrong_requests_are_refused(self):
        url, chosen = self.prepare("Checked Quiz")
        bad = [
            [], {}, {"difficulty": "medium", "subquizzes": []},
            {"difficulty": "extreme", "subquizzes": chosen},
            {"difficulty": "easy", "subquizzes": [{"topic_id": 99999, "count": 2}]},
            {"difficulty": "easy", "subquizzes": [{**chosen[0], "count": 0}]},
            {"difficulty": "easy", "subquizzes": [{**chosen[0], "count": True}]},
            {"difficulty": "easy", "subquizzes": [{"title": "Cooking", "keywords": "oven", "count": 2}]},
        ]
        for body in bad:
            with self.subTest(body):
                self.assertEqual(self.client.post(f"{url}/question-drafts", json=body).status_code, 400)
        other = f"/api/events/{self.create_event('Plain Event', 'attendance')}"
        self.assertEqual(self.client.post(f"{other}/material", data={"text": LECTURE}).status_code, 400)

    def test_generator_continues_when_gemini_fails(self):
        url, chosen = self.prepare("Fallback Quiz", count=1)
        body = {"subquizzes": chosen, "difficulty": "easy", "engine": "gemini"}
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            self.assertEqual(self.client.post(f"{url}/question-drafts", json=body).status_code, 400)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test"}), mock.patch.object(
                generator, "call_gemini", side_effect=generator.GeminiError("The free Gemini limit is used up for now.")):
            result = self.client.post(f"{url}/question-drafts", json=body).get_json()
        self.assertIn("built-in generator was used", result["warning"])
        self.assertEqual(result["created"], 2)


if __name__ == "__main__":
    unittest.main()
