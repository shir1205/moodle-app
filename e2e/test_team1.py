import os
import time
from playwright.sync_api import Page, expect

BASE = "http://localhost:3000"


def login(page: Page, role: str):
    page.goto(BASE)
    page.locator("#login-email-input").fill(os.environ[f"E2E_{role}_EMAIL"])
    page.locator('input[type="password"]').fill(os.environ[f"E2E_{role}_PASSWORD"])
    page.locator('button[type="submit"]').click()
    expect(page).not_to_have_url(f"{BASE}/", timeout=30000)


def test_student_login(page: Page):
    login(page, "STUDENT")
    page.goto(f"{BASE}/courses")
    expect(page.get_by_role("heading", name="הקורסים שלי")).to_be_visible()
    expect(page.get_by_text("מבני נתונים").first).to_be_visible(timeout=15000)


def test_student_blocked_from_admin(page: Page):
    login(page, "STUDENT")
    page.goto(f"{BASE}/admin/users")
    expect(page.get_by_role("heading", name="אין לך הרשאה לצפות בעמוד זה")).to_be_visible()
    expect(page.get_by_text("Admin Control Hub")).to_have_count(0)


def test_admin_approves_email(page: Page):
    email = f"e2e-{int(time.time())}@example.com"
    login(page, "ADMIN")
    page.goto(f"{BASE}/admin/users")
    cell = page.get_by_role("cell", name=email, exact=True)
    try:
        page.get_by_placeholder("student@example.com", exact=True).fill(email)
        page.get_by_placeholder("ישראל ישראלי", exact=True).fill("E2E Test")
        page.get_by_role("button", name="הוסף / עדכן משתמש מאושר").click()
        expect(cell).to_be_visible(timeout=15000)
        page.reload()
        expect(cell).to_be_visible(timeout=15000)
    finally:
        # מוחקים את מייל הבדיקה, אם נוצר
        page.goto(f"{BASE}/admin/users")
        try:
            expect(cell).to_be_visible(timeout=15000)
        except AssertionError:
            pass
        else:
            row = page.get_by_role("row").filter(has=cell)
            row.get_by_role("button", name="מחק").click()
            page.get_by_role("button", name="כן, למחוק").click()
            expect(cell).to_have_count(0)