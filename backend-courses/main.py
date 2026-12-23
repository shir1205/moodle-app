"""CampuScope Courses & Assignments (Team 2)"""
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from supabase import Client, create_client

load_dotenv()

_CORE_DIR = Path(__file__).resolve().parent.parent / "backend-core"
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

from auth_middleware import get_current_user as get_authenticated_user  # noqa: E402
from notification_trigger import trigger_assignment_published_notifications  # noqa: E402
from rbac import require_roles  # noqa: E402
from event_notifications import notify_grade_published, notify_new_submission  # noqa: E402

logger = logging.getLogger("backend-courses")

ALLOWED_MATERIAL_EXTENSIONS = {"PDF", "DOCX", "PPTX"}
ALLOWED_SUBMISSION_EXTENSIONS = {"PDF", "ZIP", "PY", "JAVA", "CS", "CPP", "SQL", "TXT"}
MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

supabase: Optional[Client] = None
if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
submissions_db = (
    create_client(SUPABASE_URL, service_role_key)
    if SUPABASE_URL and service_role_key
    else None
)

app = FastAPI(title="CampuScope Courses & Assignments")

_cors_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
]
if os.getenv("FRONTEND_URL"):
    _cors_origins.append(os.getenv("FRONTEND_URL").rstrip("/"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def ensure_db():
    if not supabase:
        raise HTTPException(
            status_code=500,
            detail="Supabase credentials are not configured in .env",
        )


def _get_courses_db() -> Client:
    ensure_db()
    return submissions_db or supabase


def _user_id(user: dict) -> str:
    uid = user.get("user_id") or user.get("id") or user.get("sub") or ""
    if not uid:
        raise HTTPException(status_code=401, detail="מזהה משתמש חסר בטוקן.")
    return str(uid)


def _user_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _normalize_course_codes(raw_codes) -> list[str]:
    if not raw_codes:
        return []
    if isinstance(raw_codes, list):
        return [str(c).strip().upper() for c in raw_codes if str(c).strip()]
    if isinstance(raw_codes, str):
        return [
            part.strip().upper()
            for part in raw_codes.replace(";", ",").split(",")
            if part.strip()
        ]
    return []


def _ensure_course_exists(db: Client, course_id: str) -> dict:
    res = db.table("courses").select("*").eq("id", course_id).limit(1).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="הקורס לא נמצא.")
    return res.data[0]


def _is_course_lecturer(db: Client, course: dict, uid: str) -> bool:
    if str(course.get("lecturer_id") or "") == uid:
        return True
    try:
        mem = (
            db.table("course_lecturers")
            .select("lecturer_id")
            .eq("course_id", course["id"])
            .eq("lecturer_id", uid)
            .limit(1)
            .execute()
        )
        return bool(mem.data)
    except Exception:
        return False


def _auto_enroll_from_approved_users(db: Client, user: dict) -> None:
    """
    כאשר למשתמש אין שורות ב-enrollments:
    שולף את השורה שלו מ-approved_users לפי email (אותיות קטנות),
    רושם אותו ל-enrollments לפי course_codes (מדלג ורושם בלוג על קוד שלא קיים),
    ואם תפקידו מרצה ברשימה — משייך אותו כמרצה של הקורס.
    """
    uid = _user_id(user)
    email = str(user.get("email") or "").strip().lower()
    if not email:
        return

    existing_enr = (
        db.table("enrollments").select("course_id").eq("user_id", uid).limit(1).execute()
    )
    if existing_enr.data:
        return

    try:
        approved_res = (
            db.table("approved_users")
            .select("email, role, course_codes")
            .eq("email", email)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        logger.warning("Could not query approved_users for %s: %s", email, exc)
        return

    if not approved_res.data:
        return

    approved_row = approved_res.data[0]
    approved_role = (
        str(approved_row.get("role") or _user_role(user) or "student").strip().lower()
    )
    codes = list(dict.fromkeys(_normalize_course_codes(approved_row.get("course_codes"))))
    if not codes:
        return

    courses_res = db.table("courses").select("id, code, lecturer_id").in_("code", codes).execute()
    found_by_code = {str(c["code"]).strip().upper(): c for c in (courses_res.data or [])}

    for code in codes:
        if code not in found_by_code:
            logger.info("Skipping unknown course_code '%s' for user '%s'", code, email)

    for course in found_by_code.values():
        enr_role = "lecturer" if approved_role in {"lecturer", "ta"} else "student"
        db.table("enrollments").upsert(
            {
                "course_id": course["id"],
                "user_id": uid,
                "role": enr_role,
            },
            on_conflict="course_id,user_id",
        ).execute()

        if enr_role == "lecturer":
            db.table("courses").update({"lecturer_id": uid}).eq("id", course["id"]).execute()


def _verify_course_access(db: Client, course_id: str, user: dict) -> None:
    """סטודנט רואה חומרים ומטלות רק של קורסים שהוא רשום אליהם (אחרת 403)."""
    role = _user_role(user)
    if role == "admin":
        return

    uid = _user_id(user)
    course = _ensure_course_exists(db, course_id)

    if role in {"lecturer", "ta"}:
        if _is_course_lecturer(db, course, uid):
            return
        raise HTTPException(status_code=403, detail="אין לך הרשאה לקורס זה.")

    _auto_enroll_from_approved_users(db, user)
    enr = (
        db.table("enrollments")
        .select("course_id, role")
        .eq("course_id", course_id)
        .eq("user_id", uid)
        .eq("role", "student")
        .limit(1)
        .execute()
    )
    if not enr.data:
        raise HTTPException(status_code=403, detail="אינך רשום לקורס זה.")


@app.get("/health")
def health():
    """Health check - verified by tests/test_integration.py"""
    return {"service": "backend-courses", "status": "ok"}


# =====================================================================
# Stories 7.4 & 7.5: Real Courses, Auto-Enrollment & Course Access (JWT)
# =====================================================================
class CourseCreate(BaseModel):
    institution_id: Optional[str] = None
    code: str = Field(..., min_length=1)
    title: str = Field(..., min_length=2)
    lecturer_id: Optional[str] = None
    semester: str = Field(..., min_length=1)
    description: Optional[str] = ""
    department: Optional[str] = ""


class EnrollmentCreate(BaseModel):
    user_id: Optional[str] = None
    email: Optional[str] = None
    role: str = Field(default="student")


class CourseUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2)
    code: Optional[str] = Field(default=None, min_length=1)
    semester: Optional[str] = None
    description: Optional[str] = None
    department: Optional[str] = None
    lecturer_id: Optional[str] = None


def _resolve_institution_id(db: Client, given: Optional[str]) -> str:
    cleaned = (given or "").strip()
    if cleaned:
        return cleaned
    env_value = (os.getenv("DEFAULT_INSTITUTION_ID") or "").strip()
    if env_value:
        return env_value
    existing = db.table("courses").select("institution_id").limit(1).execute()
    if existing.data and existing.data[0].get("institution_id"):
        return str(existing.data[0]["institution_id"])
    # ערך ברירת המחדל שבו משתמשים הקורסים הקיימים ב-Supabase (טבלת courses)
    return "default-institution"


def _lecturer_names(db: Client, ids) -> dict:
    """מחזיר {user_id: שם מלא} עבור רשימת מזהים (users נמצא באותו Supabase של backend-core)."""
    clean = list({str(i) for i in ids if i})
    if not clean:
        return {}
    try:
        res = db.table("users").select("id, full_name, email").in_("id", clean).execute()
    except Exception as exc:
        logger.warning("Could not resolve user names: %s", exc)
        return {}
    return {
        str(r["id"]): (r.get("full_name") or r.get("email") or "")
        for r in (res.data or [])
    }


def _with_lecturer_names(db: Client, courses: list) -> list:
    names = _lecturer_names(db, [c.get("lecturer_id") for c in courses])
    for course in courses:
        course["lecturer_name"] = names.get(str(course.get("lecturer_id") or ""), "")
    return courses


def _set_course_lecturer(db: Client, course_id: str, new_id: str, old_id: Optional[str] = None) -> None:
    """מעדכן את כל המקומות שבהם נשמר שיוך מרצה: courses, enrollments ו-course_lecturers."""
    db.table("courses").update({"lecturer_id": new_id}).eq("id", course_id).execute()

    if old_id and old_id != new_id:
        for table, column in (("enrollments", "user_id"), ("course_lecturers", "lecturer_id")):
            try:
                query = db.table(table).delete().eq("course_id", course_id).eq(column, old_id)
                if table == "enrollments":
                    query = query.eq("role", "lecturer")
                query.execute()
            except Exception as exc:
                logger.warning("Could not clean %s for old lecturer %s: %s", table, old_id, exc)

    db.table("enrollments").upsert(
        {"course_id": course_id, "user_id": new_id, "role": "lecturer"},
        on_conflict="course_id,user_id",
    ).execute()
    try:
        existing = (
            db.table("course_lecturers")
            .select("lecturer_id")
            .eq("course_id", course_id)
            .eq("lecturer_id", new_id)
            .limit(1)
            .execute()
        )
        if not existing.data:
            db.table("course_lecturers").insert(
                {"course_id": course_id, "lecturer_id": new_id}
            ).execute()
    except Exception as exc:
        logger.warning("Could not write course_lecturers for %s: %s", course_id, exc)


def _with_course_stats(db: Client, courses: list, role: str, uid: str) -> list:
    """ליקוי 3: מוסיף לכל קורס מונים אמיתיים (יחידות, חומרים, ולסטודנט גם התקדמות)."""
    ids = [c["id"] for c in courses]
    if not ids:
        return courses

    def rows(table: str, columns: str) -> list:
        return db.table(table).select(columns).in_("course_id", ids).execute().data or []

    try:
        units = rows("learning_units", "id, course_id")
        materials = rows("course_materials", "id, course_id")
        published, submitted = [], set()
        if role == "student":
            published = [a for a in rows("assignments", "id, course_id, status") if a.get("status") == "published"]
            if published:
                subs = (
                    db.table("submissions")
                    .select("assignment_id")
                    .eq("student_id", uid)
                    .in_("assignment_id", [a["id"] for a in published])
                    .execute()
                )
                submitted = {s["assignment_id"] for s in (subs.data or [])}
    except Exception as exc:
        logger.warning("Could not compute course stats: %s", exc)
        return courses

    for course in courses:
        cid = course["id"]
        course["units_count"] = sum(1 for u in units if u.get("course_id") == cid)
        course["materials_count"] = sum(1 for x in materials if x.get("course_id") == cid)
        if role == "student":
            own = [a for a in published if a.get("course_id") == cid]
            done = sum(1 for a in own if a["id"] in submitted)
            course["progress_percent"] = round(100 * done / len(own)) if own else 0
    return courses


@app.get("/api/courses")
def list_courses(user: dict = Depends(get_authenticated_user)):
    db = _get_courses_db()
    uid = _user_id(user)
    role = _user_role(user)

    try:
        if role == "admin":
            res = db.table("courses").select("*").order("created_at", desc=False).execute()
            return _with_course_stats(db, _with_lecturer_names(db, res.data or []), role, uid)

        _auto_enroll_from_approved_users(db, user)

        if role in {"lecturer", "ta"}:
            ids = set()
            own = db.table("courses").select("id").eq("lecturer_id", uid).execute()
            ids.update(r["id"] for r in (own.data or []))
            try:
                extra = (
                    db.table("course_lecturers").select("course_id").eq("lecturer_id", uid).execute()
                )
                ids.update(r["course_id"] for r in (extra.data or []))
            except Exception:
                pass
            if not ids:
                return []
            res = db.table("courses").select("*").in_("id", list(ids)).execute()
            return _with_course_stats(db, _with_lecturer_names(db, res.data or []), role, uid)

        enr_res = (
            db.table("enrollments")
            .select("course_id")
            .eq("user_id", uid)
            .eq("role", "student")
            .execute()
        )
        course_ids = [r["course_id"] for r in (enr_res.data or []) if r.get("course_id")]
        if not course_ids:
            return []

        courses_res = db.table("courses").select("*").in_("id", course_ids).execute()
        return _with_course_stats(db, _with_lecturer_names(db, courses_res.data or []), role, uid)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="לא ניתן לטעון את רשימת הקורסים כרגע.",
        ) from exc


@app.get("/api/courses/{course_id}")
def get_course(course_id: str, user: dict = Depends(get_authenticated_user)):
    db = _get_courses_db()
    _verify_course_access(db, course_id, user)
    course = _ensure_course_exists(db, course_id)
    return _with_lecturer_names(db, [course])[0]


@app.post("/api/courses", status_code=201)
def create_course(body: CourseCreate, user: dict = Depends(get_authenticated_user)):
    db = _get_courses_db()
    role = _user_role(user)
    if role not in {"lecturer", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="רק מרצה או מנהל מערכת יכולים ליצור קורס.",
        )

    uid = _user_id(user)
    # מרצה יוצר קורס רק לעצמו; אדמין בוחר מרצה אחראי
    lecturer_id = (body.lecturer_id or uid) if role == "admin" else uid
    payload = body.model_dump()
    payload["id"] = f"course-{uuid.uuid4().hex[:8]}"
    payload["code"] = body.code.strip().upper()
    payload["title"] = body.title.strip()
    payload["lecturer_id"] = lecturer_id
    payload["institution_id"] = _resolve_institution_id(db, body.institution_id)

    try:
        res = db.table("courses").insert(payload).execute()
        created = res.data[0] if res.data else payload
        _set_course_lecturer(db, created["id"], lecturer_id)
        return _with_lecturer_names(db, [created])[0]
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("create_course failed: %s", exc)
        raise HTTPException(status_code=503, detail="שמירת הקורס נכשלה.") from exc


@app.patch("/api/courses/{course_id}")
def update_course(
    course_id: str,
    body: CourseUpdate,
    user: dict = Depends(get_authenticated_user),
):
    """עריכת פרטי קורס ושינוי מרצה אחראי - מנהל מערכת בלבד."""
    db = _get_courses_db()
    if _user_role(user) != "admin":
        raise HTTPException(status_code=403, detail="רק מנהל מערכת יכול לערוך קורס.")

    course = _ensure_course_exists(db, course_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    new_lecturer = changes.pop("lecturer_id", None)
    if "code" in changes:
        changes["code"] = changes["code"].strip().upper()
    if "title" in changes:
        changes["title"] = changes["title"].strip()

    try:
        if new_lecturer:
            lec = db.table("users").select("id, role").eq("id", new_lecturer).limit(1).execute()
            if not lec.data:
                raise HTTPException(status_code=404, detail="המרצה שנבחר לא נמצא.")
            if str(lec.data[0].get("role") or "").lower() not in {"lecturer", "admin"}:
                raise HTTPException(status_code=400, detail="המשתמש שנבחר אינו מרצה.")

        if changes:
            db.table("courses").update(changes).eq("id", course_id).execute()
        if new_lecturer and new_lecturer != course.get("lecturer_id"):
            _set_course_lecturer(db, course_id, new_lecturer, course.get("lecturer_id"))

        return _with_lecturer_names(db, [_ensure_course_exists(db, course_id)])[0]
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("update_course failed: %s", exc)
        raise HTTPException(status_code=503, detail="עדכון הקורס נכשל.") from exc


@app.get("/api/courses/{course_id}/students")
def list_course_students(course_id: str, user: dict = Depends(get_authenticated_user)):
    """רשימת הסטודנטים הרשומים לקורס - למרצה/מתרגל של הקורס ולאדמין."""
    db = _get_courses_db()
    course = _ensure_course_exists(db, course_id)
    role = _user_role(user)
    if role not in {"lecturer", "ta", "admin"}:
        raise HTTPException(status_code=403, detail="אין הרשאה לצפות ברשימת הסטודנטים.")
    if role != "admin" and not _is_course_lecturer(db, course, _user_id(user)):
        raise HTTPException(status_code=403, detail="אין לך הרשאה לקורס זה.")

    try:
        enr = (
            db.table("enrollments")
            .select("user_id")
            .eq("course_id", course_id)
            .eq("role", "student")
            .execute()
        )
        ids = [str(r["user_id"]) for r in (enr.data or []) if r.get("user_id")]
        if not ids:
            return []
        users = db.table("users").select("id, email, full_name").in_("id", ids).execute()
        by_id = {str(u["id"]): u for u in (users.data or [])}
        return [
            {
                "id": i,
                "email": by_id.get(i, {}).get("email", ""),
                "full_name": by_id.get(i, {}).get("full_name")
                or by_id.get(i, {}).get("email")
                or i,
            }
            for i in ids
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="טעינת רשימת הסטודנטים נכשלה.") from exc


@app.post("/api/courses/{course_id}/enrollments", status_code=201)
def add_course_student(
    course_id: str,
    body: EnrollmentCreate,
    user: dict = Depends(get_authenticated_user),
):
    db = _get_courses_db()
    course = _ensure_course_exists(db, course_id)
    uid = _user_id(user)
    role = _user_role(user)

    if role != "admin" and not _is_course_lecturer(db, course, uid):
        raise HTTPException(
            status_code=403,
            detail="רק מרצה המשויך לקורס יכול להוסיף סטודנט.",
        )

    if body.role.strip().lower() != "student":
        raise HTTPException(
            status_code=400,
            detail="ניתן להוסיף לקורס משתמש בתפקיד student.",
        )

    target_id = (body.user_id or "").strip()
    email = (body.email or "").strip().lower()
    if not target_id and email:
        found = db.table("users").select("id, role").eq("email", email).limit(1).execute()
        if not found.data:
            raise HTTPException(status_code=404, detail="לא נמצא משתמש עם כתובת האימייל הזו.")
        if str(found.data[0].get("role") or "student").lower() != "student":
            raise HTTPException(status_code=400, detail="ניתן להוסיף לקורס רק משתמש בתפקיד סטודנט.")
        target_id = str(found.data[0]["id"])
    if not target_id:
        raise HTTPException(status_code=400, detail="יש לספק מזהה משתמש או אימייל.")

    record = {
        "course_id": course_id,
        "user_id": target_id,
        "role": "student",
    }
    try:
        res = db.table("enrollments").upsert(record, on_conflict="course_id,user_id").execute()
        return res.data[0] if res.data else record
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="הוספת הסטודנט לקורס נכשלה.",
        ) from exc


@app.delete("/api/courses/{course_id}/enrollments/{student_user_id}", status_code=204)
def remove_course_student(
    course_id: str,
    student_user_id: str,
    user: dict = Depends(get_authenticated_user),
):
    db = _get_courses_db()
    course = _ensure_course_exists(db, course_id)
    uid = _user_id(user)
    role = _user_role(user)

    if role != "admin" and not _is_course_lecturer(db, course, uid):
        raise HTTPException(
            status_code=403,
            detail="רק מרצה המשויך לקורס יכול להסיר סטודנט.",
        )

    try:
        (
            db.table("enrollments")
            .delete()
            .eq("course_id", course_id)
            .eq("user_id", student_user_id)
            .eq("role", "student")
            .execute()
        )
        return None
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="הסרת הסטודנט מהקורס נכשלה.",
        ) from exc


@app.get("/api/users/{user_id}/courses")
def get_user_course_assignments(user_id: str, user: dict = Depends(get_authenticated_user)):
    """לאדמין: באילו קורסים המשתמש רשום כסטודנט ובאילו הוא מרצה (לחלון השיוך)."""
    if _user_role(user) != "admin":
        raise HTTPException(status_code=403, detail="רק מנהל מערכת יכול לצפות בשיוכי משתמש.")
    db = _get_courses_db()
    try:
        enrollments = db.table("enrollments").select("course_id, role").eq("user_id", user_id).execute().data or []
        student_ids = sorted(
            {r["course_id"] for r in enrollments if str(r.get("role") or "").lower() == "student"}
        )
        lecturer_ids = {
            c["id"] for c in (db.table("courses").select("id").eq("lecturer_id", user_id).execute().data or [])
        }
        try:
            extra = db.table("course_lecturers").select("course_id").eq("lecturer_id", user_id).execute().data or []
            lecturer_ids.update(r["course_id"] for r in extra)
        except Exception:
            pass
        return {"student_course_ids": student_ids, "lecturer_course_ids": sorted(lecturer_ids)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="טעינת שיוכי המשתמש נכשלה.") from exc


# ==========================================
# Story 19: Learning Units API (Tasks 107)
# ==========================================
class LearningUnitCreate(BaseModel):
    course_id: str
    title: str = Field(..., min_length=1)
    description: Optional[str] = ""
    order_index: int = 1



def ensure_course_management_access(course_id: str, user: dict):
    role = _user_role(user)

    if role not in {"lecturer", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="אין הרשאה לניהול הקורס.",
        )

    _verify_course_access(_get_courses_db(), course_id, user)

@app.post("/api/units", status_code=201)
def create_learning_unit(
    unit: LearningUnitCreate,
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    ensure_db()
    ensure_course_management_access(unit.course_id, user)

    # ליקוי 4: כותרת יחידה היא ייחודית בתוך הקורס (בכל שבוע)
    try:
        existing_units = (
            supabase.table("learning_units")
            .select("id, title")
            .eq("course_id", unit.course_id)
            .execute()
            .data
        )
        if isinstance(existing_units, list) and any(
            str(u.get("title", "")).strip().lower() == unit.title.strip().lower()
            for u in existing_units
        ):
            raise HTTPException(
                status_code=409,
                detail="יחידת לימוד בשם הזה כבר קיימת בקורס.",
            )
    except HTTPException:
        raise
    except Exception as exc:  # הבדיקה היא הגנה בלבד - לא חוסמת יצירה אם נכשלה
        logger.warning("Duplicate unit check skipped: %s", exc)

    payload = unit.model_dump()
    payload["id"] = f"unit-{uuid.uuid4().hex[:8]}"
    res = supabase.table("learning_units").insert(payload).execute()
    return res.data[0]


@app.delete("/api/units/{unit_id}", status_code=204)
def delete_learning_unit(
    unit_id: str,
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    """מחיקת יחידת לימוד (כולל החומרים שבה). מטלות שהיו משויכות אליה נשארות, בלי שיוך ליחידה."""
    ensure_db()
    db = _get_courses_db()
    found = db.table("learning_units").select("id, course_id").eq("id", unit_id).limit(1).execute()
    if not found.data:
        raise HTTPException(status_code=404, detail="יחידת הלימוד לא נמצאה.")
    ensure_course_management_access(found.data[0]["course_id"], user)

    try:
        db.table("course_materials").delete().eq("unit_id", unit_id).execute()
        db.table("assignments").update({"unit_id": None}).eq("unit_id", unit_id).execute()
        db.table("learning_units").delete().eq("id", unit_id).execute()
        return None
    except Exception as exc:
        logger.error("delete_learning_unit failed: %s", exc)
        raise HTTPException(status_code=503, detail="מחיקת יחידת הלימוד נכשלה.") from exc


@app.get("/api/courses/{course_id}/units")
def get_course_units(
    course_id: str,
    user: dict = Depends(
        require_roles("student", "lecturer", "admin")
    ),
):
    ensure_db()
    _verify_course_access(_get_courses_db(), course_id, user)

    res = (
        supabase.table("learning_units")
        .select("*")
        .eq("course_id", course_id)
        .order("order_index", desc=False)
        .execute()
    )
    return res.data


# ========================================================
# Story 20: Course Materials Upload & Fetch (Tasks 109, 110)
# ========================================================
@app.post("/api/courses/{course_id}/materials", status_code=201)
async def upload_course_material(
    course_id: str,
    unit_id: str = Form(...),
    title: str = Form(...),
    description: str = Form(""),
    file: UploadFile = File(...),
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    ensure_db()
    ensure_course_management_access(course_id, user)
    uploaded_by = user["user_id"]

    allowed_exts = {".pdf", ".docx", ".pptx"}
    file_ext = os.path.splitext(file.filename or "")[1].lower()
    if file_ext not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail="פורמט קובץ לא נתמך (מותר PDF/DOCX/PPTX)",
        )

    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="גודל הקובץ חורג מהמותר (מקסימום 20MB)",
        )

    safe_filename = f"{int(time.time())}_{uuid.uuid4().hex[:8]}{file_ext}"
    storage_path = f"{course_id}/{unit_id}/{safe_filename}"

    storage = supabase.storage
    try:
        storage.from_("materials").upload(
            storage_path,
            file_bytes,
            {"content-type": file.content_type or "application/octet-stream"},
        )
    except Exception as exc:
        logger.error("Material upload to storage failed: %s", exc)
        raise HTTPException(status_code=503, detail="העלאת הקובץ לאחסון נכשלה.") from exc

    public_url = storage.from_("materials").get_public_url(storage_path)

    record = {
        "id": f"mat-{uuid.uuid4().hex[:8]}",
        "course_id": course_id,
        "unit_id": unit_id,
        "title": title,
        "description": description,
        "file_name": file.filename,
        "file_type": file_ext.replace(".", "").upper(),
        "file_url": public_url,
        "uploaded_by": uploaded_by,
    }
    res = supabase.table("course_materials").insert(record).execute()
    return res.data[0] if res.data else record


@app.get("/api/courses/{course_id}/materials")
def get_course_materials(course_id: str, user: dict = Depends(get_authenticated_user)):
    ensure_db()
    _verify_course_access(_get_courses_db(), course_id, user)
    res = (
        supabase.table("course_materials")
        .select("*")
        .eq("course_id", course_id)
        .order("created_at", desc=False)
        .execute()
    )
    return res.data


class CourseMaterialUpdate(BaseModel):
    title: str = Field(min_length=1)
    description: Optional[str] = None


def require_course_lecturer(
    course_id: str,
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    """מרצה המשויך לקורס (courses.lecturer_id או course_lecturers) או אדמין."""
    db = _get_courses_db()
    if _user_role(user) == "admin":
        return
    course = _ensure_course_exists(db, course_id)
    if not _is_course_lecturer(db, course, _user_id(user)):
        raise HTTPException(
            status_code=403,
            detail="רק מרצה המשויך לקורס יכול לערוך או למחוק חומרי לימוד.",
        )


@app.patch("/api/courses/{course_id}/materials/{material_id}")
def update_course_material(
    course_id: str,
    material_id: str,
    body: CourseMaterialUpdate,
    _access: None = Depends(require_course_lecturer),
):
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="יש להזין שם לחומר הלימוד.")

    changes = body.model_dump(exclude_unset=True)
    changes["title"] = title

    result = (
        _get_courses_db().table("course_materials")
        .update(changes)
        .eq("course_id", course_id)
        .eq("id", material_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="חומר הלימוד לא נמצא בקורס.")

    return result.data[0]


@app.delete("/api/courses/{course_id}/materials/{material_id}", status_code=204)
def delete_course_material(
    course_id: str,
    material_id: str,
    _access: None = Depends(require_course_lecturer),
):
    result = (
        _get_courses_db().table("course_materials")
        .delete()
        .eq("course_id", course_id)
        .eq("id", material_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="חומר הלימוד לא נמצא בקורס.")


# =====================================================================
# Stories 22 & 25: Draft Assignments & Active Fetch (Tasks 113, 115)
# =====================================================================
def _normalize_formats(formats: list) -> list:
    """סיומות בפורמט אחיד (‎.pdf), בלי כפילויות, ורק מתוך מה שהשרת מקבל."""
    clean = list(dict.fromkeys("." + str(f).strip().lower().lstrip(".") for f in formats))
    if not clean or any(f[1:].upper() not in ALLOWED_SUBMISSION_EXTENSIONS for f in clean):
        raise HTTPException(status_code=400, detail="יש לבחור לפחות סוג קובץ אחד מתוך הסוגים הנתמכים.")
    return clean


class AssignmentCreate(BaseModel):
    allowed_formats: list[str] = Field(default_factory=lambda: [".pdf", ".zip"])
    course_id: str
    unit_id: Optional[str] = None
    title: str = Field(..., min_length=3)
    instructions: Optional[str] = ""
    due_date: datetime
    max_grade: int = Field(default=100, ge=1)
    status: str = Field(default="draft")


@app.post("/api/assignments", status_code=201)
def create_assignment(
    assignment: AssignmentCreate,
    background_tasks: BackgroundTasks,
    user: dict = Depends(require_roles("lecturer", "admin")),
    authorization: Optional[str] = Header(default=None),
):
    ensure_db()
    ensure_course_management_access(assignment.course_id, user)

    normalized_status = assignment.status.lower()
    if normalized_status not in {"draft", "published"}:
        raise HTTPException(
            status_code=400,
            detail="סטטוס לא תקין. יש לבחור draft או published.",
        )

    now_utc = datetime.now(timezone.utc)
    due_utc = (
        assignment.due_date
        if assignment.due_date.tzinfo
        else assignment.due_date.replace(tzinfo=timezone.utc)
    )

    if normalized_status == "published" and due_utc <= now_utc:
        raise HTTPException(
            status_code=400,
            detail="לא ניתן לפרסם מטלה שתאריך ההגשה שלה כבר עבר.",
        )

    payload = assignment.model_dump()
    payload["allowed_formats"] = _normalize_formats(assignment.allowed_formats)
    payload["id"] = f"assign-{uuid.uuid4().hex[:8]}"
    payload["status"] = normalized_status
    payload["due_date"] = due_utc.isoformat()
    payload["created_by"] = user["user_id"]

    try:
        res = supabase.table("assignments").insert(payload).execute()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to save assignment") from exc

    created = res.data[0]
    if normalized_status == "published":
        background_tasks.add_task(
            trigger_assignment_published_notifications,
            course_id=created.get("course_id", payload["course_id"]),
            assignment_id=created.get("id", payload["id"]),
            assignment_title=created.get("title", payload["title"]),
            due_date=created.get("due_date", payload["due_date"]),
            authorization=authorization,
        )
    return created


@app.patch("/api/assignments/{assignment_id}/publish")
def publish_draft_assignment(
    assignment_id: str,
    background_tasks: BackgroundTasks,
    user: dict = Depends(require_roles("lecturer", "admin")),
    authorization: Optional[str] = Header(default=None),
):
    ensure_db()

    existing = supabase.table("assignments").select("*").eq("id", assignment_id).execute()

    if not existing.data:
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה.")

    ensure_course_management_access(
        existing.data[0]["course_id"],
        user,
    )

    due_utc = datetime.fromisoformat(existing.data[0]["due_date"].replace("Z", "+00:00"))
    if due_utc <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="לא ניתן לפרסם מטלה שתאריך היעד שלה בעבר.",
        )

    res = (
        supabase.table("assignments")
        .update({"status": "published"})
        .eq("id", assignment_id)
        .execute()
    )
    published = res.data[0]
    background_tasks.add_task(
        trigger_assignment_published_notifications,
        course_id=published.get("course_id", existing.data[0].get("course_id", "")),
        assignment_id=published.get("id", assignment_id),
        assignment_title=published.get("title", existing.data[0].get("title", "")),
        due_date=published.get("due_date", existing.data[0].get("due_date")),
        authorization=authorization,
    )
    return published


def _attach_submission_info(db: Client, assignments: list, role: str, uid: str) -> None:
    """מוסיף לכל מטלה: submission_count (צוות) / my_submission + my_grade (סטודנט)."""
    for a in assignments:
        a["submission_count"] = 0
        a["my_submission"] = None
        a["my_grade"] = None
    ids = [a["id"] for a in assignments]
    if not ids:
        return
    try:
        query = (
            db.table("submissions")
            .select("id, assignment_id, student_id, file_name, submitted_at")
            .in_("assignment_id", ids)
        )
        if role == "student":
            query = query.eq("student_id", uid)
        rows = query.execute().data or []
        by_id = {a["id"]: a for a in assignments}
        for row in rows:
            target = by_id.get(row["assignment_id"])
            if not target:
                continue
            target["submission_count"] += 1
            if role == "student":
                target["my_submission"] = row
        if role == "student" and rows:
            grades = (
                db.table("submission_grades")
                .select("submission_id, grade")
                .in_("submission_id", [r["id"] for r in rows])
                .not_.is_("published_at", "null")
                .execute()
                .data
                or []
            )
            grade_by_sub = {g["submission_id"]: g["grade"] for g in grades}
            for row in rows:
                target = by_id.get(row["assignment_id"])
                if target:
                    target["my_grade"] = grade_by_sub.get(row["id"])
    except Exception as exc:
        logger.warning("Could not attach submission info: %s", exc)


@app.get("/api/courses/{course_id}/assignments")
def get_course_assignments(
    course_id: str,
    user: dict = Depends(
        require_roles("student", "lecturer", "admin")
    ),
):
    ensure_db()
    db = _get_courses_db()
    _verify_course_access(db, course_id, user)

    role = _user_role(user)
    query = supabase.table("assignments").select("*").eq("course_id", course_id)

    # Students only see published assignments
    if role == "student":
        query = query.eq("status", "published")

    assignments = query.order("due_date", desc=False).execute().data or []
    _attach_submission_info(db, assignments, role, _user_id(user))
    return assignments


def _get_assignment_or_404(db: Client, assignment_id: str) -> dict:
    res = db.table("assignments").select("*").eq("id", assignment_id).limit(1).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה.")
    return res.data[0]


def _parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@app.get("/api/assignments/{assignment_id}")
def get_assignment(
    assignment_id: str,
    user: dict = Depends(require_roles("student", "lecturer", "admin")),
):
    ensure_db()
    db = _get_courses_db()
    assignment = _get_assignment_or_404(db, assignment_id)
    _verify_course_access(db, assignment["course_id"], user)
    if _user_role(user) == "student" and assignment["status"] != "published":
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה.")
    return assignment


class AssignmentUpdate(BaseModel):
    unit_id: Optional[str] = None
    title: Optional[str] = Field(default=None, min_length=3)
    instructions: Optional[str] = None
    due_date: Optional[datetime] = None
    max_grade: Optional[int] = Field(default=None, ge=1)
    status: Optional[str] = None
    allowed_formats: Optional[list[str]] = None


@app.patch("/api/assignments/{assignment_id}")
def update_assignment(
    assignment_id: str,
    body: AssignmentUpdate,
    background_tasks: BackgroundTasks,
    user: dict = Depends(require_roles("lecturer", "admin")),
    authorization: Optional[str] = Header(default=None),
):
    ensure_db()
    db = _get_courses_db()
    existing = _get_assignment_or_404(db, assignment_id)
    ensure_course_management_access(existing["course_id"], user)

    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "title" in changes:
        changes["title"] = changes["title"].strip()
    if "allowed_formats" in changes:
        changes["allowed_formats"] = _normalize_formats(changes["allowed_formats"])

    becoming_published = False
    if "status" in changes:
        new_status = changes["status"].lower()
        if new_status not in {"draft", "published"}:
            raise HTTPException(status_code=400, detail="סטטוס לא תקין. יש לבחור draft או published.")
        if existing["status"] == "published" and new_status == "draft":
            raise HTTPException(status_code=400, detail="לא ניתן להחזיר מטלה שפורסמה למצב טיוטה.")
        changes["status"] = new_status
        becoming_published = new_status == "published" and existing["status"] != "published"

    if "due_date" in changes:
        changes["due_date"] = _parse_iso(changes["due_date"].isoformat()).isoformat()

    effective_due = _parse_iso(changes.get("due_date") or existing["due_date"])
    if becoming_published and effective_due <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="לא ניתן לפרסם מטלה שתאריך ההגשה שלה כבר עבר.",
        )

    # ליקוי 6: אם כבר פורסם ציון, לא פותחים מחדש את חלון ההגשה
    if "due_date" in changes and effective_due > datetime.now(timezone.utc) >= _parse_iso(existing["due_date"]):
        subs = db.table("submissions").select("id").eq("assignment_id", assignment_id).execute().data or []
        if subs and (
            db.table("submission_grades")
            .select("submission_id")
            .in_("submission_id", [s["id"] for s in subs])
            .not_.is_("published_at", "null")
            .execute()
            .data
        ):
            raise HTTPException(status_code=409, detail="לא ניתן להאריך את מועד ההגשה אחרי שפורסמו ציונים.")

    if not changes:
        return existing

    res = db.table("assignments").update(changes).eq("id", assignment_id).execute()
    updated = res.data[0] if res.data else {**existing, **changes}
    if becoming_published:
        background_tasks.add_task(
            trigger_assignment_published_notifications,
            course_id=updated.get("course_id", existing["course_id"]),
            assignment_id=updated.get("id", assignment_id),
            assignment_title=updated.get("title", existing.get("title", "")),
            due_date=updated.get("due_date", existing.get("due_date")),
            authorization=authorization,
        )
    return updated


@app.delete("/api/assignments/{assignment_id}", status_code=204)
def delete_assignment(
    assignment_id: str,
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    ensure_db()
    db = _get_courses_db()
    existing = _get_assignment_or_404(db, assignment_id)
    ensure_course_management_access(existing["course_id"], user)

    try:
        subs = db.table("submissions").select("id").eq("assignment_id", assignment_id).execute()
        sub_ids = [s["id"] for s in (subs.data or [])]
        if sub_ids:
            db.table("submission_grades").delete().in_("submission_id", sub_ids).execute()
            db.table("submissions").delete().in_("id", sub_ids).execute()
        db.table("assignments").delete().eq("id", assignment_id).execute()
        return None
    except Exception as exc:
        logger.error("delete_assignment failed: %s", exc)
        raise HTTPException(status_code=503, detail="מחיקת המטלה נכשלה.") from exc


# =====================================================================
# Story 26: Submit & Replace Solution Before Deadline (Task 118)
# =====================================================================
@app.post("/api/assignments/{assignment_id}/submit", status_code=201)
def submit_or_replace_solution(
    assignment_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    user: dict = Depends(get_authenticated_user),
):
    ensure_db()
    deadline_check_started = time.perf_counter()
    assign_res = (
        supabase.table("assignments")
        .select("status, due_date, course_id, allowed_formats")
        .eq("id", assignment_id)
        .execute()
    )
    print(f"[deadline-query] {(time.perf_counter() - deadline_check_started) * 1000:.1f} ms", flush=True)
    if not assign_res.data:
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה.")

    assignment = assign_res.data[0]
    if _user_role(user) != "admin":
        # סטודנט יכול להגיש רק לקורס שהוא רשום אליו
        _verify_course_access(_get_courses_db(), assignment["course_id"], user)
    if assignment["status"].lower() != "published":
        raise HTTPException(
            status_code=400,
            detail="לא ניתן להגיש פתרון למטלה שנמצאת במצב טיוטה.",
        )

    now_utc = datetime.now(timezone.utc)
    due_utc = datetime.fromisoformat(assignment["due_date"].replace("Z", "+00:00"))

    deadline_passed = now_utc > due_utc
    elapsed_ms = (time.perf_counter() - deadline_check_started) * 1000
    print(f"[deadline-check] {elapsed_ms:.1f} ms", flush=True)
    if deadline_passed:
        raise HTTPException(
            status_code=403,
            detail="מועד ההגשה חלף. אזור ההעלאה ננעל.",
        )

    safe_name = file.filename or "submission.bin"
    ext = safe_name.split(".")[-1].upper() if "." in safe_name else ""
    if ext not in ALLOWED_SUBMISSION_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"סוג קובץ לא מורשה להגשה: {ext}",
        )
    allowed = assignment.get("allowed_formats")
    if allowed and f".{ext.lower()}" not in [f.lower() for f in allowed]:
        raise HTTPException(
            status_code=400,
            detail=f"במטלה זו אפשר להגיש רק: {', '.join(allowed)}",
        )

    if submissions_db is None:
        raise HTTPException(
            status_code=503,
            detail="שמירת הגשות אינה זמינה כרגע.",
        )

    content = file.file.read()
    storage_path = f"{assignment_id}/{user['user_id']}/{uuid.uuid4().hex}.{ext.lower()}"
    submissions_db.storage.from_("submissions").upload(
        path=storage_path,
        file=content,
        file_options={"content-type": file.content_type or "application/octet-stream"},
    )
    # נשמר כנתיב מזהה בלבד; ההורדה עצמה דרך קישור חתום (ליקוי 5)
    public_url = submissions_db.storage.from_("submissions").get_public_url(storage_path)

    res = submissions_db.rpc(
        "save_assignment_submission",
        {
            "p_assignment_id": assignment_id,
            "p_student_id": user["user_id"],
            "p_file_name": safe_name,
            "p_file_url": public_url,
            "p_submitted_at": now_utc.isoformat(),
        },
    ).execute()
    background_tasks.add_task(notify_new_submission, submissions_db, assignment_id)
    return res.data[0]


def require_grading_access(
    submission_id: str,
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    if submissions_db is None:
        raise HTTPException(status_code=503, detail="שירות הציונים אינו זמין כרגע.")

    submission = (
        submissions_db.table("submissions")
        .select("assignment_id")
        .eq("id", submission_id)
        .limit(1)
        .execute()
    )
    if not submission.data or submission.data[0]["assignment_id"] is None:
        raise HTTPException(status_code=404, detail="ההגשה לא נמצאה.")

    assignment = (
        submissions_db.table("assignments")
        .select("course_id, max_grade, due_date")
        .eq("id", submission.data[0]["assignment_id"])
        .limit(1)
        .execute()
    )
    if not assignment.data:
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה.")

    assignment_info = assignment.data[0]

    _verify_course_access(
        submissions_db,
        assignment_info["course_id"],
        user,
    )

    return assignment_info


def _ensure_submission_window_closed(assignment_info: dict) -> None:
    """ליקוי 6 (מקרה ב): אין ציון כל עוד תיבת ההגשה פתוחה."""
    due = assignment_info.get("due_date")
    if due and datetime.now(timezone.utc) <= _parse_iso(due):
        raise HTTPException(
            status_code=409,
            detail="לא ניתן לתת ציון לפני מועד ההגשה. תיבת ההגשה עדיין פתוחה.",
        )


class GradeDraft(BaseModel):
    grade: float = Field(ge=0, allow_inf_nan=False)
    feedback: str = ""


@app.put("/api/submissions/{submission_id}/grade")
def save_grade_draft(
    submission_id: str,
    body: GradeDraft,
    assignment_info: dict = Depends(require_grading_access),
):
    _ensure_submission_window_closed(assignment_info)
    if body.grade > assignment_info["max_grade"]:
        raise HTTPException(
            status_code=400,
            detail="הציון חורג מהציון המרבי במטלה.",
        )

    values = {"grade": body.grade, "feedback": body.feedback}
    grades = submissions_db.table("submission_grades")

    inserted = grades.upsert(
        {"submission_id": submission_id, **values},
        on_conflict="submission_id",
        ignore_duplicates=True,
    ).execute()
    if inserted.data:
        return inserted.data[0]

    updated = (
        grades.update(values)
        .eq("submission_id", submission_id)
        .is_("published_at", "null")
        .execute()
    )
    if not updated.data:
        raise HTTPException(
            status_code=409,
            detail="לא ניתן לערוך ציון שכבר פורסם.",
        )

    return updated.data[0]


@app.post("/api/submissions/{submission_id}/grade/publish")
def publish_submission_grade(
    submission_id: str,
    background_tasks: BackgroundTasks,
    assignment_info: dict = Depends(require_grading_access),
):
    _ensure_submission_window_closed(assignment_info)
    result = (
        submissions_db.table("submission_grades")
        .update({"published_at": datetime.now(timezone.utc).isoformat()})
        .eq("submission_id", submission_id)
        .is_("published_at", "null")
        .execute()
    )

    if not result.data:
        raise HTTPException(
            status_code=409,
            detail="אין טיוטת ציון זמינה לפרסום.",
        )

    background_tasks.add_task(notify_grade_published, submissions_db, submission_id)
    return result.data[0]


@app.get("/api/assignments/{assignment_id}/grading-submissions")
def get_grading_submissions(
    assignment_id: str,
    user: dict = Depends(require_roles("lecturer", "admin")),
):
    if submissions_db is None:
        raise HTTPException(status_code=503, detail="שירות הציונים אינו זמין כרגע.")

    assignment = (
        submissions_db.table("assignments")
        .select("course_id, title, max_grade, due_date")
        .eq("id", assignment_id)
        .limit(1)
        .execute()
    )
    if not assignment.data:
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה.")

    assignment_info = assignment.data[0]

    _verify_course_access(
        submissions_db,
        assignment_info["course_id"],
        user,
    )

    submissions = (
        submissions_db.table("submissions")
        .select(
            "id, student_id, file_name, file_url, submitted_at, "
            "submission_grades(grade, feedback, published_at)"
        )
        .eq("assignment_id", assignment_id)
        .order("submitted_at", desc=True, nullsfirst=False)
        .execute()
    )
    rows = submissions.data or []
    names = _lecturer_names(submissions_db, [r.get("student_id") for r in rows])
    for row in rows:
        row["student_name"] = names.get(str(row.get("student_id") or ""), "")
    return {"assignment": assignment_info, "submissions": rows}


@app.get("/api/me/submissions")
def get_my_submissions(user: dict = Depends(get_authenticated_user)):
    if submissions_db is None:
        raise HTTPException(
            status_code=503,
            detail="רשימת ההגשות אינה זמינה כרגע.",
        )

    result = (
        submissions_db.table("submissions")
        .select("id, assignment_id, file_name, submitted_at")
        .eq("student_id", user["user_id"])
        .order("submitted_at", desc=True, nullsfirst=False)
        .execute()
    )
    return _describe_submissions(submissions_db, result.data or [])


def _describe_submissions(db: Client, rows: list) -> list:
    """ליקוי 8: שם המטלה, הקורס והציון שפורסם, בקריאה אחת (במקום 2 קריאות לכל הגשה)."""
    assignment_ids = list({r["assignment_id"] for r in rows if r.get("assignment_id")})
    if not assignment_ids:
        return rows
    assignments = {
        a["id"]: a
        for a in db.table("assignments").select("id, title, course_id").in_("id", assignment_ids).execute().data or []
    }
    course_ids = list({a.get("course_id") for a in assignments.values() if a.get("course_id")})
    courses = {}
    if course_ids:
        courses = {
            c["id"]: c
            for c in db.table("courses").select("id, code, title").in_("id", course_ids).execute().data or []
        }
    grades = {
        g["submission_id"]: g
        for g in (
            db.table("submission_grades")
            .select("submission_id, grade, feedback, published_at")
            .in_("submission_id", [r["id"] for r in rows])
            .not_.is_("published_at", "null")
            .execute()
            .data
            or []
        )
    }
    for row in rows:
        assignment = assignments.get(row.get("assignment_id"), {})
        course = courses.get(assignment.get("course_id"), {})
        grade = grades.get(row["id"], {})
        row["assignment_title"] = assignment.get("title")
        row["course_id"] = assignment.get("course_id")
        row["course_code"] = course.get("code")
        row["course_title"] = course.get("title")
        row["grade"] = grade.get("grade")
        row["feedback"] = grade.get("feedback")
    return rows


SIGNED_URL_SECONDS = 60


@app.get("/api/submissions/{submission_id}/download")
def get_submission_download_link(
    submission_id: str,
    user: dict = Depends(require_roles("student", "lecturer", "admin")),
):
    """ליקוי 5: קישור חתום וזמני. סטודנט רק להגשה שלו, מרצה רק בקורסים שלו."""
    if submissions_db is None:
        raise HTTPException(status_code=503, detail="הורדת הגשות אינה זמינה כרגע.")

    found = (
        submissions_db.table("submissions")
        .select("assignment_id, student_id, file_name, file_url")
        .eq("id", submission_id)
        .limit(1)
        .execute()
    )
    if not found.data:
        raise HTTPException(status_code=404, detail="ההגשה לא נמצאה.")
    submission = found.data[0]

    if _user_role(user) == "student":
        if submission["student_id"] != _user_id(user):
            raise HTTPException(status_code=403, detail="אין הרשאה להוריד הגשה של סטודנט אחר.")
    else:
        assignment = _get_assignment_or_404(submissions_db, submission["assignment_id"])
        _verify_course_access(submissions_db, assignment["course_id"], user)

    marker = "/submissions/"
    file_url = submission.get("file_url") or ""
    if marker not in file_url:
        raise HTTPException(status_code=404, detail="הקובץ של ההגשה לא נמצא באחסון.")
    path = file_url.split(marker, 1)[1].split("?", 1)[0]

    try:
        signed = submissions_db.storage.from_("submissions").create_signed_url(path, SIGNED_URL_SECONDS)
        url = signed.get("signedURL") or signed.get("signedUrl")
    except Exception as exc:
        logger.warning("Signed URL failed for %s: %s", submission_id, exc)
        url = None
    if not url:
        raise HTTPException(status_code=404, detail="הקובץ של ההגשה לא נמצא באחסון.")
    return {"url": url, "file_name": submission["file_name"]}


@app.get("/api/assignments/{assignment_id}/my-grade")
def get_my_assignment_grade(
    assignment_id: str,
    user: dict = Depends(get_authenticated_user),
):
    ensure_db()

    submission = (
        supabase.table("submissions")
        .select("id")
        .eq("assignment_id", assignment_id)
        .eq("student_id", user["user_id"])
        .limit(1)
        .execute()
    )
    if not submission.data:
        raise HTTPException(status_code=404, detail="אין ציון שפורסם למטלה זו.")

    if submissions_db is None:
        raise HTTPException(
            status_code=503,
            detail="הצגת ציון אינה זמינה כרגע.",
        )
    result = (
        submissions_db.table("submission_grades")
        .select("grade, feedback, published_at")
        .eq("submission_id", submission.data[0]["id"])
        .not_.is_("published_at", "null")
        .limit(1)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="אין ציון שפורסם למטלה זו.")

    return result.data[0]


@app.get("/api/assignments/{assignment_id}/submissions")
def get_assignment_submissions(
    assignment_id: str,
    student_id: Optional[str] = None,
    user: dict = Depends(
        require_roles("student", "lecturer", "admin")
    ),
):
    ensure_db()

    role = _user_role(user)
    uid = _user_id(user)

    if role == "student":
        if student_id is not None and student_id != uid:
            raise HTTPException(
                status_code=403,
                detail="אין הרשאה לצפות בהגשות של סטודנט אחר.",
            )

        student_id = uid

    db = _get_courses_db()

    assignment = (
        db.table("assignments")
        .select("course_id, status")
        .eq("id", assignment_id)
        .limit(1)
        .execute()
    )

    if not assignment.data:
        raise HTTPException(
            status_code=404,
            detail="המטלה לא נמצאה.",
        )

    assignment_info = assignment.data[0]

    _verify_course_access(
        db,
        assignment_info["course_id"],
        user,
    )

    if role == "student" and assignment_info["status"] != "published":
        raise HTTPException(
            status_code=404,
            detail="המטלה לא נמצאה.",
        )

    query = (
        supabase.table("submissions")
        .select("*")
        .eq("assignment_id", assignment_id)
    )

    if student_id:
        query = query.eq("student_id", student_id)

    res = query.execute()
    return res.data