"""Unit & privacy tests for GET /analytics/me/comparison (Team 4 - Story #39, Task #174)."""
import json
import sys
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


COMPARISON_TABLES = {
    "users": [
        {"id": "student-1", "full_name": "Chana Broide", "email": "chana@example.com", "role": "student"},
        {"id": "student-2", "full_name": "Secret Peer One", "email": "peer1@example.com", "role": "student"},
        {"id": "student-3", "full_name": "Secret Peer Two", "email": "peer2@example.com", "role": "student"},
    ],
    "assignments": [
        {"id": "a1", "course_id": "CS101", "title": "HW 1", "max_grade": 100, "status": "published"},
        {"id": "a2", "course_id": "CS101", "title": "HW 2", "max_grade": 100, "status": "published"},
        {"id": "a3", "course_id": "CS201", "title": "Lab 1", "max_grade": 100, "status": "published"},
        {"id": "a_draft", "course_id": "CS101", "title": "Draft HW", "max_grade": 100, "status": "draft"},
    ],
    "submissions": [
        # a1: student-1 (90), student-2 (70), student-3 (80) -> class avg = 80.0
        {"id": "s1-a1", "assignment_id": "a1", "student_id": "student-1", "status": "submitted", "submitted_at": "2026-11-10T10:00:00Z"},
        {"id": "s2-a1", "assignment_id": "a1", "student_id": "student-2", "status": "submitted", "submitted_at": "2026-11-10T11:00:00Z"},
        {"id": "s3-a1", "assignment_id": "a1", "student_id": "student-3", "status": "submitted", "submitted_at": "2026-11-10T12:00:00Z"},
        # a2: student-1 (80, published), student-2 (40, UNPUBLISHED -> must be excluded!)
        {"id": "s1-a2", "assignment_id": "a2", "student_id": "student-1", "status": "submitted", "submitted_at": "2026-11-15T10:00:00Z"},
        {"id": "s2-a2", "assignment_id": "a2", "student_id": "student-2", "status": "submitted", "submitted_at": "2026-11-15T11:00:00Z"},
        # a3 (CS201): only student-1 has a published grade (95) -> not enough peers in CS201
        {"id": "s1-a3", "assignment_id": "a3", "student_id": "student-1", "status": "submitted", "submitted_at": "2026-11-18T10:00:00Z"},
    ],
    "submission_grades": [
        {"submission_id": "s1-a1", "grade": 90, "feedback": "great", "published_at": "2026-11-12T10:00:00Z"},
        {"submission_id": "s2-a1", "grade": 70, "feedback": "ok", "published_at": "2026-11-12T10:00:00Z"},
        {"submission_id": "s3-a1", "grade": 80, "feedback": "good", "published_at": "2026-11-12T10:00:00Z"},
        {"submission_id": "s1-a2", "grade": 80, "feedback": "nice", "published_at": "2026-11-17T10:00:00Z"},
        {"submission_id": "s2-a2", "grade": 40, "feedback": "draft grade", "published_at": None},
        {"submission_id": "s1-a3", "grade": 95, "feedback": "excellent", "published_at": "2026-11-19T10:00:00Z"},
    ],
}


def test_comparison_unauthenticated_returns_401():
    client = _make_client(user_override=None)
    resp = client.get("/analytics/me/comparison")
    assert resp.status_code == 401


def test_comparison_lecturer_forbidden_returns_403():
    client = _make_client(
        {"user_id": "lec-1", "id": "lec-1", "email": "lec@example.com", "role": "lecturer"}
    )
    resp = client.get("/analytics/me/comparison")
    assert resp.status_code == 403


def test_comparison_accuracy_and_unpublished_exclusion(monkeypatch):
    monkeypatch.setattr(
        analytics_router, "get_supabase", lambda: _FakeSupabase(COMPARISON_TABLES)
    )
    client = _make_client(
        {"user_id": "student-1", "id": "student-1", "email": "chana@example.com", "role": "student"}
    )

    resp = client.get("/analytics/me/comparison?course_id=CS101")
    assert resp.status_code == 200
    data = resp.json()

    assert data["course_id"] == "CS101"
    assert data["has_enough_data"] is True
    # student-1 grades in CS101: 90 (a1) and 80 (a2) -> average 85.0
    assert data["student_average"] == 85.0
    # Published grades in CS101: 90, 70, 80 (a1) + 80 (a2) = 320 / 4 = 80.0 (s2-a2 unpublished excluded)
    assert data["class_average"] == 80.0
    assert data["delta_from_class"] == 5.0
    assert data["message"] is None

    by_a = {item["assignment_id"]: item for item in data["assignments_comparison"]}
    assert by_a["a1"]["student_grade"] == 90.0
    assert by_a["a1"]["class_average"] == 80.0
    assert by_a["a1"]["has_enough_data"] is True

    # a2 only has 1 published student (student-1), so class_average must stay None
    assert by_a["a2"]["student_grade"] == 80.0
    assert by_a["a2"]["class_average"] is None
    assert by_a["a2"]["has_enough_data"] is False


def test_comparison_strict_privacy_no_peer_data_exposed(monkeypatch):
    """Verify NO peer names, emails, IDs, or individual peer grade fields leak in the JSON."""
    monkeypatch.setattr(
        analytics_router, "get_supabase", lambda: _FakeSupabase(COMPARISON_TABLES)
    )
    client = _make_client(
        {"user_id": "student-1", "id": "student-1", "email": "chana@example.com", "role": "student"}
    )

    resp = client.get("/analytics/me/comparison")
    assert resp.status_code == 200
    raw_json = json.dumps(resp.json(), ensure_ascii=False)

    # None of the other students' identifiers, names, or emails may appear anywhere in the payload
    for forbidden_str in [
        "student-2",
        "student-3",
        "Secret Peer One",
        "Secret Peer Two",
        "peer1@example.com",
        "peer2@example.com",
        "full_name",
        "email",
        "students",
        "peers",
    ]:
        assert forbidden_str not in raw_json


def test_comparison_insufficient_peers_in_course_returns_message(monkeypatch):
    """In CS201 only student-1 has a published grade -> must not expose class average."""
    monkeypatch.setattr(
        analytics_router, "get_supabase", lambda: _FakeSupabase(COMPARISON_TABLES)
    )
    client = _make_client(
        {"user_id": "student-1", "id": "student-1", "email": "chana@example.com", "role": "student"}
    )

    resp = client.get("/analytics/me/comparison?course_id=CS201")
    assert resp.status_code == 200
    data = resp.json()

    assert data["student_average"] == 95.0
    assert data["class_average"] is None
    assert data["has_enough_data"] is False
    assert isinstance(data["message"], str) and len(data["message"]) > 0


def test_comparison_student_without_grades_returns_message(monkeypatch):
    monkeypatch.setattr(
        analytics_router, "get_supabase", lambda: _FakeSupabase(COMPARISON_TABLES)
    )
    client = _make_client(
        {"user_id": "student-new", "id": "student-new", "email": "new@example.com", "role": "admin"}
    )

    resp = client.get("/analytics/me/comparison?course_id=CS101")
    assert resp.status_code == 200
    data = resp.json()

    assert data["student_average"] is None
    assert data["has_enough_data"] is False
    assert isinstance(data["message"], str) and len(data["message"]) > 0


def test_comparison_rls_fallback_returns_clean_empty_state(monkeypatch):
    monkeypatch.setattr(
        analytics_router,
        "get_supabase",
        lambda: _FakeSupabase(COMPARISON_TABLES, failing_tables={"submission_grades"}),
    )
    client = _make_client(
        {"user_id": "student-1", "id": "student-1", "email": "chana@example.com", "role": "student"}
    )

    resp = client.get("/analytics/me/comparison")
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_enough_data"] is False
    assert data["class_average"] is None