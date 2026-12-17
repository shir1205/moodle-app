"""סיפור 3.2: "הדבק דוגמה מתוך הקורס" מחזיר טקסט מחומר לימוד אמיתי.

- חילוץ טקסט מקבצי PDF / DOCX / PPTX שהמרצה העלה.
- כשאי אפשר לקרוא את הקובץ – משתמשים בכותרת ובתיאור.
- כשאין חומרים לקורס – הודעה ברורה (404) ולא טקסט דמו.
"""
import io

import pytest
from fastapi.testclient import TestClient

import course_materials
import main
from auth_middleware import get_current_user
from course_sample_routes import NO_SAMPLE_DETAIL
from material_text import extract_text, limit_words

client = TestClient(main.app)


# ---------- קבצים לדוגמה שנוצרים בזיכרון ----------

def make_pdf(text: str) -> bytes:
    """PDF מינימלי ותקין עם שורת טקסט אחת (בלי ספריות חיצוניות)."""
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


def make_docx(*paragraphs: str) -> bytes:
    from docx import Document

    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def make_pptx(*lines: str) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    for line in lines:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = line
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------- חילוץ טקסט ----------

def test_extracts_text_from_pdf():
    assert "Binary search tree" in extract_text(make_pdf("Binary search tree"), "PDF")


def test_extracts_text_from_docx():
    text = extract_text(make_docx("מחסנית היא מבנה LIFO", "תור הוא מבנה FIFO"), "DOCX")
    assert "מחסנית היא מבנה LIFO" in text
    assert "תור הוא מבנה FIFO" in text


def test_extracts_text_from_pptx():
    text = extract_text(make_pptx("שקף 1: רקורסיה", "שקף 2: תנאי עצירה"), "pptx")
    assert "שקף 1: רקורסיה" in text and "שקף 2: תנאי עצירה" in text


@pytest.mark.parametrize("data,file_type", [(b"not a real pdf", "PDF"), (b"x", "DOCX"), (b"abc", "TXT"), (b"", "PDF")])
def test_broken_or_unknown_file_returns_empty(data, file_type):
    assert extract_text(data, file_type) == ""


def test_limit_words_keeps_text_under_summary_limit():
    long_text = "\n".join(["מילה " * 100] * 30)  # 3000 מילים
    assert len(limit_words(long_text, 2000).split()) == 2000
    assert limit_words("קצר מאוד", 2000) == "קצר מאוד"


def test_storage_path_from_public_url():
    url = "https://x.supabase.co/storage/v1/object/public/materials/cs101/unit-1/a.pdf"
    assert course_materials._storage_path(url) == "cs101/unit-1/a.pdf"
    assert course_materials._storage_path("") is None


# ---------- נקודת הקצה ----------

MATERIALS = [
    {"id": "mat-1", "title": "הרצאה 1 – מחסניות", "description": "LIFO", "file_type": "DOCX",
     "file_url": "https://x/storage/v1/object/public/materials/c/u/1.docx"},
    {"id": "mat-2", "title": "הרצאה 2 – תורים", "description": "FIFO ודוגמאות", "file_type": "PDF",
     "file_url": "https://x/storage/v1/object/public/materials/c/u/2.pdf"},
]


def _setup(monkeypatch, files):
    monkeypatch.setattr(course_materials, "get_course_materials", lambda cid: MATERIALS)
    monkeypatch.setattr(course_materials, "download_material", lambda m: files.get(m["id"]))


def test_sample_returns_real_file_text(monkeypatch):
    _setup(monkeypatch, {"mat-1": make_docx("מחסנית: הנכנס אחרון יוצא ראשון")})
    response = client.post("/api/ai/course-sample", json={"course_id": "CS101"})
    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "file"
    assert data["material_id"] == "mat-1"
    assert "הנכנס אחרון יוצא ראשון" in data["text"]
    assert data["materials_count"] == 2
    assert data["next_material_id"] == "mat-2"


def test_next_click_moves_to_the_next_material(monkeypatch):
    _setup(monkeypatch, {"mat-1": make_docx("א"), "mat-2": make_pdf("Queue FIFO")})
    response = client.post("/api/ai/course-sample", json={"course_id": "CS101", "material_id": "mat-2"})
    assert response.json()["material_id"] == "mat-2"
    assert "Queue FIFO" in response.json()["text"]
    assert response.json()["next_material_id"] == "mat-1"


def test_unreadable_file_falls_back_to_title_and_description(monkeypatch):
    _setup(monkeypatch, {})  # ההורדה נכשלה
    data = client.post("/api/ai/course-sample", json={"course_id": "CS101"}).json()
    assert data["source"] == "description"
    assert "הרצאה 1 – מחסניות" in data["text"] and "LIFO" in data["text"]


def test_course_without_materials_returns_clear_404(monkeypatch):
    monkeypatch.setattr(course_materials, "get_course_materials", lambda cid: [])
    response = client.post("/api/ai/course-sample", json={"course_id": "EMPTY"})
    assert response.status_code == 404
    assert response.json()["detail"] == NO_SAMPLE_DETAIL


def test_no_hardcoded_demo_text_when_no_materials(monkeypatch):
    monkeypatch.setattr(course_materials, "get_course_materials", lambda cid: [])
    body = client.post("/api/ai/course-sample", json={"course_id": "EMPTY"}).text
    assert "עץ חיפוש בינארי" not in body


def test_missing_course_returns_400():
    assert client.post("/api/ai/course-sample", json={}).status_code == 400


def test_requires_login():
    main.app.dependency_overrides.pop(get_current_user, None)
    assert client.post("/api/ai/course-sample", json={"course_id": "CS101"}).status_code == 401
