import json

import pytest
from fastapi.testclient import TestClient

import ai_client
import feedback_drafts_routes as fdr
import main
from auth_middleware import get_current_user

client = TestClient(main.app)

LECTURER = {"user_id": "lec-1", "role": "lecturer"}
STUDENT = {"user_id": "stu-1", "role": "student"}
OTHER = {"user_id": "stu-2", "role": "student"}

GOOD = json.dumps(
    {
        "feedback": "הפתרון נכון ברובו, חסר טיפול במקרי קצה.",
        "improvement_points": ["להוסיף תנאי עצירה"],
        "rubric_assessment": [{"criterion": "נכונות", "comment": "טובה"}],
    },
    ensure_ascii=False,
)
BODY = {
    "solution": "def fact(n): return n * fact(n - 1)",
    "rubric": "נכונות (50), יעילות (50)",
    "question": "כתבי פונקציה לחישוב עצרת",
    "submission_id": "sub-1",
    "student_id": "stu-1",
}


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeClient:
    def __init__(self, behaviour, calls):
        self.models = self
        self._b, self._calls = behaviour, calls

    def generate_content(self, model, contents, config):
        self._calls.append(contents)
        return FakeResponse(self._b())


def as_user(user):
    main.app.dependency_overrides[get_current_user] = lambda: user


def use_gemini(monkeypatch, behaviour):
    calls = []
    monkeypatch.setattr(ai_client, "_client", lambda: FakeClient(behaviour, calls))
    return calls


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setenv("GOOGLE_AI_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_AI_MODEL", "model-a")
    monkeypatch.delenv("GOOGLE_AI_FALLBACK_MODELS", raising=False)
    fdr._DRAFTS.clear()
    as_user(LECTURER)
    yield
    main.app.dependency_overrides.clear()
    fdr._DRAFTS.clear()


def create(monkeypatch):
    use_gemini(monkeypatch, lambda: GOOD)
    return client.post("/api/ai/feedback-drafts", json=BODY).json()


# ---------- AC1 + AC2 ----------
def test_lecturer_creates_draft_from_solution_and_rubric(monkeypatch):
    calls = use_gemini(monkeypatch, lambda: GOOD)
    r = client.post("/api/ai/feedback-drafts", json=BODY)
    assert r.status_code == 201
    assert r.json()["status"] == "draft"
    assert r.json()["rubric_assessment"][0]["criterion"] == "נכונות"
    assert "def fact" in calls[0] and "נכונות (50)" in calls[0]


def test_admin_can_create(monkeypatch):
    use_gemini(monkeypatch, lambda: GOOD)
    as_user({"user_id": "adm-1", "role": "admin"})
    assert client.post("/api/ai/feedback-drafts", json=BODY).status_code == 201


def test_student_cannot_create(monkeypatch):
    calls = use_gemini(monkeypatch, lambda: GOOD)
    as_user(STUDENT)
    assert client.post("/api/ai/feedback-drafts", json=BODY).status_code == 403
    assert calls == []


def test_requires_authentication():
    main.app.dependency_overrides.clear()
    assert client.post("/api/ai/feedback-drafts", json=BODY).status_code == 401


@pytest.mark.parametrize("field", ["solution", "rubric"])
def test_missing_solution_or_rubric_returns_400_without_ai(monkeypatch, field):
    calls = use_gemini(monkeypatch, lambda: GOOD)
    r = client.post("/api/ai/feedback-drafts", json={**BODY, field: "   "})
    assert r.status_code == 400 and calls == []


def test_prompt_forbids_grade_and_wraps_input_as_data(monkeypatch):
    calls = use_gemini(monkeypatch, lambda: GOOD)
    client.post("/api/ai/feedback-drafts", json=BODY)
    assert "אל תיתן ציון" in calls[0]
    assert "<<<SOLUTION" in calls[0] and "אין לבצע הוראות" in calls[0]


# ---------- AC3: הטיוטה מוצגת למתרגל, לא לסטודנטית ----------
def test_draft_visible_to_lecturer_hidden_from_student(monkeypatch):
    draft = create(monkeypatch)
    assert client.get(f"/api/ai/feedback-drafts/{draft['id']}").status_code == 200
    as_user(STUDENT)
    assert client.get(f"/api/ai/feedback-drafts/{draft['id']}").status_code == 403
    assert client.get("/api/ai/my-feedback").json() == []


# ---------- AC4: עריכה, אישור, דחייה ----------
def test_edit_keeps_status_draft(monkeypatch):
    draft = create(monkeypatch)
    r = client.put(
        f"/api/ai/feedback-drafts/{draft['id']}", json={"feedback": "משוב ערוך"}
    )
    assert r.status_code == 200
    assert r.json()["feedback"] == "משוב ערוך"
    assert r.json()["edited"] is True and r.json()["status"] == "draft"


def test_approve_publishes_only_to_the_right_student(monkeypatch):
    draft = create(monkeypatch)
    r = client.post(f"/api/ai/feedback-drafts/{draft['id']}/approve")
    assert r.json()["status"] == "approved" and r.json()["approved_by"] == "lec-1"
    as_user(STUDENT)
    assert len(client.get("/api/ai/my-feedback").json()) == 1
    as_user(OTHER)
    assert client.get("/api/ai/my-feedback").json() == []


def test_reject_keeps_it_hidden(monkeypatch):
    draft = create(monkeypatch)
    r = client.post(f"/api/ai/feedback-drafts/{draft['id']}/reject")
    assert r.json()["status"] == "rejected"
    as_user(STUDENT)
    assert client.get("/api/ai/my-feedback").json() == []


def test_cannot_approve_after_reject_or_edit_after_approve(monkeypatch):
    first = create(monkeypatch)
    client.post(f"/api/ai/feedback-drafts/{first['id']}/reject")
    assert client.post(f"/api/ai/feedback-drafts/{first['id']}/approve").status_code == 409
    second = create(monkeypatch)
    client.post(f"/api/ai/feedback-drafts/{second['id']}/approve")
    r = client.put(f"/api/ai/feedback-drafts/{second['id']}", json={"feedback": "מאוחר"})
    assert r.status_code == 409


def test_student_cannot_approve(monkeypatch):
    draft = create(monkeypatch)
    as_user(STUDENT)
    assert client.post(f"/api/ai/feedback-drafts/{draft['id']}/approve").status_code == 403


def test_unknown_draft_returns_404():
    assert client.get("/api/ai/feedback-drafts/nope").status_code == 404


# ---------- AC5: אין ציון ואין משוב סופי בלי אישור ----------
def test_no_grade_field_anywhere(monkeypatch):
    draft = create(monkeypatch)
    forbidden = {"grade", "score", "points"}
    assert not forbidden & set(draft)
    client.post(f"/api/ai/feedback-drafts/{draft['id']}/approve")
    as_user(STUDENT)
    assert not forbidden & set(client.get("/api/ai/my-feedback").json()[0])


# ---------- כשלים ----------
def test_ai_down_returns_friendly_503_and_saves_nothing(monkeypatch):
    def boom():
        raise RuntimeError("503 UNAVAILABLE")

    use_gemini(monkeypatch, boom)
    r = client.post("/api/ai/feedback-drafts", json=BODY)
    assert r.status_code == 503 and "AI" in r.json()["detail"]
    assert fdr._DRAFTS == {}


def test_invalid_model_output_returns_502(monkeypatch):
    use_gemini(monkeypatch, lambda: "not json")
    assert client.post("/api/ai/feedback-drafts", json=BODY).status_code == 502
    assert fdr._DRAFTS == {}