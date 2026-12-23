"""בדיקות E2E של צוות 2. הפעולה הנבדקת נעשית בדפדפן; נתוני ההכנה נוצרים דרך ה-API.

משתני סביבה: E2E_LECTURER_EMAIL/PASSWORD, E2E_STUDENT_EMAIL/PASSWORD, E2E_COURSE_ID
(לא חובה: E2E_BASE_URL, E2E_CORE_URL, E2E_COURSES_URL).
"""
import json
import os
import re
import time
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from playwright.sync_api import Browser, expect

BASE = os.getenv("E2E_BASE_URL", "http://localhost:3000")
CORE = os.getenv("E2E_CORE_URL", "http://localhost:8001")
COURSES = os.getenv("E2E_COURSES_URL", "http://localhost:8002")
WAIT = 60_000


def env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"חסר משתנה סביבה {name}")
    return value


def call(method, url, token="", data=None, content_type="application/json"):
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=60) as res:
        body = res.read()
    return json.loads(body) if body else None


def token_for(role: str) -> str:
    body = json.dumps({"email": env(f"E2E_{role}_EMAIL"), "password": env(f"E2E_{role}_PASSWORD")}).encode()
    return call("POST", f"{CORE}/login", data=body)["access_token"]


def unit_id(token: str) -> str:
    units = call("GET", f"{COURSES}/api/courses/{env('E2E_COURSE_ID')}/units", token)
    assert units, "צריך לפחות יחידת לימוד אחת בקורס הבדיקה"
    return units[0]["id"]


def create_assignment(token: str, seconds: int = 2 * 86400) -> dict:
    payload = {
        "course_id": env("E2E_COURSE_ID"), "unit_id": unit_id(token),
        "title": f"E2E-{uuid.uuid4().hex[:6]}", "instructions": "E2E",
        "due_date": (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(),
        "max_grade": 100, "status": "published", "allowed_formats": [".pdf", ".txt"],
    }
    return call("POST", f"{COURSES}/api/assignments", token, json.dumps(payload).encode())


def submit_file(token: str, assignment_id: str) -> None:
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="E2E-answer.txt"\r\n'
        "Content-Type: text/plain\r\n\r\nE2E answer\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    call("POST", f"{COURSES}/api/assignments/{assignment_id}/submit", token, body,
         f"multipart/form-data; boundary={boundary}")


def delete_assignment(token: str, assignment_id: str) -> None:
    call("DELETE", f"{COURSES}/api/assignments/{assignment_id}", token)


def login(browser: Browser, role: str):
    """כל משתמש בהקשר דפדפן נפרד."""
    page = browser.new_context().new_page()
    page.goto(BASE)
    page.locator("#login-email-input").fill(env(f"E2E_{role}_EMAIL"))
    page.locator('input[type="password"]').first.fill(env(f"E2E_{role}_PASSWORD"))
    page.locator('form button[type="submit"]').first.click()
    expect(page).not_to_have_url(f"{BASE}/", timeout=WAIT)
    return page


def assignment_url(assignment: dict) -> str:
    return f"{BASE}/courses/{assignment['course_id']}/assignments/{assignment['id']}"


# בדיקה 1: מרצה מפרסמת מטלה והסטודנט רואה אותה
def test_publish_assignment(browser: Browser):
    token = token_for("LECTURER")
    course_id = env("E2E_COURSE_ID")
    title = f"E2E-{uuid.uuid4().hex[:6]}"
    try:
        lecturer = login(browser, "LECTURER")
        lecturer.goto(f"{BASE}/courses/{course_id}/assignments/new")
        lecturer.locator('input[type="text"]').first.fill(title)
        lecturer.locator("textarea").first.fill("E2E")
        publish = lecturer.get_by_role("button", name="פרסם מטלה לסטודנטים")
        expect(publish).to_be_enabled(timeout=WAIT)
        publish.click()
        expect(lecturer).not_to_have_url(re.compile("/assignments/new"), timeout=WAIT)

        student = login(browser, "STUDENT")
        student.goto(f"{BASE}/courses/{course_id}")
        student.get_by_role("button", name=re.compile("מטלות והגשות")).click(timeout=WAIT)
        expect(student.get_by_text(title)).to_be_visible(timeout=WAIT)
    finally:
        for a in call("GET", f"{COURSES}/api/courses/{course_id}/assignments", token):
            if a["title"] == title:
                delete_assignment(token, a["id"])


# בדיקה 2: סטודנט מגיש והמרצה רואה את ההגשה
def test_submit_assignment(browser: Browser):
    token = token_for("LECTURER")
    assignment = create_assignment(token)
    try:
        student = login(browser, "STUDENT")
        student.goto(assignment_url(assignment))
        student.locator("#student-file-input").set_input_files(
            files=[{"name": "E2E-answer.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 E2E"}], timeout=WAIT
        )
        student.get_by_role("button", name="הגש מטלה").click()
        expect(student.get_by_text("הוגש בהצלחה", exact=True)).to_be_visible(timeout=WAIT)

        lecturer = login(browser, "LECTURER")
        lecturer.goto(assignment_url(assignment))
        expect(lecturer.get_by_role("button", name="E2E-answer.pdf")).to_be_visible(timeout=WAIT)
        # ליקוי 6: תיבת ההגשה פתוחה, ולכן אי אפשר לתת ציון
        expect(lecturer.get_by_role("button", name="הזן ציון")).to_be_disabled()
    finally:
        delete_assignment(token, assignment["id"])


# בדיקה 3: מרצה נותנת ציון והסטודנט רואה אותו
def test_grade_submission(browser: Browser):
    token = token_for("LECTURER")
    due_in = 25
    assignment = create_assignment(token, seconds=due_in)
    created = time.monotonic()
    try:
        submit_file(token_for("STUDENT"), assignment["id"])
        # מחכים שמועד ההגשה יעבור
        time.sleep(max(0, due_in + 3 - (time.monotonic() - created)))

        lecturer = login(browser, "LECTURER")
        lecturer.goto(assignment_url(assignment))
        lecturer.get_by_role("button", name="הזן ציון").click(timeout=WAIT)
        lecturer.locator('input[type="number"]').fill("87")
        lecturer.get_by_role("button", name="פרסם ציון ושלח התראה").click()
        expect(lecturer.get_by_text("87 / 100")).to_be_visible(timeout=WAIT)

        student = login(browser, "STUDENT")
        student.goto(assignment_url(assignment))
        expect(student.get_by_text("87 / 100")).to_be_visible(timeout=WAIT)
    finally:
        delete_assignment(token, assignment["id"])