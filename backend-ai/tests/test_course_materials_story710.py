"""סיפור 7.10: העוזר עונה לפי חומרי הקורס האמיתיים מ-Supabase.

1. הצ'אט קורא את חומרי הקורס מ-Supabase במקום mock_data.py.
2. כשאין חומרים בקורס, העוזר אומר זאת במפורש.
3. בדיקות לקורס עם חומרים ולקורס בלי חומרים.
"""
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import course_materials
import main
from course_materials import NO_MATERIALS_NOTICE

client = TestClient(main.app)

REAL_MATERIALS = [
    {"id": "mat-1", "title": "הרצאה 3 - מחסניות ותורים", "description": "LIFO ו-FIFO עם דוגמאות"},
    {"id": "mat-2", "title": "תרגול 3", "description": ""},
]


def _ask(course_id: str | None, monkeypatch, materials):
    seen = {}

    def fake_gemini(prompt: str) -> str:
        seen["prompt"] = prompt
        return "מחסנית עובדת לפי LIFO.\n- דוגמה: כפתור חזור בדפדפן"

    monkeypatch.setattr(main, "get_course_materials", lambda cid: materials)
    monkeypatch.setattr(main, "ask_gemini", fake_gemini)
    body = {"message": "מה זו מחסנית?"}
    if course_id:
        body["course_id"] = course_id
    response = client.post("/api/ai/chat", json=body)
    assert response.status_code == 200
    return response.json(), seen["prompt"]


def test_course_with_materials_uses_them_in_prompt(monkeypatch):
    data, prompt = _ask("course-real", monkeypatch, REAL_MATERIALS)
    assert "הרצאה 3 - מחסניות ותורים" in prompt
    assert "LIFO ו-FIFO עם דוגמאות" in prompt
    assert "תרגול 3" in prompt
    assert data["materials_used"] == 2
    assert data["no_materials"] is False
    assert NO_MATERIALS_NOTICE not in data["reply"]


def test_course_without_materials_says_so_explicitly(monkeypatch):
    data, prompt = _ask("course-empty", monkeypatch, [])
    assert data["reply"].startswith(NO_MATERIALS_NOTICE)
    assert data["no_materials"] is True
    assert data["materials_used"] == 0
    assert "חומרי הלימוד שהמרצה העלה" not in prompt


def test_no_course_selected_has_no_notice(monkeypatch):
    data, _ = _ask(None, monkeypatch, [])
    assert NO_MATERIALS_NOTICE not in data["reply"]
    assert data["no_materials"] is False


def test_no_materials_error_is_clean_503_when_ai_is_down(monkeypatch):
    monkeypatch.setattr(main, "get_course_materials", lambda cid: [])
    with patch.object(main, "ask_gemini", side_effect=RuntimeError("503 UNAVAILABLE")):
        response = client.post("/api/ai/chat", json={"message": "שאלה", "course_id": "c-1"})
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail.strip() != ""
    assert "דוגמה 1" not in detail
    assert "התקבלה שאלתך" not in detail


def test_reads_course_materials_table_by_course_id(monkeypatch):
    """הקריאה עצמה הולכת לטבלה course_materials ומסננת לפי course_id."""
    fake_db = MagicMock()
    query = fake_db.table.return_value.select.return_value.eq.return_value.order.return_value.limit.return_value
    query.execute.return_value.data = REAL_MATERIALS
    monkeypatch.setattr(course_materials, "_db", lambda: fake_db)

    result = course_materials.get_course_materials("course-real")

    assert result == REAL_MATERIALS
    fake_db.table.assert_called_once_with("course_materials")
    fake_db.table.return_value.select.return_value.eq.assert_called_once_with(
        "course_id", "course-real"
    )
    # החומרים החדשים ביותר קודם, כדי שקובץ שהועלה עכשיו יגיע לעוזר
    fake_db.table.return_value.select.return_value.eq.return_value.order.assert_called_once_with(
        "created_at", desc=True
    )


def test_database_error_returns_empty_list(monkeypatch):
    def broken_db():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(course_materials, "_db", broken_db)
    assert course_materials.get_course_materials("course-real") == []


def test_mock_data_no_longer_used_for_materials():
    source = open(main.__file__, encoding="utf-8").read()
    assert "get_mock_materials" not in source
