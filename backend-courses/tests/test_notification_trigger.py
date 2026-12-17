"""Unit tests for Story 7.8 (#232): backend-courses notification trigger."""

import logging
import urllib.error
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app
import notification_trigger

client = TestClient(app)


def test_create_published_assignment_triggers_notifications(
    lecturer_headers, mock_course_access
):
    mock_supabase = MagicMock()
    mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [
        {
            "id": "assign-pub1",
            "course_id": "course-1",
            "unit_id": "unit-1",
            "title": "מטלה מפורסמת",
            "instructions": "הנחיות",
            "due_date": "2027-01-15T23:59:00+00:00",
            "max_grade": 100,
            "status": "published",
            "created_by": "lecturer-michal",
        }
    ]

    with (
        patch("main.supabase", mock_supabase),
        patch("main.trigger_assignment_published_notifications") as mock_trigger,
    ):
        res = client.post(
            "/api/assignments",
            headers=lecturer_headers,
            json={
                "course_id": "course-1",
                "unit_id": "unit-1",
                "title": "מטלה מפורסמת",
                "instructions": "הנחיות",
                "due_date": "2027-01-15T23:59:00+00:00",
                "max_grade": 100,
                "status": "published",
            },
        )

    assert res.status_code == 201
    mock_trigger.assert_called_once()

    kwargs = mock_trigger.call_args.kwargs

    assert kwargs["course_id"] == "course-1"
    assert kwargs["assignment_id"] == "assign-pub1"
    assert kwargs["authorization"] == lecturer_headers["Authorization"]


def test_publish_draft_assignment_succeeds_even_when_core_unreachable(
    caplog, lecturer_headers, mock_course_access
):
    mock_supabase = MagicMock()

    mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {
            "id": "assign-draft1",
            "course_id": "course-1",
            "title": "מטלת טיוטה",
            "due_date": "2027-01-20T23:59:00+00:00",
            "status": "draft",
        }
    ]

    mock_supabase.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [
        {
            "id": "assign-draft1",
            "course_id": "course-1",
            "title": "מטלת טיוטה",
            "due_date": "2027-01-20T23:59:00+00:00",
            "status": "published",
        }
    ]

    with (
        patch("main.supabase", mock_supabase),
        patch(
            "notification_trigger.urllib.request.urlopen",
            side_effect=urllib.error.URLError("backend-core unreachable"),
        ),
        caplog.at_level(logging.ERROR),
    ):
        res = client.patch(
            "/api/assignments/assign-draft1/publish",
            headers=lecturer_headers,
        )

    assert res.status_code == 200
    assert res.json()["status"] == "published"
    assert any(
        "Notification trigger failed" in rec.message
        for rec in caplog.records
    )


def test_trigger_without_authorization_skips_cleanly(caplog):
    with caplog.at_level(logging.WARNING):
        result = notification_trigger.trigger_assignment_published_notifications(
            course_id="course-1",
            assignment_id="assign-no-auth",
            assignment_title="מטלה ללא טוקן",
            authorization=None,
        )

    assert result == {
        "triggered": False,
        "reason": "missing_authorization",
    }

    assert any(
        "missing Authorization header" in rec.message
        for rec in caplog.records
    )


def test_trigger_default_and_custom_timeout_for_render(monkeypatch):
    monkeypatch.delenv("NOTIFICATION_TRIGGER_TIMEOUT", raising=False)
    assert notification_trigger.get_trigger_timeout_seconds() == 25.0

    captured_timeout = {}
    fake_resp = MagicMock()
    fake_resp.read.return_value = b'{"notifications_created": 2, "emails_sent": 1}'
    fake_cm = MagicMock()
    fake_cm.__enter__.return_value = fake_resp
    fake_cm.__exit__.return_value = False

    def fake_urlopen(req, timeout=None):
        captured_timeout["timeout"] = timeout
        captured_timeout["url"] = req.full_url
        return fake_cm

    with patch("notification_trigger.urllib.request.urlopen", side_effect=fake_urlopen):
        res = notification_trigger.trigger_assignment_published_notifications(
            course_id="course-1",
            assignment_id="assign-render-1",
            assignment_title="מטלת Render",
            authorization="Bearer valid-jwt",
        )

    assert res["triggered"] is True
    assert captured_timeout["timeout"] == 25.0

    monkeypatch.setenv("NOTIFICATION_TRIGGER_TIMEOUT", "40")
    assert notification_trigger.get_trigger_timeout_seconds() == 40.0

    monkeypatch.setenv("NOTIFICATION_TRIGGER_TIMEOUT", "invalid")
    assert notification_trigger.get_trigger_timeout_seconds() == 25.0