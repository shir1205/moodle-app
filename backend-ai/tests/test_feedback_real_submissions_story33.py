"""סיפור 3.3: משוב ה-AI וטיוטת המשוב למרצה על מטלות והגשות אמיתיות.

1. המשוב שולף את פרטי המטלה וההגשה האמיתיים ממסד הנתונים.
2. בכל תגובה יש הבהרה על מגבלות המשוב והמלצות לשיפור.
3. הגשה ריקה או שגויה מקבלת הודעה ברורה.
"""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

import assignment_data
import feedback_drafts_routes
import main
from auth_middleware import get_current_user
from material_text import extract_text

client = TestClient(main.app)

STUDENT = {"user_id": "stu-1", "id": "stu-1", "role": "student"}
LECTURER = {"user_id": "lec-1", "id": "lec-1", "role": "lecturer"}

ASSIGNMENT = {
    "id": "asg-1",
    "course_id": "CS201",
    "title": "מטלה 2 – מחסנית",
    "instructions": "ממשי מחסנית עם push ו-pop וטפלי במחסנית ריקה",
}
MY_SUBMISSION = {"id": "sub-1", "assignment_id": "asg-1", "student_id": "stu-1", "file_name": "stack.py"}
OTHER_SUBMISSION = {"id": "sub-2", "assignment_id": "asg-1", "student_id": "stu-9", "file_name": "s.py"}
SUBMISSIONS = {"sub-1": MY_SUBMISSION, "sub-2": OTHER_SUBMISSION}

GOOD_FEEDBACK = json.dumps(
    {
        "positive_points": ["מימוש ברור של push"],
        "logical_errors": [{"issue": "pop על מחסנית ריקה", "explanation": "אין בדיקה", "fix_hint": "הוסיפי תנאי"}],
        "improvement_suggestions": ["הוסיפי בדיקה למחסנית ריקה"],
    }
)


def as_user(user):
    main.app.dependency_overrides[get_current_user] = lambda: user


@pytest.fixture
def real_data(monkeypatch):
    """מסד נתונים מדומה: מטלה אחת והגשה של הסטודנטית."""
    calls = {"prompts": [], "materials_for": [], "read": []}
    monkeypatch.setattr(assignment_data, "get_assignment", lambda aid: ASSIGNMENT if aid == "asg-1" else None)
    monkeypatch.setattr(assignment_data, "get_submission", lambda sid: SUBMISSIONS.get(sid))
    monkeypatch.setattr(
        assignment_data,
        "find_student_submission",
        lambda aid, uid: MY_SUBMISSION if (aid, uid) == ("asg-1", "stu-1") else None,
    )

    def read(sub):
        calls["read"].append(sub["id"])
        return "class Stack:\n    def pop(self):\n        return self.items.pop()"

    monkeypatch.setattr(assignment_data, "submission_text", read)

    def fake_gemini(prompt):
        calls["prompts"].append(prompt)
        return GOOD_FEEDBACK

    monkeypatch.setattr(main, "ask_gemini", fake_gemini)

    def materials(course_id):
        calls["materials_for"].append(course_id)
        return []

    monkeypatch.setattr(main, "get_course_materials", materials)
    return calls


# ---------- משוב לסטודנטית ----------

def test_feedback_uses_real_assignment_and_my_submission(real_data):
    as_user(STUDENT)
    response = client.post("/api/ai/feedback", json={"assignment_id": "asg-1"})
    assert response.status_code == 200
    prompt = real_data["prompts"][0]
    assert "ממשי מחסנית עם push ו-pop" in prompt          # הוראות המטלה האמיתיות
    assert "return self.items.pop()" in prompt             # הקוד מקובץ ההגשה
    assert real_data["materials_for"] == ["CS201"]         # הקורס נלקח מהמטלה
    assert response.json()["course_id"] == "CS201"


def test_pasted_solution_is_used_instead_of_the_file(real_data):
    as_user(STUDENT)
    response = client.post(
        "/api/ai/feedback", json={"assignment_id": "asg-1", "solution": "def push(x): pass"}
    )
    assert response.status_code == 200
    assert real_data["read"] == []
    assert "def push(x): pass" in real_data["prompts"][0]


def test_no_submission_gives_clear_message_without_ai_call(real_data):
    as_user({"user_id": "stu-5", "role": "student"})
    response = client.post("/api/ai/feedback", json={"assignment_id": "asg-1"})
    assert response.status_code == 400
    assert response.json()["detail"] == main.NO_SUBMISSION_DETAIL
    assert real_data["prompts"] == []


def test_unreadable_submission_file_gives_clear_message(real_data, monkeypatch):
    monkeypatch.setattr(assignment_data, "submission_text", lambda sub: "")
    as_user(STUDENT)
    response = client.post("/api/ai/feedback", json={"assignment_id": "asg-1"})
    assert response.status_code == 400
    assert response.json()["detail"] == main.UNREADABLE_SUBMISSION_DETAIL
    assert real_data["prompts"] == []


def test_student_cannot_get_feedback_on_another_students_submission(real_data):
    as_user(STUDENT)
    response = client.post("/api/ai/feedback", json={"submission_id": "sub-2"})
    assert response.status_code == 403
    assert real_data["read"] == []


def test_lecturer_can_get_feedback_on_any_submission(real_data):
    as_user(LECTURER)
    response = client.post("/api/ai/feedback", json={"submission_id": "sub-2"})
    assert response.status_code == 200
    assert real_data["read"] == ["sub-2"]


@pytest.mark.parametrize("body,status", [({"assignment_id": "nope"}, 404), ({"submission_id": "nope"}, 404)])
def test_unknown_assignment_or_submission_returns_404(real_data, body, status):
    as_user(STUDENT)
    assert client.post("/api/ai/feedback", json=body).status_code == status


def test_every_answer_has_disclaimer_and_improvements(real_data, monkeypatch):
    as_user(STUDENT)
    ok = client.post("/api/ai/feedback", json={"assignment_id": "asg-1"}).json()
    assert ok["disclaimer"] == main.FEEDBACK_DISCLAIMER
    assert ok["improvement_suggestions"]

    monkeypatch.setattr(main, "ask_gemini", lambda p: (_ for _ in ()).throw(RuntimeError("503 UNAVAILABLE")))
    down = client.post("/api/ai/feedback", json={"assignment_id": "asg-1"}).json()
    assert down["is_fallback"] is True
    assert down["disclaimer"] == main.FEEDBACK_DISCLAIMER
    assert down["improvement_suggestions"]


def test_empty_pasted_fields_without_assignment_still_return_400(real_data):
    as_user(STUDENT)
    response = client.post("/api/ai/feedback", json={"question": "", "solution": ""})
    assert response.status_code == 400


# ---------- טיוטת משוב למרצה ----------

def test_lecturer_draft_reads_real_submission_and_assignment(real_data, monkeypatch):
    seen = {}

    def fake_generate(prompt, schema, **kwargs):
        seen["prompt"] = prompt
        return schema(feedback="טיוטה", improvement_points=["בדקי מחסנית ריקה"], rubric_assessment=[])

    monkeypatch.setattr(feedback_drafts_routes, "generate_json", fake_generate)
    as_user(LECTURER)
    response = client.post("/api/ai/feedback-drafts", json={"submission_id": "sub-1"})
    assert response.status_code == 201
    assert response.json()["student_id"] == "stu-1"
    assert "return self.items.pop()" in seen["prompt"]
    assert "עמידה בהוראות המטלה" in seen["prompt"]       # רובריקה מהוראות המטלה
    assert "מטלה 2 – מחסנית" in seen["prompt"]


def test_lecturer_draft_unreadable_submission(real_data, monkeypatch):
    monkeypatch.setattr(assignment_data, "submission_text", lambda sub: "")
    as_user(LECTURER)
    response = client.post("/api/ai/feedback-drafts", json={"submission_id": "sub-1"})
    assert response.status_code == 400


def test_student_cannot_create_lecturer_draft(real_data):
    as_user(STUDENT)
    assert client.post("/api/ai/feedback-drafts", json={"submission_id": "sub-1"}).status_code == 403


# ---------- קריאת קובצי הגשה ----------

def test_code_file_keeps_indentation():
    code = "def f(x):\n    if x:\n        return 1\n"
    assert extract_text(code.encode(), "py") == code.rstrip()


def test_zip_submission_reads_code_files_inside():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hw/stack.py", "class Stack:\n    pass\n")
        z.writestr("hw/README.txt", "הסבר קצר")
        z.writestr("hw/image.png", b"\x89PNG")
    text = extract_text(buf.getvalue(), "zip")
    assert "--- hw/stack.py ---" in text and "class Stack:" in text
    assert "הסבר קצר" in text
    assert "PNG" not in text


def test_can_use_submission_rules():
    assert assignment_data.can_use_submission(MY_SUBMISSION, STUDENT)
    assert not assignment_data.can_use_submission(OTHER_SUBMISSION, STUDENT)
    assert assignment_data.can_use_submission(OTHER_SUBMISSION, LECTURER)
    assert not assignment_data.can_use_submission(MY_SUBMISSION, {"role": "student"})


# ---------- זמן תגובה למשוב ----------

def test_feedback_gets_longer_timeout_only_inside_the_block():
    import time
    from unittest.mock import patch

    import ai_limits

    def slow():
        time.sleep(0.2)
        return "ok"

    with patch("ai_limits.AI_TIMEOUT_SECONDS", 0.05):
        with ai_limits.ai_timeout(1.0):
            assert ai_limits.call_with_timeout(slow) == "ok"
        with pytest.raises(ai_limits.AITimeoutError):
            ai_limits.call_with_timeout(slow)


def test_feedback_endpoint_uses_feedback_timeout(real_data, monkeypatch):
    import ai_limits

    seen = {}

    def fake_gemini(prompt):
        seen["timeout"] = ai_limits._timeout_override.get()
        return GOOD_FEEDBACK

    monkeypatch.setattr(main, "ask_gemini", fake_gemini)
    as_user(STUDENT)
    assert client.post("/api/ai/feedback", json={"assignment_id": "asg-1"}).status_code == 200
    assert seen["timeout"] == ai_limits.FEEDBACK_TIMEOUT_SECONDS
