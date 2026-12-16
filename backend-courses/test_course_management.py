"""בדיקות (mock בלבד, בלי Supabase אמיתי) ל-endpoints החדשים: עריכת קורס, רשימת סטודנטים, עריכת/מחיקת מטלה."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi.testclient import TestClient

import auth_middleware
import main

SECRET = "campuscope-isolated-test-secret-235"
COURSE = {"id": "course-1", "lecturer_id": "lec-1", "title": "Old", "code": "CS1"}


def headers(role, user_id):
    token = jwt.encode(
        {"sub": user_id, "email": f"{user_id}@example.test", "role": role,
         "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
        SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


class FakeDb:
    """db.table(name) -> שרשרת שמחזירה את הנתונים שהוגדרו לטבלה."""
    def __init__(self, tables):
        self.tables = tables
        self.calls = []

    def table(self, name):
        q = MagicMock()
        for m in ("select", "eq", "in_", "limit", "order", "update", "delete",
                  "insert", "upsert", "is_"):
            getattr(q, m).side_effect = lambda *a, _m=m, _n=name, **k: (self.calls.append((_n, _m, a)) or q)
        q.not_ = q
        q.execute.return_value.data = self.tables.get(name, [])
        return q


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(auth_middleware, "JWT_SECRET", SECRET)
    monkeypatch.setattr(main, "supabase", MagicMock())
    monkeypatch.setattr(main, "trigger_assignment_published_notifications", MagicMock())


@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c


def use_db(monkeypatch, tables):
    db = FakeDb(tables)
    monkeypatch.setattr(main, "submissions_db", db)
    return db


def test_only_admin_can_edit_course(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE]})
    r = client.patch("/api/courses/course-1", headers=headers("lecturer", "lec-1"), json={"title": "New"})
    assert r.status_code == 403


def test_admin_can_edit_course_and_change_lecturer(client, monkeypatch):
    db = use_db(monkeypatch, {"courses": [COURSE], "users": [{"id": "lec-2", "role": "lecturer", "full_name": "Dana", "email": "d@x"}]})
    r = client.patch("/api/courses/course-1", headers=headers("admin", "admin-1"),
                     json={"title": "New title", "lecturer_id": "lec-2"})
    assert r.status_code == 200
    assert ("courses", "update", ({"title": "New title"},)) in db.calls
    assert ("courses", "update", ({"lecturer_id": "lec-2"},)) in db.calls
    # שיוך המרצה החדש נרשם גם ב-enrollments
    assert any(c[0] == "enrollments" and c[1] == "upsert" for c in db.calls)


def test_admin_cannot_assign_non_lecturer(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE], "users": [{"id": "stu-1", "role": "student"}]})
    r = client.patch("/api/courses/course-1", headers=headers("admin", "admin-1"), json={"lecturer_id": "stu-1"})
    assert r.status_code == 400


def test_student_cannot_list_students(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE]})
    r = client.get("/api/courses/course-1/students", headers=headers("student", "stu-1"))
    assert r.status_code == 403


def test_course_lecturer_lists_students_with_names(client, monkeypatch):
    use_db(monkeypatch, {
        "courses": [COURSE],
        "enrollments": [{"user_id": "stu-1"}],
        "users": [{"id": "stu-1", "email": "s@x", "full_name": "Shira"}],
    })
    r = client.get("/api/courses/course-1/students", headers=headers("lecturer", "lec-1"))
    assert r.status_code == 200
    assert r.json() == [{"id": "stu-1", "email": "s@x", "full_name": "Shira"}]


def test_other_lecturer_cannot_list_students(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE], "course_lecturers": []})
    r = client.get("/api/courses/course-1/students", headers=headers("lecturer", "someone-else"))
    assert r.status_code == 403


def test_cannot_unpublish_assignment(client, monkeypatch):
    use_db(monkeypatch, {
        "courses": [COURSE],
        "assignments": [{"id": "a1", "course_id": "course-1", "status": "published",
                         "due_date": "2099-01-01T00:00:00+00:00", "title": "T"}],
    })
    r = client.patch("/api/assignments/a1", headers=headers("lecturer", "lec-1"), json={"status": "draft"})
    assert r.status_code == 400
