"""סעיף 18: "עד איפה למדתי" בבחירה היררכית (קורס, יחידה, חומר) ובלי כפילויות."""
import json

import pytest
from fastapi.testclient import TestClient

import ai_client
import course_materials
import main

client = TestClient(main.app)

UNITS = [
    {"id": "u1", "title": "שבוע 1 - מערכים", "order_index": 1},
    {"id": "u2", "title": "שבוע 2 - עצים", "order_index": 2},
    {"id": "u3", "title": "שבוע 3 - גרפים", "order_index": 3},
]
MATERIALS = [
    {"id": "m1", "unit_id": "u1", "title": "Lecture 1 Slides", "description": "מערכים"},
    {"id": "m1b", "unit_id": "u1", "title": "Lecture 1 Slides", "description": "מערכים"},
    {"id": "m2", "unit_id": "u2", "title": "Lecture 1 Slides", "description": "עצים"},
    {"id": "m3", "unit_id": "u3", "title": "גרפים וסריקות", "description": "BFS ו-DFS"},
    {"id": "m4", "unit_id": None, "title": "טופס כללי", "description": ""},
]
GOOD = json.dumps(
    {"questions": [{
        "question": "מהו עץ?", "options": ["א", "ב"], "correct_answer": "א", "explanation": "",
    }]},
    ensure_ascii=False,
)


class _Resp:
    def __init__(self, text):
        self.text = text


class _Client:
    def __init__(self, calls):
        self.models = self
        self._calls = calls

    def generate_content(self, model, contents, config):
        self._calls.append(contents)
        return _Resp(GOOD)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GOOGLE_AI_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_AI_MODEL", "model-a")
    monkeypatch.setenv("GOOGLE_AI_FALLBACK_MODELS", "")
    monkeypatch.setattr(course_materials, "get_course_materials", lambda course_id, **kw: MATERIALS)
    monkeypatch.setattr(course_materials, "get_course_units", lambda course_id: UNITS)


@pytest.fixture
def prompts(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_client, "_client", lambda: _Client(calls))
    return calls


def scope():
    return client.get("/api/ai/practice-scope", params={"course_id": "c"}).json()


def test_scope_groups_materials_under_their_units_in_order():
    units = scope()["units"]
    assert [u["title"] for u in units] == ["שבוע 1 - מערכים", "שבוע 2 - עצים", "שבוע 3 - גרפים", "חומרים נוספים"]
    assert [m["title"] for m in units[2]["materials"]] == ["גרפים וסריקות"]


def test_scope_has_no_duplicate_titles_inside_a_unit():
    first = scope()["units"][0]
    assert [m["title"] for m in first["materials"]] == ["Lecture 1 Slides"]


def test_same_title_in_different_units_stays_under_each_unit():
    units = scope()["units"]
    assert units[0]["materials"][0]["title"] == units[1]["materials"][0]["title"] == "Lecture 1 Slides"
    assert units[0]["materials"][0]["id"] != units[1]["materials"][0]["id"]


def test_flat_list_is_still_deduplicated():
    assert [m["title"] for m in scope()["materials"]] == ["Lecture 1 Slides", "גרפים וסריקות", "טופס כללי"]


def test_course_without_units_puts_everything_under_other_materials(monkeypatch):
    monkeypatch.setattr(course_materials, "get_course_units", lambda course_id: [])
    units = scope()["units"]
    assert [u["title"] for u in units] == ["חומרים נוספים"]


def test_selected_unit_includes_it_and_earlier_units_only(prompts):
    client.post(
        "/api/ai/generate-questions",
        json={"topic": "עצים", "count": 1, "course_id": "c", "unit_id": "u2"},
    )
    prompt = prompts[0]
    assert "מערכים" in prompt and "עצים" in prompt
    assert "BFS" not in prompt and "גרפים וסריקות" not in prompt


def test_selected_material_is_the_only_source(prompts):
    client.post(
        "/api/ai/generate-questions",
        json={"topic": "גרפים", "count": 1, "course_id": "c", "unit_id": "u3", "material_id": "m3"},
    )
    prompt = prompts[0]
    assert "גרפים וסריקות" in prompt and "מערכים" not in prompt and "Lecture 1 Slides" not in prompt


def test_unknown_selection_falls_back_to_all_materials(prompts):
    r = client.post(
        "/api/ai/generate-questions",
        json={"topic": "x", "count": 1, "course_id": "c", "unit_id": "nope", "material_id": "nope"},
    )
    assert r.status_code == 200 and r.json()["materials_used"] is True
    assert "גרפים וסריקות" in prompts[0]


def test_without_selection_all_materials_are_used(prompts):
    client.post("/api/ai/generate-questions", json={"topic": "x", "count": 1, "course_id": "c"})
    assert "גרפים וסריקות" in prompts[0] and "מערכים" in prompts[0]
