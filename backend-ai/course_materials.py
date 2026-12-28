"""סיפור 7.10: חומרי הקורס האמיתיים שהמרצה העלה, מתוך Supabase.

העוזר קורא את הטבלה course_materials (צוות 2) במקום את קובץ הדמה mock_data.py.
"""
import logging
import os

import httpx
from supabase import Client, create_client

from material_text import extract_text, limit_words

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
        # מפתח השירות (אם הוגדר) עוקף RLS כמו ב-backend-courses; אחרת המפתח הרגיל
        key = (
            os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or ""
        ).strip()
        if not url or not key:
            return None
        _client = create_client(url, key)
    return _client


def get_course_materials(course_id: str, limit: int = MAX_MATERIALS) -> list[dict]:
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
            .select("id, title, description, file_name, file_type, file_url, unit_id")
            .eq("course_id", course_id)
            # החומרים החדשים קודם: בלי מיון, בקורס עם יותר מ-20 חומרים קובץ
            # שהמרצה העלתה עכשיו יכול לא להגיע לעוזר בכלל (נמצא בבדיקת E2E)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not read course materials for %s: %s", course_id, error)
        return []


def get_course_units(course_id: str) -> list[dict]:
    """יחידות הלימוד של הקורס לפי הסדר (learning_units). בכל תקלה מחזיר רשימה ריקה."""
    if not course_id:
        return []
    try:
        db = _db()
        if db is None:
            return []
        res = (
            db.table("learning_units")
            .select("id, title, order_index")
            .eq("course_id", course_id)
            .order("order_index")
            .execute()
        )
        return res.data or []
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not read units for %s: %s", course_id, error)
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


# ---------------------------------------------------------------------------
# סיפור 3.2: "הדבק דוגמה מתוך הקורס" – טקסט אמיתי מחומר שהמרצה העלה
# ---------------------------------------------------------------------------
STORAGE_BUCKET = "materials"
DOWNLOAD_TIMEOUT = 8.0


def _storage_path(file_url: str) -> str | None:
    """מחלץ את הנתיב בתוך ה-bucket מתוך ה-URL הציבורי של הקובץ."""
    marker = f"/{STORAGE_BUCKET}/"
    if not file_url or marker not in file_url:
        return None
    return file_url.split(marker, 1)[1].split("?", 1)[0]


def download_material(material: dict) -> bytes | None:
    """מוריד את קובץ החומר: קודם דרך Supabase Storage, ואם לא הצליח – מה-URL הציבורי."""
    file_url = (material.get("file_url") or "").strip()
    path = _storage_path(file_url)
    db = _db()
    if db is not None and path:
        try:
            return db.storage.from_(STORAGE_BUCKET).download(path)
        except Exception as error:  # noqa: BLE001
            logger.warning("Storage download failed for %s: %s", material.get("id"), error)
    if file_url:
        try:
            response = httpx.get(file_url, timeout=DOWNLOAD_TIMEOUT, follow_redirects=True)
            response.raise_for_status()
            return response.content
        except Exception as error:  # noqa: BLE001
            logger.warning("HTTP download failed for %s: %s", material.get("id"), error)
    return None


def material_sample(material: dict) -> dict | None:
    """טקסט לדוגמה מחומר אחד: תוכן הקובץ, ואם אי אפשר – הכותרת והתיאור."""
    title = (material.get("title") or material.get("file_name") or "").strip()
    text = ""
    source = "file"
    data = download_material(material)
    if data:
        text = extract_text(data, material.get("file_type") or "")
    if not text.strip():
        source = "description"
        description = (material.get("description") or "").strip()
        text = f"{title}\n{description}".strip() if description else ""
    if not text.strip():
        return None
    return {
        "material_id": material.get("id"),
        "title": title,
        "text": limit_words(text),
        "source": source,
    }


def get_course_sample(course_id: str, material_id: str | None = None) -> dict | None:
    """מחזיר דוגמה מחומר אמיתי של הקורס, או None כשאין חומר עם טקסט.

    כשנשלח material_id – מתחילים ממנו (כך הכפתור עובר בין החומרים בכל לחיצה).
    """
    materials = get_course_materials(course_id)
    if not materials:
        return None
    if material_id:
        ids = [m.get("id") for m in materials]
        if material_id in ids:
            start = ids.index(material_id)
            materials = materials[start:] + materials[:start]
    for material in materials:
        sample = material_sample(material)
        if sample:
            sample["materials_count"] = len(materials)
            sample["next_material_id"] = _next_id(materials, material.get("id"))
            return sample
    return None


def _next_id(materials: list[dict], current_id: str | None) -> str | None:
    ids = [m.get("id") for m in materials if m.get("id")]
    if len(ids) < 2 or current_id not in ids:
        return None
    return ids[(ids.index(current_id) + 1) % len(ids)]
