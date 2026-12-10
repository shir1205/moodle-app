"""JWT and RBAC regression tests for Team 2 - Bug #235."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi.testclient import TestClient

import main
import auth_middleware


TEST_SECRET = "campuscope-isolated-test-secret-235"
STUDENT_ID = "student-test"
LECTURER_ID = "lecturer-test"
COURSE_ID = "course-test"
ASSIGNMENT_ID = "assignment-test"

DUE_DATE = (
    datetime.now(timezone.utc) + timedelta(days=30)
).isoformat()


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    """Prevent access to real databases and notification services."""
    monkeypatch.setattr(
        auth_middleware, "JWT_SECRET", TEST_SECRET
    )

    monkeypatch.setattr(main, "supabase", MagicMock())
    monkeypatch.setattr(main, "submissions_db", MagicMock())

    monkeypatch.setattr(
        main,
        "trigger_assignment_published_notifications",
        MagicMock(),
    )


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def auth_headers(
    role="student",
    user_id=STUDENT_ID,
    expired=False,
    secret=TEST_SECRET,
):
    """Generate a signed JWT using an isolated test secret."""
    expiration = datetime.now(timezone.utc) + timedelta(
        minutes=-10 if expired else 10
    )

    token = jwt.encode(
        {
            "sub": user_id,
            "email": f"{user_id}@example.test",
            "role": role,
            "exp": expiration,
        },
        secret,
        algorithm="HS256",
    )

    return {"Authorization": f"Bearer {token}"}


def assignment_payload(status="draft"):
    return {
        "course_id": COURSE_ID,
        "title": "Test assignment",
        "instructions": "Test instructions",
        "due_date": DUE_DATE,
        "max_grade": 100,
        "status": status,
    }


PROTECTED_ENDPOINTS = [
    ("POST", "/api/units"),
    ("POST", f"/api/courses/{COURSE_ID}/materials"),
    ("POST", "/api/assignments"),
    ("PATCH", f"/api/assignments/{ASSIGNMENT_ID}/publish"),
    ("GET", f"/api/courses/{COURSE_ID}/assignments"),
    ("GET", f"/api/assignments/{ASSIGNMENT_ID}/submissions"),
]


@pytest.mark.parametrize("method,path", PROTECTED_ENDPOINTS)
def test_missing_token(client, method, path):
    response = client.request(method, path)

    assert response.status_code == 401
    main.supabase.table.assert_not_called()
    main.submissions_db.table.assert_not_called()


def test_invalid_token(client):
    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers={"Authorization": "Bearer fake-token"},
    )

    assert response.status_code == 401


def test_wrong_signature(client):
    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers=auth_headers(
            secret="wrong-isolated-test-secret-235-123456789"
        ),
    )

    assert response.status_code == 401


def test_expired_token(client):
    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers=auth_headers(expired=True),
    )

    assert response.status_code == 401


def test_legacy_headers_cannot_bypass_authentication(client):
    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers={
            "X-User-Role": "LECTURER",
            "X-User-Id": LECTURER_ID,
        },
    )

    assert response.status_code == 401


def test_unknown_role_is_rejected(client):
    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers=auth_headers(role="unknown-role"),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "method,path",
    PROTECTED_ENDPOINTS[:4],
)
def test_student_cannot_manage_course(client, method, path):
    response = client.request(
        method,
        path,
        headers=auth_headers(),
    )

    assert response.status_code == 403
    main.supabase.table.assert_not_called()
    main.trigger_assignment_published_notifications.assert_not_called()


def test_student_cannot_view_another_students_submission(client):
    response = client.get(
        f"/api/assignments/{ASSIGNMENT_ID}/submissions",
        params={"student_id": "another-student"},
        headers=auth_headers(),
    )

    assert response.status_code == 403
    main.supabase.table.assert_not_called()


def test_student_submissions_are_filtered_by_identity(client):
    query = main.supabase.table.return_value.select.return_value
    query.eq.return_value = query
    query.execute.return_value.data = []

    response = client.get(
        f"/api/assignments/{ASSIGNMENT_ID}/submissions",
        headers=auth_headers(),
    )

    assert response.status_code == 200
    query.eq.assert_any_call("assignment_id", ASSIGNMENT_ID)
    query.eq.assert_any_call("student_id", STUDENT_ID)


def test_student_only_requests_published_assignments(client):
    query = main.supabase.table.return_value.select.return_value
    query.eq.return_value = query
    query.execute.return_value.data = []

    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers=auth_headers(),
    )

    assert response.status_code == 200
    query.eq.assert_any_call("status", "published")


def mock_lecturer_membership(allowed):
    membership_query = (
        main.submissions_db.table.return_value
        .select.return_value
    )

    membership_query.eq.return_value = membership_query
    membership_query.limit.return_value = membership_query

    membership_query.execute.return_value.data = (
        [{"lecturer_id": LECTURER_ID}] if allowed else []
    )

    return membership_query


def test_lecturer_cannot_manage_unassigned_course(client):
    membership_query = mock_lecturer_membership(False)

    response = client.post(
        "/api/assignments",
        headers=auth_headers("lecturer", LECTURER_ID),
        json=assignment_payload(),
    )

    assert response.status_code == 403
    membership_query.eq.assert_any_call("course_id", COURSE_ID)
    membership_query.eq.assert_any_call("lecturer_id", LECTURER_ID)
    main.supabase.table.assert_not_called()


def test_authorized_lecturer_can_create_draft(client):
    mock_lecturer_membership(True)

    main.supabase.table.return_value.insert.return_value.execute.return_value.data = [
        {
            "id": ASSIGNMENT_ID,
            **assignment_payload(),
            "created_by": LECTURER_ID,
        }
    ]

    response = client.post(
        "/api/assignments",
        headers=auth_headers("lecturer", LECTURER_ID),
        json=assignment_payload(),
    )

    assert response.status_code == 201

    inserted = (
        main.supabase.table.return_value.insert.call_args.args[0]
    )

    assert inserted["created_by"] == LECTURER_ID
    assert inserted["status"] == "draft"

    main.trigger_assignment_published_notifications.assert_not_called()


def test_authorized_lecturer_can_publish_assignment(client):
    mock_lecturer_membership(True)

    draft = {
        "id": ASSIGNMENT_ID,
        **assignment_payload(),
    }

    table = main.supabase.table.return_value

    table.select.return_value.eq.return_value.execute.return_value.data = [
        draft
    ]

    table.update.return_value.eq.return_value.execute.return_value.data = [
        {**draft, "status": "published"}
    ]

    headers = auth_headers("lecturer", LECTURER_ID)

    response = client.patch(
        f"/api/assignments/{ASSIGNMENT_ID}/publish",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "published"

    main.trigger_assignment_published_notifications.assert_called_once()

    notification_args = (
        main.trigger_assignment_published_notifications.call_args.kwargs
    )

    assert notification_args["assignment_id"] == ASSIGNMENT_ID
    assert notification_args["course_id"] == COURSE_ID
    assert notification_args["authorization"] == headers["Authorization"]
