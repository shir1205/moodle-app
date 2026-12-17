"""סיפור 3.6: הרחבת בדיקות שירות ה-AI - הצלחה, שגיאה, מגבלת קצב וזמני תגובה.

כל הבדיקות רצות על Gemini מדומה ובלי Supabase או משתמשים אמיתיים.
"""
import json
import re
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import ai_client
import main
import practice_routes
import summary_routes
from ai_limits import FALLBACK_NOTICES

client = TestClient(main.app)

SUMMARY_OK = json.dumps(
    {
        "summary": "עץ בינארי הוא מבנה היררכי.",
        "key_points": ["לכל צומת עד שני בנים"],
        "key_terms": [{"term": "צומת", "definition": "איבר בעץ"}],
    },
    ensure_ascii=False,
)
QUESTIONS_OK = json.dumps(
    {"questions": [{
        "question": "מה סיבוכיות החיפוש ב-BST מאוזן?",
        "options": ["O(1)", "O(log n)", "O(n)", "O(n^2)"],
        "correct_answer": "O(log n)",
        "explanation": "מחצים בכל צעד.",
    }]},
    ensure_ascii=False,
)
SUMMARY_BODY = {"text": "עץ בינארי הוא מבנה נתונים היררכי."}
PRACTICE_BODY = {"topic": "עצים", "difficulty": "קל", "count": 1}
FEEDBACK_BODY = {"question": "כתבי פונקציית עצרת", "solution": "return n * fact(n-1)"}


class _Resp:
    def __init__(self, text):
        self.text = text


class _Client:
    def __init__(self, behaviour):
        self.models = self
        self._b = behaviour

    def generate_content(self, model, contents, config):
        return _Resp(self._b(model))


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GOOGLE_AI_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_AI_MODEL", "model-a")
    monkeypatch.setenv("GOOGLE_AI_FALLBACK_MODELS", "")


def use_gemini(monkeypatch, behaviour):
    monkeypatch.setattr(ai_client, "_client", lambda: _Client(behaviour))


def failing(message):
    def boom(model):
        raise RuntimeError(message)

    return boom


# ---------- מגבלת קצב / זמינות: אותה התנהגות בכל נקודות הקצה ----------
ENDPOINTS = [
    ("/api/ai/generate-summary", SUMMARY_BODY),
    ("/api/ai/generate-questions", PRACTICE_BODY),
]


@pytest.mark.parametrize("path,body", ENDPOINTS)
def test_rate_limit_gives_wait_message_and_retry_after(monkeypatch, path, body):
    use_gemini(monkeypatch, failing("429 RESOURCE_EXHAUSTED"))
    r = client.post(path, json=body)
    assert r.status_code == 503
    assert r.json() == {"detail": FALLBACK_NOTICES["rate_limit"]}
    assert r.headers["retry-after"] == "10"


@pytest.mark.parametrize("path,body", ENDPOINTS)
def test_unavailable_gives_busy_message(monkeypatch, path, body):
    use_gemini(monkeypatch, failing("503 UNAVAILABLE"))
    r = client.post(path, json=body)
    assert r.status_code == 503 and r.json() == {"detail": FALLBACK_NOTICES["unavailable"]}


@pytest.mark.parametrize("path,body", ENDPOINTS)
def test_failure_returns_only_a_clean_notice_no_demo_content(monkeypatch, path, body):
    """הודעת השגיאה היא הטקסט היחיד: בלי סיכום/שאלות דמו מתחתיה."""
    use_gemini(monkeypatch, failing("503 UNAVAILABLE"))
    r = client.post(path, json=body)
    assert set(r.json().keys()) == {"detail"}


@pytest.mark.parametrize("path,body", ENDPOINTS)
def test_garbage_output_returns_502_not_fake_content(monkeypatch, path, body):
    use_gemini(monkeypatch, lambda m: "זה לא JSON")
    r = client.post(path, json=body)
    assert r.status_code == 502 and set(r.json().keys()) == {"detail"}


def test_timeout_reason_is_reported(monkeypatch):
    monkeypatch.setattr(summary_routes, "SUMMARY_TIMEOUT", 0.2)
    monkeypatch.setattr(summary_routes, "SUMMARY_BUDGET", 1.0)

    def slow(model):
        time.sleep(1)
        return SUMMARY_OK

    use_gemini(monkeypatch, slow)
    started = time.perf_counter()
    r = client.post("/api/ai/generate-summary", json=SUMMARY_BODY)
    assert r.status_code == 503 and r.json()["detail"] == FALLBACK_NOTICES["timeout"]
    assert time.perf_counter() - started < 1.5  # לא מחכים לתשובה האיטית


# ---------- סיכומים ----------
def test_summary_success_schema_and_processing_time(monkeypatch):
    use_gemini(monkeypatch, lambda m: SUMMARY_OK)
    r = client.post("/api/ai/generate-summary", json=SUMMARY_BODY)
    body = r.json()
    assert r.status_code == 200
    assert set(body) == {"summary", "key_points", "key_terms", "processing_ms"}
    assert isinstance(body["processing_ms"], int) and body["processing_ms"] < 10_000
    assert body["key_terms"][0] == {"term": "צומת", "definition": "איבר בעץ"}


def test_summary_whitespace_only_is_400_without_ai(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_client, "_client", lambda: calls.append(1))
    assert client.post("/api/ai/generate-summary", json={"text": " \n\t "}).status_code == 400
    assert calls == []


def test_summary_missing_key_points_is_502(monkeypatch):
    bad = json.dumps({"summary": "x", "key_points": [], "key_terms": []})
    use_gemini(monkeypatch, lambda m: bad)
    assert client.post("/api/ai/generate-summary", json=SUMMARY_BODY).status_code == 502


def test_summary_budget_is_10_seconds_or_less():
    assert summary_routes.SUMMARY_BUDGET <= 10.0
    assert summary_routes.SUMMARY_TIMEOUT < summary_routes.SUMMARY_BUDGET


# ---------- משוב (סיפורים 69-71) ----------
def _feedback(ai_answer=None, error=None):
    kwargs = {"side_effect": error} if error else {"return_value": ai_answer}
    with patch.object(main, "ask_gemini", **kwargs):
        return client.post("/api/ai/feedback", json=FEEDBACK_BODY)


FEEDBACK_OK = json.dumps(
    {
        "positive_points": ["זיהית נכון את הקריאה הרקורסיבית"],
        "logical_errors": [
            {"issue": "חסר תנאי עצירה", "location": "שורה 1", "explanation": "אין base case", "fix_hint": "הוסיפי if"}
        ],
        "improvement_suggestions": ["הוסיפי תנאי עצירה"],
    },
    ensure_ascii=False,
)


def test_feedback_success_schema():
    body = _feedback(FEEDBACK_OK).json()
    for key in ("positive_points", "logical_errors", "improvement_suggestions", "is_logical_valid", "disclaimer"):
        assert key in body
    assert body["is_fallback"] is False and body["is_logical_valid"] is False
    assert body["logical_errors"][0]["issue"] == "חסר תנאי עצירה"


def test_feedback_timeout_and_rate_limit_have_different_reasons():
    from ai_limits import AITimeoutError

    assert _feedback(error=AITimeoutError("slow")).json()["fallback_reason"] == "timeout"
    assert _feedback(error=RuntimeError("429 RESOURCE_EXHAUSTED")).json()["fallback_reason"] == "rate_limit"


def test_feedback_invalid_json_falls_back_without_crashing():
    body = _feedback("לא JSON בכלל").json()
    assert body["is_fallback"] is True and body["disclaimer"]


def test_feedback_never_contains_a_grade():
    graded = json.dumps(
        {
            "positive_points": ["ציון: 95", "קוד קריא"],
            "logical_errors": [],
            "improvement_suggestions": ["קיבלת 90 נקודות", "הוסיפי הערות"],
        },
        ensure_ascii=False,
    )
    body = _feedback(graded).json()
    text = json.dumps(body, ensure_ascii=False)
    assert "95" not in text and "90 נקודות" not in text


# ---------- זמני תגובה ----------
@pytest.mark.parametrize("path,body", ENDPOINTS)
def test_response_time_header_present_on_success_and_failure(monkeypatch, path, body):
    use_gemini(monkeypatch, lambda m: SUMMARY_OK if "summary" in path else QUESTIONS_OK)
    assert int(client.post(path, json=body).headers["X-Response-Time-Ms"]) >= 0
    use_gemini(monkeypatch, failing("503"))
    assert int(client.post(path, json=body).headers["X-Response-Time-Ms"]) < 5000


def test_practice_budget_covers_one_slow_call():
    assert practice_routes.PRACTICE_BUDGET >= practice_routes.PRACTICE_TIMEOUT


# ---------- אין תשובות דמו קשיחות ובדיקות בלי תלות חיצונית ----------
SERVICE_FILES = [
    p for p in Path(main.__file__).parent.glob("*.py") if p.name not in {"mock_data.py"}
]


def test_no_hardcoded_demo_answers_in_service_code():
    """חומרי הדמו נשארים רק ב-mock_data.py (שיחות), ולא בקוד של הסיכום, התרגול והמשוב."""
    pattern = re.compile(r"דמו|הדגמה|demo|lorem", re.IGNORECASE)
    offenders = [
        p.name
        for p in SERVICE_FILES
        if p.name in {"summary_routes.py", "practice_routes.py", "feedback_drafts_routes.py"}
        and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_tests_never_reach_the_real_supabase():
    import course_materials

    assert course_materials._db() is None
    assert course_materials.get_course_materials("CS101") == []


def test_no_real_users_are_hardcoded_in_tests():
    here = Path(__file__).parent
    forbidden = ("lecturer.demo@example.com", "student.demo@example.com", "CampusLecturer2026", "CampusStudent2026")
    for path in here.glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        assert not any(item in text for item in forbidden), path.name
