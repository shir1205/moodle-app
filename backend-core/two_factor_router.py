import hashlib
import os
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr
from supabase import Client, create_client

router = APIRouter(prefix="/2fa", tags=["2FA"])

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")

CODE_TTL_MINUTES = 10
MAX_ATTEMPTS = 5


class SendCodeRequest(BaseModel):
    user_id: str
    email: EmailStr


class VerifyCodeRequest(BaseModel):
    user_id: str
    code: str


def _get_supabase() -> Client:
    url = os.environ.get("SUPABASE_URL")
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_SECRET_KEY")
        or os.environ.get("SUPABASE_KEY")
    )
    if not url or not key:
        raise HTTPException(
            status_code=500, detail="חיבור ל-Supabase אינו מוגדר בשרת"
        )
    return create_client(url, key)


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _send_email_otp(to_email: str, code: str) -> None:
    if not SMTP_USER or not SMTP_PASSWORD:
        raise HTTPException(status_code=500, detail="SMTP credentials are missing")

    body = (
        f"קוד האימות שלך ל-CampuScope הוא: {code}\n\n"
        f"הקוד תקף ל-{CODE_TTL_MINUTES} דקות.\n"
        "אם לא ביקשת קוד זה, אפשר להתעלם מהודעה זו."
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = "CampuScope – קוד אימות דו-שלבי (2FA)"
    msg["From"] = SMTP_USER
    msg["To"] = to_email

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)


@router.post("/send")
def send_2fa_code(payload: SendCodeRequest):
    supabase = _get_supabase()

    code = f"{secrets.randbelow(1000000):06d}"
    code_hash = _hash_code(code)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(minutes=CODE_TTL_MINUTES)
    ).isoformat()

    # ביטול קודים קודמים שלא נוצלו
    supabase.table("two_factor_codes").update({"used": True}).eq(
        "user_id", payload.user_id
    ).eq("used", False).execute()

    # שמירת הקוד החדש
    supabase.table("two_factor_codes").insert(
        {
            "user_id": payload.user_id,
            "code_hash": code_hash,
            "expires_at": expires_at,
            "attempts": 0,
            "used": False,
        }
    ).execute()

    try:
        _send_email_otp(payload.email, code)
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Failed to send email: {str(e)}"
        )

    return {"status": "sent"}


@router.post("/verify")
def verify_2fa_code(payload: VerifyCodeRequest):
    supabase = _get_supabase()

    res = (
        supabase.table("two_factor_codes")
        .select("*")
        .eq("user_id", payload.user_id)
        .eq("used", False)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )

    if not res.data:
        raise HTTPException(
            status_code=400, detail="לא נמצא קוד פעיל. שלחי קוד חדש."
        )

    record = res.data[0]
    expires_at = datetime.fromisoformat(
        record["expires_at"].replace("Z", "+00:00")
    )

    if datetime.now(timezone.utc) > expires_at:
        supabase.table("two_factor_codes").update({"used": True}).eq(
            "id", record["id"]
        ).execute()
        raise HTTPException(
            status_code=400, detail="פג תוקפו של הקוד. שלחי קוד חדש."
        )

    if record["attempts"] >= MAX_ATTEMPTS:
        supabase.table("two_factor_codes").update({"used": True}).eq(
            "id", record["id"]
        ).execute()
        raise HTTPException(
            status_code=429,
            detail="יותר מדי ניסיונות שגויים. שלחי קוד חדש.",
        )

    if _hash_code(payload.code.strip()) != record["code_hash"]:
        supabase.table("two_factor_codes").update(
            {"attempts": record["attempts"] + 1}
        ).eq("id", record["id"]).execute()
        raise HTTPException(status_code=400, detail="הקוד שגוי, נסי שוב.")

    supabase.table("two_factor_codes").update({"used": True}).eq(
        "id", record["id"]
    ).execute()
    return {"status": "verified"}