"""בדיקות E2E של צוות 3 (עוזר AI).

משתני סביבה: E2E_STUDENT_EMAIL/PASSWORD, E2E_COURSE_ID, ולבדיקת הסיכום גם
E2E_LECTURER_EMAIL/PASSWORD (לא חובה: E2E_BASE_URL, E2E_CORE_URL, E2E_COURSES_URL).
"""
import io
import json
import os
import re
import urllib.request
import uuid

import pytest
from playwright.sync_api import Page, expect

BASE = os.getenv("E2E_BASE_URL", "http://localhost:3000")
CORE = os.getenv("E2E_CORE_URL", "http://localhost:8001")
COURSES = os.getenv("E2E_COURSES_URL", "http://localhost:8002")
AI_WAIT = 90_000  # ה-AI עשוי לקחת כמה שניות


def env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"חסר משתנה סביבה {name}")
    return value


def creds(role: str):
    return env(f"E2E_{role}_EMAIL"), env(f"E2E_{role}_PASSWORD")


def ui_login(page: Page, role: str) -> None:
    email, password = creds(role)
    page.goto(BASE)
    page.locator("#login-email-input").fill(email)
    page.locator('input[type="password"]').first.fill(password)
    page.locator('form button[type="submit"]').first.click()
    expect(page).not_to_have_url(f"{BASE}/", timeout=60_000)


# ---------- הכנת נתונים דרך ה-API (כמו בבדיקות של צוות 2) ----------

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
    email, password = creds(role)
    body = json.dumps({"email": email, "password": password}).encode()
    return call("POST", f"{CORE}/login", data=body)["access_token"]


def make_pdf(text: str) -> bytes:
    """PDF קטן ותקין עם שורת טקסט אחת באנגלית (בלי ספריות חיצוניות)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return out.getvalue()


def upload_material(token: str, course_id: str, title: str, pdf: bytes) -> dict:
    units = call("GET", f"{COURSES}/api/courses/{course_id}/units", token)
    assert units, "צריך לפחות יחידת לימוד אחת בקורס הבדיקה"
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in (("unit_id", units[0]["id"]), ("title", title), ("description", "E2E")):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"E2E-material.pdf\"\r\n"
        "Content-Type: application/pdf\r\n\r\n".encode() + pdf + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return call(
        "POST", f"{COURSES}/api/courses/{course_id}/materials", token, b"".join(parts),
        f"multipart/form-data; boundary={boundary}",
    )


def delete_material(token: str, course_id: str, material_id: str) -> None:
    call("DELETE", f"{COURSES}/api/courses/{course_id}/materials/{material_id}", token)


# בדיקה 1: מרצה מעלה חומר והסטודנט מקבל ממנו סיכום (סיפור 3.2, ‏AB#297)
def test_summary_from_material(page: Page):
    course_id = env("E2E_COURSE_ID")
    lecturer = token_for("LECTURER")
    title = f"E2E-{uuid.uuid4().hex[:6]}"
    marker = "E2E stack: last in first out. Push adds an item and pop removes the top item."

    # הכנה: המרצה מעלה קובץ PDF לקורס (דרך ה-API, כדי לא לעבור את מסך האימות הדו-שלבי)
    material = upload_material(lecturer, course_id, title, make_pdf(marker))
    try:
        ui_login(page, "STUDENT")
        page.goto(f"{BASE}/ai-assistant?courseId={course_id}&tab=summary")

        # כל לחיצה מביאה את החומר הבא בקורס, עד שמגיעים לחומר שהמרצה העלתה
        paste = page.get_by_role("button", name="הדבק דוגמה מתוך הקורס")
        notice = page.get_by_text(f"הודבק תוכן מתוך: {title}")
        for _ in range(20):
            paste.click()
            page.wait_for_timeout(500)  # נותנים לכפתור לעבור למצב טעינה
            expect(paste).to_be_enabled(timeout=AI_WAIT)  # ההורדה והחילוץ הסתיימו
            if notice.is_visible():
                break
        expect(notice).to_be_visible()

        # תיבת הטקסט מכילה את התוכן האמיתי מתוך קובץ ה-PDF
        expect(page.locator("textarea").first).to_have_value(re.compile("last in first out"))

        # הסטודנטית מקבלת סיכום אמיתי מהחומר
        page.get_by_role("button", name="צור סיכום").click()
        expect(page.get_by_text("סיכום תמציתי", exact=True)).to_be_visible(timeout=AI_WAIT)
        expect(page.get_by_text("נקודות מפתח מרכזיות", exact=True)).to_be_visible()
    finally:
        delete_material(lecturer, course_id, material["id"])


# בדיקה 2: משוב AI על פתרון. הסטודנט מדביק שאלה ופתרון (בלי מטלה, בלי הגשה אמיתית)
def test_ai_feedback(page: Page):
    course_id = env("E2E_COURSE_ID")
    ui_login(page, "STUDENT")

    page.goto(f"{BASE}/ai-assistant?courseId={course_id}&tab=feedback")

    # ההערה שהמשוב אינו ציון רשמי מוצגת עוד לפני הלחיצה
    expect(page.get_by_text("אינו מהווה ציון רשמי").first).to_be_visible(timeout=30_000)

    # בלי מטלה: הנתונים מודבקים בידיים (לא נוגעים בשום הגשה אמיתית)
    page.get_by_placeholder("הדבק כאן את שאלת המטלה...").fill(
        "E2E-כתבי פונקציה רקורסיבית שמחשבת עצרת של מספר n"
    )
    page.get_by_placeholder(re.compile("הדבק כאן את פונקציית הקוד")).fill(
        "def fact(n):\n    return n * fact(n - 1)"
    )
    page.get_by_role("button", name="קבל משוב פדגוגי").click()

    # ה-AI עשוי לקחת כמה שניות
    expect(page.get_by_text("חוזקות בפתרון")).to_be_visible(timeout=90_000)
    expect(page.get_by_text("טעויות ומקרי קצה")).to_be_visible()
    expect(page.get_by_text("הצעות לשיפור וייעול")).to_be_visible()
    # הערת הסיכום מהשרת: "סיכום הערכה: ... אינו מהווה ציון רשמי"
    expect(page.get_by_text("סיכום הערכה")).to_be_visible()


# בדיקה 3: יצירת שאלות תרגול מיחידה (סיפורים 3.5 ו-7.9, סעיף 18)
def test_practice_questions(page: Page):
    course_id = env("E2E_COURSE_ID")
    lecturer = token_for("LECTURER")
    title = f"E2E-{uuid.uuid4().hex[:6]}"
    marker = "E2E queue: first in first out. Enqueue adds an item and dequeue removes the first item."

    # הכנה: המרצה מעלה חומר ליחידה בקורס, כדי שתהיה יחידה עם חומר לבחירה
    material = upload_material(lecturer, course_id, title, make_pdf(marker))
    try:
        ui_login(page, "STUDENT")
        page.goto(f"{BASE}/ai-assistant?courseId={course_id}&tab=practice")

        # הסטודנטית בוחרת יחידה (ואז חומר ספציפי) ולא מקלידה טקסט חופשי
        unit = page.locator("#practice-unit")
        expect(page.locator(f'#practice-unit option[value="{material["unit_id"]}"]')).to_have_count(
            1, timeout=60_000
        )
        unit.select_option(value=material["unit_id"])
        page.locator("#practice-material").select_option(value=material["id"])

        page.get_by_placeholder(re.compile("יסודות|נושא התרגול")).first.fill("E2E תור (Queue)")
        page.get_by_role("button", name=re.compile("חולל .* שאלות")).click()

        # ה-AI עשוי לקחת כמה שניות: מופיע שאלון עם שאלה ראשונה ואפשרויות תשובה
        expect(page.get_by_text(re.compile("שאלה 1 מתוך"))).to_be_visible(timeout=AI_WAIT)
        # יש חומר בקורס, ולכן אין הודעה שאין חומרי לימוד
        expect(page.get_by_text("עדיין לא הועלו חומרי לימוד")).to_have_count(0)
    finally:
        delete_material(lecturer, course_id, material["id"])
