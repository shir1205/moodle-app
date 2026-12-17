"""סיפור 3.3: פרטי המטלה וההגשה האמיתיים מ-Supabase (הטבלאות של צוות 2).

המשוב והטיוטה למרצה משתמשים בהוראות המטלה ובקובץ שהסטודנטית הגישה,
במקום טקסט שהודבק ידנית בלבד.
"""
import logging

import httpx

import course_materials
from material_text import extract_text, limit_words

logger = logging.getLogger("backend-ai")

SUBMISSIONS_BUCKET = "submissions"
MAX_SOLUTION_WORDS = 4000
STAFF_ROLES = {"lecturer", "admin"}


def _first(table: str, columns: str, **filters) -> dict | None:
    db = course_materials._db()
    if db is None:
        logger.warning("Supabase is not configured - cannot read %s", table)
        return None
    try:
        query = db.table(table).select(columns)
        for column, value in filters.items():
            query = query.eq(column, value)
        res = query.limit(1).execute()
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not read %s %s: %s", table, filters, error)
        return None
    return res.data[0] if res.data else None


def get_assignment(assignment_id: str) -> dict | None:
    if not assignment_id:
        return None
    return _first(
        "assignments", "id, course_id, title, instructions, max_grade, status", id=assignment_id
    )


def get_submission(submission_id: str) -> dict | None:
    if not submission_id:
        return None
    return _first(
        "submissions", "id, assignment_id, student_id, file_name, file_url", id=submission_id
    )


def find_student_submission(assignment_id: str, student_id: str) -> dict | None:
    if not assignment_id or not student_id:
        return None
    return _first(
        "submissions",
        "id, assignment_id, student_id, file_name, file_url",
        assignment_id=assignment_id,
        student_id=student_id,
    )


def assignment_question(assignment: dict) -> str:
    """השאלה שנשלחת ל-AI: כותרת המטלה וההוראות שלה."""
    title = (assignment.get("title") or "").strip()
    instructions = (assignment.get("instructions") or "").strip()
    return f"{title}\n{instructions}".strip()


def can_use_submission(submission: dict, user: dict) -> bool:
    """סטודנטית רואה רק את ההגשה שלה. מרצה ואדמין רואים כל הגשה."""
    if (user.get("role") or "").lower() in STAFF_ROLES:
        return True
    uid = str(user.get("user_id") or user.get("id") or "")
    return bool(uid) and str(submission.get("student_id") or "") == uid


def _download(submission: dict) -> bytes | None:
    file_url = (submission.get("file_url") or "").strip()
    marker = f"/{SUBMISSIONS_BUCKET}/"
    db = course_materials._db()
    if db is not None and marker in file_url:
        path = file_url.split(marker, 1)[1].split("?", 1)[0]
        try:
            return db.storage.from_(SUBMISSIONS_BUCKET).download(path)
        except Exception as error:  # noqa: BLE001
            logger.warning("Submission storage download failed for %s: %s", submission.get("id"), error)
    if file_url:
        try:
            response = httpx.get(file_url, timeout=course_materials.DOWNLOAD_TIMEOUT, follow_redirects=True)
            response.raise_for_status()
            return response.content
        except Exception as error:  # noqa: BLE001
            logger.warning("Submission HTTP download failed for %s: %s", submission.get("id"), error)
    return None


def submission_text(submission: dict) -> str:
    """הטקסט שבקובץ ההגשה, או מחרוזת ריקה אם אי אפשר לקרוא אותו."""
    data = _download(submission)
    if not data:
        return ""
    name = (submission.get("file_name") or submission.get("file_url") or "").strip()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    return limit_words(extract_text(data, ext), MAX_SOLUTION_WORDS)
