"""סיפור 3.2: חילוץ טקסט מקבצי חומרי הלימוד (PDF / DOCX / PPTX).

הפונקציות כאן לא תלויות ב-FastAPI או ב-Supabase, כדי שיהיה קל לבדוק אותן.
"""
import io
import logging

logger = logging.getLogger("backend-ai")

MAX_SAMPLE_WORDS = 2000  # כמו המגבלה של מחולל הסיכומים


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _docx_text(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs)


def _pptx_text(data: bytes) -> str:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    lines = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in paragraph.runs)
                    if text.strip():
                        lines.append(text)
    return "\n".join(lines)


_EXTRACTORS = {"PDF": _pdf_text, "DOCX": _docx_text, "PPTX": _pptx_text}


def extract_text(data: bytes, file_type: str) -> str:
    """מחזיר את הטקסט שבקובץ, או מחרוזת ריקה אם אי אפשר לקרוא אותו."""
    extractor = _EXTRACTORS.get((file_type or "").strip().upper().lstrip("."))
    if not extractor or not data:
        return ""
    try:
        text = extractor(data)
    except Exception as error:  # noqa: BLE001 - קובץ פגום לא מפיל את השירות
        logger.warning("Could not extract text from %s file: %s", file_type, error)
        return ""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def limit_words(text: str, max_words: int = MAX_SAMPLE_WORDS) -> str:
    """חותך טקסט ארוך כך שיעבור את מגבלת המילים של מחולל הסיכומים."""
    words = text.split()
    if len(words) <= max_words:
        return text
    kept = 0
    out_lines = []
    for line in text.splitlines():
        line_words = line.split()
        if kept + len(line_words) > max_words:
            out_lines.append(" ".join(line_words[: max_words - kept]))
            break
        out_lines.append(line)
        kept += len(line_words)
    return "\n".join(out_lines).strip()
