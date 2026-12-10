"""Isolated HTTP trigger from backend-courses to backend-core (Story 7.8 / #232).

Uses Python's built-in urllib.request (zero extra pip dependencies).
Failures are logged cleanly and never fail assignment creation/publishing.
"""

import json
import logging
import os
from typing import Optional
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

DEFAULT_BACKEND_CORE_URL = "http://backend-core:8000"
TRIGGER_TIMEOUT_SECONDS = 5


def trigger_assignment_published_notifications(
    course_id: str,
    assignment_id: str,
    assignment_title: str,
    due_date: Optional[str] = None,
    course_name: Optional[str] = None,
    authorization: Optional[str] = None,
) -> dict:
    """Notify backend-core that an assignment was published.

    Always catches exceptions and returns a summary dict so publishing never fails.
    """
    auth_header = (authorization or "").strip()
    if not auth_header:
        logger.warning(
            "Skipping assignment-published notification trigger for assignment_id=%s: missing Authorization header",
            assignment_id,
        )
        return {"triggered": False, "reason": "missing_authorization"}

    base_url = os.getenv("BACKEND_CORE_URL", DEFAULT_BACKEND_CORE_URL).strip().rstrip("/")
    url = f"{base_url}/notifications/assignment-published"

    payload_dict = {
        "course_id": course_id,
        "assignment_id": assignment_id,
        "assignment_title": assignment_title,
        "course_name": course_name,
        "due_date": due_date,
    }
    data = json.dumps(payload_dict).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": auth_header,
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=TRIGGER_TIMEOUT_SECONDS) as response:
            raw_body = response.read().decode("utf-8") if response else ""
            body = json.loads(raw_body) if raw_body else {}
            return {"triggered": True, "response": body}
    except urllib.error.HTTPError as exc:
        logger.error(
            "Notification trigger returned HTTP %s for assignment_id=%s",
            exc.code,
            assignment_id,
        )
        return {"triggered": False, "reason": f"http_{exc.code}"}
    except Exception as exc:
        logger.error(
            "Notification trigger failed for assignment_id=%s (%s)",
            assignment_id,
            exc.__class__.__name__,
        )
        return {"triggered": False, "reason": "request_failed"}
