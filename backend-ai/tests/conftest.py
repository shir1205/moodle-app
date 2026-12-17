"""הגדרות משותפות לבדיקות של שירות ה-AI.

כל נקודות הקצה של העוזר דורשות JWT, ולכן כברירת מחדל כל בדיקה רצה עם
משתמש מחובר מדומה. בדיקה שבודקת חסימה בלי טוקן מנקה את ה-override בעצמה.
"""
import pytest

import main
from auth_middleware import get_current_user

TEST_USER = {"user_id": "test-user-123", "id": "test-user-123", "role": "student"}


@pytest.fixture(autouse=True)
def _authenticated_user():
    main.app.dependency_overrides[get_current_user] = lambda: TEST_USER
    yield
    main.app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch):
    """הבדיקות לא פונות ל-Supabase האמיתי: כברירת מחדל אין חומרים לקורס."""
    monkeypatch.setattr(main, "get_course_materials", lambda course_id: [])


@pytest.fixture(autouse=True)
def _no_real_supabase_client(monkeypatch):
    """סיפור 3.2: גם הורדת קבצי החומרים לא פונה ל-Supabase האמיתי בבדיקות."""
    import course_materials

    monkeypatch.setattr(course_materials, "_db", lambda: None)
