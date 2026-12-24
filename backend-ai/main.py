"""CampuScope AI Assistant (Team 3)"""
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from pydantic import BaseModel

from ai_limits import (  # noqa: E402
    AI_TIMEOUT_SECONDS,
    FALLBACK_NOTICES,
    FEEDBACK_TIMEOUT_SECONDS,
    ai_timeout,
    call_with_timeout,
    classify_error,
)
from fallback import safe_generate
import assignment_data  # noqa: E402
from course_materials import NO_MATERIALS_NOTICE, get_course_materials, materials_prompt_block
from mock_data import get_mock_conversation, save_mock_turn
from navigation import find_destination, is_navigation_question

load_dotenv()
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# חיבור למודול האימות המשותף של צוות 1 (backend-core/auth_middleware.py)
_CORE_DIR = Path(__file__).resolve().parent.parent / "backend-core"
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

from auth_middleware import get_current_user  # noqa: E402

app = FastAPI(title="CampuScope AI Assistant")
from summary_routes import router as summary_router  # noqa: E402

app.include_router(summary_router)

from feedback_drafts_routes import router as feedback_drafts_router  # noqa: E402

app.include_router(feedback_drafts_router)

from practice_routes import router as practice_router  # noqa: E402

app.include_router(practice_router)

from course_sample_routes import router as course_sample_router  # noqa: E402

app.include_router(course_sample_router)

from generate_routes import router as generate_router  # noqa: E402

app.include_router(generate_router)
# מאפשר ל-Frontend (פורט 3000) לפנות לשירות
_cors_origins = ["http://localhost:3000", "http://localhost:5173"]
if os.getenv("FRONTEND_URL"):
    _cors_origins.append(os.getenv("FRONTEND_URL").rstrip("/"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Response-Time-Ms"],
)

logger = logging.getLogger("backend-ai")


@app.middleware("http")
async def add_response_time_header(request: Request, call_next):
    """סיפור 79: מדידת זמן תגובה לכל בקשה - נשלח בכותרת X-Response-Time-Ms."""
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.0f}"
    if elapsed_ms > AI_TIMEOUT_SECONDS * 1000:
        logger.warning("Slow response: %s %.0f ms", request.url.path, elapsed_ms)
    return response


@app.get("/health")
def health():
    """בדיקת תקינות - נבדקת ב-tests/test_integration.py"""
    return {"service": "backend-ai", "status": "ok"}


class Question(BaseModel):
    question: str


def _get_gemini_client() -> genai.Client:
    api_key = os.environ.get("GOOGLE_AI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="GOOGLE_AI_API_KEY is missing")
    return genai.Client(api_key=api_key)


def ask_gemini(question: str) -> str:
    """קריאה ל-Google AI. מיובא כאן כדי שהבדיקות יוכלו לרוץ גם בלי מפתח."""
    client = _get_gemini_client()
    # סיפור 79: מחכים לתשובה לכל היותר 5 שניות
    response = call_with_timeout(
        lambda: client.models.generate_content(
            model=os.environ.get("GOOGLE_AI_MODEL", "gemini-3.5-flash-lite"),
            contents=question,
        )
    )
    return (response.text or "").strip()


@app.post("/ask")
def ask(q: Question, current_user: dict = Depends(get_current_user)):
    """שולח שאלה ל-Google AI ומחזיר את התשובה.
    סיפור 45: אם ה-AI לא זמין, מוחזרת הודעת גיבוי עם fallback=true."""
    if not q.question.strip():
        raise HTTPException(status_code=400, detail="Question must not be empty")
    return safe_generate(lambda: ask_gemini(q.question))


@app.post("/api/ai/navigate")
def navigate(q: Question, current_user: dict = Depends(get_current_user)):
    """סיפור 44: שאלת ניווט - מחזיר הסבר וקישור למסך המתאים."""
    if not q.question.strip():
        raise HTTPException(status_code=400, detail="Question must not be empty")
    result = find_destination(q.question)
    result["is_navigation"] = is_navigation_question(q.question)
    return result


class ChatMessage(BaseModel):
    role: str = "user"
    content: str


class ChatRequest(BaseModel):
    message: str | None = None
    messages: list[ChatMessage] | None = None
    conversation_id: str | None = None
    course_id: str | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    answer: str
    reply: str
    examples: list[str] = []
    fallback: bool = False
    fallback_reason: str | None = None
    materials_used: int = 0
    no_materials: bool = False


def _user_id(current_user: dict) -> str:
    return str(current_user.get("user_id") or current_user.get("id") or "")


def _check_conversation_owner(conv: dict, current_user: dict) -> None:
    """שיחה שייכת למשתמש שיצר אותה בלבד (אדמין יכול לצפות בכל שיחה)."""
    if current_user.get("role") == "admin":
        return
    if str(conv.get("user_id")) != _user_id(current_user):
        raise HTTPException(status_code=403, detail="אין לך הרשאה לצפות בשיחה זו")


@app.post("/api/ai/chat", response_model=ChatResponse)
def ai_chat(req: ChatRequest, current_user: dict = Depends(get_current_user)):
    """Story 42: מענה לשאלות לימודיות עם דוגמאות | Story 43: שמירת הקשר שיחה"""
    incoming_message = (req.message or "").strip()
    incoming_history: list[ChatMessage] = []

    if req.messages:
        user_msgs = [
            m.content.strip()
            for m in req.messages
            if m.role == "user" and m.content.strip()
        ]
        if not incoming_message and user_msgs:
            incoming_message = user_msgs[-1]
        if len(req.messages) > 1:
            incoming_history = req.messages[:-1]

    if not incoming_message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    conv_id = req.conversation_id or f"conv-{uuid4().hex[:8]}"

    # שליפת היסטוריית שיחה קודמת (Story 43)
    existing_conv = get_mock_conversation(conv_id)
    if existing_conv:
        _check_conversation_owner(existing_conv, current_user)
    history_lines = []
    if existing_conv:
        for msg in existing_conv["messages"]:
            role_label = "סטודנט" if msg["role"] == "user" else "עוזר AI"
            history_lines.append(f"{role_label}: {msg['content']}")
    elif incoming_history:
        for msg in incoming_history:
            role_label = "סטודנט" if msg.role == "user" else "עוזר AI"
            history_lines.append(f"{role_label}: {msg.content}")

    # סיפור 7.10: חומרי הקורס האמיתיים מ-Supabase (טבלת course_materials של צוות 2)
    materials_text = ""
    no_materials = False
    materials_count = 0
    if req.course_id:
        materials = get_course_materials(req.course_id)
        materials_text = materials_prompt_block(materials)
        materials_count = len(materials) if materials_text else 0
        no_materials = not materials_text

    history_block = ""
    if history_lines:
        history_block = "\nהיסטוריית השיחה עד כה:\n" + "\n".join(history_lines)

    prompt = (
        "את עוזרת לימודית חכמה לסטודנטים. עני בעברית בצורה ברורה ומסודרת, "
        "והוסיפי דוגמאות להמחשה בסוף התשובה (כל דוגמה בשורה שמתחילה ב-'- ')."
        f"{materials_text}"
        f"{history_block}\n"
        f"שאלה חדשה של הסטודנט: {incoming_message}"
    )

    try:
        raw_text = ask_gemini(prompt)
        if not raw_text:
            raise RuntimeError("Empty response from Gemini")
    except Exception as error:
        fallback_reason = classify_error(error)
        logger.warning("Chat unavailable (%s): %s", fallback_reason, error)
        raise HTTPException(
            status_code=503,
            detail=FALLBACK_NOTICES[fallback_reason].strip(),
        )

    # סיפור 7.10: כשאין חומרים לקורס העוזר אומר זאת במפורש
    if no_materials:
        raw_text = f"{NO_MATERIALS_NOTICE}\n\n{raw_text}"

    # פירוק פשוט של דוגמאות אם המודל החזיר שורות עם מקף
    examples = [
        line.lstrip("- ").strip()
        for line in raw_text.splitlines()
        if line.strip().startswith("- ")
    ][:3]

    save_mock_turn(
        conversation_id=conv_id,
        user_message=incoming_message,
        assistant_answer=raw_text,
        examples=examples,
        course_id=req.course_id,
        user_id=_user_id(current_user),
    )

    return ChatResponse(
        conversation_id=conv_id,
        answer=raw_text,
        reply=raw_text,
        examples=examples,
        ffallback=False,
        fallback_reason=None,
        materials_used=materials_count,
        no_materials=no_materials,
    )


@app.get("/api/ai/conversations/{conversation_id}")
def get_conversation_history(
    conversation_id: str, current_user: dict = Depends(get_current_user)
):
    """Story 43: שליפת היסטוריית הודעות של שיחה קיימת (רק של המשתמש המחובר)"""
    conv = get_mock_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    _check_conversation_owner(conv, current_user)
    return conv


class FeedbackRequest(BaseModel):
    question: str = ""
    solution: str = ""
    course_id: str | None = None
    assignment_id: str | None = None
    # סיפור 3.3: משוב על הגשה אמיתית. בלי פתרון מודבק – נקרא קובץ ההגשה מ-Supabase
    submission_id: str | None = None


class LogicalError(BaseModel):
    issue: str
    location: str = "כללי בפתרון"
    explanation: str
    fix_hint: str = ""


# סיפור 71: הבהרה שמצורפת לכל משוב - המשוב אינו ציון רשמי
FEEDBACK_DISCLAIMER = (
    "משוב אוטומטי לצורכי למידה בלבד ואינו מהווה ציון רשמי או תחליף לבדיקת המתרגל."
)

# סיפור 71: משוב לא כולל ציון או ניקוד. משפטים כאלה מסוננים מהתשובה.
_GRADING_PATTERN = re.compile(
    r"ציון|ניקוד|\d+\s*נקודות|\b\d{1,3}\s*/\s*(?:10|100)\b|\bscore\b|\bgrade\b",
    re.IGNORECASE,
)


def remove_grading(items: list[str]) -> list[str]:
    """מסיר מהרשימה כל משפט שנותן ציון, ניקוד או הערכה מספרית."""
    return [item for item in items if not _GRADING_PATTERN.search(item)]


class FeedbackResponse(BaseModel):
    user_id: str
    course_id: str | None = None
    assignment_id: str | None = None
    positive_points: list[str]
    logical_errors: list[LogicalError]
    improvement_suggestions: list[str]
    is_logical_valid: bool
    is_fallback: bool = False
    fallback_reason: str | None = None
    disclaimer: str = FEEDBACK_DISCLAIMER


def _extract_json_block(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No valid JSON object in model response")
    return json.loads(cleaned[start : end + 1])



# ---------------------------------------------------------------------------
# סיפור 3.3: משוב על מטלה והגשה אמיתיות
# ---------------------------------------------------------------------------
NO_SUBMISSION_DETAIL = "לא נמצאה הגשה שלך למטלה הזו. אפשר להדביק את הפתרון ידנית."
UNREADABLE_SUBMISSION_DETAIL = (
    "לא ניתן היה לקרוא את קובץ ההגשה. אפשר להדביק את הפתרון ידנית."
)


def _load_real_assignment(
    req: "FeedbackRequest", user: dict, question: str, solution: str
) -> tuple[str, str, str | None]:
    """משלים שאלה ופתרון מהמטלה וההגשה ב-Supabase. מחזיר (שאלה, פתרון, קורס)."""
    submission = None
    if req.submission_id:
        submission = assignment_data.get_submission(req.submission_id)
        if submission is None:
            raise HTTPException(status_code=404, detail="ההגשה לא נמצאה")
        if not assignment_data.can_use_submission(submission, user):
            raise HTTPException(status_code=403, detail="אין לך הרשאה לצפות בהגשה זו")

    assignment_id = req.assignment_id or (submission or {}).get("assignment_id")
    assignment = assignment_data.get_assignment(assignment_id) if assignment_id else None
    if req.assignment_id and assignment is None:
        raise HTTPException(status_code=404, detail="המטלה לא נמצאה")

    course_id = req.course_id or (assignment or {}).get("course_id")
    if not question and assignment:
        question = assignment_data.assignment_question(assignment)

    if not solution:
        if submission is None and assignment is not None:
            submission = assignment_data.find_student_submission(
                assignment["id"], _user_id(user)
            )
            if submission is None:
                raise HTTPException(status_code=400, detail=NO_SUBMISSION_DETAIL)
        if submission is not None:
            solution = assignment_data.submission_text(submission)
            if not solution:
                raise HTTPException(status_code=400, detail=UNREADABLE_SUBMISSION_DETAIL)
    return question, solution, course_id


@app.post("/api/ai/feedback", response_model=FeedbackResponse)
def ai_feedback(
    req: FeedbackRequest,
    current_user: dict = Depends(get_current_user),
):
    """Story 69 (3.3.1): משוב ראשוני על פתרון | Story 70 (3.3.2): זיהוי טעויות לוגיות"""
    question_text = (req.question or "").strip()
    solution_text = (req.solution or "").strip()
    course_id = req.course_id

    # סיפור 3.3: השאלה וההגשה מגיעות מהמטלה האמיתית כשהן לא הודבקו ידנית
    if req.assignment_id or req.submission_id:
        question_text, solution_text, course_id = _load_real_assignment(
            req, current_user, question_text, solution_text
        )

    # אם חסרה שאלה או פתרון — לא שולחים בקשה לשירות ה-AI
    if not question_text and not solution_text:
        raise HTTPException(
            status_code=400,
            detail="יש להשלים את השאלה ואת הפתרון לפני קבלת משוב",
        )
    if not question_text:
        raise HTTPException(
            status_code=400,
            detail="יש להשלים את שדה השאלה החסר לפני קבלת משוב",
        )
    if not solution_text:
        raise HTTPException(
            status_code=400,
            detail="יש להשלים את שדה הפתרון החסר לפני קבלת משוב",
        )

    no_materials_note: str | None = None
    materials_text = ""
    if course_id:
        materials_text = materials_prompt_block(get_course_materials(course_id))
        if not materials_text:
            no_materials_note = (
                f"לא נמצאו חומרי לימוד עבור הקורס ({course_id}); "
                "המשוב מבוסס על השאלה והפתרון בלבד."
            )

    assignment_line = f"\nמזהה מטלה: {req.assignment_id}" if req.assignment_id else ""

    prompt = (
        "את עוזרת הוראה אקדמית בעברית. נתח את הפתרון של הסטודנטית לשאלה, "
        "והחזר תשובת JSON בלבד (ללא טקסט נוסף וללא markdown) במבנה המדויק הבא:\n"
        "{\n"
        '  "positive_points": ["נקודה חיובית 1"],\n'
        '  "logical_errors": [\n'
        "    {\n"
        '      "issue": "שם קצר של הטעות הלוגית",\n'
        '      "location": "החלק בפתרון שבו מופיעה הטעות",\n'
        '      "explanation": "הסבר מדוע יש כאן טעות לוגית",\n'
        '      "fix_hint": "רמז קצר לתיקון"\n'
        "    }\n"
        "  ],\n"
        '  "improvement_suggestions": ["הצעה לשיפור 1"]\n'
        "}\n"
        "אם אין טעויות לוגיות, החזר רשימה ריקה עבור logical_errors.\n"
        "בשדה improvement_suggestions כתבי 2 עד 4 המלצות מעשיות וקונקרטיות לשיפור הפתרון: "
        "כל המלצה מתחילה בפועל (למשל 'הוסיפי', 'בדקי', 'פצלי') ומתייחסת לחלק מסוים בפתרון.\n"
        "אסור לתת ציון, ניקוד או הערכה מספרית, ואסור לכתוב אם הפתרון 'עובר' או 'נכשל' - "
        "זהו משוב לימודי בלבד."
        f"{assignment_line}{materials_text}\n"
        f"השאלה:\n{question_text}\n\n"
        f"פתרון הסטודנטית:\n{solution_text}"
    )

    try:
        with ai_timeout(FEEDBACK_TIMEOUT_SECONDS):
            raw_text = ask_gemini(prompt)
        parsed = _extract_json_block(raw_text)

        positive_points = remove_grading([
            str(item).strip()
            for item in parsed.get("positive_points", [])
            if str(item).strip()
        ]) or ["הפתרון מנסה להתמודד ישירות עם דרישות השאלה"]

        raw_errors = parsed.get("logical_errors", [])
        logical_errors: list[LogicalError] = []
        if isinstance(raw_errors, list):
            for err in raw_errors:
                if isinstance(err, dict) and str(err.get("issue", "")).strip():
                    logical_errors.append(
                        LogicalError(
                            issue=str(err.get("issue")).strip(),
                            location=str(err.get("location") or "כללי בפתרון").strip(),
                            explanation=str(
                                err.get("explanation") or "נמצאה בעיה לוגית בפתרון"
                            ).strip(),
                            fix_hint=str(err.get("fix_hint") or "").strip(),
                        )
                    )

        improvement_suggestions = remove_grading([
            str(item).strip()
            for item in parsed.get("improvement_suggestions", [])
            if str(item).strip()
        ]) or ["מומלץ לבדוק מקרי קצה ולאמת כל שלב מול הגדרות השאלה"]

        if no_materials_note:
            improvement_suggestions.insert(0, no_materials_note)

        return FeedbackResponse(
            user_id=str(current_user.get("user_id", "")),
            course_id=course_id,
            assignment_id=req.assignment_id,
            positive_points=positive_points,
            logical_errors=logical_errors,
            improvement_suggestions=improvement_suggestions,
            is_logical_valid=len(logical_errors) == 0,
            is_fallback=False,
        )
    except HTTPException:
        raise
    except Exception as error:
        reason = classify_error(error)  # סיפור 79: timeout / rate_limit / unavailable
        logger.warning("Feedback fallback (%s): %r", reason, error)
        notice = FALLBACK_NOTICES.get(reason, "").strip()
        fallback_line = (
            f"{notice} " if notice else ""
        ) + (
            "השירות אינו זמין כרגע ומוצגת תשובת גיבוי; "
            "נסי שוב מאוחר יותר או בדקי ידנית מקרי קצה ותנאי עצירה."
        )
        fallback_suggestions = [fallback_line]
        if no_materials_note:
            fallback_suggestions.insert(0, no_materials_note)

        return FeedbackResponse(
            user_id=str(current_user.get("user_id", "")),
            course_id=course_id,
            assignment_id=req.assignment_id,
            positive_points=[],
            logical_errors=[],
            improvement_suggestions=fallback_suggestions,
            is_logical_valid=False,
            is_fallback=True,
            fallback_reason=reason,
        )