from fastapi.testclient import TestClient

import main as ai_main
from auth_middleware import get_current_user

client = TestClient(ai_main.app)


def _override_user():
    return {
        "user_id": "test-user-123",
        "id": "test-user-123",
        "email": "student@example.com",
        "role": "student",
    }


def _stub_storage(monkeypatch):
    """לא ניגשים למסד הנתונים האמיתי בבדיקות."""
    monkeypatch.setattr(ai_main, "get_mock_conversation", lambda _cid: None)
    monkeypatch.setattr(ai_main, "save_mock_turn", lambda **_kw: None)


def test_chat_success_returns_real_answer(monkeypatch):
    ai_main.app.dependency_overrides[get_current_user] = _override_user
    _stub_storage(monkeypatch)
    monkeypatch.setattr(
        ai_main, "ask_gemini", lambda _prompt: "רקורסיה היא קריאה עצמית.\n- דוגמה: עצרת"
    )

    resp = client.post("/api/ai/chat", json={"message": "מהי רקורסיה?"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is False
    assert "רקורסיה היא קריאה עצמית" in data["answer"]
    ai_main.app.dependency_overrides.clear()


def test_chat_failure_returns_clean_503_without_demo_text(monkeypatch):
    ai_main.app.dependency_overrides[get_current_user] = _override_user
    _stub_storage(monkeypatch)

    def _failing_ask(_prompt: str) -> str:
        raise RuntimeError("503 UNAVAILABLE")

    monkeypatch.setattr(ai_main, "ask_gemini", _failing_ask)

    resp = client.post("/api/ai/chat", json={"message": "מהי רקורסיה?"})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail.strip() != ""
    assert "דוגמה 1" not in detail
    assert "התקבלה שאלתך" not in detail
    ai_main.app.dependency_overrides.clear()