"""רשימת משתמשים מאושרת – דרישת לקוח (פגישת Review 09.12.2026).

רק מי שמופיע בטבלת approved_users יכול להירשם, והתפקיד שלו נלקח מהרשימה.
אדמין מעלה את הרשימה כקובץ CSV עם העמודות: email, full_name, role, course_codes
(קודי קורסים מופרדים ב-; למשל CS101;CS202), או מוסיף משתמש בודד.
"""
import csv
import io
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from admin_router import require_admin, _get_supabase

router = APIRouter(tags=["Approved users"])

APPROVED_ROLES = {"student", "lecturer", "admin"}
REQUIRED_COLUMNS = ("email", "full_name", "role")
MAX_ROWS = 2000
NOT_APPROVED_MESSAGE = "כתובת הדוא״ל אינה ברשימת המשתמשים המורשים. פנו למזכירות המוסד."
LOGIN_NOT_APPROVED_MESSAGE = "החשבון אינו מורשה עוד להיכנס למערכת. פנו למזכירות המוסד."
LIST_UNAVAILABLE_MESSAGE = "לא ניתן לבדוק כרגע את רשימת המשתמשים המורשים. נסו שוב מאוחר יותר."


def approval_required() -> bool:
    """ניתן לכבות זמנית בסביבת פיתוח עם REGISTRATION_REQUIRES_APPROVAL=false."""
    return os.environ.get("REGISTRATION_REQUIRES_APPROVAL", "true").strip().lower() != "false"


def _valid_email(email: str) -> bool:
    return "@" in email and "." in email.split("@")[-1] and " " not in email


def parse_approved_csv(text: str):
    """מחזיר (rows, errors). כל שגיאה כוללת את מספר השורה בקובץ."""
    rows, errors, seen = [], [], set()
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        return [], [f"חסרות עמודות בקובץ: {', '.join(missing)}"]

    for line_no, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        email = row.get("email", "").lower()
        full_name = row.get("full_name", "")
        role = (row.get("role") or "student").lower()
        codes = [c.strip().upper() for c in row.get("course_codes", "").replace("|", ";").split(";") if c.strip()]

        if not _valid_email(email):
            errors.append(f"שורה {line_no}: כתובת דוא״ל לא תקינה")
            continue
        if not full_name:
            errors.append(f"שורה {line_no}: חסר שם מלא")
            continue
        if role not in APPROVED_ROLES:
            errors.append(f"שורה {line_no}: תפקיד לא תקין ({role}). מותר: student, lecturer, admin")
            continue
        if email in seen:
            errors.append(f"שורה {line_no}: הדוא״ל {email} מופיע יותר מפעם אחת")
            continue
        seen.add(email)
        rows.append({"email": email, "full_name": full_name, "role": role, "course_codes": codes})

    if len(rows) > MAX_ROWS:
        errors.append(f"הקובץ גדול מדי (מקסימום {MAX_ROWS} שורות)")
    if not rows and not errors:
        errors.append("הקובץ ריק")
    return rows, errors


def find_approved_user(supabase, email: str):
    """מחזיר את שורת המשתמש המאושר, None אם אינו ברשימה, וזורק 503 אם הרשימה לא זמינה."""
    try:
        res = supabase.table("approved_users").select("*").eq("email", email).limit(1).execute()
    except Exception:
        raise HTTPException(status_code=503, detail=LIST_UNAVAILABLE_MESSAGE)
    return res.data[0] if res.data else None


class ApprovedCsvRequest(BaseModel):
    csv: str


class ApprovedUserCreateRequest(BaseModel):
    email: str
    full_name: str
    role: str = "student"
    course_codes: list[str] = []


@router.post("/admin/approved-users")
def add_approved_user(body: ApprovedUserCreateRequest, current_user: dict = Depends(require_admin)):
    email = body.email.strip().lower()
    full_name = body.full_name.strip()
    role = (body.role or "student").strip().lower()
    codes = [c.strip().upper() for c in (body.course_codes or []) if c.strip()]

    parts = email.split("@")
    if (
        not _valid_email(email)
        or len(parts) != 2
        or not parts[0]
        or parts[1].startswith(".")
        or parts[1].endswith(".")
        or ".." in parts[1]
    ):
        raise HTTPException(status_code=400, detail="כתובת דוא״ל לא תקינה")
    if not full_name:
        raise HTTPException(status_code=400, detail="יש להזין שם מלא")
    if role not in APPROVED_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"תפקיד לא תקין ({role}). מותר: student, lecturer, admin",
        )

    supabase = _get_supabase()
    if not supabase:
        raise HTTPException(status_code=500, detail="חיבור ל-Supabase אינו מוגדר בשרת")

    row = {
        "email": email,
        "full_name": full_name,
        "role": role,
        "course_codes": codes,
    }
    try:
        res = supabase.table("approved_users").upsert(row, on_conflict="email").execute()
    except Exception:
        raise HTTPException(status_code=500, detail="שמירת המשתמש במסד הנתונים נכשלה")

    saved = res.data[0] if res.data else row
    return {"success": True, "approved_user": saved}


@router.post("/admin/approved-users/import")
def import_approved_users(body: ApprovedCsvRequest, current_user: dict = Depends(require_admin)):
    rows, errors = parse_approved_csv(body.csv)
    if errors:
        raise HTTPException(status_code=400, detail={"message": "הקובץ לא נקלט – יש לתקן את השורות", "errors": errors})

    supabase = _get_supabase()
    if not supabase:
        raise HTTPException(status_code=500, detail="חיבור ל-Supabase אינו מוגדר בשרת")
    try:
        supabase.table("approved_users").upsert(rows, on_conflict="email").execute()
    except Exception:
        raise HTTPException(status_code=500, detail="שמירת הרשימה במסד הנתונים נכשלה")
    return {"success": True, "imported": len(rows)}


@router.get("/admin/approved-users")
def list_approved_users(current_user: dict = Depends(require_admin)):
    supabase = _get_supabase()
    if not supabase:
        raise HTTPException(status_code=500, detail="חיבור ל-Supabase אינו מוגדר בשרת")
    try:
        res = supabase.table("approved_users").select("*").order("email").execute()
    except Exception:
        raise HTTPException(status_code=503, detail=LIST_UNAVAILABLE_MESSAGE)
    return {"approved_users": res.data or []}


@router.delete("/admin/approved-users/{email}")
def delete_approved_user(email: str, current_user: dict = Depends(require_admin)):
    supabase = _get_supabase()
    if not supabase:
        raise HTTPException(status_code=500, detail="חיבור ל-Supabase אינו מוגדר בשרת")
    try:
        res = supabase.table("approved_users").delete().eq("email", email.strip().lower()).execute()
    except Exception:
        raise HTTPException(status_code=500, detail="המחיקה נכשלה")
    if not res.data:
        raise HTTPException(status_code=404, detail="המשתמש לא נמצא ברשימה")
    return {"success": True}