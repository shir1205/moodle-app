"""בדיקות רגרסיה: התחברות מוצלחת של משתמש רגיל (לא נעול) לא קורסת.

נוספה אחרי באג שבו login_error הוגדר רק בתוך בדיקת הנעילה,
ולכן התחברות מוצלחת של משתמש ללא locked_until החזירה 500.
"""
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main

client = TestClient(main.app, raise_server_exceptions=False)


def _supabase_with_user(record):
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.execute.return_value.data = (
        [record] if record else []
    )
    user = MagicMock()
    user.id = "u1"
    user.email = "student@test.com"
    sb.auth.sign_in_with_password.return_value = MagicMock(user=user)
    return sb


def _login(sb):
    with patch("main.get_supabase", return_value=sb):
        return client.post("/login", json={"email": "student@test.com", "password": "Pass1234"})


def test_login_success_user_without_lock():
    sb = _supabase_with_user(
        {"id": "u1", "email": "student@test.com", "role": "student", "full_name": "סטודנטית",
         "failed_login_attempts": 0, "locked_until": None}
    )
    res = _login(sb)
    assert res.status_code == 200
    body = res.json()
    assert body["access_token"]
    assert body["user"]["role"] == "student"


def test_login_success_user_with_expired_lock():
    sb = _supabase_with_user(
        {"id": "u1", "email": "student@test.com", "role": "lecturer", "full_name": "מרצה",
         "failed_login_attempts": 5, "locked_until": "2020-01-01T00:00:00+00:00"}
    )
    res = _login(sb)
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "lecturer"


def test_login_success_without_users_row():
    res = _login(_supabase_with_user(None))
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "student"


def test_register_checks_approved_list_with_service_key():
    """אם הוגדר SUPABASE_SERVICE_ROLE_KEY, הבדיקה מול approved_users נעשית עם מפתח השרת."""
    regular, service = MagicMock(), MagicMock()
    service.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
    with patch("main.get_supabase", return_value=regular), \
         patch("main.get_service_supabase", return_value=service), \
         patch("main.approval_required", return_value=True):
        res = client.post("/register", json={"full_name": "א ב", "email": "x@test.com", "password": "Pass1234"})
    assert res.status_code == 403
    service.table.assert_called_with("approved_users")
    regular.auth.sign_up.assert_not_called()
