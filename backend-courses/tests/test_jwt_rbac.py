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

def mock_student_course_access(enrolled=True, status="published"):
    assignment_query = MagicMock()
    assignment_query.select.return_value = assignment_query
    assignment_query.eq.return_value = assignment_query
    assignment_query.limit.return_value = assignment_query
    assignment_query.execute.return_value.data = [
        {
            "course_id": COURSE_ID,
            "status": status,
        }
    ]

    course_query = MagicMock()
    course_query.select.return_value = course_query
    course_query.eq.return_value = course_query
    course_query.limit.return_value = course_query
    course_query.execute.return_value.data = [
        {
            "id": COURSE_ID,
            "lecturer_id": LECTURER_ID,
        }
    ]

    enrollment_query = MagicMock()
    enrollment_query.select.return_value = enrollment_query
    enrollment_query.eq.return_value = enrollment_query
    enrollment_query.limit.return_value = enrollment_query
    enrollment_query.execute.return_value.data = (
        [{"course_id": COURSE_ID, "role": "student"}]
        if enrolled else []
    )

    approved_query = MagicMock()
    approved_query.select.return_value = approved_query
    approved_query.eq.return_value = approved_query
    approved_query.limit.return_value = approved_query
    approved_query.execute.return_value.data = []

    tables = {
        "assignments": assignment_query,
        "courses": course_query,
        "enrollments": enrollment_query,
        "approved_users": approved_query,
    }

    main.submissions_db.table.side_effect = tables.__getitem__

    return enrollment_query

def test_student_submissions_are_filtered_by_identity(client):
    mock_student_course_access()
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
    mock_student_course_access()

    query = main.supabase.table.return_value.select.return_value
    query.eq.return_value = query
    query.execute.return_value.data = []

    response = client.get(
        f"/api/courses/{COURSE_ID}/assignments",
        headers=auth_headers(),
    )

    assert response.status_code == 200
    query.eq.assert_any_call("status", "published")


def mock_lecturer_membership(allowed=True):
    course_query = MagicMock()
    course_query.select.return_value = course_query
    course_query.eq.return_value = course_query
    course_query.limit.return_value = course_query

    course_query.execute.return_value.data = [
        {
            "id": COURSE_ID,
            "lecturer_id": "another-lecturer",
        }
    ]

    membership_query = MagicMock()
    membership_query.select.return_value = membership_query
    membership_query.eq.return_value = membership_query
    membership_query.limit.return_value = membership_query

    membership_query.execute.return_value.data = (
        [{"lecturer_id": LECTURER_ID}] if allowed else []
    )

    def table_side_effect(table_name):
        if table_name == "courses":
            return course_query

        if table_name == "course_lecturers":
            return membership_query

        raise AssertionError(f"Unexpected table: {table_name}")

    main.submissions_db.table.side_effect = table_side_effect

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

def test_unenrolled_student_cannot_view_submissions(client):
    mock_student_course_access(enrolled=False)

    response = client.get(
        f"/api/assignments/{ASSIGNMENT_ID}/submissions",
        headers=auth_headers(),
    )

    assert response.status_code == 403
    main.supabase.table.assert_not_called()


def test_student_cannot_view_draft_assignment_submissions(client):
    mock_student_course_access(
        enrolled=True,
        status="draft",
    )

    response = client.get(
        f"/api/assignments/{ASSIGNMENT_ID}/submissions",
        headers=auth_headers(),
    )

    assert response.status_code == 404
    main.supabase.table.assert_not_called()

@pytest.mark.parametrize(
    "access_type,expected_status",
    [
        ("owner", 200),
        ("member", 200),
        ("unassigned", 403),
    ],
)
@pytest.mark.parametrize(
    "endpoint",
    ["submissions", "grading-submissions"],
)
def test_lecturer_submission_access(
    client, access_type, expected_status, endpoint
):
    def make_query(data):
        query = MagicMock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.order.return_value = query
        query.execute.return_value.data = data
        return query

    tables = {
        "assignments": make_query([
            {
                "course_id": COURSE_ID,
                "status": "published",
                "title": "Test assignment",
                "max_grade": 100,
            }
        ]),
        "courses": make_query([
            {
                "id": COURSE_ID,
                "lecturer_id": (
                    LECTURER_ID
                    if access_type == "owner"
                    else "another-lecturer"
                ),
            }
        ]),
        "course_lecturers": make_query(
            [{"lecturer_id": LECTURER_ID}]
            if access_type == "member"
            else []
        ),
        "submissions": make_query([]),
    }

    main.submissions_db.table.side_effect = tables.__getitem__

    main.supabase.table.return_value = tables["submissions"]

    response = client.get(
        f"/api/assignments/{ASSIGNMENT_ID}/{endpoint}",
        headers=auth_headers("lecturer", LECTURER_ID),
    )

    assert response.status_code == expected_status

    if expected_status == 403:
        tables["submissions"].select.assert_not_called()

@pytest.mark.parametrize(
    "access_type,expected_status",
    [
        ("owner", 200),
        ("member", 200),
        ("unassigned", 403),
        ("student", 403),
    ],
)
@pytest.mark.parametrize("action", ["save", "publish"])
def test_grading_write_access(
    client, access_type, expected_status, action
):
    def make_query(data):
        query = MagicMock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        query.upsert.return_value = query
        query.update.return_value = query
        query.is_.return_value = query
        query.execute.return_value.data = data
        return query

    submission_id = "submission-test"

    tables = {
        "submissions": make_query([
            {"assignment_id": ASSIGNMENT_ID}
        ]),
        "assignments": make_query([
            {
                "course_id": COURSE_ID,
                "max_grade": 100,
            }
        ]),
        "courses": make_query([
            {
                "id": COURSE_ID,
                "lecturer_id": (
                    LECTURER_ID
                    if access_type == "owner"
                    else "another-lecturer"
                ),
            }
        ]),
        "course_lecturers": make_query(
            [{"lecturer_id": LECTURER_ID}]
            if access_type == "member"
            else []
        ),
        "submission_grades": make_query([
            {
                "submission_id": submission_id,
                "grade": 90,
                "feedback": "Good work",
            }
        ]),
    }

    main.submissions_db.table.side_effect = tables.__getitem__

    headers = (
        auth_headers()
        if access_type == "student"
        else auth_headers("lecturer", LECTURER_ID)
    )

    path = f"/api/submissions/{submission_id}/grade"

    if action == "save":
        response = client.put(
            path,
            headers=headers,
            json={
                "grade": 90,
                "feedback": "Good work",
            },
        )
    else:
        response = client.post(
            f"{path}/publish",
            headers=headers,
        )

    assert response.status_code == expected_status

    grades = tables["submission_grades"]

    if expected_status == 403:
        grades.upsert.assert_not_called()
        grades.update.assert_not_called()
    elif action == "save":
        grades.upsert.assert_called_once()
    else:
        grades.update.assert_called_once()

def test_course_units_require_jwt(client):
    response = client.get(
        f"/api/courses/{COURSE_ID}/units"
    )

    assert response.status_code == 401
    main.supabase.table.assert_not_called()


def test_unenrolled_student_cannot_view_units(client):
    mock_student_course_access(enrolled=False)

    response = client.get(
        f"/api/courses/{COURSE_ID}/units",
        headers=auth_headers(),
    )

    assert response.status_code == 403
    main.supabase.table.assert_not_called()


def test_enrolled_student_can_view_units(client):
    mock_student_course_access(enrolled=True)

    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.order.return_value = query
    query.execute.return_value.data = [
        {"id": "unit-test", "course_id": COURSE_ID}
    ]

    main.supabase.table.return_value = query

    response = client.get(
        f"/api/courses/{COURSE_ID}/units",
        headers=auth_headers(),
    )

    assert response.status_code == 200
    assert response.json()[0]["id"] == "unit-test"
    query.eq.assert_any_call("course_id", COURSE_ID)

