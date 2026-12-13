from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest

import main
import auth_middleware


TEST_SECRET = "campuscope-isolated-test-secret-235"
LECTURER_ID = "lecturer-michal"


@pytest.fixture
def lecturer_headers(monkeypatch):
    monkeypatch.setattr(
        auth_middleware, "JWT_SECRET", TEST_SECRET
    )

    token = jwt.encode(
        {
            "sub": LECTURER_ID,
            "email": "lecturer@example.test",
            "role": "lecturer",
            "exp": datetime.now(timezone.utc)
            + timedelta(minutes=10),
        },
        TEST_SECRET,
        algorithm="HS256",
    )

    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def mock_course_access(monkeypatch):
    mock_db = MagicMock()

    course_query = MagicMock()
    course_query.select.return_value = course_query
    course_query.eq.return_value = course_query
    course_query.limit.return_value = course_query

    course_query.execute.return_value.data = [
        {
            "id": "course-1",
            "lecturer_id": LECTURER_ID,
        }
    ]

    def table_side_effect(table_name):
        if table_name == "courses":
            return course_query

        raise AssertionError(
            f"Unexpected table: {table_name}"
        )

    mock_db.table.side_effect = table_side_effect

    monkeypatch.setattr(main, "submissions_db", mock_db)

    return mock_db
