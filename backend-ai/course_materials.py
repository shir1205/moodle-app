"""סיפור 7.10: חומרי הקורס האמיתיים שהמרצה העלה, מתוך Supabase.

העוזר קורא את הטבלה course_materials (צוות 2) במקום את קובץ הדמה mock_data.py.
"""
import logging
import os

from supabase import Client, create_client

logger = logging.getLogger("backend-ai")

MAX_MATERIALS = 20
NO_MATERIALS_NOTICE = (
    "שימי לב: המרצה עדיין לא העלה חומרי לימוד לקורס הזה, "
    "ולכן התשובה מבוססת על ידע כללי ולא על חומרי הקורס."
)

_client: Client | None = None


def _db() -> Client | None:
    global _client
    if _client is None:
        url = (os.getenv("SUPABASE_URL") or "").strip()
        key = (os.getenv("SUPABASE_KEY") or "").strip()
        if not url or not key:
            return None
        _client = create_client(url, key)
    return _client


def get_course_materials(course_id: str) -> list[dict]:
    """מחזיר את חומרי הקורס מהטבלה. בכל תקלה מחזיר רשימה ריקה (והעוזר יודיע שאין חומרים)."""
    if not course_id:
        return []
    try:
        db = _db()
        if db is None:
            logger.warning("Supabase is not configured - no course materials")
            return []
        res = (
            db.table("course_materials")
            .select("id, title, description, file_name, file_type, unit_id")
            .eq("course_id", course_id)
            .limit(MAX_MATERIALS)
            .execute()
        )
        return res.data or []
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not read course materials for %s: %s", course_id, error)
        return []


def materials_prompt_block(materials: list[dict]) -> str:
    """בונה את קטע הפרומפט שמציג לג'מיני את חומרי הקורס."""
    lines = []
    for m in materials:
        title = (m.get("title") or m.get("file_name") or "").strip()
        if not title:
            continue
        description = (m.get("description") or "").strip()
        lines.append(f"- {title}: {description}" if description else f"- {title}")
    if not lines:
        return ""
    return (
        "\nחומרי הלימוד שהמרצה העלה לקורס (יש לבסס את התשובה עליהם ולציין באיזה חומר מדובר):\n"
        + "\n".join(lines)
    )
