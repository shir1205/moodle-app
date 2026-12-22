"""סטטוס שירות המייל ובדיקת שליחה למנהל (ליקוי 14)."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from supabase import create_client

import email_service
from rbac import require_admin

router = APIRouter(prefix="/admin", tags=["Email status"])


def _notifications_today():
    try:
        key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
        db = create_client(os.environ["SUPABASE_URL"], key)
        start = datetime.now(ZoneInfo("Asia/Jerusalem")).replace(hour=0, minute=0, second=0, microsecond=0)
        res = db.table("notifications").select("id", count="exact").gte("created_at", start.isoformat()).execute()
        return res.count
    except Exception as exc:
        print(f"Notification count failed: {exc}")
        return None


@router.get("/email-status")
def email_status(current_user: dict = Depends(require_admin)):
    return {
        "provider": email_service.provider_name(),
        "sent": email_service.STATS["sent"],
        "failed": email_service.STATS["failed"],
        "notifications_today": _notifications_today(),
    }


@router.post("/email-test")
def email_test(current_user: dict = Depends(require_admin)):
    result = email_service.send_email(
        current_user.get("email") or "", "CampuScope - מייל בדיקה", "שירות המייל פועל."
    )
    if result.status != "sent":
        raise HTTPException(status_code=502, detail=f"השליחה נכשלה: {result.error}")
    return {"status": "sent", "provider": result.provider, "to": current_user.get("email")}
