"""סיפור 3.2: הכפתור "הדבק דוגמה מתוך הקורס" מחזיר טקסט מחומר לימוד אמיתי."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import course_materials
from auth_middleware import get_current_user

router = APIRouter()

NO_SAMPLE_DETAIL = "לקורס הזה עדיין לא הועלו חומרי לימוד שאפשר לסכם"


class CourseSampleRequest(BaseModel):
    course_id: str | None = None
    material_id: str | None = None


class CourseSampleResponse(BaseModel):
    material_id: str | None = None
    title: str
    text: str
    source: str  # file = תוכן הקובץ, description = כותרת ותיאור בלבד
    materials_count: int
    next_material_id: str | None = None


@router.post("/api/ai/course-sample", response_model=CourseSampleResponse)
def course_sample(req: CourseSampleRequest, current_user: dict = Depends(get_current_user)):
    course_id = (req.course_id or "").strip()
    if not course_id:
        raise HTTPException(status_code=400, detail="יש לבחור קורס כדי להדביק דוגמה")
    sample = course_materials.get_course_sample(course_id, req.material_id)
    if not sample:
        raise HTTPException(status_code=404, detail=NO_SAMPLE_DETAIL)
    return sample
