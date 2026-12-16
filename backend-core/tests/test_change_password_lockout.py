"""ספרינט 3, צוות 1: ניסיונות שגויים ב-/change-password נספרים לנעילה.

אותו מונה של ההתחברות (failed_login_attempts), כך שאי אפשר לנחש סיסמה
דרך שינוי סיסמה ולעקוף את הנעילה אחרי 5 ניסיונות.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app, create_access_token, MAX_LOGIN_ATTEMPTS

client = TestClient(app)
BODY = {"current_password": "Wrong123", "new_password": "NewPass456"}


def auth_header():
    token = create_access_token(user_id="user-1", email="dana@demo.ac.il", role="student")
    return {"Authorization": f"Bearer {token}"}


def mock_supabase(record, password_ok=False):
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [record]
    if password_ok:
        sb.auth.sign_in_with_password.return_value = SimpleNamespace(user=SimpleNamespace(id="user-1"))
    else:
        sb.auth.sign_in_with_password.side_effect = Exception("Invalid login credentials")
    return sb


def record(attempts=0, locked_until=None):
    return {"id": "user-1", "email": "dana@demo.ac.il", "failed_login_attempts": attempts, "locked_until": locked_until}


def post(sb, body=BODY):
    with patch("main.get_supabase", return_value=sb):
        return client.post("/change-password", json=body, headers=auth_header())


def last_update(sb):
    return sb.table.return_value.update.call_args.args[0]


def test_wrong_current_password_increments_counter():
    sb = mock_supabase(record(attempts=1))
    res = post(sb)
    assert res.status_code == 400
    assert last_update(sb) == {"failed_login_attempts": 2}
    sb.auth.update_user.assert_not_called()


def test_fifth_wrong_attempt_locks_account():
    sb = mock_supabase(record(attempts=MAX_LOGIN_ATTEMPTS - 1))
    res = post(sb)
    assert res.status_code == 423
    update = last_update(sb)
    assert update["failed_login_attempts"] == MAX_LOGIN_ATTEMPTS
    assert "locked_until" in update


def test_locked_account_cannot_try_even_with_correct_password():
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    sb = mock_supabase(record(attempts=5, locked_until=future), password_ok=True)
    res = post(sb, {"current_password": "OldPass123", "new_password": "NewPass456"})
    assert res.status_code == 423
    sb.auth.sign_in_with_password.assert_not_called()
    sb.auth.update_user.assert_not_called()


def test_correct_password_resets_counter_and_changes():
    sb = mock_supabase(record(attempts=3), password_ok=True)
    res = post(sb, {"current_password": "OldPass123", "new_password": "NewPass456"})
    assert res.status_code == 200
    assert last_update(sb) == {"failed_login_attempts": 0, "locked_until": None}
    sb.auth.update_user.assert_called_once_with({"password": "NewPass456"})


def test_expired_lock_allows_change():
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    sb = mock_supabase(record(attempts=5, locked_until=past), password_ok=True)
    res = post(sb, {"current_password": "OldPass123", "new_password": "NewPass456"})
    assert res.status_code == 200
