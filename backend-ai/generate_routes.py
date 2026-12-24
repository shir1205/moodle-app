"""ליקוי 17 (ספרינט 4): יצירת טקסט חופשי מ-Gemini עבור שלוש פונקציות בפרונט:
תובנות AI על הכיתה (מרצה), המלצה אישית לסטודנט, וטיוטת הודעת עידוד.

עד עכשיו הן עברו דרך frontend/server.ts, אבל האתר החי ב-Render הוא Static Site
ולכן server.ts לא רץ שם בכלל. עכשיו הן עוברות דרך backend-ai, כמו שאר ה-AI.
"""
import logging
import sys
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from google.genai import types
from pydantic import BaseModel, Field

_CORE_DIR = Path(__file__).resolve().parent.parent / "backend-core"
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

from auth_middleware import get_current_user  # noqa: E402
from ai_client import AIUnavailableError, _client, _model_chain  # noqa: E402
from ai_limits import (  # noqa: E402
    FALLBACK_NOTICES,
    FEEDBACK_TIMEOUT_SECONDS,
    REASON_UNAVAILABLE,
    call_with_timeout,
    classify_error,
)

logger = logging.getLogger("backend-ai")
router = APIRouter()

GENERATE_BUDGET_SECONDS = 20.0
DEFAULT_SYSTEM_INSTRUCTION = (
    "אתה עוזר פדגוגי ומומחה אקדמי של מערכת CampuScope. "
    "השב תמיד בעברית רהוטה, מקצועית ומעודדת לסטודנטים ולמרצים."
)


class GenerateRequest(BaseModel):
    prompt: str = Field(default="", max_length=8000)
    systemInstruction: str | None = Field(default=None, max_length=2000)


class GenerateResponse(BaseModel):
    text: str


def _generate_text(prompt: str, system_instruction: str) -> str:
    """קורא ל-Gemini (עם מודלי גיבוי ותקציב זמן כולל) ומחזיר טקסט."""
    client = _client()
    deadline = time.monotonic() + GENERATE_BUDGET_SECONDS
    last_exc: Exception | None = None

    for model in _model_chain():
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            break
        try:
            response = call_with_timeout(
                lambda m=model: client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.7,
                    ),
                ),
                min(FEEDBACK_TIMEOUT_SECONDS, remaining),
            )
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("Gemini generate failed (model=%s): %s", model, exc)
            continue
        text = (response.text or "").strip()
        if text:
            return text
        logger.warning("Gemini returned an empty answer (model=%s)", model)

    raise AIUnavailableError(classify_error(last_exc) if last_exc else REASON_UNAVAILABLE)


@router.post("/api/ai/generate", response_model=GenerateResponse)
def generate(req: GenerateRequest, current_user: dict = Depends(get_current_user)):
    """מקבל הודעה ומחזיר תשובה מ-Gemini. דורש משתמש מחובר."""
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="יש להזין טקסט לשליחה")
    try:
        text = _generate_text(req.prompt, req.systemInstruction or DEFAULT_SYSTEM_INSTRUCTION)
    except AIUnavailableError as exc:
        # ההודעה בעברית מוצגת למשתמש; הפרונט מציג אותה כשהיא בעברית
        notice = FALLBACK_NOTICES.get(exc.reason, FALLBACK_NOTICES[REASON_UNAVAILABLE])
        raise HTTPException(status_code=503, detail=notice) from exc
    return {"text": text}
