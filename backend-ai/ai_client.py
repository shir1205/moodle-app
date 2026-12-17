"""שכבת קריאה משותפת ל-Gemini (ספרינט 2): מודלי גיבוי ותקציב זמן כולל."""
import logging
import os
import time

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from ai_limits import AI_TIMEOUT_SECONDS, REASON_UNAVAILABLE, call_with_timeout, classify_error

logger = logging.getLogger("backend-ai")


class AIUnavailableError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class AIBadResponseError(Exception):
    pass


def _api_key() -> str | None:
    return os.environ.get("GOOGLE_AI_API_KEY") or os.environ.get("GOOGLE_AI_KEY")


def _client() -> genai.Client:
    key = _api_key()
    if not key:
        raise AIUnavailableError(REASON_UNAVAILABLE)
    return genai.Client(api_key=key)


def _model_chain() -> list[str]:
    # המודל הראשי הוא אותו מודל מהיר שהצ'אט משתמש בו. gemini-3.8-flash איטי מדי לתקציב של
    # 10 שניות: הוא "אכל" 8 שניות ולמודל הגיבוי נשארו 2, ולכן הסיכום נכשל תמיד.
    primary = os.environ.get("GOOGLE_AI_MODEL", "gemini-3.5-flash-lite")
    extra = os.environ.get("GOOGLE_AI_FALLBACK_MODELS", "")
    return [primary, *[m.strip() for m in extra.split(",") if m.strip()]]


def generate_json(
    prompt: str,
    schema: type[BaseModel],
    *,
    per_call_timeout: float | None = None,
    budget_seconds: float = 10.0,
) -> BaseModel:
    """קורא ל-Gemini ומחזיר אובייקט מאומת. עוצר כשנגמר התקציב הכולל."""
    client = _client()
    per_call = per_call_timeout or AI_TIMEOUT_SECONDS
    deadline = time.monotonic() + budget_seconds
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
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=0.4,
                    ),
                ),
                min(per_call, remaining),
            )
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("Gemini call failed (model=%s): %s", model, exc)
            continue
        try:
            return schema.model_validate_json(response.text or "")
        except ValidationError as exc:
            logger.warning("Invalid model output: %s", exc)
            raise AIBadResponseError(str(exc)) from exc

    raise AIUnavailableError(classify_error(last_exc) if last_exc else REASON_UNAVAILABLE)