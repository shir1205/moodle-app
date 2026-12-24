"""בדיקות E2E של צוות 3 (עוזר AI)."""
import os
import re

import pytest
from playwright.sync_api import Page, expect

BASE = os.getenv("E2E_BASE_URL", "http://localhost:3000")


def env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"חסר משתנה סביבה {name}")
    return value


def creds(role: str):
    return env(f"E2E_{role}_EMAIL"), env(f"E2E_{role}_PASSWORD")


def ui_login(page: Page, role: str) -> None:
    email, password = creds(role)
    page.goto(BASE)
    page.locator("#login-email-input").fill(email)
    page.locator('input[type="password"]').first.fill(password)
    page.locator('form button[type="submit"]').first.click()
    expect(page).not_to_have_url(f"{BASE}/", timeout=60_000)


# בדיקה 1: מרצה מעלה חומר והסטודנט מקבל ממנו סיכום
def test_summary_from_material(page: Page):
    pytest.skip("TODO")


# בדיקה 2: משוב AI על פתרון. הסטודנט מדביק שאלה ופתרון (בלי מטלה, בלי הגשה אמיתית)
def test_ai_feedback(page: Page):
    course_id = env("E2E_COURSE_ID")
    ui_login(page, "STUDENT")

    page.goto(f"{BASE}/ai-assistant?courseId={course_id}&tab=feedback")

    # ההערה שהמשוב אינו ציון רשמי מוצגת עוד לפני הלחיצה
    expect(page.get_by_text("אינו מהווה ציון רשמי").first).to_be_visible(timeout=30_000)

    # בלי מטלה: הנתונים מודבקים בידיים (לא נוגעים בשום הגשה אמיתית)
    page.get_by_placeholder("הדבק כאן את שאלת המטלה...").fill(
        "E2E-כתבי פונקציה רקורסיבית שמחשבת עצרת של מספר n"
    )
    page.get_by_placeholder(re.compile("הדבק כאן את פונקציית הקוד")).fill(
        "def fact(n):\n    return n * fact(n - 1)"
    )
    page.get_by_role("button", name="קבל משוב פדגוגי").click()

    # ה-AI עשוי לקחת כמה שניות
    expect(page.get_by_text("חוזקות בפתרון")).to_be_visible(timeout=90_000)
    expect(page.get_by_text("טעויות ומקרי קצה")).to_be_visible()
    expect(page.get_by_text("הצעות לשיפור וייעול")).to_be_visible()
    # הערת הסיכום מהשרת: "סיכום הערכה: ... אינו מהווה ציון רשמי"
    expect(page.get_by_text("סיכום הערכה")).to_be_visible()


# בדיקה 3: יצירת שאלות תרגול מיחידה
def test_practice_questions(page: Page):
    pytest.skip("TODO")
