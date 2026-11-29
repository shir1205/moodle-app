"""סיפור 79 - מענה מהיר של מודול ה-AI תחת עומס.

1. הגבלת זמן: כל קריאה ל-Gemini מוגבלת ל-5 שניות (אפשר לשנות דרך AI_TIMEOUT_SECONDS).
   אם אין תשובה בזמן, הקריאה נחשבת כשל ומוחזרת תשובת גיבוי במקום להשאיר את הסטודנט לחכות.
2. זיהוי Rate Limit: כש-Gemini מחזיר 429 / RESOURCE_EXHAUSTED (יותר מדי בקשות),
   מוחזרת הודעה ברורה שמסבירה שצריך לחכות רגע ולנסות שוב.
"""
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError

logger = logging.getLogger("backend-ai")

AI_TIMEOUT_SECONDS = float(os.environ.get("AI_TIMEOUT_SECONDS", "5"))

# סיבות אפשריות לתשובת גיבוי
REASON_TIMEOUT = "timeout"
REASON_RATE_LIMIT = "rate_limit"
REASON_UNAVAILABLE = "unavailable"

FALLBACK_NOTICES = {
    REASON_TIMEOUT: (
        "שירות ה-AI לא הספיק לענות בזמן (מעל 5 שניות). "
        "אפשר ללחוץ על 'נסה שוב' בעוד כמה רגעים."
    ),
    REASON_RATE_LIMIT: (
        "שירות ה-AI קיבל יותר מדי בקשות בזמן קצר. "
        "יש להמתין כדקה ואז ללחוץ על 'נסה שוב'."
    ),
    REASON_UNAVAILABLE: (
        "שירות ה-AI עמוס או לא זמין כרגע. השאלה שלך נשמרה, "
        "אפשר ללחוץ על 'נסה שוב' בעוד כמה רגעים."
    ),
}

_executor = ThreadPoolExecutor(max_workers=8)


class AITimeoutError(Exception):
    """ה-AI לא ענה בזמן שהוקצב."""


def call_with_timeout(func, timeout: float | None = None):
    """מריץ את func (בלי פרמטרים) ומחכה לתשובה לכל היותר timeout שניות."""
    seconds = AI_TIMEOUT_SECONDS if timeout is None else timeout
    future = _executor.submit(func)
    try:
        return future.result(timeout=seconds)
    except FutureTimeoutError:
        future.cancel()
        logger.warning("AI call exceeded %.1f seconds", seconds)
        raise AITimeoutError(f"AI did not respond within {seconds} seconds")


def is_rate_limit_error(error: Exception) -> bool:
    """האם השגיאה היא חריגה ממגבלת הקריאות (429 / RESOURCE_EXHAUSTED)."""
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    if code == 429:
        return True
    text = str(error).upper()
    return any(
        marker in text
        for marker in ("429", "RESOURCE_EXHAUSTED", "RATE LIMIT", "RATE_LIMIT", "QUOTA")
    )


def classify_error(error: Exception) -> str:
    """מחזיר את סיבת הכשל: timeout / rate_limit / unavailable."""
    if isinstance(error, AITimeoutError):
        return REASON_TIMEOUT
    if is_rate_limit_error(error):
        return REASON_RATE_LIMIT
    return REASON_UNAVAILABLE
