"""Analytics Router (Team 4 - Story #7: At-risk students, Story #37: Personal progress, Story #39: Anonymous class comparison, Story #309: Live Supabase course analytics)."""
import os
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from supabase import Client, create_client

from rbac import UserRole, require_lecturer, require_roles

router = APIRouter(prefix="/analytics", tags=["Analytics"])

# Explicit RBAC dependency per Wiki matrix: student & admin only (blocks lecturer with 403)
require_student_or_admin = require_roles(UserRole.STUDENT, UserRole.ADMIN)

# Minimum distinct graded students required to publish an anonymous class average
MIN_STUDENTS_FOR_CLASS_COMPARISON = 2


def get_supabase() -> Client:
    """Connect to Supabase using credentials from the .env file."""
    url: Optional[str] = os.environ.get("SUPABASE_URL")
    key: Optional[str] = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise ValueError("Supabase credentials not found in environment variables")
    return create_client(url, key)


def _extract_submission_grade(
    submission: dict[str, Any],
    grades_by_submission_id: Optional[dict[str, float]] = None,
) -> Optional[float]:
    """
    Extract grade for a submission from public.submission_grades (mapped by
    submission_id), falling back to submission.get("grade") if present.
    """
    submission_id = submission.get("id")
    if grades_by_submission_id and submission_id in grades_by_submission_id:
        return grades_by_submission_id[submission_id]

    raw_grade = submission.get("grade")
    if raw_grade is None:
        return None
    try:
        return float(raw_grade)
    except (TypeError, ValueError):
        return None


def _fetch_courses_safe(
    supabase: Client,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Fetch courses metadata safely (returns empty maps if table is unavailable/blocked)."""
    by_id: dict[str, dict[str, Any]] = {}
    by_code: dict[str, dict[str, Any]] = {}
    try:
        res = (
            supabase.table("courses")
            .select("id, code, title, lecturer_id")
            .execute()
        )
        for row in res.data or []:
            cid = str(row.get("id") or "").strip()
            code = str(row.get("code") or "").strip()
            if cid:
                by_id[cid.lower()] = row
            if code:
                by_code[code.lower()] = row
    except Exception as e:
        print(f"Warning: unable to fetch courses metadata: {e}")
    return by_id, by_code


def _fetch_enrollments_safe(supabase: Client) -> list[dict[str, Any]]:
    """Fetch course enrollments safely (returns empty list if table is unavailable/blocked)."""
    try:
        res = (
            supabase.table("enrollments")
            .select("course_id, user_id")
            .execute()
        )
        return res.data or []
    except Exception as e:
        print(f"Warning: unable to fetch enrollments: {e}")
        return []


def _resolve_course_keys(
    identifier: Optional[str],
    courses_by_id: dict[str, dict[str, Any]],
    courses_by_code: dict[str, dict[str, Any]],
) -> set[str]:
    """Return all lowercase identifiers (id and code) referring to the same course."""
    cleaned = str(identifier or "").strip().lower()
    if not cleaned:
        return set()
    keys = {cleaned}
    matched = courses_by_id.get(cleaned) or courses_by_code.get(cleaned)
    if matched:
        cid = str(matched.get("id") or "").strip().lower()
        code = str(matched.get("code") or "").strip().lower()
        if cid:
            keys.add(cid)
        if code:
            keys.add(code)
    return keys


def _course_matches(
    record_course_id: Optional[str],
    target_course_id: Optional[str],
    courses_by_id: dict[str, dict[str, Any]],
    courses_by_code: dict[str, dict[str, Any]],
) -> bool:
    if not target_course_id:
        return True
    rec_keys = _resolve_course_keys(record_course_id, courses_by_id, courses_by_code)
    target_keys = _resolve_course_keys(target_course_id, courses_by_id, courses_by_code)
    return bool(rec_keys and target_keys and (rec_keys & target_keys))


def _format_course_label(
    course_id: Optional[str],
    courses_by_id: dict[str, dict[str, Any]],
    courses_by_code: dict[str, dict[str, Any]],
) -> Optional[str]:
    cleaned = str(course_id or "").strip().lower()
    if not cleaned:
        return None
    matched = courses_by_id.get(cleaned) or courses_by_code.get(cleaned)
    if not matched:
        return None
    code = str(matched.get("code") or "").strip()
    title = str(matched.get("title") or "").strip()
    if code and title:
        return f"{code} - {title}"
    return title or code or None


def _filter_assignments_for_student(
    assignments: list[dict[str, Any]],
    student_id: str,
    course_id: Optional[str] = None,
    allowed_course_keys: Optional[set[str]] = None,
    courses_by_id: Optional[dict[str, dict[str, Any]]] = None,
    courses_by_code: Optional[dict[str, dict[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """Filter published assignments for a student, honoring enrollments when available."""
    del student_id
    c_by_id = courses_by_id or {}
    c_by_code = courses_by_code or {}

    published = [
        a
        for a in assignments
        if (a.get("status") or "published").strip().lower() == "published"
    ]
    if allowed_course_keys is not None:
        published = [
            a
            for a in published
            if _resolve_course_keys(a.get("course_id"), c_by_id, c_by_code) & allowed_course_keys
        ]
    if course_id:
        return [
            a
            for a in published
            if _course_matches(a.get("course_id"), course_id, c_by_id, c_by_code)
        ]
    return published


def _parse_due_date(raw_due_date: Optional[str]) -> Optional[datetime]:
    if not raw_due_date:
        return None
    try:
        parsed = datetime.fromisoformat(raw_due_date.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def _fetch_published_grades(
    supabase: Client,
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """
    Fetch published grades from public.submission_grades (published_at IS NOT NULL).
    Returns:
      - published_grades: mapping submission_id -> {grade, feedback, published_at}
      - unpublished_ids: submission_ids that exist in submission_grades with published_at IS NULL
    Falls back cleanly to empty dicts if submission_grades is blocked by RLS or unavailable.
    """
    published_grades: dict[str, dict[str, Any]] = {}
    unpublished_ids: set[str] = set()
    try:
        grades_res = (
            supabase.table("submission_grades")
            .select("submission_id, grade, feedback, published_at")
            .execute()
        )
        for grade_row in grades_res.data or []:
            sub_id = grade_row.get("submission_id")
            if not sub_id:
                continue

            published_at = grade_row.get("published_at")
            if published_at is None:
                unpublished_ids.add(sub_id)
                continue

            raw_grade = grade_row.get("grade")
            if raw_grade is None:
                continue
            try:
                grade_val = float(raw_grade)
            except (TypeError, ValueError):
                continue

            published_grades[sub_id] = {
                "grade": grade_val,
                "feedback": grade_row.get("feedback"),
                "published_at": published_at,
            }
    except Exception as e:
        print(
            "Warning: unable to fetch submission_grades (using submissions.grade fallback): "
            f"{e}"
        )

    return published_grades, unpublished_ids


def _resolve_published_grade(
    submission: dict[str, Any],
    published_grades: dict[str, dict[str, Any]],
    unpublished_ids: set[str],
) -> tuple[Optional[float], Optional[str], Optional[str]]:
    """
    Resolve (grade, feedback, published_at) for a single submission.
    Explicitly hides grades whose submission_id is marked unpublished (published_at IS NULL).
    """
    sub_id = submission.get("id")
    if sub_id and sub_id in unpublished_ids:
        return None, None, None

    if sub_id and sub_id in published_grades:
        entry = published_grades[sub_id]
        return entry["grade"], entry.get("feedback"), entry.get("published_at")

    # Fallback if submission_grades is blocked by RLS and submissions has a legacy grade field
    raw_grade = submission.get("grade")
    if raw_grade is None:
        return None, None, None
    try:
        return float(raw_grade), submission.get("feedback"), submission.get("updated_at")
    except (TypeError, ValueError):
        return None, None, None


@router.get("/at-risk")
async def get_at_risk_students(
    course_id: Optional[str] = None,
    min_grade_threshold: float = Query(default=60.0, ge=0.0, le=100.0),
    missed_submissions_threshold: int = Query(default=2, ge=1),
    current_user: dict = Depends(require_lecturer),
):
    """Identify at-risk students based on low grade average or missed past-due assignments."""
    del current_user  # Enforced via rbac.require_lecturer (lecturer/admin)

    normalized_course_id = course_id.strip() if course_id and course_id.strip() else None

    try:
        supabase = get_supabase()
        users_res = supabase.table("users").select("id, email, full_name, role").execute()
        assignments_res = supabase.table("assignments").select("*").execute()
        submissions_res = supabase.table("submissions").select("*").execute()
    except HTTPException:
        raise
    except Exception as e:
        print(f"Database error (GET /analytics/at-risk): {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch analytics data from Supabase",
        )

    users = users_res.data or []
    assignments = assignments_res.data or []
    submissions = submissions_res.data or []

    grades_by_submission_id: dict[str, float] = {}
    try:
        grades_res = (
            supabase.table("submission_grades")
            .select("submission_id, grade")
            .execute()
        )
        for grade_row in grades_res.data or []:
            sub_id = grade_row.get("submission_id")
            raw_grade = grade_row.get("grade")
            if sub_id and raw_grade is not None:
                try:
                    grades_by_submission_id[sub_id] = float(raw_grade)
                except (TypeError, ValueError):
                    continue
    except Exception as e:
        print(
            "Warning: unable to fetch submission_grades (using submissions.grade fallback): "
            f"{e}"
        )

    courses_by_id, courses_by_code = _fetch_courses_safe(supabase)
    enrollments = _fetch_enrollments_safe(supabase)
    has_enrollments = len(enrollments) > 0

    enrolled_keys_by_user: dict[str, set[str]] = {}
    if has_enrollments:
        for row in enrollments:
            uid = row.get("user_id")
            cid = row.get("course_id")
            if uid and cid:
                enrolled_keys_by_user.setdefault(uid, set()).update(
                    _resolve_course_keys(cid, courses_by_id, courses_by_code)
                )

    students = [
        u for u in users if (u.get("role") or "").strip().lower() == "student"
    ]
    assignment_by_id = {a.get("id"): a for a in assignments if a.get("id")}
    now_utc = datetime.now(timezone.utc)

    at_risk_students: list[dict[str, Any]] = []

    for student in students:
        student_id = student.get("id")
        if not student_id:
            continue

        all_student_subs = [
            s for s in submissions if s.get("student_id") == student_id
        ]

        allowed_course_keys: Optional[set[str]] = None
        if has_enrollments:
            allowed_course_keys = set(enrolled_keys_by_user.get(student_id, set()))
            for sub in all_student_subs:
                linked = assignment_by_id.get(sub.get("assignment_id"))
                if linked and linked.get("course_id"):
                    allowed_course_keys.update(
                        _resolve_course_keys(
                            linked.get("course_id"), courses_by_id, courses_by_code
                        )
                    )
            if not allowed_course_keys:
                continue

        relevant_assignments = _filter_assignments_for_student(
            assignments,
            student_id,
            normalized_course_id,
            allowed_course_keys=allowed_course_keys,
            courses_by_id=courses_by_id,
            courses_by_code=courses_by_code,
        )
        relevant_assignment_ids = {
            a.get("id") for a in relevant_assignments if a.get("id")
        }

        if has_enrollments and not relevant_assignment_ids:
            continue

        student_submissions = [
            s
            for s in all_student_subs
            if (
                (normalized_course_id is None and not has_enrollments)
                or s.get("assignment_id") in relevant_assignment_ids
            )
        ]

        grades = [
            grade
            for sub in student_submissions
            if (grade := _extract_submission_grade(sub, grades_by_submission_id)) is not None
        ]
        average_grade: Optional[float] = (
            round(sum(grades) / len(grades), 2) if grades else None
        )

        submitted_assignment_ids = {
            s.get("assignment_id")
            for s in student_submissions
            if s.get("assignment_id")
        }

        missed_assignments_count = 0
        involved_courses: set[str] = set()

        for assignment in relevant_assignments:
            due_dt = _parse_due_date(assignment.get("due_date"))
            if due_dt is not None and due_dt < now_utc:
                if assignment.get("id") not in submitted_assignment_ids:
                    missed_assignments_count += 1
                    if assignment.get("course_id"):
                        involved_courses.add(assignment["course_id"])

        for sub in student_submissions:
            linked_assignment = assignment_by_id.get(sub.get("assignment_id"))
            if linked_assignment and linked_assignment.get("course_id"):
                involved_courses.add(linked_assignment["course_id"])

        is_low_grade = (
            average_grade is not None and average_grade < min_grade_threshold
        )
        is_missed_excessive = missed_assignments_count >= missed_submissions_threshold

        if not (is_low_grade or is_missed_excessive):
            continue

        risk_reasons: list[str] = []
        if is_low_grade:
            risk_reasons.append(
                f"ממוצע ציונים נמוך ({average_grade} < {min_grade_threshold})"
            )
        if is_missed_excessive:
            risk_reasons.append(
                f"אי-הגשת {missed_assignments_count} מטלות שמועדן חלף"
            )

        if (
            (is_low_grade and is_missed_excessive)
            or (average_grade is not None and average_grade < 50)
            or missed_assignments_count >= 3
        ):
            severity = "high"
        else:
            severity = "medium"

        sorted_courses = sorted(involved_courses)
        primary_course_id = normalized_course_id or (
            sorted_courses[0] if sorted_courses else None
        )
        course_title = _format_course_label(
            primary_course_id, courses_by_id, courses_by_code
        )

        at_risk_students.append(
            {
                "student_id": student_id,
                "full_name": student.get("full_name") or "",
                "email": student.get("email") or "",
                "average_grade": average_grade,
                "missed_assignments_count": missed_assignments_count,
                "risk_reasons": risk_reasons,
                "course_id": primary_course_id,
                "course_title": course_title,
                "courses": sorted_courses,
                "severity": severity,
            }
        )

    return at_risk_students


@router.get("/course/{course_id}")
async def get_course_analytics(
    course_id: str,
    assignment_id: Optional[str] = None,
    current_user: dict = Depends(require_lecturer),
):
    """
    Story #309 (4.3): Return real Supabase KPIs, grade histogram, and submission trends
    for a lecturer's course (no local/demo fallback).
    """
    del current_user  # Enforced via rbac.require_lecturer (lecturer/admin)

    normalized_course_id = (course_id or "").strip()
    if not normalized_course_id:
        raise HTTPException(status_code=400, detail="חסר מזהה קורס")

    normalized_assignment_id = (
        assignment_id.strip()
        if assignment_id and assignment_id.strip() and assignment_id.strip().lower() != "all"
        else None
    )

    try:
        supabase = get_supabase()
        assignments_res = supabase.table("assignments").select("*").execute()
        submissions_res = supabase.table("submissions").select("*").execute()
    except HTTPException:
        raise
    except Exception as e:
        print(f"Database error (GET /analytics/course/{normalized_course_id}): {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch course analytics data from Supabase",
        )

    all_assignments = assignments_res.data or []
    all_submissions = submissions_res.data or []

    grades_by_submission_id: dict[str, float] = {}
    try:
        grades_res = (
            supabase.table("submission_grades")
            .select("submission_id, grade")
            .execute()
        )
        for grade_row in grades_res.data or []:
            sub_id = grade_row.get("submission_id")
            raw_grade = grade_row.get("grade")
            if sub_id and raw_grade is not None:
                try:
                    grades_by_submission_id[sub_id] = float(raw_grade)
                except (TypeError, ValueError):
                    continue
    except Exception as e:
        print(
            "Warning: unable to fetch submission_grades for course analytics: "
            f"{e}"
        )

    courses_by_id, courses_by_code = _fetch_courses_safe(supabase)
    enrollments = _fetch_enrollments_safe(supabase)

    student_user_ids: set[str] = set()
    try:
        users_res = supabase.table("users").select("id, role").execute()
        for u in users_res.data or []:
            if (u.get("role") or "").strip().lower() == "student" and u.get("id"):
                student_user_ids.add(u["id"])
    except Exception as e:
        print(f"Warning: unable to fetch users for enrollment role filter: {e}")

    course_assignments = [
        a
        for a in all_assignments
        if (a.get("status") or "published").strip().lower() == "published"
        and _course_matches(
            a.get("course_id"), normalized_course_id, courses_by_id, courses_by_code
        )
    ]
    course_assignments.sort(key=lambda a: (a.get("due_date") or "", a.get("title") or ""))

    course_assignment_ids = {a.get("id") for a in course_assignments if a.get("id")}

    if normalized_assignment_id:
        target_assignments = [
            a for a in course_assignments if a.get("id") == normalized_assignment_id
        ]
    else:
        target_assignments = course_assignments
    target_assignment_ids = {a.get("id") for a in target_assignments if a.get("id")}

    # Determine real enrolled students count for this course
    enrolled_ids = {
        row["user_id"]
        for row in enrollments
        if row.get("user_id")
        and _course_matches(
            row.get("course_id"), normalized_course_id, courses_by_id, courses_by_code
        )
    }
    if student_user_ids and enrolled_ids:
        enrolled_student_ids = enrolled_ids & student_user_ids
    else:
        enrolled_student_ids = enrolled_ids

    # Deduplicate latest submission per (assignment_id, student_id) across the course
    latest_course_subs: dict[tuple[str, str], dict[str, Any]] = {}
    for sub in all_submissions:
        a_id = sub.get("assignment_id")
        s_id = sub.get("student_id")
        if not a_id or not s_id or a_id not in course_assignment_ids:
            continue
        if (sub.get("status") or "submitted").strip().lower() == "not_submitted":
            continue
        key = (a_id, s_id)
        existing = latest_course_subs.get(key)
        if existing is None:
            latest_course_subs[key] = sub
            continue
        new_grade = _extract_submission_grade(sub, grades_by_submission_id)
        old_grade = _extract_submission_grade(existing, grades_by_submission_id)
        if new_grade is not None and old_grade is None:
            latest_course_subs[key] = sub
        elif (sub.get("submitted_at") or "") >= (existing.get("submitted_at") or ""):
            latest_course_subs[key] = sub

    if not enrolled_student_ids:
        enrolled_student_ids = {s_id for (_, s_id) in latest_course_subs.keys()}

    enrolled_students_count = len(enrolled_student_ids)

    filtered_subs = [
        sub
        for (a_id, _), sub in latest_course_subs.items()
        if a_id in target_assignment_ids
    ]

    grades = sorted(
        grade
        for sub in filtered_subs
        if (grade := _extract_submission_grade(sub, grades_by_submission_id)) is not None
    )

    has_graded_data = len(grades) > 0
    class_average: Optional[float] = (
        round(sum(grades) / len(grades), 2) if has_graded_data else None
    )
    class_median: Optional[float] = None
    if has_graded_data:
        mid = len(grades) // 2
        if len(grades) % 2 == 1:
            class_median = round(grades[mid], 2)
        else:
            class_median = round((grades[mid - 1] + grades[mid]) / 2, 2)

    total_possible = enrolled_students_count * len(target_assignments)
    submission_rate_percent = (
        min(100.0, round((len(filtered_subs) / total_possible) * 100, 1))
        if total_possible > 0
        else 0.0
    )

    bins = [
        ("0-59", 0.0, 59.9999),
        ("60-69", 60.0, 69.9999),
        ("70-79", 70.0, 79.9999),
        ("80-89", 80.0, 89.9999),
        ("90-100", 90.0, 100.0),
    ]
    histogram = [
        {
            "range": label,
            "count": sum(1 for g in grades if low <= g <= high),
        }
        for label, low, high in bins
    ]

    # Build real submission trend per published assignment when at least one submission exists
    weekly_submission_trends: list[dict[str, Any]] = []
    if latest_course_subs and course_assignments:
        counts_by_assignment: dict[str, int] = {}
        for a_id, _ in latest_course_subs.keys():
            counts_by_assignment[a_id] = counts_by_assignment.get(a_id, 0) + 1
        for a in course_assignments:
            a_id = a.get("id")
            if not a_id:
                continue
            raw_title = str(a.get("title") or a_id).strip()
            short_label = raw_title if len(raw_title) <= 18 else f"{raw_title[:16]}..."
            weekly_submission_trends.append(
                {
                    "week": short_label,
                    "count": counts_by_assignment.get(a_id, 0),
                    "total_expected": enrolled_students_count,
                }
            )

    matched_course = (
        courses_by_id.get(normalized_course_id.lower())
        or courses_by_code.get(normalized_course_id.lower())
    )

    return {
        "course_id": normalized_course_id,
        "course_code": matched_course.get("code") if matched_course else None,
        "course_title": _format_course_label(
            normalized_course_id, courses_by_id, courses_by_code
        )
        or normalized_course_id,
        "assignment_id": normalized_assignment_id,
        "enrolled_students_count": enrolled_students_count,
        "class_average": class_average,
        "class_median": class_median,
        "graded_submissions_count": len(grades),
        "submissions_count": len(filtered_subs),
        "submission_rate_percent": submission_rate_percent,
        "has_graded_data": has_graded_data,
        "histogram": histogram,
        "weekly_submission_trends": weekly_submission_trends,
        "assignments": [
            {
                "id": a["id"],
                "title": a.get("title") or a["id"],
                "due_date": a.get("due_date"),
            }
            for a in course_assignments
            if a.get("id")
        ],
    }


@router.get("/me/progress")
async def get_my_progress(
    course_id: Optional[str] = None,
    current_user: dict = Depends(require_student_or_admin),
):
    """
    Story #37 (4.2.1): Return personal grades, average grade, and completion
    percentage strictly for the authenticated student.
    """
    student_id = current_user.get("user_id") or current_user.get("id")
    if not student_id:
        raise HTTPException(status_code=401, detail="לא ניתן לזהות את המשתמש המחובר")

    normalized_course_id = (
        course_id.strip()
        if course_id and course_id.strip() and course_id.strip().lower() != "all"
        else None
    )

    try:
        supabase = get_supabase()
        assignments_res = supabase.table("assignments").select("*").execute()
        # Filter submissions strictly by the authenticated user's ID
        submissions_res = (
            supabase.table("submissions")
            .select("*")
            .eq("student_id", student_id)
            .execute()
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"Database error (GET /analytics/me/progress): {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch student progress data from Supabase",
        )

    all_assignments = assignments_res.data or []
    student_submissions = [
        s for s in (submissions_res.data or []) if s.get("student_id") == student_id
    ]
    published_grades, unpublished_ids = _fetch_published_grades(supabase)
    courses_by_id, courses_by_code = _fetch_courses_safe(supabase)
    enrollments = _fetch_enrollments_safe(supabase)

    allowed_course_keys: Optional[set[str]] = None
    user_role = (current_user.get("role") or "").strip().lower()
    if enrollments and user_role == "student":
        allowed_course_keys = set()
        for row in enrollments:
            if row.get("user_id") == student_id and row.get("course_id"):
                allowed_course_keys.update(
                    _resolve_course_keys(
                        row.get("course_id"), courses_by_id, courses_by_code
                    )
                )
        assignment_by_id = {a.get("id"): a for a in all_assignments if a.get("id")}
        for sub in student_submissions:
            linked = assignment_by_id.get(sub.get("assignment_id"))
            if linked and linked.get("course_id"):
                allowed_course_keys.update(
                    _resolve_course_keys(
                        linked.get("course_id"), courses_by_id, courses_by_code
                    )
                )

    all_published_assignments = _filter_assignments_for_student(
        all_assignments,
        student_id,
        course_id=None,
        allowed_course_keys=allowed_course_keys,
        courses_by_id=courses_by_id,
        courses_by_code=courses_by_code,
    )
    available_courses = sorted(
        {
            a["course_id"]
            for a in all_published_assignments
            if a.get("course_id")
        }
    )

    relevant_assignments = (
        [
            a
            for a in all_published_assignments
            if _course_matches(
                a.get("course_id"), normalized_course_id, courses_by_id, courses_by_code
            )
        ]
        if normalized_course_id
        else all_published_assignments
    )

    # Map each assignment_id to the best/latest submission for the current student
    submission_by_assignment: dict[str, dict[str, Any]] = {}
    for sub in student_submissions:
        a_id = sub.get("assignment_id")
        if not a_id:
            continue
        existing = submission_by_assignment.get(a_id)
        if existing is None:
            submission_by_assignment[a_id] = sub
            continue

        # Prefer a submission with a published grade; otherwise prefer the latest submitted_at
        new_grade, _, _ = _resolve_published_grade(sub, published_grades, unpublished_ids)
        old_grade, _, _ = _resolve_published_grade(existing, published_grades, unpublished_ids)
        if new_grade is not None and old_grade is None:
            submission_by_assignment[a_id] = sub
        elif (sub.get("submitted_at") or "") > (existing.get("submitted_at") or ""):
            submission_by_assignment[a_id] = sub

    now_utc = datetime.now(timezone.utc)
    assignment_grades: list[dict[str, Any]] = []
    upcoming_assignments: list[dict[str, Any]] = []
    graded_values: list[float] = []
    completed_assignments_count = 0

    course_buckets: dict[str, dict[str, Any]] = {}

    for assignment in relevant_assignments:
        a_id = assignment.get("id")
        if not a_id:
            continue

        a_course_id = assignment.get("course_id") or "general"
        bucket = course_buckets.setdefault(
            a_course_id,
            {
                "course_id": a_course_id,
                "total_assignments_count": 0,
                "completed_assignments_count": 0,
                "grades": [],
            },
        )
        bucket["total_assignments_count"] += 1

        sub = submission_by_assignment.get(a_id)
        is_submitted = (
            sub is not None
            and (sub.get("status") or "submitted").strip().lower() != "not_submitted"
        )
        if is_submitted:
            completed_assignments_count += 1
            bucket["completed_assignments_count"] += 1

        grade_val: Optional[float] = None
        feedback_val: Optional[str] = None
        published_at_val: Optional[str] = None
        if sub is not None:
            grade_val, feedback_val, published_at_val = _resolve_published_grade(
                sub, published_grades, unpublished_ids
            )
            if grade_val is not None:
                graded_values.append(grade_val)
                bucket["grades"].append(grade_val)

        max_grade_raw = assignment.get("max_grade")
        try:
            max_grade = float(max_grade_raw) if max_grade_raw is not None else 100.0
        except (TypeError, ValueError):
            max_grade = 100.0

        assignment_grades.append(
            {
                "assignment_id": a_id,
                "course_id": a_course_id,
                "assignment_title": assignment.get("title") or a_id,
                "due_date": assignment.get("due_date"),
                "max_grade": max_grade,
                "status": (sub.get("status") if sub else "not_submitted"),
                "submitted_at": sub.get("submitted_at") if sub else None,
                "student_grade": grade_val,
                "feedback": feedback_val,
                "published_at": published_at_val,
            }
        )

        due_dt = _parse_due_date(assignment.get("due_date"))
        if due_dt is not None and due_dt > now_utc:
            upcoming_assignments.append(
                {
                    "id": a_id,
                    "course_id": a_course_id,
                    "title": assignment.get("title") or a_id,
                    "due_date": assignment.get("due_date"),
                    "max_grade": max_grade,
                    "is_submitted": is_submitted,
                }
            )

    upcoming_assignments.sort(key=lambda item: item.get("due_date") or "")

    total_assignments_count = len(assignment_grades)
    completion_rate_percent = (
        min(100.0, round((completed_assignments_count / total_assignments_count) * 100, 1))
        if total_assignments_count > 0
        else 0.0
    )

    has_grades = len(graded_values) > 0
    student_average: Optional[float] = (
        round(sum(graded_values) / len(graded_values), 2) if has_grades else None
    )

    courses_summary: list[dict[str, Any]] = []
    for cid in sorted(course_buckets.keys()):
        b = course_buckets[cid]
        total_c = b["total_assignments_count"]
        comp_c = b["completed_assignments_count"]
        c_grades = b["grades"]
        courses_summary.append(
            {
                "course_id": cid,
                "total_assignments_count": total_c,
                "completed_assignments_count": comp_c,
                "completion_rate_percent": (
                    min(100.0, round((comp_c / total_c) * 100, 1)) if total_c > 0 else 0.0
                ),
                "graded_assignments_count": len(c_grades),
                "average_grade": (
                    round(sum(c_grades) / len(c_grades), 2) if c_grades else None
                ),
            }
        )

    return {
        "student_id": student_id,
        "course_id": normalized_course_id,
        "available_courses": available_courses,
        "completion_rate_percent": completion_rate_percent,
        "completed_assignments_count": completed_assignments_count,
        "total_assignments_count": total_assignments_count,
        "graded_assignments_count": len(graded_values),
        "student_average": student_average,
        "has_grades": has_grades,
        "message": None if has_grades else "טרם פורסמו ציונים עבורך בקורסים הנבחרים.",
        "courses_summary": courses_summary,
        "assignment_grades": assignment_grades,
        "upcoming_assignments": upcoming_assignments,
    }


@router.get("/me/comparison")
async def get_my_class_comparison(
    course_id: Optional[str] = None,
    current_user: dict = Depends(require_student_or_admin),
):
    """
    Story #39 (4.2.2): Return anonymous comparison of the authenticated student's
    personal average / grades against the class average per course and per assignment.
    Strictly aggregates server-side without exposing any other student's identity or grades.
    """
    student_id = current_user.get("user_id") or current_user.get("id")
    if not student_id:
        raise HTTPException(status_code=401, detail="לא ניתן לזהות את המשתמש המחובר")

    normalized_course_id = (
        course_id.strip()
        if course_id and course_id.strip() and course_id.strip().lower() != "all"
        else None
    )

    try:
        supabase = get_supabase()
        assignments_res = supabase.table("assignments").select("*").execute()
        submissions_res = supabase.table("submissions").select("*").execute()
    except HTTPException:
        raise
    except Exception as e:
        print(f"Database error (GET /analytics/me/comparison): {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch class comparison data from Supabase",
        )

    all_assignments = assignments_res.data or []
    all_submissions = submissions_res.data or []
    published_grades, unpublished_ids = _fetch_published_grades(supabase)
    courses_by_id, courses_by_code = _fetch_courses_safe(supabase)
    enrollments = _fetch_enrollments_safe(supabase)

    allowed_course_keys: Optional[set[str]] = None
    user_role = (current_user.get("role") or "").strip().lower()
    if enrollments and user_role == "student":
        allowed_course_keys = set()
        for row in enrollments:
            if row.get("user_id") == student_id and row.get("course_id"):
                allowed_course_keys.update(
                    _resolve_course_keys(
                        row.get("course_id"), courses_by_id, courses_by_code
                    )
                )
        assignment_by_id = {a.get("id"): a for a in all_assignments if a.get("id")}
        for sub in all_submissions:
            if sub.get("student_id") == student_id:
                linked = assignment_by_id.get(sub.get("assignment_id"))
                if linked and linked.get("course_id"):
                    allowed_course_keys.update(
                        _resolve_course_keys(
                            linked.get("course_id"), courses_by_id, courses_by_code
                        )
                    )

    all_published_assignments = _filter_assignments_for_student(
        all_assignments,
        student_id,
        course_id=None,
        allowed_course_keys=allowed_course_keys,
        courses_by_id=courses_by_id,
        courses_by_code=courses_by_code,
    )
    available_courses = sorted(
        {
            a["course_id"]
            for a in all_published_assignments
            if a.get("course_id")
        }
    )

    relevant_assignments = (
        [
            a
            for a in all_published_assignments
            if _course_matches(
                a.get("course_id"), normalized_course_id, courses_by_id, courses_by_code
            )
        ]
        if normalized_course_id
        else all_published_assignments
    )
    relevant_assignment_ids = {a.get("id") for a in relevant_assignments if a.get("id")}

    # Deduplicate published grades per (assignment_id, student_id) using latest submission
    latest_graded: dict[tuple[str, str], tuple[str, float]] = {}
    for sub in all_submissions:
        a_id = sub.get("assignment_id")
        sub_student_id = sub.get("student_id")
        if not a_id or not sub_student_id or a_id not in relevant_assignment_ids:
            continue

        grade_val, _, _ = _resolve_published_grade(sub, published_grades, unpublished_ids)
        if grade_val is None:
            continue

        key = (a_id, sub_student_id)
        submitted_ts = sub.get("submitted_at") or ""
        if key not in latest_graded or submitted_ts >= latest_graded[key][0]:
            latest_graded[key] = (submitted_ts, grade_val)

    # Group deduplicated grades by assignment_id -> {student_id: grade}
    grades_by_assignment: dict[str, dict[str, float]] = {}
    for (a_id, sub_student_id), (_, grade_val) in latest_graded.items():
        grades_by_assignment.setdefault(a_id, {})[sub_student_id] = grade_val

    assignments_comparison: list[dict[str, Any]] = []
    course_buckets: dict[str, dict[str, Any]] = {}
    overall_student_grades: list[float] = []
    overall_class_grades: list[float] = []
    overall_distinct_students: set[str] = set()

    for assignment in relevant_assignments:
        a_id = assignment.get("id")
        if not a_id:
            continue

        a_course_id = assignment.get("course_id") or "general"
        c_bucket = course_buckets.setdefault(
            a_course_id,
            {
                "student_grades": [],
                "class_grades": [],
                "distinct_students": set(),
            },
        )

        student_grade_map = grades_by_assignment.get(a_id, {})
        my_grade = student_grade_map.get(student_id)
        if my_grade is not None:
            overall_student_grades.append(my_grade)
            c_bucket["student_grades"].append(my_grade)

        for sid, g_val in student_grade_map.items():
            overall_class_grades.append(g_val)
            overall_distinct_students.add(sid)
            c_bucket["class_grades"].append(g_val)
            c_bucket["distinct_students"].add(sid)

        # Only expose anonymous class average when >= MIN_STUDENTS_FOR_CLASS_COMPARISON distinct students have published grades
        if len(student_grade_map) >= MIN_STUDENTS_FOR_CLASS_COMPARISON:
            a_class_avg: Optional[float] = round(
                sum(student_grade_map.values()) / len(student_grade_map), 2
            )
        else:
            a_class_avg = None

        max_grade_raw = assignment.get("max_grade")
        try:
            max_grade = float(max_grade_raw) if max_grade_raw is not None else 100.0
        except (TypeError, ValueError):
            max_grade = 100.0

        assignments_comparison.append(
            {
                "assignment_id": a_id,
                "course_id": a_course_id,
                "assignment_title": assignment.get("title") or a_id,
                "max_grade": max_grade,
                "student_grade": my_grade,
                "class_average": a_class_avg,
                "has_enough_data": my_grade is not None and a_class_avg is not None,
            }
        )

    courses_comparison: list[dict[str, Any]] = []
    for cid in sorted(course_buckets.keys()):
        b = course_buckets[cid]
        c_student_grades = b["student_grades"]
        c_class_grades = b["class_grades"]
        c_distinct_students = b["distinct_students"]

        c_student_avg: Optional[float] = (
            round(sum(c_student_grades) / len(c_student_grades), 2)
            if c_student_grades
            else None
        )
        c_class_avg: Optional[float] = (
            round(sum(c_class_grades) / len(c_class_grades), 2)
            if len(c_distinct_students) >= MIN_STUDENTS_FOR_CLASS_COMPARISON and c_class_grades
            else None
        )
        c_delta: Optional[float] = (
            round(c_student_avg - c_class_avg, 2)
            if c_student_avg is not None and c_class_avg is not None
            else None
        )

        courses_comparison.append(
            {
                "course_id": cid,
                "student_average": c_student_avg,
                "class_average": c_class_avg,
                "delta_from_class": c_delta,
                "has_enough_data": c_student_avg is not None and c_class_avg is not None,
            }
        )

    student_average: Optional[float] = (
        round(sum(overall_student_grades) / len(overall_student_grades), 2)
        if overall_student_grades
        else None
    )
    class_average: Optional[float] = (
        round(sum(overall_class_grades) / len(overall_class_grades), 2)
        if len(overall_distinct_students) >= MIN_STUDENTS_FOR_CLASS_COMPARISON
        and overall_class_grades
        else None
    )
    delta_from_class: Optional[float] = (
        round(student_average - class_average, 2)
        if student_average is not None and class_average is not None
        else None
    )

    has_enough_data = student_average is not None and class_average is not None
    if has_enough_data:
        message: Optional[str] = None
    elif student_average is None:
        message = "טרם פורסמו ציונים עבורך, ולכן אין עדיין מספיק נתונים להשוואה לממוצע הכיתה."
    else:
        message = "אין עדיין מספיק נתונים אנונימיים מסטודנטים נוספים כדי להציג ממוצע כיתתי להשוואה."

    return {
        "student_id": student_id,
        "course_id": normalized_course_id,
        "available_courses": available_courses,
        "student_average": student_average,
        "class_average": class_average,
        "delta_from_class": delta_from_class,
        "has_enough_data": has_enough_data,
        "message": message,
        "courses_comparison": courses_comparison,
        "assignments_comparison": assignments_comparison,
    }