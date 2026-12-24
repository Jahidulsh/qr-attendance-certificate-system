# Event Attendance and Quiz Portal

The application has separate teacher and student portals. Login is intentionally
not enabled yet.

## Run on Windows

From the project root, run:

```bat
run_windows.bat
```

The launcher creates the local `venv` if necessary, installs
`backend\requirements.txt`, and starts Flask. Open `http://127.0.0.1:5000`.
For students on the same Wi-Fi, open the teacher portal using the host
computer's LAN address shown by Flask (rather than `127.0.0.1`) before creating
the QR; the downloaded QR points back to the address currently being used.

## Teacher workflow

1. Open **Teacher portal**.
2. Create an online attendance, on-site attendance, or quiz event. Event names
   are unique, ignoring letter case. Set the event date and its end time; the
   event closes automatically at that time, using the server's local timezone.
3. Download the generated QR image and share it with participants.
4. For online attendance, open **Teacher tools → Online meeting links**, save a
   meeting URL for the event, and make it available to students. The link can be
   edited later without taking it offline.
5. For quiz events, open the separate **Quiz question portal**, select the
   event, and add questions, four choices, and the correct choice.
6. Review event attendance totals and the quiz leaderboard, including correct
   answer counts and ranks.

## Student workflow

1. Scan the event QR image.
2. Enter a full name and student ID to record attendance. On-site events
   require scanning the teacher's event QR code.
3. For online attendance, enter the published meeting link after checking in to
   receive a participant certificate record.
4. For quiz events, answer and submit each question once.
5. The portal displays the database-backed certificate record. Quiz submissions
   create rank certificate records. Certificate records are not image files.

The event QR opens the check-in page. On-site attendance QR codes include an
event-specific token, so they must be scanned from the teacher's QR. The
SQLite schema is in `database\schema.sql`. On first
startup after this update, the legacy demo tables are replaced with the empty
event schema. This one-time migration deletes the old demo records.
Existing events keep their previous end-of-day expiration behavior after the
end-time migration; newly created events use the end time selected by the
teacher.

## Deploy

For a Linux host such as Render, use:

- **Build command:** `pip install -r backend/requirements.txt`
- **Start command:** `gunicorn --chdir backend app:app --bind 0.0.0.0:$PORT`

Set `SDP_DB_PATH` to a persistent SQLite location if the hosting platform uses
ephemeral filesystems.
