"""Unit tests for Bug #253: role & ownership restrictions on POST /notifications/."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app, create_access_token

client = TestClient(app)

STUDENT_UUID = "11111111-2222-4333-8444-555555555501"
OTHER_STUDENT_UUID = "11111111-2222-4333-8444-555555555502"
LECTURER_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def auth_header(user_id: str, email: str, role: str) -> dict:
    token = create_access_token(user_id=user_id, email=email, role=role)
    return {"Authorization": f"Bearer {token}"}


def mock_supabase_insert(returned_row=None):
    mock_supabase = MagicMock()
    mock_supabase.table.return_value.insert.return_value.execute.return_value = (
        SimpleNamespace(data=[returned_row] if returned_row is not None else [])
    )
    return mock_supabase


def test_create_notification_unauthenticated_returns_401():
    response = client.post(
        "/notifications/",
        json={"user_id": OTHER_STUDENT_UUID, "title": "בדיקה", "message": "תוכן"},
    )
    assert response.status_code == 401


def test_create_notification_student_for_other_user_forbidden_403():
    mock_supabase = mock_supabase_insert()

    for role in ("student", "STUDENT", "ta"):
        with patch("notifications_router.get_supabase", return_value=mock_supabase):
            response = client.post(
                "/notifications/",
                json={
                    "user_id": OTHER_STUDENT_UUID,
                    "title": "התראה לא מורשית",
                    "message": "ניסיון שליחה למשתמש אחר",
                },
                headers=auth_header(STUDENT_UUID, "student@demo.ac.il", role),
            )

        assert response.status_code == 403
        assert "אין לך הרשאה" in response.json()["detail"]

    mock_supabase.table.assert_not_called()


def test_create_notification_student_for_self_allowed_201():
    for target_id in (None, "", STUDENT_UUID):
        expected_row = {
            "id": 1,
            "user_id": STUDENT_UUID,
            "title": "תזכורת אישית",
            "message": "להגיש את מטלה 2",
            "is_read": False,
            "link": None,
        }
        mock_supabase = mock_supabase_insert(returned_row=expected_row)

        payload = {"title": "תזכורת אישית", "message": "להגיש את מטלה 2"}
        if target_id is not None:
            payload["user_id"] = target_id

        with patch("notifications_router.get_supabase", return_value=mock_supabase):
            response = client.post(
                "/notifications/",
                json=payload,
                headers=auth_header(STUDENT_UUID, "student@demo.ac.il", "student"),
            )

        assert response.status_code == 201
        inserted = mock_supabase.table.return_value.insert.call_args[0][0]
        assert inserted["user_id"] == STUDENT_UUID


def test_create_notification_lecturer_and_admin_for_other_user_allowed_201():
    for role in ("lecturer", "LECTURER", "admin", "ADMIN"):
        expected_row = {
            "id": 2,
            "user_id": OTHER_STUDENT_UUID,
            "title": "עדכון קורס",
            "message": "פורסם ציון חדש",
            "is_read": False,
            "link": "/courses/cs101",
        }
        mock_supabase = mock_supabase_insert(returned_row=expected_row)

        with patch("notifications_router.get_supabase", return_value=mock_supabase):
            response = client.post(
                "/notifications/",
                json={
                    "user_id": OTHER_STUDENT_UUID,
                    "title": "עדכון קורס",
                    "message": "פורסם ציון חדש",
                    "link": "/courses/cs101",
                },
                headers=auth_header(LECTURER_UUID, "michal@demo.ac.il", role),
            )

        assert response.status_code == 201
        inserted = mock_supabase.table.return_value.insert.call_args[0][0]
        assert inserted["user_id"] == OTHER_STUDENT_UUID