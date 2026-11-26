import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.board.boardroom as boardroom
import app.board.ceo as ceo_mod
import app.board.cfo as cfo_mod
import app.board.cto as cto_mod
from app.board.ceo import CeoBrief
from app.board.cfo import CfoVerdict
from app.board.cto import CtoPlan
from app.llm.ollama_client import OllamaClientError


def _async_return(value):
    async def _inner(*args, **kwargs):
        return value
    return _inner


def _async_raise(exc):
    async def _inner(*args, **kwargs):
        raise exc
    return _inner


# --- CEO -------------------------------------------------------------------

def test_ceo_parses_trivial(monkeypatch) -> None:
    monkeypatch.setattr(ceo_mod, "build_board_officer_context", lambda *a, **k: "")
    monkeypatch.setattr(
        ceo_mod,
        "ask_ollama_json",
        _async_return(
            {
                "objective": "dire bonjour",
                "complexity": "trivial",
                "needs_cto": False,
                "needs_cfo": False,
                "direct_answer": "Salut Victor.",
            }
        ),
    )
    brief = asyncio.run(ceo_mod.deliberate_ceo("salut"))
    assert brief.is_trivial
    assert brief.direct_answer == "Salut Victor."


def test_ceo_fallback_on_brain_error(monkeypatch) -> None:
    monkeypatch.setattr(ceo_mod, "build_board_officer_context", lambda *a, **k: "")
    monkeypatch.setattr(ceo_mod, "ask_ollama_json", _async_raise(OllamaClientError("down")))
    brief = asyncio.run(ceo_mod.deliberate_ceo("fais un truc complexe"))
    assert brief.complexity == "standard"
    assert brief.needs_cto and brief.needs_cfo


# --- CFO --------------------------------------------------------------------

def test_cfo_block_verdict(monkeypatch) -> None:
    monkeypatch.setattr(cfo_mod, "build_board_officer_context", lambda *a, **k: "")
    monkeypatch.setattr(
        cfo_mod,
        "ask_ollama_json",
        _async_return(
            {
                "verdict": "bloquer",
                "risk_level": "eleve",
                "reversible": False,
                "requires_confirmation": True,
                "reason": "envoi externe non valide",
            }
        ),
    )
    verdict = asyncio.run(cfo_mod.deliberate_cfo("obj", "envoie un mail a tout le monde"))
    assert verdict.blocks
    assert verdict.requires_confirmation


def test_cfo_fallback_requires_confirmation(monkeypatch) -> None:
    monkeypatch.setattr(cfo_mod, "build_board_officer_context", lambda *a, **k: "")
    monkeypatch.setattr(cfo_mod, "ask_ollama_json", _async_raise(OllamaClientError("down")))
    verdict = asyncio.run(cfo_mod.deliberate_cfo("obj", "supprime des fichiers"))
    assert verdict.requires_confirmation is True


# --- Boardroom orchestration ------------------------------------------------


def _board_payload(**sections):
    return {
        "ceo": sections.get("ceo", {}),
        "cto": sections.get("cto", {}),
        "cfo": sections.get("cfo", {}),
        "coo": sections.get("coo", {}),
    }


def _run_board(monkeypatch, payload, message="fais quelque chose"):
    calls = []

    async def fake_json(system_prompt, user_prompt, **kwargs):
        calls.append(system_prompt)
        return payload

    monkeypatch.setattr(boardroom, "append_board_decision", lambda *a, **k: True)
    monkeypatch.setattr(boardroom, "build_board_officer_context", lambda *a, **k: "")
    monkeypatch.setattr(boardroom, "ask_ollama_json", fake_json)
    result = asyncio.run(boardroom.run_board_deliberation(message))
    return result, calls


def test_board_is_a_single_brain_call(monkeypatch) -> None:
    payload = _board_payload(
        ceo={"objective": "publier un post", "complexity": "complexe", "needs_cto": True, "needs_cfo": True, "needs_coo": True},
        cto={"approach": "ouvrir LinkedIn", "steps": ["rediger", "ouvrir"], "feasible": True},
        cfo={"verdict": "go", "risk_level": "faible", "requires_confirmation": False},
        coo={"next_action": "rediger le brouillon", "execute_now": True, "owner": "linkedin_assistant"},
    )
    result, calls = _run_board(monkeypatch, payload)
    assert len(calls) == 1, "le board doit deliberer en UN appel (quota Groq)"
    assert [stage["label"] for stage in result.trace["stages"]] == ["CEO", "CTO", "CFO", "COO"]
    assert "COO / prochaine action: rediger le brouillon" in result.deliberation_context


def test_board_short_circuits_on_trivial(monkeypatch) -> None:
    payload = _board_payload(
        ceo={"objective": "dire bonjour", "complexity": "trivial", "needs_cto": False, "direct_answer": "Salut."},
    )
    # direct_answer vit dans la section CEO.
    payload["ceo"]["direct_answer"] = "Salut."
    result, _ = _run_board(monkeypatch, payload, "salut")
    assert result.is_direct
    assert result.direct_answer == "Salut."
    assert [stage["label"] for stage in result.trace["stages"]] == ["CEO"]


def test_cfo_prudence_requires_confirmation_and_blocks_coo_execution(monkeypatch) -> None:
    payload = _board_payload(
        ceo={"objective": "publier", "complexity": "complexe", "needs_cto": True, "needs_cfo": True, "needs_coo": True},
        cto={"approach": "linkedin", "feasible": True},
        cfo={"verdict": "prudence", "risk_level": "moyen", "requires_confirmation": True, "reason": "publication externe"},
        # Le modele dit execute_now=True, mais le CFO n'a pas donne le feu vert.
        coo={"next_action": "publier", "execute_now": True},
    )
    result, _ = _run_board(monkeypatch, payload, "publie ce post sur LinkedIn")
    assert result.requires_confirmation
    assert "validation" in result.confirmation_note.lower()
    coo_stage = [stage for stage in result.trace["stages"] if stage["label"] == "COO"][0]
    assert coo_stage["status"] == "ready", "le COO ne doit pas executer sans feu vert du CFO"


def test_cfo_block_skips_coo(monkeypatch) -> None:
    payload = _board_payload(
        ceo={"objective": "supprimer", "complexity": "standard", "needs_cto": True, "needs_cfo": True, "needs_coo": True},
        cto={"approach": "lister puis supprimer", "feasible": True},
        cfo={"verdict": "bloquer", "risk_level": "eleve", "requires_confirmation": True, "reason": "suppression"},
        coo={"next_action": "supprimer", "execute_now": True},
    )
    result, _ = _run_board(monkeypatch, payload, "supprime tout le dossier")
    assert result.requires_confirmation
    assert "bloque" in result.confirmation_note
    assert [stage["label"] for stage in result.trace["stages"]] == ["CEO", "CTO", "CFO"]


def test_board_brain_failure_is_harmless(monkeypatch) -> None:
    async def failing_json(*args, **kwargs):
        raise OllamaClientError("quota")

    monkeypatch.setattr(boardroom, "build_board_officer_context", lambda *a, **k: "")
    monkeypatch.setattr(boardroom, "ask_ollama_json", failing_json)
    result = asyncio.run(boardroom.run_board_deliberation("organise ma semaine"))
    assert not result.is_direct
    assert result.deliberation_context == ""
    assert result.confirmation_note == ""


def test_board_only_for_real_tasks() -> None:
    assert boardroom.should_convene_board("prepare un mail pour relancer le client")
    assert boardroom.should_convene_board("Organise ma semaine")
    assert not boardroom.should_convene_board("quel jour est on aujourd'hui")
    assert not boardroom.should_convene_board("c'est quoi la descente de gradient ?")


def test_board_enabled_resolution(monkeypatch) -> None:
    monkeypatch.setattr(boardroom, "settings", SimpleNamespace(eva_board_enabled="true"))
    assert boardroom.board_enabled() is True
    monkeypatch.setattr(boardroom, "settings", SimpleNamespace(eva_board_enabled="false"))
    assert boardroom.board_enabled() is False
    monkeypatch.setattr(boardroom, "settings", SimpleNamespace(eva_board_enabled="auto"))
    monkeypatch.setattr(boardroom, "resolve_provider", lambda: "groq")
    assert boardroom.board_enabled() is True
    monkeypatch.setattr(boardroom, "resolve_provider", lambda: "ollama")
    assert boardroom.board_enabled() is False
