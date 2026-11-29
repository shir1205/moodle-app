"""סיפור 45 - הודעת גיבוי כשה-AI לא זמין (הורחב בסיפור 79).

עוטף כל קריאה ל-Gemini: אם היא נכשלת (עומס 503, תקלת רשת, מפתח חסר,
חריגה מזמן התגובה או ממגבלת הקריאות), מוחזרת הודעה ידידותית עם fallback=True
במקום שגיאה, כדי שהמסך לא יקרוס והפרונט יוכל להציג כפתור "נסה שוב".
"""
import logging

from ai_limits import FALLBACK_NOTICES, REASON_UNAVAILABLE, classify_error

logger = logging.getLogger("backend-ai")

FALLBACK_MESSAGE = FALLBACK_NOTICES[REASON_UNAVAILABLE]


def safe_generate(generate) -> dict:
    """מריץ את הפונקציה generate (קריאה ל-AI) ומחזיר תמיד תשובה מסודרת.

    generate - פונקציה בלי פרמטרים שמחזירה את טקסט התשובה.
    מחזיר: {"answer": str, "fallback": False}
    או, כשיש כשל: {"answer": הודעה, "fallback": True, "reason": סיבה}
    """
    try:
        text = generate()
        if not text or not str(text).strip():
            raise ValueError("Empty response from AI")
        return {"answer": str(text), "fallback": False}
    except Exception as error:  # כל כשל של השירות החיצוני מטופל כאן
        reason = classify_error(error)
        logger.warning("AI fallback (%s): %s", reason, error)
        return {"answer": FALLBACK_NOTICES[reason], "fallback": True, "reason": reason}
