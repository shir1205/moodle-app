"""נעילת נקודות הקצה של העוזר החכם עם JWT (הערת המרצה).

בלי טוקן מוחזר 401, ושיחה נגישה רק למשתמש שיצר אותה.
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import main
from auth_middleware import get_current_user

client = TestClient(main.app)


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("post", "/ask", {"question": "מה זו מחסנית?"}),
        ("post", "/api/ai/navigate", {"question": "איפה ההתראות?"}),
        ("post", "/api/ai/chat", {"message": "מה זו רקורסיה?"}),
        ("get", "/api/ai/conversations/conv-123", None),
    ],
)
def test_endpoint_requires_token(method, path, body):
    main.app.dependency_overrides.pop(get_current_user, None)
    response = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
    assert response.status_code == 401


def test_invalid_token_is_rejected():
    main.app.dependency_overrides.pop(get_current_user, None)
    response = client.post(
        "/api/ai/navigate",
        json={"question": "איפה ההתראות?"},
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    assert response.status_code == 401


def test_health_stays_public():
    main.app.dependency_overrides.pop(get_current_user, None)
    assert client.get("/health").status_code == 200


def _login_as(user_id, role="student"):
    main.app.dependency_overrides[get_current_user] = lambda: {
        "user_id": user_id,
        "id": user_id,
        "role": role,
    }


def test_conversation_belongs_to_its_owner():
    _login_as("dana")
    with patch.object(main, "ask_gemini", return_value="תשובה"):
        conv_id = client.post("/api/ai/chat", json={"message": "שאלה"}).json()["conversation_id"]

    assert client.get(f"/api/ai/conversations/{conv_id}").status_code == 200

    _login_as("someone-else")
    assert client.get(f"/api/ai/conversations/{conv_id}").status_code == 403
    with patch.object(main, "ask_gemini", return_value="תשובה"):
        response = client.post(
            "/api/ai/chat", json={"message": "המשך", "conversation_id": conv_id}
        )
    assert response.status_code == 403


def test_admin_can_view_any_conversation():
    _login_as("dana")
    with patch.object(main, "ask_gemini", return_value="תשובה"):
        conv_id = client.post("/api/ai/chat", json={"message": "שאלה"}).json()["conversation_id"]
    _login_as("yossi", role="admin")
    assert client.get(f"/api/ai/conversations/{conv_id}").status_code == 200


def test_chat_without_ai_key_returns_clean_503_not_500():
    """בלי מפתח של ג'מיני הצ'אט מחזיר הודעת שגיאה נקייה (503) ולא שגיאת שרת או תשובת דמו (סיפור 45, 3.1)."""
    with patch.dict("os.environ", {"GOOGLE_AI_API_KEY": ""}):
        response = client.post("/api/ai/chat", json={"message": "שאלה"})
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail.strip() != ""
    assert "דוגמה 1" not in detail
    assert "התקבלה שאלתך" not in detail
