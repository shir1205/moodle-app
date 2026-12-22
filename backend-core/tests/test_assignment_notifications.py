"""Unit tests for Story 7.8 (#232) & Sprint 3 4.2 (#289): assignment-published notifications & email delivery."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from assignment_notifications_router import format_due_date_clean
import email_service
from main import app, create_access_token

client = TestClient(app)

LECTURER_UUID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
STUDENT_1_UUID = "11111111-1111-4111-8111-111111111101"
STUDENT_2_UUID = "11111111-1111-4111-8111-111111111102"
STUDENT_3_UUID = "11111111-1111-4111-8111-111111111103"


def auth_header(
    user_id: str = LECTURER_UUID,
    email: str = "michal@demo.ac.il",
    role: str = "lecturer",
) -> dict:
    token = create_access_token(user_id=user_id, email=email, role=role)
    return {"Authorization": f"Bearer {token}"}


class FakeTable:
    def __init__(self, rows=None, error=None, inserted_log=None):
        self._rows = list(rows or [])
        self._error = error
        self._inserted_log = inserted_log if inserted_log is not None else []
        self._mode = "select"
        self._pending_insert = None

    def select(self, *_args, **_kwargs):
        self._mode = "select"
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def in_(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def insert(self, row):
        self._mode = "insert"
        self._pending_insert = row
        return self

    def execute(self):
        if self._error is not None:
            raise self._error
        if self._mode == "insert":
            self._inserted_log.append(self._pending_insert)
            return SimpleNamespace(data=[self._pending_insert])
        return SimpleNamespace(data=self._rows)


class FakeSupabase:
    def __init__(
        self,
        enrollments=None,
        enrollments_error=None,
        users=None,
        preferences=None,
        courses=None,
        courses_error=None,
    ):
        self.inserted_notifications: list[dict] = []
        self._tables = {
            "enrollments": FakeTable(rows=enrollments, error=enrollments_error),
            "users": FakeTable(rows=users),
            "notification_preferences": FakeTable(rows=preferences),
            "courses": FakeTable(rows=courses, error=courses_error),
            "notifications": FakeTable(inserted_log=self.inserted_notifications),
        }

    def table(self, name: str):
        return self._tables[name]


def _sample_payload() -> dict:
    return {
        "course_id": "course-cs101",
        "assignment_id": "assign-1234",
        "assignment_title": "מטלה 3 - גרפים",
        "course_name": "מבני נתונים",
        "due_date": "2026-12-25T21:59:00+00:00",
    }


def test_assignment_published_requires_jwt_401():
    res = client.post("/notifications/assignment-published", json=_sample_payload())
    assert res.status_code == 401


def test_assignment_published_forbids_student_403():
    res = client.post(
        "/notifications/assignment-published",
        json=_sample_payload(),
        headers=auth_header(user_id=STUDENT_1_UUID, email="s1@demo.ac.il", role="student"),
    )
    assert res.status_code == 403


def test_format_due_date_clean_variants():
    # 21:59 UTC in winter (UTC+2 Israel) -> 23:59 numeric DD/MM/YYYY HH:MM
    assert format_due_date_clean("2026-12-25T21:59:00+00:00") == "25/12/2026 23:59"
    assert format_due_date_clean("2026-12-25T10:30:00Z") == "25/12/2026 12:30"
    assert format_due_date_clean("2026-12-25T18:05:00") == "25/12/2026 18:05"
    assert format_due_date_clean(None) is None
    assert format_due_date_clean("   ") is None
    assert format_due_date_clean("invalid-date-value") is None


def test_assignment_published_creates_notifications_and_respects_email_preferences():
    fake_db = FakeSupabase(
        enrollments=[
            {"course_id": "course-cs101", "user_id": STUDENT_1_UUID, "role": "student"},
            {"course_id": "course-cs101", "user_id": STUDENT_2_UUID, "role": "student"},
            {"course_id": "course-cs101", "user_id": STUDENT_3_UUID, "role": "student"},
            {"course_id": "course-cs101", "user_id": LECTURER_UUID, "role": "lecturer"},
        ],
        users=[
            {"id": STUDENT_1_UUID, "email": "s1@demo.ac.il", "full_name": "סטודנט 1", "role": "student"},
            {"id": STUDENT_2_UUID, "email": "s2@demo.ac.il", "full_name": "סטודנט 2", "role": "student"},
            {"id": STUDENT_3_UUID, "email": "s3@demo.ac.il", "full_name": "סטודנט 3", "role": "student"},
        ],
        preferences=[
            {"user_id": STUDENT_1_UUID, "new_assignment_email": True},
            {"user_id": STUDENT_2_UUID, "new_assignment_email": False},
            # STUDENT_3 has no row -> defaults to True
        ],
    )

    sent_to: list[str] = []

    def fake_send_email(to_email: str, subject: str, body_text: str):
        sent_to.append(to_email)
        assert "25/12/2026 23:59" in body_text
        assert "T21:59" not in body_text
        return email_service.EmailResult(status="sent", provider="resend")

    with (
        patch("assignment_notifications_router.get_supabase", return_value=fake_db),
        patch("assignment_notifications_router.send_email", side_effect=fake_send_email),
    ):
        res = client.post(
            "/notifications/assignment-published",
            json=_sample_payload(),
            headers=auth_header(),
        )

    assert res.status_code == 200
    body = res.json()
    assert body["notifications_created"] == 3
    assert body["emails_sent"] == 2
    assert body["emails_failed"] == 0
    assert body["emails_skipped"] == 1

    # Verify exact DB columns (no 'type' column), formatted numeric date, and lecturer exclusion
    assert len(fake_db.inserted_notifications) == 3
    notified_ids = [row["user_id"] for row in fake_db.inserted_notifications]
    assert notified_ids == [STUDENT_1_UUID, STUDENT_2_UUID, STUDENT_3_UUID]
    for row in fake_db.inserted_notifications:
        assert set(row.keys()) == {"user_id", "title", "message", "is_read", "link"}
        assert "type" not in row
        assert row["is_read"] is False
        assert row["link"] == "/courses/course-cs101/assignments/assign-1234"
        assert "מטלה 3 - גרפים" in row["title"]
        assert "25/12/2026 23:59" in row["message"]
        assert "2026-12-25T" not in row["message"]

    # Only opted-in (True) and default-opt-in (no row) received email
    assert sent_to == ["s1@demo.ac.il", "s3@demo.ac.il"]


def test_resolves_course_name_from_courses_table_and_sends_resend_email(monkeypatch):
    fake_db = FakeSupabase(
        enrollments=[
            {"course_id": "course-cs101", "user_id": STUDENT_1_UUID, "role": "student"},
        ],
        users=[
            {"id": STUDENT_1_UUID, "email": "s1@demo.ac.il", "full_name": "סטודנט 1", "role": "student"},
        ],
        preferences=[
            {"user_id": STUDENT_1_UUID, "new_assignment_email": True},
        ],
        courses=[
            {"id": "course-cs101", "code": "CS101", "title": "מבוא למדעי המחשב"},
        ],
    )

    monkeypatch.setenv("RESEND_API_KEY", "re_live_mock_key")
    monkeypatch.setenv("EMAIL_FROM", "CampuScope <noreply@campuscope.ac.il>")

    captured_requests: list[dict] = []
    fake_response = MagicMock()
    fake_response.status = 200
    fake_cm = MagicMock()
    fake_cm.__enter__.return_value = fake_response
    fake_cm.__exit__.return_value = False

    def fake_urlopen(req, timeout=None):
        captured_requests.append(json.loads(req.data.decode("utf-8")))
        return fake_cm

    payload_without_course_name = {
        "course_id": "course-cs101",
        "assignment_id": "assign-5555",
        "assignment_title": "מטלה 4 - עצים בינאריים",
        "due_date": "2026-12-30T20:00:00Z",
    }

    with (
        patch("assignment_notifications_router.get_supabase", return_value=fake_db),
        patch("email_service.urllib.request.urlopen", side_effect=fake_urlopen),
    ):
        res = client.post(
            "/notifications/assignment-published",
            json=payload_without_course_name,
            headers=auth_header(),
        )

    assert res.status_code == 200
    body = res.json()
    assert body["notifications_created"] == 1
    assert body["emails_sent"] == 1
    assert body["emails_failed"] == 0

    inserted = fake_db.inserted_notifications[0]
    assert "מבוא למדעי המחשב (CS101)" in inserted["title"]
    assert "30/12/2026 22:00" in inserted["message"]
    assert "2026-12-30T" not in inserted["message"]

    assert len(captured_requests) == 1
    assert captured_requests[0]["to"] == ["s1@demo.ac.il"]
    assert "30/12/2026 22:00" in captured_requests[0]["text"]


def test_missing_or_invalid_due_date_does_not_fail():
    fake_db = FakeSupabase(
        enrollments=[
            {"course_id": "course-cs101", "user_id": STUDENT_1_UUID, "role": "student"},
        ],
        users=[
            {"id": STUDENT_1_UUID, "email": "s1@demo.ac.il", "full_name": "סטודנט 1", "role": "student"},
        ],
        preferences=[
            {"user_id": STUDENT_1_UUID, "new_assignment_email": False},
        ],
        courses_error=RuntimeError("courses table RLS warning"),
    )

    payload = {
        "course_id": "course-cs101",
        "assignment_id": "assign-nodate",
        "assignment_title": "מטלה ללא תאריך תקין",
        "due_date": "bad-date",
    }

    with patch("assignment_notifications_router.get_supabase", return_value=fake_db):
        res = client.post(
            "/notifications/assignment-published",
            json=payload,
            headers=auth_header(),
        )

    assert res.status_code == 200
    assert res.json()["notifications_created"] == 1
    msg = fake_db.inserted_notifications[0]["message"]
    assert "bad-date" not in msg
    assert "מועד הגשה" not in msg


def test_email_failure_does_not_fail_notifications_and_logs_error(monkeypatch, caplog):
    fake_db = FakeSupabase(
        enrollments=[
            {"course_id": "course-cs101", "user_id": STUDENT_1_UUID, "role": "student"},
        ],
        users=[
            {"id": STUDENT_1_UUID, "email": "s1@demo.ac.il", "full_name": "סטודנט 1", "role": "student"},
        ],
        preferences=[
            {"user_id": STUDENT_1_UUID, "new_assignment_email": True},
        ],
    )

    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "noreply@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "super-secret-password")

    with (
        patch("assignment_notifications_router.get_supabase", return_value=fake_db),
        patch("email_service.smtplib.SMTP", side_effect=RuntimeError("SMTP connection refused")),
        caplog.at_level(logging.ERROR),
    ):
        res = client.post(
            "/notifications/assignment-published",
            json=_sample_payload(),
            headers=auth_header(),
        )

    assert res.status_code == 200
    body = res.json()
    assert body["notifications_created"] == 1
    assert body["emails_sent"] == 0
    assert body["emails_failed"] == 1
    assert any("SMTP email delivery failed" in rec.message for rec in caplog.records)
    assert all("super-secret-password" not in rec.message for rec in caplog.records)


def test_missing_email_env_vars_skips_cleanly(monkeypatch, caplog):
    fake_db = FakeSupabase(
        enrollments=[
            {"course_id": "course-cs101", "user_id": STUDENT_1_UUID, "role": "student"},
        ],
        users=[
            {"id": STUDENT_1_UUID, "email": "s1@demo.ac.il", "full_name": "סטודנט 1", "role": "student"},
        ],
        preferences=[],
    )

    for var in ("RESEND_API_KEY", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)

    with (
        patch("assignment_notifications_router.get_supabase", return_value=fake_db),
        caplog.at_level(logging.WARNING),
    ):
        res = client.post(
            "/notifications/assignment-published",
            json=_sample_payload(),
            headers=auth_header(),
        )

    assert res.status_code == 200
    body = res.json()
    assert body["notifications_created"] == 1
    assert body["emails_sent"] == 0
    assert body["emails_failed"] == 0
    assert body["emails_skipped"] == 1
    assert any("Email provider is not configured" in rec.message for rec in caplog.records)


def test_missing_enrollments_table_returns_zero_cleanly():
    fake_db = FakeSupabase(
        enrollments_error=RuntimeError("relation public.enrollments does not exist")
    )

    with patch("assignment_notifications_router.get_supabase", return_value=fake_db):
        res = client.post(
            "/notifications/assignment-published",
            json=_sample_payload(),
            headers=auth_header(),
        )

    assert res.status_code == 200
    assert res.json() == {
        "course_id": "course-cs101",
        "assignment_id": "assign-1234",
        "notifications_created": 0,
        "emails_sent": 0,
        "emails_failed": 0,
        "emails_skipped": 0,
    }


def test_email_service_prefers_resend_when_api_key_set(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")
    monkeypatch.setenv("EMAIL_FROM", "CampuScope <noreply@campuscope.ac.il>")

    fake_response = MagicMock()
    fake_response.status = 200
    fake_cm = MagicMock()
    fake_cm.__enter__.return_value = fake_response
    fake_cm.__exit__.return_value = False

    with patch("email_service.urllib.request.urlopen", return_value=fake_cm) as mock_open:
        result = email_service.send_email("student@demo.ac.il", "נושא", "תוכן")

    assert result.status == "sent"
    assert result.provider == "resend"
    mock_open.assert_called_once()
