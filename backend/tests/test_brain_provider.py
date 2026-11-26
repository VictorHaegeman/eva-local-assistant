import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.llm.brain as brain


def _fake_settings(monkeypatch, **kwargs) -> None:
    defaults = {
        "eva_brain_provider": "auto",
        "groq_api_key": "",
        "groq_base_url": "https://api.groq.com/openai/v1",
        "groq_model": "",
        "groq_reasoning_model": "",
        "openrouter_api_key": "",
        "openrouter_base_url": "https://openrouter.ai/api/v1",
        "openrouter_model": "",
        "openrouter_reasoning_model": "",
        "gemini_api_key": "",
        "gemini_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini_model": "",
        "gemini_reasoning_model": "",
        "ollama_model": "llama3.1:8b",
        "ollama_reasoning_model": "llama3.1:8b",
    }
    defaults.update(kwargs)
    monkeypatch.setattr(brain, "settings", SimpleNamespace(**defaults))


def test_auto_uses_ollama_without_key(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="auto", groq_api_key="")
    assert brain.resolve_provider() == "ollama"


def test_auto_uses_groq_with_key(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="auto", groq_api_key="gsk_test")
    assert brain.resolve_provider() == "groq"


def test_forced_groq_falls_back_to_ollama_without_key(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="groq", groq_api_key="")
    assert brain.resolve_provider() == "ollama"


def test_forced_ollama_ignores_key(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="ollama", groq_api_key="gsk_test")
    assert brain.resolve_provider() == "ollama"


def test_auto_priority_groq_over_openrouter(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="auto", groq_api_key="g", openrouter_api_key="o")
    assert brain.resolve_provider() == "groq"


def test_auto_falls_to_openrouter_then_gemini(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="auto", openrouter_api_key="o")
    assert brain.resolve_provider() == "openrouter"
    _fake_settings(monkeypatch, eva_brain_provider="auto", gemini_api_key="g")
    assert brain.resolve_provider() == "gemini"


def test_forced_openrouter_without_key_falls_back(monkeypatch) -> None:
    _fake_settings(monkeypatch, eva_brain_provider="openrouter", openrouter_api_key="")
    assert brain.resolve_provider() == "ollama"


def test_model_for_tier_uses_configured_or_fallback(monkeypatch) -> None:
    _fake_settings(monkeypatch, groq_model="", groq_reasoning_model="custom-reason")
    # Vide -> premier modele connu-bon (auto-reparation).
    assert brain.model_for_tier("chat", "groq") == brain.PROVIDER_FALLBACK_MODELS["groq"][0]
    # Configure -> respecte le choix.
    assert brain.model_for_tier("reasoning", "groq") == "custom-reason"


def test_candidate_models_starts_with_requested_then_fallbacks() -> None:
    candidates = brain._candidate_models("groq", "openai/gpt-oss-20b")
    assert candidates[0] == "openai/gpt-oss-20b"
    # Les autres modeles connus suivent, sans doublon.
    assert "openai/gpt-oss-120b" in candidates
    assert len(candidates) == len(set(candidates))


def test_deprecated_model_in_env_is_ignored(monkeypatch) -> None:
    _fake_settings(monkeypatch, groq_model="llama-3.3-70b-versatile")
    assert brain.model_for_tier("chat", "groq") == brain.PROVIDER_FALLBACK_MODELS["groq"][0]
    assert "llama-3.3-70b-versatile" not in brain._candidate_models("groq", "llama-3.3-70b-versatile")


def test_model_for_tier_ollama(monkeypatch) -> None:
    _fake_settings(
        monkeypatch,
        ollama_model="llama3.1:8b",
        ollama_reasoning_model="reason:8b",
    )
    assert brain.model_for_tier("chat", "ollama") == "llama3.1:8b"
    assert brain.model_for_tier("reasoning", "ollama") == "reason:8b"


# --- Chaine de secours (quota Groq -> autres modeles -> autres clouds -> Ollama) ---

import asyncio


def _chain_settings(monkeypatch, **kwargs) -> None:
    _fake_settings(monkeypatch, groq_api_key="g", **kwargs)
    brain.settings.groq_timeout_seconds = 5
    brain.settings.openrouter_timeout_seconds = 5
    brain.settings.gemini_timeout_seconds = 5
    brain.settings.ollama_timeout_seconds = 5
    brain.settings.ollama_reasoning_timeout_seconds = 5
    brain._COOLDOWNS.clear()


def test_rate_limited_model_falls_to_next_groq_model(monkeypatch) -> None:
    _chain_settings(monkeypatch)
    tried = []

    async def fake_cloud(provider, base_url, api_key, model, *args):
        tried.append((provider, model))
        if model == "openai/gpt-oss-120b":
            raise brain.BrainRateLimitError("429", retry_after=10)
        return f"ok:{model}"

    monkeypatch.setattr(brain, "_openai_compatible_chat", fake_cloud)
    result = asyncio.run(brain.brain_chat([{"role": "user", "content": "x"}]))
    assert result == "ok:openai/gpt-oss-20b"
    assert tried[0] == ("groq", "openai/gpt-oss-120b")
    # Le modele sature est mis en pause: au message suivant il passe en dernier.
    tried.clear()
    asyncio.run(brain.brain_chat([{"role": "user", "content": "x"}]))
    assert tried[0] == ("groq", "openai/gpt-oss-20b")


def test_all_groq_saturated_uses_other_cloud_then_ollama(monkeypatch) -> None:
    _chain_settings(monkeypatch, gemini_api_key="gm")

    async def fake_cloud(provider, base_url, api_key, model, *args):
        if provider == "groq":
            raise brain.BrainRateLimitError("429")
        return f"{provider}:{model}"

    monkeypatch.setattr(brain, "_openai_compatible_chat", fake_cloud)
    assert asyncio.run(brain.brain_chat([{"role": "user", "content": "x"}])).startswith("gemini:")

    async def all_down(*args, **kwargs):
        raise brain.BrainRateLimitError("429")

    async def fake_ollama(*args, **kwargs):
        return "ollama-ok"

    brain._COOLDOWNS.clear()
    monkeypatch.setattr(brain, "_openai_compatible_chat", all_down)
    monkeypatch.setattr(brain, "_ollama_chat", fake_ollama)
    assert asyncio.run(brain.brain_chat([{"role": "user", "content": "x"}])) == "ollama-ok"


def test_reasoning_tier_uses_separate_groq_bucket(monkeypatch) -> None:
    _fake_settings(monkeypatch, groq_api_key="g", groq_reasoning_model="")
    assert brain.model_for_tier("reasoning", "groq") == "openai/gpt-oss-20b"
