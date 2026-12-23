"""בדיקות mock לזרימות המטלות, ההגשות והציונים של צוות 2.

מחליפות את הבדיקות שרצו מול Supabase האמיתי (test_integration.py -> TestTeam2CoursesAPI) ויצרו בו
מטלות והגשות בדיקה. כאן הכל רץ על "מסד נתונים" בזיכרון, בלי רשת ובלי לגעת ב-Supabase.
"""
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi.testclient import TestClient

import auth_middleware
import main

SECRET = "campuscope-isolated-test-secret-235"
COURSE_ID = "course-ds-101"
LECTURER_ID = "lecturer-michal"
STUDENT_ID = "student-shira"
OTHER_STUDENT_ID = "student-not-enrolled"


def future(days=30):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def past(days=30):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def headers(role, user_id):
    token = jwt.encode(
        {"sub": user_id, "email": f"{user_id}@example.test", "role": role,
         "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
        SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


LECTURER = lambda: headers("lecturer", LECTURER_ID)  # noqa: E731
STUDENT = lambda: headers("student", STUDENT_ID)  # noqa: E731


# ---------------------------------------------------------------- in-memory Supabase
class _Result:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, db, name):
        self.db, self.name = db, name
        self.op, self.payload, self.cols = "select", None, "*"
        self.filters, self._neg, self._limit, self.opts = [], False, None, {}

    @property
    def not_(self):
        self._neg = True
        return self

    def select(self, cols="*", **_):
        self.op, self.cols = "select", cols
        return self

    def eq(self, col, val):
        self.filters.append(("eq", col, val, False))
        return self

    def in_(self, col, vals):
        self.filters.append(("in", col, list(vals), False))
        return self

    def is_(self, col, val):
        neg, self._neg = self._neg, False
        self.filters.append(("is", col, val, neg))
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def upsert(self, payload, on_conflict=None, ignore_duplicates=False):
        self.op, self.payload = "upsert", payload
        self.opts = {"on_conflict": on_conflict, "ignore": ignore_duplicates}
        return self

    def _match(self, row):
        for kind, col, val, neg in self.filters:
            if kind == "eq":
                ok = row.get(col) == val
            elif kind == "in":
                ok = row.get(col) in val
            else:  # is null
                ok = row.get(col) is None
            if ok == neg:
                return False
        return True

    def execute(self):
        rows = self.db.tables.setdefault(self.name, [])
        matched = [r for r in rows if self._match(r)]
        if self.op == "select":
            data = [dict(r) for r in matched]
            if "submission_grades(" in self.cols:
                grades = self.db.tables.get("submission_grades", [])
                for r in data:
                    r["submission_grades"] = next(
                        (dict(g) for g in grades if g["submission_id"] == r["id"]), None)
            return _Result(data[: self._limit] if self._limit else data)
        if self.op == "insert":
            row = dict(self.payload)
            row.setdefault("id", f"{self.name}-{uuid.uuid4().hex[:8]}")
            row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            rows.append(row)
            return _Result([dict(row)])
        if self.op == "update":
            for r in matched:
                r.update(self.payload)
            return _Result([dict(r) for r in matched])
        if self.op == "delete":
            for r in matched:
                rows.remove(r)
            return _Result([dict(r) for r in matched])
        if self.op == "upsert":
            keys = [k.strip() for k in (self.opts["on_conflict"] or "id").split(",")]
            existing = next((r for r in rows if all(r.get(k) == self.payload.get(k) for k in keys)), None)
            if existing:
                if self.opts["ignore"]:
                    return _Result([])
                existing.update(self.payload)
                return _Result([dict(existing)])
            row = dict(self.payload)
            rows.append(row)
            return _Result([dict(row)])
        raise AssertionError(self.op)


class InMemorySupabase:
    def __init__(self):
        self.tables = {
            "courses": [{"id": COURSE_ID, "lecturer_id": LECTURER_ID, "code": "CS201",
                         "title": "מבני נתונים", "institution_id": "default-institution"}],
            "users": [
                {"id": LECTURER_ID, "email": "l@x", "full_name": "מיכל", "role": "lecturer"},
                {"id": STUDENT_ID, "email": "s@x", "full_name": "שירה", "role": "student"},
            ],
            "enrollments": [{"course_id": COURSE_ID, "user_id": STUDENT_ID, "role": "student"}],
        }
        self.storage = MagicMock()
        self.storage.from_.return_value.get_public_url.return_value = "https://files.test/submission"

    def table(self, name):
        return _Query(self, name)

    def rpc(self, name, params):
        assert name == "save_assignment_submission"
        db = self

        class _Rpc:
            def execute(self_inner):
                rows = db.tables.setdefault("submissions", [])
                row = next((r for r in rows if r["assignment_id"] == params["p_assignment_id"]
                            and r["student_id"] == params["p_student_id"]), None)
                values = {"assignment_id": params["p_assignment_id"], "student_id": params["p_student_id"],
                          "file_name": params["p_file_name"], "file_url": params["p_file_url"],
                          "submitted_at": params["p_submitted_at"], "status": "submitted"}
                if row:
                    row.update(values)
                else:
                    row = {"id": f"sub-{uuid.uuid4().hex[:8]}", **values}
                    rows.append(row)
                return _Result([dict(row)])

        return _Rpc()


@pytest.fixture
def db(monkeypatch):
    fake = InMemorySupabase()
    monkeypatch.setattr(auth_middleware, "JWT_SECRET", SECRET)
    monkeypatch.setattr(main, "supabase", fake)
    monkeypatch.setattr(main, "submissions_db", fake)
    monkeypatch.setattr(main, "trigger_assignment_published_notifications", MagicMock())
    return fake


@pytest.fixture
def client(db):
    with TestClient(main.app) as c:
        yield c


def new_assignment(status="draft", due=None, **extra):
    return {"course_id": COURSE_ID, "unit_id": "unit-1", "title": "מטלת בדיקה", "instructions": "הנחיות",
            "due_date": due or future(), "max_grade": 100, "status": status, "allowed_formats": [".py"], **extra}


# ---------------------------------------------------------------- stories 22 & 25
def test_draft_visible_to_lecturer_hidden_from_student(client):
    created = client.post("/api/assignments", json=new_assignment("draft"), headers=LECTURER())
    assert created.status_code == 201 and created.json()["status"] == "draft"
    draft_id = created.json()["id"]

    lec = client.get(f"/api/courses/{COURSE_ID}/assignments", headers=LECTURER())
    assert draft_id in [a["id"] for a in lec.json()]

    stu = client.get(f"/api/courses/{COURSE_ID}/assignments", headers=STUDENT())
    assert stu.status_code == 200
    assert draft_id not in [a["id"] for a in stu.json()]
    assert all(a["status"] == "published" for a in stu.json())


def test_create_assignment_errors(client):
    assert client.post("/api/assignments", json=new_assignment(), headers=STUDENT()).status_code == 403
    past_published = new_assignment("published", due=past())
    assert client.post("/api/assignments", json=past_published, headers=LECTURER()).status_code == 400


def test_publish_draft_and_errors(client):
    assignment_id = client.post("/api/assignments", json=new_assignment(), headers=LECTURER()).json()["id"]
    url = f"/api/assignments/{assignment_id}/publish"

    assert client.patch(url, headers=STUDENT()).status_code == 403
    published = client.patch(url, headers=LECTURER())
    assert published.status_code == 200 and published.json()["status"] == "published"
    main.trigger_assignment_published_notifications.assert_called_once()
    assert client.patch("/api/assignments/nonexistent-id-999/publish", headers=LECTURER()).status_code == 404


# ---------------------------------------------------------------- story 26
def test_submit_flow_and_errors(client):
    draft_id = client.post("/api/assignments", json=new_assignment("draft"), headers=LECTURER()).json()["id"]
    files = {"file": ("solution.py", b"print('hi')", "text/x-python")}
    assert client.post(f"/api/assignments/{draft_id}/submit", files=files, headers=STUDENT()).status_code == 400

    pub_id = client.post("/api/assignments", json=new_assignment("published"), headers=LECTURER()).json()["id"]
    ok = client.post(f"/api/assignments/{pub_id}/submit", files=files, headers=STUDENT())
    assert ok.status_code == 201
    body = ok.json()
    assert body["assignment_id"] == pub_id
    for field in ("id", "student_id", "file_name", "file_url", "status"):
        assert field in body

    bad = {"file": ("bad.exe", b"MZ", "application/octet-stream")}
    assert client.post(f"/api/assignments/{pub_id}/submit", files=bad, headers=STUDENT()).status_code == 400


def test_student_not_enrolled_cannot_submit(client):
    pub_id = client.post("/api/assignments", json=new_assignment("published"), headers=LECTURER()).json()["id"]
    files = {"file": ("solution.py", b"x", "text/x-python")}
    r = client.post(f"/api/assignments/{pub_id}/submit", files=files, headers=headers("student", OTHER_STUDENT_ID))
    assert r.status_code == 403


def test_submit_after_deadline_is_blocked(client, db):
    pub_id = client.post("/api/assignments", json=new_assignment("published"), headers=LECTURER()).json()["id"]
    next(a for a in db.tables["assignments"] if a["id"] == pub_id)["due_date"] = past()
    files = {"file": ("solution.py", b"x", "text/x-python")}
    assert client.post(f"/api/assignments/{pub_id}/submit", files=files, headers=STUDENT()).status_code == 403


# ---------------------------------------------------------------- grading
def test_grading_flow_draft_publish_and_student_view(client, db):
    pub_id = client.post("/api/assignments", json=new_assignment("published"), headers=LECTURER()).json()["id"]
    files = {"file": ("solution.py", b"print(1)", "text/x-python")}
    submission_id = client.post(f"/api/assignments/{pub_id}/submit", files=files, headers=STUDENT()).json()["id"]

    # המרצה רואה את ההגשה עם שם הסטודנט וקישור לקובץ
    listing = client.get(f"/api/assignments/{pub_id}/grading-submissions", headers=LECTURER()).json()
    row = listing["submissions"][0]
    assert row["student_name"] == "שירה" and row["file_url"]
    assert row["submission_grades"] is None

    grade_url = f"/api/submissions/{submission_id}/grade"
    # ליקוי 6: כל עוד תיבת ההגשה פתוחה אי אפשר לתת ציון
    early = client.put(grade_url, json={"grade": 90, "feedback": ""}, headers=LECTURER())
    assert early.status_code == 409
    next(a for a in db.tables["assignments"] if a["id"] == pub_id)["due_date"] = past()
    assert client.put(grade_url, json={"grade": 101, "feedback": ""}, headers=LECTURER()).status_code == 400
    assert client.put(grade_url, json={"grade": 90, "feedback": "יפה"}, headers=STUDENT()).status_code == 403
    assert client.put(grade_url, json={"grade": 90, "feedback": "יפה"}, headers=LECTURER()).status_code == 200

    # טיוטה: הסטודנט עדיין לא רואה ציון
    assert client.get(f"/api/assignments/{pub_id}/my-grade", headers=STUDENT()).status_code == 404

    assert client.post(f"{grade_url}/publish", headers=LECTURER()).status_code == 200
    mine = client.get(f"/api/assignments/{pub_id}/my-grade", headers=STUDENT())
    assert mine.status_code == 200 and mine.json()["grade"] == 90 and mine.json()["feedback"] == "יפה"

    # ציון שפורסם נעול לעריכה ולפרסום חוזר
    assert client.put(grade_url, json={"grade": 50, "feedback": ""}, headers=LECTURER()).status_code == 409
    assert client.post(f"{grade_url}/publish", headers=LECTURER()).status_code == 409

    # רשימת המטלות של הסטודנט כוללת את ההגשה והציון
    mine_list = client.get(f"/api/courses/{COURSE_ID}/assignments", headers=STUDENT()).json()
    item = next(a for a in mine_list if a["id"] == pub_id)
    assert item["my_submission"]["id"] == submission_id and item["my_grade"] == 90


# ---------------------------------------------------------------- ליקויי ספרינט 4
def test_course_list_has_real_counters_and_progress(client, db):
    db.tables["learning_units"] = [{"id": "unit-1", "course_id": COURSE_ID}]
    db.tables["course_materials"] = [{"id": "m1", "course_id": COURSE_ID}, {"id": "m2", "course_id": COURSE_ID}]
    client.post("/api/assignments", json=new_assignment("published"), headers=LECTURER())
    course = client.get("/api/courses", headers=STUDENT()).json()[0]
    assert (course["units_count"], course["materials_count"], course["progress_percent"]) == (1, 2, 0)


def test_download_link_only_for_owner_and_lecturer(client, db):
    db.tables["submissions"] = [{"id": "s1", "assignment_id": "a1", "student_id": STUDENT_ID, "file_name": "x.py",
                                 "file_url": "https://x/storage/v1/object/public/submissions/a1/u/f.py"}]
    db.tables["assignments"] = [{"id": "a1", "course_id": COURSE_ID}]
    db.storage.from_.return_value.create_signed_url.return_value = {"signedURL": "https://signed"}
    url = "/api/submissions/s1/download"
    assert client.get(url, headers=STUDENT()).json() == {"url": "https://signed", "file_name": "x.py"}
    assert client.get(url, headers=LECTURER()).status_code == 200
    assert client.get(url, headers=headers("student", OTHER_STUDENT_ID)).status_code == 403
    db.storage.from_.return_value.create_signed_url.assert_called_with("a1/u/f.py", 60)


def test_my_submissions_include_assignment_and_course(client, db):
    db.tables["submissions"] = [{"id": "s1", "assignment_id": "a1", "student_id": STUDENT_ID, "file_name": "x.py"}]
    db.tables["assignments"] = [{"id": "a1", "course_id": COURSE_ID, "title": "מטלה 1"}]
    row = client.get("/api/me/submissions", headers=STUDENT()).json()[0]
    assert (row["assignment_title"], row["course_id"], row["course_title"]) == ("מטלה 1", COURSE_ID, "מבני נתונים")


def test_allowed_formats_are_saved_and_enforced(client, db):
    body = {**new_assignment("published"), "allowed_formats": [".PY"]}
    created = client.post("/api/assignments", json=body, headers=LECTURER()).json()
    assert created["allowed_formats"] == [".py"]
    url = f"/api/assignments/{created['id']}"
    rejected = client.post(f"{url}/submit", files={"file": ("a.pdf", b"x")}, headers=STUDENT())
    assert rejected.status_code == 400
    updated = client.patch(url, json={"allowed_formats": [".pdf", ".zip"]}, headers=LECTURER()).json()
    assert updated["allowed_formats"] == [".pdf", ".zip"]
    assert client.patch(url, json={"allowed_formats": [".exe"]}, headers=LECTURER()).status_code == 400