import json

import pytest
from fastapi.testclient import TestClient

import ai_client
import main

client = TestClient(main.app)

GOOD = json.dumps(
    {"questions": [{
        "question": "מה סיבוכיות החיפוש הממוצעת ב-BST מאוזן?",
        "options": ["O(1)", "O(log n)", "O(n)", "O(n^2)"],
        "correct_answer": "O(log n)",
        "explanation": "בכל צעד מחצים את מרחב החיפוש.",
    }]},
    ensure_ascii=False,
)
BODY = {"topic": "עצי חיפוש בינאריים", "difficulty": "בינוני", "count": 1}
CHECK = {
    "question": "מה סיבוכיות החיפוש?",
    "options": ["O(1)", "O(log n)", "O(n)"],
    "correct_answer": "O(log n)",
    "student_answer": "O(n)",
    "explanation": "הסבר שמור",
}


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeClient:
    def __init__(self, behaviour, calls):
        self.models = self
        self._b, self._calls = behaviour, calls

    def generate_content(self, model, contents, config):
        self._calls.append((model, contents))
        return FakeResponse(self._b(model))


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GOOGLE_AI_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_AI_MODEL", "model-a")
    monkeypatch.setenv("GOOGLE_AI_FALLBACK_MODELS", "")


def use_gemini(monkeypatch, behaviour):
    calls = []
    monkeypatch.setattr(ai_client, "_client", lambda: FakeClient(behaviour, calls))
    return calls


def test_generates_questions(monkeypatch):
    use_gemini(monkeypatch, lambda m: GOOD)
    r = client.post("/api/ai/generate-questions", json=BODY)
    assert r.status_code == 200
    q = r.json()["questions"][0]
    assert q["id"] == "q1" and q["topic"] == BODY["topic"]
    assert q["correct_answer"] in q["options"] and q["explanation"]


def test_studied_up_to_is_sent_to_ai(monkeypatch):
    calls = use_gemini(monkeypatch, lambda m: GOOD)
    client.post("/api/ai/generate-questions", json={**BODY, "studied_up_to": "שבוע 3 - עצי AVL"})
    assert "שבוע 3 - עצי AVL" in calls[0][1]
    assert "למדה עד" in calls[0][1]


def test_without_studied_up_to_prompt_has_no_scope_line(monkeypatch):
    calls = use_gemini(monkeypatch, lambda m: GOOD)
    client.post("/api/ai/generate-questions", json=BODY)
    assert "למדה עד" not in calls[0][1]


def test_blank_topic_returns_400_without_ai(monkeypatch):
    calls = use_gemini(monkeypatch, lambda m: GOOD)
    assert client.post("/api/ai/generate-questions", json={**BODY, "topic": "   "}).status_code == 400
    assert calls == []


def test_count_out_of_range_returns_422():
    assert client.post("/api/ai/generate-questions", json={**BODY, "count": 0}).status_code == 422
    assert client.post("/api/ai/generate-questions", json={**BODY, "count": 11}).status_code == 422


def test_requires_authentication():
    main.app.dependency_overrides.clear()
    assert client.post("/api/ai/generate-questions", json=BODY).status_code == 401
    assert client.post("/api/ai/check-answer", json=CHECK).status_code == 401


def test_ai_down_returns_friendly_hebrew_503(monkeypatch):
    def boom(model):
        raise RuntimeError("503 UNAVAILABLE")

    use_gemini(monkeypatch, boom)
    r = client.post("/api/ai/generate-questions", json=BODY)
    assert r.status_code == 503
    assert "AI" in r.json()["detail"] and r.headers["retry-after"] == "10"


def test_quota_gives_rate_limit_message(monkeypatch):
    def boom(model):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    use_gemini(monkeypatch, boom)
    r = client.post("/api/ai/generate-questions", json=BODY)
    assert r.status_code == 503 and "יותר מדי בקשות" in r.json()["detail"]


def test_invalid_output_returns_502(monkeypatch):
    use_gemini(monkeypatch, lambda m: "not json")
    assert client.post("/api/ai/generate-questions", json=BODY).status_code == 502


def test_correct_answer_not_in_options_returns_502(monkeypatch):
    bad = json.dumps({"questions": [{
        "question": "?", "options": ["א", "ב"], "correct_answer": "ג", "explanation": "",
    }]}, ensure_ascii=False)
    use_gemini(monkeypatch, lambda m: bad)
    assert client.post("/api/ai/generate-questions", json=BODY).status_code == 502


def test_check_answer_wrong_uses_ai_explanation(monkeypatch):
    use_gemini(monkeypatch, lambda m: json.dumps({"explanation": "הסבר מה-AI"}, ensure_ascii=False))
    body = client.post("/api/ai/check-answer", json=CHECK).json()
    assert body["is_correct"] is False and body["ai_generated"] is True
    assert body["explanation"] == "הסבר מה-AI" and "אינו ציון רשמי" in body["disclaimer"]


def test_check_answer_correct(monkeypatch):
    use_gemini(monkeypatch, lambda m: json.dumps({"explanation": "מחזק"}, ensure_ascii=False))
    body = client.post("/api/ai/check-answer", json={**CHECK, "student_answer": "O(log n)"}).json()
    assert body["is_correct"] is True


def test_check_answer_survives_ai_outage(monkeypatch):
    def boom(model):
        raise RuntimeError("503 UNAVAILABLE")

    use_gemini(monkeypatch, boom)
    r = client.post("/api/ai/check-answer", json=CHECK)
    assert r.status_code == 200
    assert r.json()["explanation"] == "הסבר שמור" and r.json()["ai_generated"] is False


def test_check_answer_rejects_unknown_option():
    assert client.post("/api/ai/check-answer", json={**CHECK, "student_answer": "לא קיים"}).status_code == 422