"""התראות על הגשה חדשה (למרצה) ועל פרסום ציון (לסטודנט). ליקויים 12, 13.

רצות ברקע, וכישלון בהן לא מכשיל את ההגשה או את הציון.
"""
import logging

logger = logging.getLogger(__name__)


def _wants(db, user_id: str, column: str) -> bool:
    try:
        res = db.table("notification_preferences").select(column).eq("user_id", user_id).execute()
        return not (res.data and res.data[0].get(column) is False)
    except Exception as exc:
        logger.warning("Preference lookup failed: %s", exc)
        return True


def _insert(db, user_id: str, title: str, message: str, link: str) -> None:
    db.table("notifications").insert(
        {"user_id": user_id, "title": title, "message": message, "is_read": False, "link": link}
    ).execute()


def notify_new_submission(db, assignment_id: str) -> None:
    try:
        a = db.table("assignments").select("title, course_id").eq("id", assignment_id).execute().data[0]
        course_id = a["course_id"]
        course = db.table("courses").select("title, lecturer_id").eq("id", course_id).execute().data[0]
        lecturers = {str(course.get("lecturer_id") or "")}
        try:
            rows = db.table("course_lecturers").select("lecturer_id").eq("course_id", course_id).execute().data
            lecturers |= {str(r.get("lecturer_id") or "") for r in rows or []}
        except Exception as exc:
            logger.warning("course_lecturers lookup failed: %s", exc)

        for uid in lecturers - {""}:
            if _wants(db, uid, "submission_in_app"):
                _insert(
                    db,
                    uid,
                    f"הגשה חדשה: {a['title']}",
                    f"התקבלה הגשה שטרם נבדקה במטלה \"{a['title']}\" בקורס {course['title']}.",
                    f"/courses/{course_id}/assignments/{assignment_id}",
                )
    except Exception as exc:
        logger.error("New-submission notification failed: %s", exc)


def notify_grade_published(db, submission_id: str) -> None:
    try:
        sub = db.table("submissions").select("student_id, assignment_id").eq("id", submission_id).execute().data[0]
        a = db.table("assignments").select("title, course_id").eq("id", sub["assignment_id"]).execute().data[0]
        if _wants(db, sub["student_id"], "grade_in_app"):
            _insert(
                db,
                sub["student_id"],
                f"פורסם ציון במטלה: {a['title']}",
                f"הציון שלך במטלה \"{a['title']}\" פורסם.",
                f"/courses/{a['course_id']}/assignments/{sub['assignment_id']}",
            )
    except Exception as exc:
        logger.error("Grade notification failed: %s", exc)
