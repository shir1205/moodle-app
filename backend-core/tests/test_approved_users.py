"""דרישת לקוח: רשימת משתמשים מאושרת. Supabase מוחלף ב-Mock, אין צורך בחיבור אמיתי."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app
from approved_users import parse_approved_csv, NOT_APPROVED_MESSAGE
from auth_middleware import get_current_user

client = TestClient(app)

GOOD_CSV = "email,full_name,role,course_codes\nDana@Demo.ac.il,דנה כהן,student,CS101;cs202\nmichal@demo.ac.il,מיכל לוי,lecturer,CS101\n"


# ---------- קריאת קובץ ה-CSV ----------

def test_parse_valid_csv_normalizes_values():
    rows, errors = parse_approved_csv(GOOD_CSV)
    assert errors == []
    assert rows[0] == {"email": "dana@demo.ac.il", "full_name": "דנה כהן", "role": "student", "course_codes": ["CS101", "CS202"]}
    assert rows[1]["role"] == "lecturer"


def test_parse_reports_line_numbers_for_bad_rows():
    text = "email,full_name,role\nbad-email,דנה,student\nx@demo.ac.il,,student\ny@demo.ac.il,יוסי,ta\n"
    rows, errors = parse_approved_csv(text)
    assert rows == []
    assert errors[0].startswith("שורה 2")
    assert errors[1].startswith("שורה 3")
    assert errors[2].startswith("שורה 4") and "ta" in errors[2]


def test_parse_missing_columns_and_duplicates():
    _, errors = parse_approved_csv("email,role\na@b.co,student\n")
    assert "full_name" in errors[0]
    _, errors = parse_approved_csv("email,full_name,role\na@b.co,A,student\nA@B.co,A,student\n")
    assert "יותר מפעם אחת" in errors[0]


def test_parse_empty_file():
    _, errors = parse_approved_csv("email,full_name,role\n")
    assert errors == ["הקובץ ריק"]


# ---------- הרשמה ----------

def _register_supabase(approved_row):
    mock = MagicMock()
    mock.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = (
        [approved_row] if approved_row else []
    )
    mock.auth.sign_up.return_value = SimpleNamespace(user=SimpleNamespace(id="user-1", identities=[{"id": "x"}]))
    return mock


def test_register_blocked_when_email_not_approved():
    mock = _register_supabase(None)
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/register", json={"full_name": "דנה", "email": "dana@demo.ac.il", "password": "Secret123"})
    assert response.status_code == 403
    assert response.json()["detail"] == NOT_APPROVED_MESSAGE
    mock.auth.sign_up.assert_not_called()


def test_register_uses_role_from_approved_list():
    mock = _register_supabase({"email": "michal@demo.ac.il", "role": "lecturer"})
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/register", json={"full_name": "מיכל", "email": "Michal@demo.ac.il", "password": "Secret123"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "lecturer"
    inserted = mock.table.return_value.insert.call_args[0][0]
    assert inserted["role"] == "lecturer"


def test_register_returns_503_when_list_unavailable():
    mock = MagicMock()
    mock.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.side_effect = Exception("db down")
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/register", json={"full_name": "דנה", "email": "dana@demo.ac.il", "password": "Secret123"})
    assert response.status_code == 503
    mock.auth.sign_up.assert_not_called()


def test_register_without_approval_when_flag_disabled(monkeypatch):
    monkeypatch.setenv("REGISTRATION_REQUIRES_APPROVAL", "false")
    mock = _register_supabase(None)
    with patch("main.get_supabase", return_value=mock):
        response = client.post("/register", json={"full_name": "דנה", "email": "dana@demo.ac.il", "password": "Secret123"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "student"


# ---------- נתיבי אדמין ----------

def _as(role):
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u1", "email": f"{role}@demo.ac.il", "role": role}


def teardown_function():
    app.dependency_overrides.clear()


def test_import_requires_admin():
    _as("student")
    with patch("admin_router._get_supabase", return_value=None):
        response = client.post("/admin/approved-users/import", json={"csv": GOOD_CSV})
    assert response.status_code == 403


def test_import_saves_rows_for_admin():
    _as("admin")
    mock = MagicMock()
    with patch("admin_router._get_supabase", return_value=None), patch("approved_users._get_supabase", return_value=mock):
        response = client.post("/admin/approved-users/import", json={"csv": GOOD_CSV})
    assert response.status_code == 200
    assert response.json() == {"success": True, "imported": 2}
    saved = mock.table.return_value.upsert.call_args[0][0]
    assert [r["email"] for r in saved] == ["dana@demo.ac.il", "michal@demo.ac.il"]


def test_import_rejects_bad_file_without_saving():
    _as("admin")
    mock = MagicMock()
    with patch("admin_router._get_supabase", return_value=None), patch("approved_users._get_supabase", return_value=mock):
        response = client.post("/admin/approved-users/import", json={"csv": "email,full_name,role\nbad,דנה,student\n"})
    assert response.status_code == 400
    assert response.json()["detail"]["errors"][0].startswith("שורה 2")
    mock.table.return_value.upsert.assert_not_called()


def test_list_and_delete_for_admin():
    _as("admin")
    mock = MagicMock()
    mock.table.return_value.select.return_value.order.return_value.execute.return_value.data = [{"email": "dana@demo.ac.il"}]
    mock.table.return_value.delete.return_value.eq.return_value.execute.return_value.data = [{"email": "dana@demo.ac.il"}]
    with patch("admin_router._get_supabase", return_value=None), patch("approved_users._get_supabase", return_value=mock):
        assert client.get("/admin/approved-users").json() == {"approved_users": [{"email": "dana@demo.ac.il"}]}
        assert client.delete("/admin/approved-users/Dana@demo.ac.il").status_code == 200
    mock.table.return_value.delete.return_value.eq.assert_called_with("email", "dana@demo.ac.il")
