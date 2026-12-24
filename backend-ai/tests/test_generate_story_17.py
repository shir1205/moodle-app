"""ליקוי 17 (ספרינט 4): POST /api/ai/generate - טקסט חופשי עבור תובנות, המלצה וטיוטת עידוד."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import generate_routes
import main as ai_main
from ai_limits import FALLBACK_NOTICES, REASON_RATE_LIMIT, REASON_UNAVAILABLE
from ai_client import AIUnavailableError
from auth_middleware import get_current_user

client = TestClient(ai_main.app)


def test_generate_requires_auth():
    ai_main.app.dependency_overrides.pop(get_current_user, None)
    resp = client.post("/api/ai/generate", json={"prompt": "שלום"})
    assert resp.status_code == 401


def test_generate_empty_prompt_does_not_call_gemini(monkeypatch):
    called = {"count": 0}

    def _fake(_prompt, _system):
        called["count"] += 1
        return "x"

    monkeypatch.setattr(generate_routes, "_generate_text", _fake)
    resp = client.post("/api/ai/generate", json={"prompt": "   "})
    assert resp.status_code == 400
    assert called["count"] == 0


def test_generate_prompt_too_long_is_rejected():
    resp = client.post("/api/ai/generate", json={"prompt": "א" * 8001})
    assert resp.status_code == 422


def test_generate_returns_text_with_default_system_instruction(monkeypatch):
    seen = {}

    def _fake(prompt, system):
        seen["prompt"] = prompt
        seen["system"] = system
        return "תובנה לדוגמה"

    monkeypatch.setattr(generate_routes, "_generate_text", _fake)
    resp = client.post("/api/ai/generate", json={"prompt": "נתח את הכיתה"})
    assert resp.status_code == 200
    assert resp.json() == {"text": "תובנה לדוגמה"}
    assert seen["prompt"] == "נתח את הכיתה"
    assert seen["system"] == generate_routes.DEFAULT_SYSTEM_INSTRUCTION


def test_generate_uses_custom_system_instruction(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        generate_routes, "_generate_text", lambda p, s: seen.setdefault("system", s) or "ok"
    )
    client.post("/api/ai/generate", json={"prompt": "שלום", "systemInstruction": "ענה בקצרה"})
    assert seen["system"] == "ענה בקצרה"


def test_generate_unavailable_returns_503_with_hebrew_notice(monkeypatch):
    def _boom(_p, _s):
        raise AIUnavailableError(REASON_RATE_LIMIT)

    monkeypatch.setattr(generate_routes, "_generate_text", _boom)
    resp = client.post("/api/ai/generate", json={"prompt": "שלום"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == FALLBACK_NOTICES[REASON_RATE_LIMIT]


class _FakeModels:
    def __init__(self, behaviours):
        self.behaviours = list(behaviours)
        self.models_used = []

    def generate_content(self, model, contents, config):
        self.models_used.append(model)
        behaviour = self.behaviours.pop(0)
        if isinstance(behaviour, Exception):
            raise behaviour
        return SimpleNamespace(text=behaviour)


def _fake_client(models):
    return SimpleNamespace(models=models)


def test_generate_text_falls_back_to_second_model(monkeypatch):
    models = _FakeModels([RuntimeError("503 overloaded"), "תשובה מהמודל השני"])
    monkeypatch.setattr(generate_routes, "_client", lambda: _fake_client(models))
    monkeypatch.setattr(generate_routes, "_model_chain", lambda: ["primary", "backup"])
    text = generate_routes._generate_text("שלום", "מערכת")
    assert text == "תשובה מהמודל השני"
    assert models.models_used == ["primary", "backup"]


def test_generate_text_all_models_fail_raises_unavailable(monkeypatch):
    models = _FakeModels([RuntimeError("boom"), RuntimeError("boom")])
    monkeypatch.setattr(generate_routes, "_client", lambda: _fake_client(models))
    monkeypatch.setattr(generate_routes, "_model_chain", lambda: ["primary", "backup"])
    try:
        generate_routes._generate_text("שלום", "מערכת")
    except AIUnavailableError as exc:
        assert exc.reason == REASON_UNAVAILABLE
    else:
        raise AssertionError("expected AIUnavailableError")
