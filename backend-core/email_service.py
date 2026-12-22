"""Email delivery service for CampuScope (Story 7.8 / #232).

Reads all mail provider settings strictly from environment variables:
1. Resend API (priority 1 when RESEND_API_KEY is set)
2. SMTP with STARTTLS (priority 2 when SMTP_HOST, SMTP_USER, SMTP_PASSWORD are set)
3. Unconfigured -> logs a warning and returns status="skipped" without raising.

All delivery errors are caught and logged without exposing secrets, so email
failures never fail in-app notification creation or assignment publishing.
"""

from dataclasses import dataclass
from email.message import EmailMessage
import json
import logging
import os
import smtplib
from typing import Optional
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"
DEFAULT_RESEND_FROM = "CampuScope <onboarding@resend.dev>"
DEFAULT_SMTP_PORT = 587
EMAIL_TIMEOUT_SECONDS = 10


@dataclass
class EmailResult:
    status: str  # "sent" | "failed" | "skipped"
    provider: str  # "resend" | "smtp" | "none"
    error: Optional[str] = None


def is_valid_email(email: Optional[str]) -> bool:
    cleaned = (email or "").strip()
    if not cleaned or "@" not in cleaned:
        return False
    local, _, domain = cleaned.partition("@")
    return bool(local and "." in domain)


def _send_via_resend(to_email: str, subject: str, body_text: str, api_key: str) -> EmailResult:
    sender = (
        os.getenv("EMAIL_FROM", "").strip()
        or os.getenv("SMTP_FROM", "").strip()
        or DEFAULT_RESEND_FROM
    )
    payload = json.dumps(
        {
            "from": sender,
            "to": [to_email],
            "subject": subject,
            "text": body_text,
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        RESEND_API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "CampuScope/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=EMAIL_TIMEOUT_SECONDS) as response:
            status_code = getattr(response, "status", 200)
            if 200 <= status_code < 300:
                return EmailResult(status="sent", provider="resend")
            logger.error(
                "Resend email delivery returned HTTP %s for recipient %s",
                status_code,
                to_email,
            )
            return EmailResult(
                status="failed",
                provider="resend",
                error=f"HTTP {status_code}",
            )
    except urllib.error.HTTPError as exc:
        logger.error(
            "Resend email delivery HTTP error %s for recipient %s",
            exc.code,
            to_email,
        )
        return EmailResult(status="failed", provider="resend", error=f"HTTP {exc.code}")
    except Exception as exc:
        logger.error(
            "Resend email delivery failed for recipient %s: %s",
            to_email,
            exc.__class__.__name__,
        )
        return EmailResult(status="failed", provider="resend", error=str(exc))


def _send_via_smtp(
    to_email: str,
    subject: str,
    body_text: str,
    host: str,
    port: int,
    user: str,
    password: str,
) -> EmailResult:
    sender = (
        os.getenv("SMTP_FROM", "").strip()
        or os.getenv("EMAIL_FROM", "").strip()
        or user
    )
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(host, port, timeout=EMAIL_TIMEOUT_SECONDS) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)
        return EmailResult(status="sent", provider="smtp")
    except Exception as exc:
        logger.error(
            "SMTP email delivery failed for recipient %s via %s:%s (%s)",
            to_email,
            host,
            port,
            exc.__class__.__name__,
        )
        return EmailResult(status="failed", provider="smtp", error=str(exc))


def _deliver(to_email: str, subject: str, body_text: str) -> EmailResult:
    """Send a plain-text email using configured environment variables.

    Never raises exceptions; failures and missing configuration are logged cleanly.
    """
    recipient = (to_email or "").strip()
    if not is_valid_email(recipient):
        logger.warning("Skipping email send: invalid or empty recipient address")
        return EmailResult(status="skipped", provider="none", error="invalid_recipient")

    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_api_key:
        return _send_via_resend(recipient, subject, body_text, resend_api_key)

    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    if smtp_host and smtp_user and smtp_password:
        raw_port = os.getenv("SMTP_PORT", str(DEFAULT_SMTP_PORT)).strip()
        try:
            smtp_port = int(raw_port)
        except ValueError:
            logger.warning(
                "Invalid SMTP_PORT value; falling back to default port %s",
                DEFAULT_SMTP_PORT,
            )
            smtp_port = DEFAULT_SMTP_PORT
        return _send_via_smtp(
            recipient,
            subject,
            body_text,
            smtp_host,
            smtp_port,
            smtp_user,
            smtp_password,
        )

    logger.warning(
        "Email provider is not configured (set RESEND_API_KEY or SMTP_HOST/SMTP_USER/SMTP_PASSWORD); skipping email to %s",
        recipient,
    )
    return EmailResult(status="skipped", provider="none", error="provider_not_configured")


# מונה בזיכרון (מתאפס בהפעלה מחדש של השרת) - ליקוי 14
STATS = {"sent": 0, "failed": 0}


def send_email(to_email: str, subject: str, body_text: str) -> EmailResult:
    result = _deliver(to_email, subject, body_text)
    if result.status in STATS:
        STATS[result.status] += 1
    return result


def provider_name() -> str:
    if os.getenv("RESEND_API_KEY", "").strip():
        return "resend"
    if all(os.getenv(k, "").strip() for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD")):
        return "smtp"
    return "none"
