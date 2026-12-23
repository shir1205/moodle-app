"""ח׳.4: ממלא את קורס הדמו ביחידה, חומר, מטלה והגשה אמיתיים (דרך ה-API). אפשר להריץ שוב.

משתני סביבה כמו בבדיקות ה-E2E: E2E_LECTURER_*, E2E_STUDENT_*, E2E_COURSE_ID, E2E_CORE_URL, E2E_COURSES_URL.
"""
import io
import json
import os
import urllib.request
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

CORE = os.getenv("E2E_CORE_URL", "http://localhost:8001")
API = os.getenv("E2E_COURSES_URL", "http://localhost:8002")
COURSE = os.getenv("E2E_COURSE_ID", "course-ds-101")

UNIT_TITLE = "מבוא למחסניות ותורים"
ASSIGNMENT_TITLE = "מימוש מחסנית"
TEXT = [
    "מחסנית (Stack) היא מבנה נתונים בשיטת LIFO: האיבר האחרון שנכנס הוא הראשון שיוצא.",
    "הפעולות במחסנית הן push להוספה, pop להוצאה ו-peek לצפייה באיבר העליון, כולן בזמן O(1).",
    "תור (Queue) פועל בשיטת FIFO: האיבר הראשון שנכנס הוא הראשון שיוצא.",
    "הפעולות בתור הן enqueue להוספה בסוף ו-dequeue להוצאה מההתחלה.",
]
SOLUTION = b"class Stack:\n    def __init__(self):\n        self.items = []\n\n    def push(self, x):\n        self.items.append(x)\n\n    def pop(self):\n        return self.items.pop()\n"


def call(method, url, token="", data=None, content_type="application/json"):
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=90) as res:
        body = res.read()
    return json.loads(body) if body else None


def post_json(url, token, payload):
    return call("POST", url, token, json.dumps(payload).encode())


def post_file(url, token, filename, content, fields=None):
    boundary = uuid.uuid4().hex
    parts = b""
    for name, value in (fields or {}).items():
        parts += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    parts += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return call("POST", url, token, parts, f"multipart/form-data; boundary={boundary}")


def docx(paragraphs) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in paragraphs)
    main_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{main_type}"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body>{body}</w:body></w:document>")
    return out.getvalue()


def login(role):
    creds = {"email": os.environ[f"E2E_{role}_EMAIL"], "password": os.environ[f"E2E_{role}_PASSWORD"]}
    return post_json(f"{CORE}/login", "", creds)["access_token"]


def main():
    lecturer, student = login("LECTURER"), login("STUDENT")

    units = call("GET", f"{API}/api/courses/{COURSE}/units", lecturer)
    unit = next((u for u in units if u["title"] == UNIT_TITLE), None) or post_json(
        f"{API}/api/units", lecturer,
        {"course_id": COURSE, "title": UNIT_TITLE, "description": "", "order_index": len(units) + 1},
    )

    materials = call("GET", f"{API}/api/courses/{COURSE}/materials", lecturer)
    if not any(m["unit_id"] == unit["id"] for m in materials):
        post_file(f"{API}/api/courses/{COURSE}/materials", lecturer, "stacks_and_queues.docx", docx(TEXT),
                  {"unit_id": unit["id"], "title": "מחסניות ותורים", "description": "חומר דמו"})

    assignments = call("GET", f"{API}/api/courses/{COURSE}/assignments", lecturer)
    assignment = next((a for a in assignments if a["title"] == ASSIGNMENT_TITLE), None) or post_json(
        f"{API}/api/assignments", lecturer,
        {"course_id": COURSE, "unit_id": unit["id"], "title": ASSIGNMENT_TITLE,
         "instructions": "ממשו מחסנית עם push ו-pop.", "max_grade": 100, "status": "published",
         "allowed_formats": [".py"],
         "due_date": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()},
    )
    call("PATCH", f"{API}/api/assignments/{assignment['id']}", lecturer,
         json.dumps({"allowed_formats": [".py"]}).encode())
    post_file(f"{API}/api/assignments/{assignment['id']}/submit", student, "stack.py", SOLUTION)
    print("קורס הדמו מוכן:", COURSE)


if __name__ == "__main__":
    main()