"""אכיפת הרשימה המאושרת גם בהתחברות (ספרינט 3, צוות 1).

מי שנמחק מהרשימה המאושרת לא יכול להמשיך להתחבר, גם אם יש לו חשבון.
מנהלי מערכת פטורים, כדי שאדמין לא יינעל מחוץ למערכת.
"""
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main
from approved_users import LOGIN_NOT_APPROVED_MESSAGE

client = TestClient(main.app, raise_server_exceptions=False)


def _supabase(role="student", approved=True):
    sb = MagicMock()
    users_table = MagicMock()
    users_table.select.return_value.eq.return_value.execute.return_value.data = [
        {"id": "u1", "email": "user@test.com", "role": role, "full_name": "משתמשת",
         "failed_login_attempts": 0, "locked_until": None}
    ]
    approved_table = MagicMock()
    approved_table.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = (
        [{"email": "user@test.com", "role": role}] if approved else []
    )
    sb.table.side_effect = lambda name: approved_table if name == "approved_users" else users_table
    user = MagicMock()
    user.id = "u1"
    user.email = "user@test.com"
    sb.auth.sign_in_with_password.return_value = MagicMock(user=user)
    return sb


def _login(sb, approval=True):
    with patch("main.get_supabase", return_value=sb), \
         patch("main.get_service_supabase", return_value=None), \
         patch("main.approval_required", return_value=approval):
        return client.post("/login", json={"email": "user@test.com", "password": "Pass1234"})


def test_approved_student_can_login():
    res = _login(_supabase("student", approved=True))
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "student"


def test_removed_from_list_cannot_login():
    res = _login(_supabase("student", approved=False))
    assert res.status_code == 403
    assert res.json()["detail"] == LOGIN_NOT_APPROVED_MESSAGE
    assert "access_token" not in res.json()


def test_removed_lecturer_cannot_login():
    res = _login(_supabase("lecturer", approved=False))
    assert res.status_code == 403


def test_admin_not_in_list_can_still_login():
    res = _login(_supabase("admin", approved=False))
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "admin"


def test_approval_disabled_allows_login():
    res = _login(_supabase("student", approved=False), approval=False)
    assert res.status_code == 200


def test_not_approved_does_not_count_as_failed_attempt():
    sb = _supabase("student", approved=False)
    _login(sb)
    users_table = sb.table("users")
    for call in users_table.update.call_args_list:
        assert "failed_login_attempts" not in call.args[0] or call.args[0]["failed_login_attempts"] == 0
