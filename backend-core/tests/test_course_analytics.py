"""Unit tests for Story #309 (4.3): Live course analytics & enrollment-aware analytics. Supabase is mocked."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import analytics_router
from auth_middleware import get_current_user


class _FakeQuery:
    def __init__(self, rows: list[dict], should_fail: bool = False):
        self._rows = list(rows)
        self._should_fail = should_fail

    def select(self, *args, **kwargs):
        return self

    def eq(self, column: str, value):
        self._rows = [r for r in self._rows if r.get(column) == value]
        return self

    def execute(self):
        if self._should_fail:
            raise RuntimeError("RLS policy denied access")
        return SimpleNamespace(data=self._rows)


class _FakeSupabase:
    def __init__(self, tables: dict[str, list[dict]], failing_tables: set[str] | None = None):
        self._tables = tables
        self._failing_tables = failing_tables or set()

    def table(self, name: str):
        return _FakeQuery(
            self._tables.get(name, []),
            should_fail=name in self._failing_tables,
        )


def _make_client(user_override: dict | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(analytics_router.router)
    if user_override is not None:
        app.dependency_overrides[get_current_user] = lambda: user_override
    return TestClient(app)


COURSE_UUID = "c0000000-0000-4000-8000-000000000101"
COURSE_2_UUID = "c0000000-0000-4000-8000-000000000201"


def _sample_tables() -> dict[str, list[dict]]:
    now = datetime.now(timezone.utc)
    past_1 = (now - timedelta(days=10)).isoformat()
    past_2 = (now - timedelta(days=4)).isoformat()

    return {
        "courses": [
            {"id": COURSE_UUID, "code": "CS101", "title": "מבוא למדעי המחשב", "lecturer_id": "lec-1"},
            {"id": COURSE_2_UUID, "code": "CS201", "title": "מבני נתונים", "lecturer_id": "lec-1"},
        ],
        "users": [
            {"id": "lec-1", "email": "lec@example.com", "full_name": "מרצה בדיקה", "role": "lecturer"},
            {"id": "s1", "email": "s1@example.com", "full_name": "סטודנטית 1", "role": "student"},
            {"id": "s2", "email": "s2@example.com", "full_name": "סטודנטית 2", "role": "student"},
            {"id": "s3", "email": "s3@example.com", "full_name": "סטודנטית 3", "role": "student"},
        ],
        "enrollments": [
            {"course_id": COURSE_UUID, "user_id": "lec-1"},  # Lecturer must not be counted as student
            {"course_id": COURSE_UUID, "user_id": "s1"},
            {"course_id": COURSE_UUID, "user_id": "s2"},
            {"course_id": COURSE_2_UUID, "user_id": "s3"},
        ],
        "assignments": [
            {"id": "a1", "course_id": COURSE_UUID, "title": "מטלה 1", "due_date": past_1, "max_grade": 100, "status": "published"},
            {"id": "a2", "course_id": COURSE_UUID, "title": "מטלה 2", "due_date": past_2, "max_grade": 100, "status": "published"},
            {"id": "a_draft", "course_id": COURSE_UUID, "title": "טיוטה", "due_date": past_1, "max_grade": 100, "status": "draft"},
            {"id": "a3", "course_id": COURSE_2_UUID, "title": "מעבדה 1", "due_date": past_1, "max_grade": 100, "status": "published"},
        ],
        "submissions": [
            {"id": "sub1", "assignment_id": "a1", "student_id": "s1", "status": "submitted", "submitted_at": past_1},
            {"id": "sub2", "assignment_id": "a2", "student_id": "s1", "status": "submitted", "submitted_at": past_2},
            {"id": "sub3", "assignment_id": "a1", "student_id": "s2", "status": "submitted", "submitted_at": past_1},
        ],
        "submission_grades": [
            {"submission_id": "sub1", "grade": 90, "feedback": "מצוין", "published_at": past_1},
            {"submission_id": "sub2", "grade": 80, "feedback": "טוב מאוד", "published_at": past_2},
            {"submission_id": "sub3", "grade": 50, "feedback": "חסרים מקרי קצה", "published_at": past_1},
        ],
    }


def test_course_analytics_unauthenticated_returns_401():
    client = _make_client(user_override=None)
    resp = client.get(f"/analytics/course/{COURSE_UUID}")
    assert resp.status_code == 401


def test_course_analytics_student_forbidden_returns_403():
    client = _make_client(
        {"user_id": "s1", "id": "s1", "email": "s1@example.com", "role": "student"}
    )
    resp = client.get(f"/analytics/course/{COURSE_UUID}")
    assert resp.status_code == 403


def test_course_analytics_returns_live_kpis_histogram_and_trends(monkeypatch):
    monkeypatch.setattr(analytics_router, "get_supabase", lambda: _FakeSupabase(_sample_tables()))
    client = _make_client(
        {"user_id": "lec-1", "id": "lec-1", "email": "lec@example.com", "role": "lecturer"}
    )

    resp = client.get(f"/analytics/course/{COURSE_UUID}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["course_title"] == "CS101 - מבוא למדעי המחשב"
    assert data["enrolled_students_count"] == 2  # lec-1 excluded
    assert data["submissions_count"] == 3
    assert data["submission_rate_percent"] == 75.0  # 3 / (2 * 2)
    assert data["has_graded_data"] is True
    assert data["class_average"] == 73.33
    assert data["class_median"] == 80.0
    assert len(data["assignments"]) == 2  # draft excluded

    bins = {b["range"]: b["count"] for b in data["histogram"]}
    assert bins == {"0-59": 1, "60-69": 0, "70-79": 0, "80-89": 1, "90-100": 1}
    assert len(data["weekly_submission_trends"]) == 2


def test_course_analytics_assignment_filter_and_code_resolution(monkeypatch):
    monkeypatch.setattr(analytics_router, "get_supabase", lambda: _FakeSupabase(_sample_tables()))
    client = _make_client(
        {"user_id": "admin-1", "id": "admin-1", "email": "admin@example.com", "role": "admin"}
    )

    resp = client.get("/analytics/course/CS101?assignment_id=a1")
    assert resp.status_code == 200
    data = resp.json()

    assert data["submissions_count"] == 2
    assert data["submission_rate_percent"] == 100.0
    assert data["class_average"] == 70.0
    assert data["class_median"] == 70.0


def test_course_analytics_empty_course_has_no_demo_data(monkeypatch):
    monkeypatch.setattr(analytics_router, "get_supabase", lambda: _FakeSupabase(_sample_tables()))
    client = _make_client(
        {"user_id": "lec-1", "id": "lec-1", "email": "lec@example.com", "role": "lecturer"}
    )

    resp = client.get(f"/analytics/course/{COURSE_2_UUID}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["enrolled_students_count"] == 1
    assert data["has_graded_data"] is False
    assert data["class_average"] is None
    assert data["class_median"] is None
    assert data["weekly_submission_trends"] == []


def test_at_risk_respects_enrollments_and_excludes_unenrolled_students(monkeypatch):
    monkeypatch.setattr(analytics_router, "get_supabase", lambda: _FakeSupabase(_sample_tables()))
    client = _make_client(
        {"user_id": "lec-1", "id": "lec-1", "email": "lec@example.com", "role": "lecturer"}
    )

    resp = client.get(f"/analytics/at-risk?course_id={COURSE_UUID}")
    assert resp.status_code == 200
    data = resp.json()

    # s2 has avg 50 in CS101; s3 is only enrolled in CS201 so must NOT appear in CS101 at-risk
    returned_ids = {row["student_id"] for row in data}
    assert returned_ids == {"s2"}
    assert data[0]["course_title"] == "CS101 - מבוא למדעי המחשב"


def test_me_progress_respects_enrollments_when_present(monkeypatch):
    monkeypatch.setattr(analytics_router, "get_supabase", lambda: _FakeSupabase(_sample_tables()))
    client = _make_client(
        {"user_id": "s1", "id": "s1", "email": "s1@example.com", "role": "student"}
    )

    resp = client.get("/analytics/me/progress")
    assert resp.status_code == 200
    data = resp.json()

    # s1 is enrolled only in CS101 (2 assignments), not CS201 (a3 excluded)
    assert data["total_assignments_count"] == 2
    assert data["completed_assignments_count"] == 2
    assert data["completion_rate_percent"] == 100.0
    assert data["available_courses"] == [COURSE_UUID]