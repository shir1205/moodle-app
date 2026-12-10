"""באג: התחברות עם מייל שלא אומת נספרה כסיסמה שגויה ונעלה את החשבון. Supabase מוחלף ב-Mock."""
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app, EMAIL_NOT_CONFIRMED_MESSAGE

client = TestClient(app)


class FakeAuthError(Exception):
    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = code


def make_supabase(sign_in_error, attempts=0):
    mock = MagicMock()
    users_table = mock.table.return_value
    users_table.select.return_value.eq.return_value.execute.return_value.data = [
        {"id": "user-1", "email": "dana@demo.ac.il", "failed_login_attempts": attempts, "locked_until": None}
    ]
    mock.auth.sign_in_with_password.side_effect = sign_in_error
    return mock


def test_unconfirmed_email_returns_403_and_is_not_counted():
    mock = make_supabase(FakeAuthError("Email not confirmed", code="email_not_confirmed"))
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/login", json={"email": "dana@demo.ac.il", "password": "Secret123"})

    assert response.status_code == 403
    assert response.json()["detail"] == EMAIL_NOT_CONFIRMED_MESSAGE
    mock.table.return_value.update.assert_not_called()


def test_unconfirmed_email_never_locks_even_after_four_failures():
    mock = make_supabase(FakeAuthError("Email not confirmed", code="email_not_confirmed"), attempts=4)
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/login", json={"email": "dana@demo.ac.il", "password": "Secret123"})

    assert response.status_code == 403
    mock.table.return_value.update.assert_not_called()


def test_wrong_password_is_still_counted():
    mock = make_supabase(FakeAuthError("Invalid login credentials", code="invalid_credentials"), attempts=1)
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/login", json={"email": "dana@demo.ac.il", "password": "Wrong123"})

    assert response.status_code == 401
    mock.table.return_value.update.assert_called_once_with({"failed_login_attempts": 2})


def test_fifth_wrong_password_still_locks():
    mock = make_supabase(FakeAuthError("Invalid login credentials", code="invalid_credentials"), attempts=4)
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/login", json={"email": "dana@demo.ac.il", "password": "Wrong123"})

    assert response.status_code == 423