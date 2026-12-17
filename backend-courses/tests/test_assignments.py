from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_create_assignment_as_draft(
    lecturer_headers, mock_course_access
):
    mock_supabase = MagicMock()
    mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [
        {
            "id": "assign-test1234",
            "course_id": "course-1",
            "unit_id": "unit-1",
            "title": "מטלת בדיקה",
            "instructions": "פתרו את השאלות",
            "due_date": "2026-12-15T23:59:00+02:00",
            "max_grade": 100,
            "status": "draft",
            "created_by": "lecturer-michal",
        }
    ]

    with patch("main.supabase", mock_supabase):
        response = client.post(
            "/api/assignments",
            headers=lecturer_headers,
            json={
                "course_id": "course-1",
                "unit_id": "unit-1",
                "title": "מטלת בדיקה",
                "instructions": "פתרו את השאלות",
                "due_date": "2026-12-15T23:59:00+02:00",
                "max_grade": 100,
                "status": "draft",
            },
        )

    assert response.status_code == 201
    assert response.json()["status"] == "draft"

    inserted_data = mock_supabase.table.return_value.insert.call_args.args[0]
    assert inserted_data["title"] == "מטלת בדיקה"
    assert inserted_data["status"] == "draft"
    assert inserted_data["course_id"] == "course-1"
    assert inserted_data["id"]
    assert inserted_data["created_by"] == "lecturer-michal"


def test_create_assignment_with_short_title(
    lecturer_headers, mock_course_access
):
    mock_supabase = MagicMock()

    with patch("main.supabase", mock_supabase):
        response = client.post(
            "/api/assignments",
            headers=lecturer_headers,
            json={
                "course_id": "course-1",
                "unit_id": "unit-1",
                "title": "AB",
                "due_date": "2026-12-15T23:59:00+02:00",
            },
        )

    assert response.status_code == 422
    mock_supabase.table.assert_not_called()


def test_create_assignment_when_database_fails(
    lecturer_headers, mock_course_access
):
    mock_supabase = MagicMock()
    mock_supabase.table.return_value.insert.return_value.execute.side_effect = Exception(
        "Database unavailable"
    )

    with patch("main.supabase", mock_supabase):
        response = client.post(
            "/api/assignments",
            headers=lecturer_headers,
            json={
                "course_id": "course-1",
                "unit_id": "unit-1",
                "title": "מטלת בדיקה",
                "due_date": "2026-12-15T23:59:00+02:00",
            },
        )

    assert response.status_code == 503
    assert response.json()["detail"] == "Unable to save assignment"