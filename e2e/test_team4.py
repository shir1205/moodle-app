"""בדיקות E2E של צוות 4. הנתונים נוצרים דרך ה-API, והבדיקה עצמה רצה בדפדפן."""
import json
import os
import re
import time
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from playwright.sync_api import Browser, Page, expect

BASE = os.getenv("E2E_BASE_URL", "http://localhost:3000")
CORE = os.getenv("E2E_CORE_URL", "http://localhost:8001")
COURSES = os.getenv("E2E_COURSES_URL", "http://localhost:8002")


def env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"חסר משתנה סביבה {name}")
    return value


def creds(role: str):
    return env(f"E2E_{role}_EMAIL"), env(f"E2E_{role}_PASSWORD")


def call(method: str, url: str, token: str = "", data: bytes | None = None, content_type="application/json"):
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=60) as res:
        body = res.read()
    return json.loads(body) if body else None


def token_for(role: str) -> str:
    email, password = creds(role)
    body = json.dumps({"email": email, "password": password}).encode()
    return call("POST", f"{CORE}/login", data=body)["access_token"]


def publish_assignment(token: str, due_in: timedelta = timedelta(days=2)) -> dict:
    course_id = env("E2E_COURSE_ID")
    unit_id = os.getenv("E2E_UNIT_ID")
    if not unit_id:
        units = call("GET", f"{COURSES}/api/courses/{course_id}/units", token)
        unit_id = units[0]["id"]
    payload = {
        "course_id": course_id,
        "unit_id": unit_id,
        "title": f"E2E-{uuid.uuid4().hex[:6]}",
        "instructions": "E2E",
        "due_date": (datetime.now(timezone.utc) + due_in).isoformat(),
        "max_grade": 100,
        "status": "published",
        "allowed_formats": [".pdf", ".txt"],
    }
    return call("POST", f"{COURSES}/api/assignments", token, json.dumps(payload).encode())

def delete_assignment(token: str, assignment_id: str) -> None:
    call("DELETE", f"{COURSES}/api/assignments/{assignment_id}", token)


def submit_file(token: str, assignment_id: str) -> None:
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="E2E-answer.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "E2E answer\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    call("POST", f"{COURSES}/api/assignments/{assignment_id}/submit", token, body,
         f"multipart/form-data; boundary={boundary}")


def ui_login(page: Page, role: str) -> None:
    email, password = creds(role)
    page.goto(BASE)
    page.locator("#login-email-input").fill(email)
    page.locator('input[type="password"]').first.fill(password)
    page.locator('form button[type="submit"]').first.click()
    expect(page).not_to_have_url(f"{BASE}/", timeout=60_000)


# בדיקה 1: פרסום מטלה יוצר התראה שמובילה אליה
def test_assignment_notification(page: Page):
    lecturer = token_for("LECTURER")
    assignment = publish_assignment(lecturer)
    try:
        ui_login(page, "STUDENT")
        page.goto(f"{BASE}/notifications")
        page.get_by_role("heading", name=re.compile(assignment["title"])).first.click(timeout=30_000)
        expect(page).to_have_url(re.compile(f"/assignments/{assignment['id']}$"))
    finally:
        delete_assignment(lecturer, assignment["id"])


# בדיקה 2: ציון חדש מתעדכן בלוח הביצועים
def test_grade_in_dashboard(page: Page):
    lecturer = token_for("LECTURER")
    # אפשר לתת ציון רק אחרי מועד ההגשה (ליקוי 6)
    assignment = publish_assignment(lecturer, timedelta(seconds=25))
    try:
        submit_file(token_for("STUDENT"), assignment["id"])
        time.sleep(28)
        data = call("GET", f"{COURSES}/api/assignments/{assignment['id']}/grading-submissions", lecturer)
        rows = data if isinstance(data, list) else data["submissions"]
        sub_id = rows[0]["id"]
        call("PUT", f"{COURSES}/api/submissions/{sub_id}/grade", lecturer,
             json.dumps({"grade": 87, "feedback": "E2E"}).encode())
        call("POST", f"{COURSES}/api/submissions/{sub_id}/grade/publish", lecturer)

        ui_login(page, "STUDENT")
        page.goto(f"{BASE}/dashboard")
        row = page.get_by_role("row").filter(has_text=assignment["title"])
        expect(row).to_contain_text("87 / 100", timeout=30_000)
    finally:
        delete_assignment(lecturer, assignment["id"])


# בדיקה 3: הודעת עידוד מנורות האזהרה מגיעה לסטודנט.
# דורש שסטודנט הבדיקה (E2E_STUDENT_NAME) יופיע כרגע בנורות האזהרה.
def test_encouragement_message(browser: Browser):
    student_name = env("E2E_STUDENT_NAME")
    subject = f"E2E-{uuid.uuid4().hex[:6]}"

    lecturer = browser.new_context().new_page()
    ui_login(lecturer, "LECTURER")
    lecturer.goto(f"{BASE}/lecturer/at-risk")
    row = lecturer.get_by_role("row").filter(has_text=student_name).first
    row.get_by_role("button", name="שלח הודעת עידוד").click(timeout=30_000)

    subject_box = lecturer.locator('input[type="text"]').last
    content_box = lecturer.locator("textarea")
    expect(content_box).to_be_visible(timeout=60_000)  # ממתינים לניסוח ה-AI
    subject_box.fill(subject)
    content_box.fill("E2E בהצלחה")
    with lecturer.expect_response(re.compile("/notifications/encouragement")) as resp:
        lecturer.get_by_role("button", name="שלח הודעת עידוד").last.click()
    assert resp.value.status == 201

    student = browser.new_context().new_page()
    ui_login(student, "STUDENT")
    student.goto(f"{BASE}/notifications")
    expect(student.get_by_role("heading", name=subject)).to_be_visible(timeout=30_000)