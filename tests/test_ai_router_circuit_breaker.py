import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ai_router


def test_transient_provider_failures_are_not_retried_repeatedly_in_same_worker(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setenv("MODEL_API_KEY", "test-meta")
    monkeypatch.setattr(ai_router, "_GEMINI_QUOTA_EXHAUSTED", False)
    monkeypatch.setattr(ai_router, "_GEMINI_TEMPORARILY_UNAVAILABLE", False)
    monkeypatch.setattr(ai_router, "_UNAVAILABLE_ALTERNATES", set())

    calls = []
    router = ai_router.RoutedClient(api_key="test-gemini")

    def fail_gemini(*args, **kwargs):
        calls.append("gemini")
        raise RuntimeError("503 UNAVAILABLE")

    def fail_alternate(provider, *args, **kwargs):
        calls.append(provider)
        raise RuntimeError(f"{provider} unavailable")

    monkeypatch.setattr(router, "_generate_gemini", fail_gemini)
    monkeypatch.setattr(router, "_generate_openai_compatible", fail_alternate)

    try:
        router.generate("prompt", model="test-model")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Expected all providers to fail")

    assert calls == ["gemini", "groq", "openrouter", "meta"]
    assert ai_router._GEMINI_TEMPORARILY_UNAVAILABLE is True
    assert ai_router._UNAVAILABLE_ALTERNATES == {"groq", "openrouter", "meta"}

    try:
        router.generate("prompt", model="test-model")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Expected the unavailable circuits to remain open")

    assert calls == ["gemini", "groq", "openrouter", "meta"]
