"""בדיקות לסיפור 79 (מענה מהיר תחת עומס) ולסיפור 71 (המלצות לשיפור והבהרת מגבלות המשוב).
ה-AI מוחלף ב-Mock, אין צורך במפתח או בחיבור לאינטרנט.

הרצה מתוך התיקייה backend-ai:
    pip install pytest httpx
    python -m pytest tests -v
"""
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import main as ai_main
from ai_limits import (
    FALLBACK_NOTICES,
    REASON_RATE_LIMIT,
    REASON_TIMEOUT,
    REASON_UNAVAILABLE,
    AITimeoutError,
    call_with_timeout,
    classify_error,
    is_rate_limit_error,
)
from auth_middleware import get_current_user
from fallback import safe_generate

client = TestClient(ai_main.app)


def _override_user():
    return {"user_id": "test-user-123", "id": "test-user-123", "role": "student"}


class FakeRateLimitError(Exception):
    """מדמה את השגיאה ש-Gemini מחזיר כשיש יותר מדי בקשות."""

    def __init__(self):
        super().__init__("429 RESOURCE_EXHAUSTED. Quota exceeded")
        self.code = 429


# ---------- סיפור 79, משימה 193: הגבלת זמן של 5 שניות ----------

def test_default_timeout_is_5_seconds():
    assert ai_main.AI_TIMEOUT_SECONDS == 5


def test_call_with_timeout_returns_fast_answer():
    assert call_with_timeout(lambda: "תשובה", timeout=1) == "תשובה"


def test_call_with_timeout_stops_slow_answer():
    def slow():
        time.sleep(0.5)
        return "מאוחר מדי"

    start = time.perf_counter()
    try:
        call_with_timeout(slow, timeout=0.1)
        assert False, "expected AITimeoutError"
    except AITimeoutError:
        pass
    assert time.perf_counter() - start < 0.4


def test_ask_gemini_uses_timeout():
    """קריאה איטית ל-Gemini נעצרת, ולא נשארים לחכות לה."""

    def slow_generate(**_kwargs):
        time.sleep(0.5)
        return SimpleNamespace(text="מאוחר מדי")

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=slow_generate))
    with patch.object(ai_main, "_get_gemini_client", return_value=fake_client), \
            patch("ai_limits.AI_TIMEOUT_SECONDS", 0.1):
        try:
            ai_main.ask_gemini("שאלה")
            assert False, "expected AITimeoutError"
        except AITimeoutError:
            pass


def test_ask_returns_timeout_fallback():
    with patch.object(ai_main, "ask_gemini", side_effect=AITimeoutError("slow")):
        response = client.post("/ask", json={"question": "מה זו מחסנית?"})
    assert response.status_code == 200
    body = response.json()
    assert body["fallback"] is True
    assert body["reason"] == REASON_TIMEOUT
    assert body["answer"] == FALLBACK_NOTICES[REASON_TIMEOUT]


# ---------- סיפור 79, משימה 194: זיהוי Rate Limit והודעה ברורה ----------

def test_detects_rate_limit_by_code():
    assert is_rate_limit_error(FakeRateLimitError())


def test_detects_rate_limit_by_text():
    assert is_rate_limit_error(RuntimeError("RESOURCE_EXHAUSTED"))


def test_regular_error_is_not_rate_limit():
    assert not is_rate_limit_error(RuntimeError("503 UNAVAILABLE"))


def test_classify_error():
    assert classify_error(AITimeoutError()) == REASON_TIMEOUT
    assert classify_error(FakeRateLimitError()) == REASON_RATE_LIMIT
    assert classify_error(RuntimeError("503 UNAVAILABLE")) == REASON_UNAVAILABLE


def test_safe_generate_rate_limit_message():
    def limited():
        raise FakeRateLimitError()

    result = safe_generate(limited)
    assert result["fallback"] is True
    assert result["reason"] == REASON_RATE_LIMIT
    assert "יותר מדי בקשות" in result["answer"]


def test_chat_returns_rate_limit_message():
    with patch.object(ai_main, "ask_gemini", side_effect=FakeRateLimitError()):
        response = client.post("/api/ai/chat", json={"message": "מה זו רקורסיה?"})
    assert response.status_code == 200
    body = response.json()
    assert body["fallback"] is True
    assert body["fallback_reason"] == REASON_RATE_LIMIT
    assert "יותר מדי בקשות" in body["answer"]


def test_chat_normal_answer_is_not_fallback():
    with patch.object(ai_main, "ask_gemini", return_value="רקורסיה היא...\n- דוגמה"):
        response = client.post("/api/ai/chat", json={"message": "מה זו רקורסיה?"})
    body = response.json()
    assert body["fallback"] is False
    assert body["fallback_reason"] is None


# ---------- סיפור 79, משימה 195: מדידת זמן תגובה ----------

def test_response_time_header_on_every_response():
    response = client.get("/health")
    assert "X-Response-Time-Ms" in response.headers
    assert int(response.headers["X-Response-Time-Ms"]) >= 0


def test_fallback_answer_is_fast():
    """גם כשה-AI נופל, הסטודנט מקבל תשובה תוך פחות מ-5 שניות."""
    with patch.object(ai_main, "ask_gemini", side_effect=AITimeoutError("slow")):
        response = client.post("/ask", json={"question": "מה זו מחסנית?"})
    assert int(response.headers["X-Response-Time-Ms"]) < 5000


# ---------- סיפור 71: המלצות לשיפור והבהרת מגבלות המשוב ----------

def _post_feedback(ai_answer=None, error=None):
    ai_main.app.dependency_overrides[get_current_user] = _override_user
    try:
        kwargs = {"side_effect": error} if error else {"return_value": ai_answer}
        with patch.object(ai_main, "ask_gemini", **kwargs) as mocked:
            response = client.post(
                "/api/ai/feedback",
                json={"question": "כתוב פונקציה לעצרת", "solution": "return n * fact(n-1)"},
            )
        return response, mocked
    finally:
        ai_main.app.dependency_overrides.clear()


def test_prompt_asks_for_practical_suggestions_without_grade():
    """משימה 196: הפרומפט מבקש המלצות מעשיות ואוסר לתת ציון."""
    payload = json.dumps(
        {"positive_points": ["כיוון נכון"], "logical_errors": [], "improvement_suggestions": ["הוסיפי תנאי עצירה"]}
    )
    _, mocked = _post_feedback(ai_answer=payload)
    prompt = mocked.call_args[0][0]
    assert "המלצות מעשיות" in prompt
    assert "אסור לתת ציון" in prompt


def test_feedback_returns_improvement_suggestions():
    payload = json.dumps(
        {
            "positive_points": ["כיוון נכון"],
            "logical_errors": [],
            "improvement_suggestions": ["הוסיפי תנאי עצירה עבור n == 0", "בדקי קלט שלילי"],
        }
    )
    response, _ = _post_feedback(ai_answer=payload)
    assert response.json()["improvement_suggestions"] == [
        "הוסיפי תנאי עצירה עבור n == 0",
        "בדקי קלט שלילי",
    ]


def test_feedback_always_includes_disclaimer():
    """משימה 197: ההבהרה מופיעה בכל משוב."""
    payload = json.dumps({"positive_points": ["א"], "logical_errors": [], "improvement_suggestions": ["ב"]})
    response, _ = _post_feedback(ai_answer=payload)
    assert response.json()["disclaimer"] == ai_main.FEEDBACK_DISCLAIMER
    assert "לצורכי למידה בלבד" in response.json()["disclaimer"]


def test_fallback_feedback_also_includes_disclaimer():
    response, _ = _post_feedback(error=RuntimeError("503 UNAVAILABLE"))
    body = response.json()
    assert body["is_fallback"] is True
    assert body["disclaimer"] == ai_main.FEEDBACK_DISCLAIMER


def test_feedback_removes_grades():
    """משימה 198: גם אם ה-AI נתן ציון, הוא לא מוצג לסטודנט."""
    payload = json.dumps(
        {
            "positive_points": ["הציון שלך הוא 85", "קוד קריא"],
            "logical_errors": [],
            "improvement_suggestions": ["קיבלת 8/10", "הוסיפי תנאי עצירה"],
        }
    )
    response, _ = _post_feedback(ai_answer=payload)
    body = response.json()
    assert body["positive_points"] == ["קוד קריא"]
    assert body["improvement_suggestions"] == ["הוסיפי תנאי עצירה"]
    assert "grade" not in body and "score" not in body


def test_remove_grading_keeps_normal_sentences():
    items = ["בדקי מקרה של 10 איברים", "ציון: 90", "ניקוד 7 נקודות"]
    assert ai_main.remove_grading(items) == ["בדקי מקרה של 10 איברים"]


def test_feedback_rate_limit_reason():
    response, _ = _post_feedback(error=FakeRateLimitError())
    body = response.json()
    assert body["fallback_reason"] == REASON_RATE_LIMIT
    assert "יותר מדי בקשות" in body["improvement_suggestions"][0]
