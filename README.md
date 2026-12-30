<a href="https://jahidulsh.github.io/#attendx"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/desk-dark.webp"><img src="docs/desk-light.webp" alt="A check-in card with a QR code, and a certificate with a gold seal" width="100%"></picture></a>

# AttendX

A web app for event attendance, quizzes and certificates. Students scan a QR code to check in, take the quiz once and download a PDF certificate. Teachers can turn a lecture file into quiz questions and approve each one before students see it.

Team university project (SDP, BUBT), 2026, team of 5.

**My part (Md. Jahidul Islam Shihab):** the database, including the rules that stop double check-ins and repeated quiz submissions.

![AttendX home page](docs/home.jpg)

## What it can do

| Teachers | Students |
| :-- | :-- |
| Create attendance and quiz events with a QR code | Check in with the QR code |
| Make quiz questions from a PDF, PPTX or TXT file | Answer each quiz once |
| Edit, approve and publish questions | See a score for each topic |
| See attendance, rankings and results | Review answers after the event ends |
| Share online meeting links | Download certificates and keep a profile |

## Question generator

![Question generator with topics and checked questions](docs/question-generator.jpg)

1. The teacher uploads a lecture. The app reads it and finds the topics.
2. Each chosen topic becomes a small quiz.
3. The app writes multiple choice questions with built-in rules. This works offline.
4. Every question must pass checks for its source sentence, answer, options and duplicates.
5. The teacher approves, edits or deletes each question.

Google Gemini can write the questions instead, if you add your own key. This part was tested only with a stand-in, not with the real service.

## Database

SQLite, 14 tables. The schema is in [`database/schema.sql`](database/schema.sql). These are the main ones:

```mermaid
erDiagram
    events ||--o{ event_attendance : has
    students ||--o{ event_attendance : "checks in"
    events ||--o{ quiz_subquizzes : "is split into"
    quiz_subquizzes ||--o{ quiz_questions : contains
    events ||--o{ quiz_submissions : receives
    students ||--o{ quiz_submissions : submits
    quiz_submissions ||--o{ quiz_answers : "is made of"
    events ||--o| quiz_materials : "uses lecture"
    quiz_materials ||--o{ material_topics : "is split into"
    events ||--o{ question_drafts : "waits for approval"
    events ||--o{ certificates : issues
    accounts ||--o| account_profiles : has
```

| Rule | How the database enforces it |
| :-- | :-- |
| A student checks in once per event | Primary key on `event_id` and `student_id` |
| A student submits each quiz once | Unique constraint on `event_id` and `student_id` |
| One certificate per student per event | Unique constraint on `event_id` and `student_id` |
| Event names cannot repeat | Unique index that ignores capital letters |

## Built with

Python, Flask, SQLite, pypdf, ReportLab, HTML, Tailwind CSS and JavaScript

## Run it on Windows

Double-click `run.bat`, or run:

```powershell
.\run.bat
```

The first start creates an empty database and installs the packages. Then open http://127.0.0.1:5000. `sample_lecture.pdf` is a small file for trying the question generator.

To use Gemini, copy `backend/.env.example` to `backend/.env` and add your key. The chosen lecture text is then sent to Google. Never upload `.env`.

## Tests

```powershell
cd backend
python -m unittest test_app test_question_generator test_profiles
```

All 40 tests pass.

## Limits

- Built-in questions test facts and definitions, in English only.
- Scanned files without selectable text do not work.
- A teacher should read every question before publishing.

## Credits

Fonts and icons: Archivo, Lucide and qrcodejs. Their licences are in `frontend/theme`.
