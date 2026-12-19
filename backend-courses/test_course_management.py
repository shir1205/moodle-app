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


def test_duplicate_unit_is_rejected(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE]})
    main.supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
        {"id": "unit-1", "title": "שבוע 1 - בדיקה"}
    ]
    r = client.post("/api/units", headers=headers("lecturer", "lec-1"),
                    json={"course_id": "course-1", "title": " שבוע 1 - בדיקה ", "order_index": 1})
    assert r.status_code == 409


def test_course_lecturer_can_delete_unit(client, monkeypatch):
    db = use_db(monkeypatch, {"courses": [COURSE], "learning_units": [{"id": "unit-1", "course_id": "course-1"}]})
    r = client.delete("/api/units/unit-1", headers=headers("lecturer", "lec-1"))
    assert r.status_code == 204
    assert ("course_materials", "delete", ()) in db.calls
    assert ("learning_units", "delete", ()) in db.calls


def test_student_cannot_delete_unit(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE], "learning_units": [{"id": "unit-1", "course_id": "course-1"}]})
    assert client.delete("/api/units/unit-1", headers=headers("student", "stu-1")).status_code == 403


def test_unit_delete_not_found(client, monkeypatch):
    use_db(monkeypatch, {"courses": [COURSE], "learning_units": []})
    assert client.delete("/api/units/nope", headers=headers("lecturer", "lec-1")).status_code == 404


def test_user_course_assignments_admin_only(client, monkeypatch):
    use_db(monkeypatch, {
        "enrollments": [{"course_id": "course-1", "role": "student"}],
        "courses": [{"id": "course-9"}],
        "course_lecturers": [],
    })
    ok = client.get("/api/users/stu-1/courses", headers=headers("admin", "admin-1"))
    assert ok.status_code == 200
    assert ok.json() == {"student_course_ids": ["course-1"], "lecturer_course_ids": ["course-9"]}
    assert client.get("/api/users/stu-1/courses", headers=headers("lecturer", "lec-1")).status_code == 403


def test_enrolling_twice_does_not_fail_or_duplicate(client, monkeypatch):
    db = use_db(monkeypatch, {"courses": [COURSE], "users": [{"id": "stu-1", "role": "student"}]})
    for _ in range(2):
        r = client.post("/api/courses/course-1/enrollments", headers=headers("admin", "admin-1"),
                        json={"user_id": "stu-1"})
        assert r.status_code == 201
    # רישום נעשה תמיד ב-upsert על (course_id, user_id) ולכן אין כפילות
    assert [c for c in db.calls if c[0] == "enrollments" and c[1] == "upsert"]