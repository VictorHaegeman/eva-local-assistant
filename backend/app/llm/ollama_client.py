import json
import re
from typing import Any, Literal, TypedDict

import httpx

from app.agents.modes import get_mode_prompt
from app.config import settings
from app.llm.brain import BrainError, brain_chat, resolve_provider
from app.memory.memory_store import build_memory_prompt_context
from app.memory.memory_router import build_relevant_memory_prompt_context
from app.memory.obsidian_store import build_obsidian_prompt_context
from app.memory.operating_rules_store import build_operating_rules_prompt_context
from app.memory.profile_store import build_profile_prompt_context
from app.prompts.system_prompt import EVA_SYSTEM_PROMPT
from app.prompts.time_context import build_time_context
from app.skills.registry import build_skills_prompt_context


class OllamaClientError(Exception):
    """Raised when Eva cannot get a usable answer from Ollama."""


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


def _extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
        if not match:
            raise OllamaClientError("Ollama n'a pas renvoye de JSON exploitable.")
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise OllamaClientError("Ollama a renvoye un JSON invalide.") from exc

    if not isinstance(data, dict):
        raise OllamaClientError("Ollama a renvoye un JSON inattendu.")
    return data


def _extract_ollama_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip()

    if isinstance(payload, dict):
        error = payload.get("error") or payload.get("detail")
        if isinstance(error, str):
            return error.strip()

    return response.text.strip()


def _looks_like_missing_model(error_text: str) -> bool:
    normalized = error_text.lower()
    return (
        "model" in normalized
        and (
            "not found" in normalized
            or "pull" in normalized
            or "does not exist" in normalized
            or "introuvable" in normalized
        )
    )


CONTEXT_BUDGET_BY_PROVIDER = {
    # Groq free tier: 8000 tokens/min PAR modele -> ~16k caracteres (~4k tokens) de
    # contexte laisse de la place a la conversation et a la reponse.
    "groq": 16_000,
    "ollama": 12_000,
    "openrouter": 32_000,
    "gemini": 32_000,
}


def context_budget_chars() -> int:
    configured = int(getattr(settings, "eva_context_max_chars", 0) or 0)
    if configured > 0:
        return configured
    return CONTEXT_BUDGET_BY_PROVIDER.get(resolve_provider(), 16_000)


def _safe_block(builder) -> str:
    """Un bloc de contexte en erreur est ignore au lieu de faire echouer la reponse."""
    try:
        return (builder() or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def build_system_prompt(latest_user_message: str, extra_context: str | None = None, mode: str = "chat") -> str:
    """Assemble le prompt systeme par priorite, dans un budget adapte au fournisseur.

    Ordre: date > regles permanentes > identite Eva > mode > ce qui concerne CETTE
    demande (outils, fichiers, web, board) > vault Obsidian > memoires pertinentes >
    profil > skills correspondantes > memoires recentes.
    """
    budget = context_budget_chars()
    mandatory = [
        build_time_context(),
        _safe_block(build_operating_rules_prompt_context),
        EVA_SYSTEM_PROMPT,
        _safe_block(lambda: get_mode_prompt(mode)),
    ]
    parts = [block for block in mandatory if block]

    def used() -> int:
        return sum(len(part) + 2 for part in parts)

    def add(block: str, truncate_min: int = 0) -> None:
        if not block:
            return
        remaining = budget - used()
        if len(block) + 2 <= remaining:
            parts.append(block)
        elif truncate_min and remaining > truncate_min:
            parts.append(block[: remaining - 40].rstrip() + "\n[... contexte tronque]")

    if extra_context and extra_context.strip():
        add("Contexte de cette demande (resultats d'outils, fichiers, web, board):\n" + extra_context.strip(), 800)

    obsidian_budget = max(2500, min(9000, int(budget * 0.45)))
    add(_safe_block(lambda: build_obsidian_prompt_context(latest_user_message, max_chars=obsidian_budget)), 1200)
    add(_safe_block(lambda: build_relevant_memory_prompt_context(latest_user_message)))
    add(_safe_block(build_profile_prompt_context))
    add(_safe_block(lambda: build_skills_prompt_context(latest_user_message, include_fallback=False)))
    add(_safe_block(build_memory_prompt_context), 600)

    return "\n\n".join(parts)


async def ask_ollama(
    messages: list[ChatMessage],
    extra_context: str | None = None,
    mode: str = "chat",
) -> str:
    latest_user_message = next(
        (message["content"] for message in reversed(messages) if message["role"] == "user"),
        "",
    )
    system_prompt = build_system_prompt(latest_user_message, extra_context=extra_context, mode=mode)

    # Un seul cerveau: brain_chat choisit Groq/OpenRouter/Gemini/Ollama et change
    # tout seul de modele si l'un est retire (auto-reparation).
    full_messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        *messages,
    ]

    try:
        return await brain_chat(
            full_messages,
            tier="chat",
            temperature=settings.ollama_temperature,
            json_mode=False,
        )
    except BrainError as exc:
        raise OllamaClientError(str(exc)) from exc


async def ask_ollama_json(
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
    timeout_seconds: float | None = None,
    temperature: float = 0.1,
) -> dict[str, Any]:
    full_messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        content = await brain_chat(
            full_messages,
            tier="reasoning",
            temperature=temperature,
            timeout_seconds=timeout_seconds,
            json_mode=True,
        )
    except BrainError as exc:
        raise OllamaClientError(str(exc)) from exc

    return _extract_json_object(content)


async def ask_ollama_vision(
    image_base64: str,
    prompt: str,
    model: str,
) -> str:
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [image_base64],
            }
        ],
        "options": {
            "temperature": 0.1,
        },
    }

    try:
        async with httpx.AsyncClient(
            base_url=settings.ollama_base_url,
            timeout=max(settings.ollama_timeout_seconds, 120.0),
        ) as client:
            response = await client.post("/api/chat", json=payload)
            response.raise_for_status()
    except httpx.ConnectError as exc:
        raise OllamaClientError(
            "Ollama n'est pas lance ou n'est pas accessible pour l'analyse ecran."
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaClientError(
            "Le modele vision Ollama ne repond pas assez vite. Utilise un modele plus leger."
        ) from exc
    except httpx.HTTPStatusError as exc:
        error_text = _extract_ollama_error(exc.response)
        if exc.response.status_code == 404 or _looks_like_missing_model(error_text):
            raise OllamaClientError(
                f"Le modele vision Ollama '{model}' n'est pas installe. Lance: ollama pull {model}"
            ) from exc
        detail = f" Detail Ollama: {error_text}" if error_text else ""
        raise OllamaClientError(
            f"L'API Ollama vision a repondu avec une erreur HTTP {exc.response.status_code}.{detail}"
        ) from exc
    except httpx.HTTPError as exc:
        raise OllamaClientError("Impossible de contacter l'API Ollama vision.") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise OllamaClientError("Ollama vision a renvoye une reponse non JSON.") from exc

    if isinstance(data, dict) and data.get("error"):
        error_text = str(data["error"])
        if _looks_like_missing_model(error_text):
            raise OllamaClientError(
                f"Le modele vision Ollama '{model}' n'est pas installe. Lance: ollama pull {model}"
            )
        raise OllamaClientError(f"Erreur Ollama vision: {error_text}")

    if not isinstance(data, dict):
        raise OllamaClientError("Ollama vision a renvoye une reponse inattendue.")

    content = data.get("message", {}).get("content", "").strip()
    if not content:
        raise OllamaClientError("Ollama vision n'a pas renvoye d'analyse exploitable.")

    return content
