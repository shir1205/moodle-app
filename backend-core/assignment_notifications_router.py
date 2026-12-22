"""Assignment-published notifications & email broadcast router (Story 7.8 / #232 & 4.2 / #289).

Isolated from notifications_router.py to avoid merge conflicts.
"""

from datetime import datetime, timedelta, timezone
import logging
import os
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from supabase import Client, create_client

from email_service import is_valid_email, send_email
from rbac import require_lecturer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["Notifications"])

_FALLBACK_ISRAEL_TZ = timezone(timedelta(hours=2))


def _get_israel_tz():
    try:
        return ZoneInfo("Asia/Jerusalem")
    except ZoneInfoNotFoundError:
        return _FALLBACK_ISRAEL_TZ


def format_due_date_clean(raw_due_date: Optional[str]) -> Optional[str]:
    """Format an ISO due_date string cleanly as numeric 'DD/MM/YYYY HH:MM'.

    Converts timezone-aware timestamps to Israel time (with safe UTC+2 fallback
    when tzdata is absent on Windows) and returns None for missing/invalid values
    without raising.
    """
    cleaned = (raw_due_date or "").strip()
    if not cleaned:
        return None
    try:
        normalized = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        logger.warning("Unable to parse due_date %r; omitting formatted due_date", raw_due_date)
        return None

    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(_get_israel_tz())
    return parsed.strftime("%d/%m/%Y %H:%M")


class AssignmentPublishedPayload(BaseModel):
    course_id: str
    assignment_id: str
    assignment_title: str
    course_name: Optional[str] = None
    due_date: Optional[str] = None

    @field_validator("course_id", "assignment_id", "assignment_title")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("Field must not be empty")
        return cleaned


def get_supabase() -> Client:
    """Connect to Supabase using service role key when available, else anon key."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        or os.environ.get("SUPABASE_KEY", "").strip()
    )
    if not url or not key:
        raise ValueError("Supabase credentials not found in environment variables")
    return create_client(url, key)


def _resolve_course_label(
    supabase: Client,
    course_id: str,
    provided_name: Optional[str],
) -> str:
    """Return provided course_name if given, otherwise look up public.courses safely."""
    explicit = (provided_name or "").strip()
    if explicit:
        return explicit

    try:
        res = (
            supabase.table("courses")
            .select("code, title")
            .eq("id", course_id)
            .limit(1)
            .execute()
        )
        rows = res.data or []
        if rows and isinstance(rows[0], dict):
            title = str(rows[0].get("title") or "").strip()
            code = str(rows[0].get("code") or "").strip()
            if title and code and code.lower() not in title.lower():
                return f"{title} ({code})"
            if title:
                return title
            if code:
                return code
    except Exception as exc:
        logger.warning(
            "Unable to look up course name for course_id=%s (%s); proceeding without course label",
            course_id,
            exc,
        )
    return ""


def _extract_enrolled_student_ids(enrollment_rows: list[dict]) -> list[str]:
    """Extract unique student IDs from enrollments(course_id, user_id, role).

    Supports fallback to student_id if user_id is absent.
    Filters out non-students whenever role is present on the enrollment row.
    """
    student_ids: list[str] = []
    seen: set[str] = set()
    for row in enrollment_rows or []:
        if not isinstance(row, dict):
            continue
        row_role = row.get("role")
        if row_role is not None and str(row_role).strip().lower() != "student":
            continue
        uid = str(row.get("user_id") or row.get("student_id") or "").strip()
        if uid and uid not in seen:
            seen.add(uid)
            student_ids.append(uid)
    return student_ids


def _build_notification_content(
    payload: AssignmentPublishedPayload,
    resolved_course_label: str = "",
) -> tuple[str, str, str]:
    course_label = (resolved_course_label or payload.course_name or "").strip()
    if course_label:
        title = f"מטלה חדשה בקורס {course_label}: {payload.assignment_title}"
    else:
        title = f"מטלה חדשה פורסמה: {payload.assignment_title}"

    parts = [f'פורסמה מטלה חדשה: "{payload.assignment_title}"']
    if course_label:
        parts.append(f"בקורס {course_label}")

    formatted_due = format_due_date_clean(payload.due_date)
    if formatted_due:
        parts.append(f"(מועד הגשה: {formatted_due})")
    message = " ".join(parts) + "."

    email_body = (
        f"שלום,\n\n"
        f"{message}\n"
        f"ניתן לצפות במטלה ולהגיש אותה דרך המערכת (קישור: /courses/{payload.course_id}/assignments/{payload.assignment_id}).\n\n"
        f"בהצלחה,\nצוות CampuScope"
    )
    return title, message, email_body


@router.post("/assignment-published", status_code=200)
def notify_assignment_published(
    payload: AssignmentPublishedPayload,
    current_user: dict = Depends(require_lecturer),
):
    """Create in-app notifications for all enrolled course students and email opted-in students."""
    del current_user  # Enforced via Depends(require_lecturer)

    try:
        supabase = get_supabase()
    except Exception as exc:
        logger.error("Failed to initialize Supabase client: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="חיבור למסד הנתונים אינו זמין כרגע",
        ) from exc

    # 1. Fetch enrollments for the course (graceful handling if table missing/empty)
    try:
        enroll_res = (
            supabase.table("enrollments")
            .select("*")
            .eq("course_id", payload.course_id)
            .execute()
        )
        enrollment_rows = enroll_res.data or []
    except Exception as exc:
        logger.warning(
            "Unable to query enrollments for course_id=%s (%s); returning 0 notifications",
            payload.course_id,
            exc,
        )
        return {
            "course_id": payload.course_id,
            "assignment_id": payload.assignment_id,
            "notifications_created": 0,
            "emails_sent": 0,
            "emails_failed": 0,
            "emails_skipped": 0,
        }

    candidate_student_ids = _extract_enrolled_student_ids(enrollment_rows)
    if not candidate_student_ids:
        logger.info(
            "No enrolled students found for course_id=%s (assignment_id=%s)",
            payload.course_id,
            payload.assignment_id,
        )
        return {
            "course_id": payload.course_id,
            "assignment_id": payload.assignment_id,
            "notifications_created": 0,
            "emails_sent": 0,
            "emails_failed": 0,
            "emails_skipped": 0,
        }

    # 2. Fetch user profiles (id, email, full_name, role) and verify student role
    users_by_id: dict[str, dict] = {}
    try:
        users_res = (
            supabase.table("users")
            .select("id, email, full_name, role")
            .in_("id", candidate_student_ids)
            .execute()
        )
        for user_row in users_res.data or []:
            uid = str(user_row.get("id") or "").strip()
            if uid:
                users_by_id[uid] = user_row
    except Exception as exc:
        logger.warning(
            "Failed to query users table for course_id=%s (%s); continuing with in-app notifications",
            payload.course_id,
            exc,
        )

    eligible_student_ids: list[str] = []
    for uid in candidate_student_ids:
        user_row = users_by_id.get(uid)
        if user_row is not None:
            user_role = user_row.get("role")
            if user_role is not None and str(user_role).strip().lower() != "student":
                continue
        eligible_student_ids.append(uid)

    if not eligible_student_ids:
        return {
            "course_id": payload.course_id,
            "assignment_id": payload.assignment_id,
            "notifications_created": 0,
            "emails_sent": 0,
            "emails_failed": 0,
            "emails_skipped": 0,
        }

    # 3. Fetch notification_preferences (default new_assignment_email=True when row absent)
    email_pref_by_user: dict[str, bool] = {}
    in_app_off: set[str] = set()
    try:
        prefs_res = (
            supabase.table("notification_preferences")
            .select("user_id, new_assignment_email, new_assignment_in_app")
            .in_("user_id", eligible_student_ids)
            .execute()
        )
        for pref_row in prefs_res.data or []:
            uid = str(pref_row.get("user_id") or "").strip()
            if uid:
                raw_pref = pref_row.get("new_assignment_email")
                email_pref_by_user[uid] = True if raw_pref is None else bool(raw_pref)
                if pref_row.get("new_assignment_in_app") is False:
                    in_app_off.add(uid)
    except Exception as exc:
        logger.warning(
            "Failed to query notification_preferences for course_id=%s (%s); defaulting new_assignment_email=True",
            payload.course_id,
            exc,
        )

    # 4. Resolve course label (when omitted by trigger) and build clean notification content
    resolved_course_label = _resolve_course_label(
        supabase,
        payload.course_id,
        payload.course_name,
    )
    title, message, email_body = _build_notification_content(payload, resolved_course_label)
    link = f"/courses/{payload.course_id}/assignments/{payload.assignment_id}"

    notifications_created = 0
    emails_sent = 0
    emails_failed = 0
    emails_skipped = 0

    for student_id in eligible_student_ids:
        notification_row = {
            "user_id": student_id,
            "title": title,
            "message": message,
            "is_read": False,
            "link": link,
        }
        if student_id not in in_app_off:
            try:
                supabase.table("notifications").insert(notification_row).execute()
                notifications_created += 1
            except Exception as exc:
                logger.error(
                    "Failed to insert notification for student_id=%s (assignment_id=%s): %s",
                    student_id,
                    payload.assignment_id,
                    exc,
                )

        wants_email = email_pref_by_user.get(student_id, True)
        user_email = (users_by_id.get(student_id) or {}).get("email")

        if not wants_email or not is_valid_email(user_email):
            emails_skipped += 1
            continue

        result = send_email(
            to_email=str(user_email),
            subject=title,
            body_text=email_body,
        )
        if result.status == "sent":
            emails_sent += 1
        elif result.status == "failed":
            emails_failed += 1
        else:
            emails_skipped += 1

    return {
        "course_id": payload.course_id,
        "assignment_id": payload.assignment_id,
        "notifications_created": notifications_created,
        "emails_sent": emails_sent,
        "emails_failed": emails_failed,
        "emails_skipped": emails_skipped,
    }
