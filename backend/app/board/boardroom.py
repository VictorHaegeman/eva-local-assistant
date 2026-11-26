"""Boardroom — orchestration CEO -> CTO -> CFO -> COO -> décision.

Les quatre officiers délibèrent dans UN SEUL appel au cerveau (chacun remplit sa
section du JSON). Avant, c'était 4 appels successifs: sur le free tier Groq
(8000 tokens/minute par modèle) ça épuisait le quota et dégradait les réponses.

Le board n'est convoqué que pour les vraies tâches (préparer, envoyer, organiser...),
pas pour les questions simples. Il produit une délibération (contexte pour la réponse
finale), une note de confirmation si le CFO l'exige, et une trace affichable.
Les décisions sont journalisées dans Obsidian.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.board.ceo import CeoBrief, ceo_from_payload
from app.board.cfo import CfoVerdict, cfo_from_payload
from app.board.coo import CooPlan, coo_from_payload
from app.board.cto import CtoPlan, cto_from_payload
from app.config import settings
from app.llm.brain import resolve_provider
from app.llm.ollama_client import OllamaClientError, ask_ollama_json
from app.memory.obsidian_store import (
    ObsidianMemoryError,
    append_board_decision,
    build_board_officer_context,
)


BOARD_SYSTEM_PROMPT = (
    "Tu es le conseil interne d'Eva, l'assistante de Victor. Quatre officiers deliberent "
    "ensemble, chacun dans sa section, avec un role precis:\n"
    "- CEO: clarifie l'objectif reel, juge la complexite, decide qui doit intervenir.\n"
    "- CTO: decide COMMENT faire avec les outils locaux d'Eva (Brave, Gmail, ecran, "
    "Spotify, projets/Cursor, recherche web, fichiers autorises), en petites etapes verifiables.\n"
    "- CFO: evalue cout (temps, argent, tokens), risque et irreversibilite; garde-fou avant "
    "toute action critique (envoyer, publier, supprimer, push, depenser, compte externe).\n"
    "- COO: transforme la decision en UNE prochaine action concrete; n'execute que si le CFO dit go.\n"
    "Reponds UNIQUEMENT en JSON avec ces cles:\n"
    '{"ceo": {"objective": str, "complexity": "trivial|standard|complexe", '
    '"needs_cto": bool, "needs_cfo": bool, "needs_coo": bool, "rationale": str},\n'
    ' "cto": {"approach": str, "steps": [str], "tools": [str], "feasible": bool, '
    '"technical_risk": "faible|moyen|eleve", "blocker": str},\n'
    ' "cfo": {"verdict": "go|prudence|bloquer", "risk_level": "faible|moyen|eleve", '
    '"reversible": bool, "requires_confirmation": bool, "cost": str, "reason": str},\n'
    ' "coo": {"next_action": str, "sequence": [str], "execute_now": bool, "owner": str, '
    '"follow_up": str}}\n'
    "needs_cfo doit etre true des qu'une action peut envoyer, publier, supprimer, depenser "
    "ou toucher un compte externe. Sois concis: 1 phrase par champ texte."
)

# Verbes d'action: une demande qui en contient un est une tache -> board utile.
ACTION_VERBS = frozenset(
    """
    fais faire cree creer envoie envoyer prepare preparer organise organiser planifie
    planifier lance lancer ouvre ouvrir publie publier supprime supprimer ecris ecrire
    redige rediger reponds repondre analyse analyser construis construire code coder
    installe installer achete acheter deploie deployer automatise automatiser reserve
    reserver contacte contacter relance relancer range ranger trie trier optimise optimiser
    ameliore ameliorer modifie modifier configure configurer mets mettre ajoute ajouter
    gere gerer programme programmer migre migrer investis investir vends vendre paie payer
    commande commander genere generer resume resumer compare comparer transforme transformer
    corrige corriger developpe developper rends rendre trouve trouver
    """.split()
)
BOARD_MIN_WORDS_FOR_LONG_REQUEST = 30


@dataclass
class BoardDeliberation:
    objective: str
    direct_answer: str = ""
    deliberation_context: str = ""
    requires_confirmation: bool = False
    confirmation_note: str = ""
    officers_summary: str = ""
    trace: dict[str, Any] = field(default_factory=dict)

    @property
    def is_direct(self) -> bool:
        return bool(self.direct_answer.strip())


def board_enabled() -> bool:
    """Le board n'est utile qu'avec un cerveau capable (Groq) sauf forçage explicite."""
    raw = str(getattr(settings, "eva_board_enabled", "auto")).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    # auto: actif seulement si le cerveau effectif est un cloud rapide (pas Ollama 8B).
    return resolve_provider() != "ollama"


def should_convene_board(message: str) -> bool:
    """Le board ne sert que pour les vraies taches, pas pour les questions simples."""
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFKD", (message or "").lower())
        if not unicodedata.combining(char)
    )
    words = re.findall(r"[a-z0-9]+", normalized)
    if not words:
        return False
    if any(word in ACTION_VERBS for word in words):
        return True
    return len(words) >= BOARD_MIN_WORDS_FOR_LONG_REQUEST


_RISK_STATUS = {"faible": "done", "moyen": "partial", "eleve": "blocked"}


def _ceo_stage(ceo: CeoBrief) -> dict[str, Any]:
    return {
        "key": "ceo",
        "label": "CEO",
        "status": "done",
        "detail": f"{ceo.objective} ({ceo.complexity})",
    }


def _cto_stage(cto: CtoPlan) -> dict[str, Any]:
    detail = cto.approach or "Plan technique"
    if cto.blocker:
        detail = f"{detail} — blocage: {cto.blocker}"
    return {
        "key": "cto",
        "label": "CTO",
        "status": _RISK_STATUS.get(cto.technical_risk, "done") if cto.feasible else "blocked",
        "detail": detail,
    }


def _cfo_stage(cfo: CfoVerdict) -> dict[str, Any]:
    status = "done" if cfo.verdict == "go" else ("partial" if cfo.verdict == "prudence" else "blocked")
    detail = f"verdict={cfo.verdict}, risque={cfo.risk_level}"
    if cfo.reason:
        detail = f"{detail} — {cfo.reason}"
    return {"key": "cfo", "label": "CFO", "status": status, "detail": detail}


def _coo_stage(coo: CooPlan) -> dict[str, Any]:
    detail = coo.next_action or "Prochaine action"
    if coo.owner:
        detail = f"{detail} ({coo.owner})"
    return {
        "key": "coo",
        "label": "COO",
        "status": "done" if coo.execute_now else "ready",
        "detail": detail,
    }


def _build_context(
    ceo: CeoBrief,
    cto: CtoPlan | None,
    cfo: CfoVerdict | None,
    coo: "CooPlan | None" = None,
) -> str:
    lines = [
        "Deliberation du board interne d'Eva (a respecter pour la reponse finale):",
        f"- CEO / objectif: {ceo.objective}",
    ]
    if ceo.rationale:
        lines.append(f"- CEO / raison: {ceo.rationale}")
    if cto:
        lines.append(f"- CTO / approche: {cto.approach or 'n/a'}")
        if cto.steps:
            lines.append("- CTO / etapes: " + " | ".join(cto.steps))
        if cto.tools:
            lines.append("- CTO / outils: " + ", ".join(cto.tools))
        lines.append(f"- CTO / faisabilite: {'oui' if cto.feasible else 'non'}, risque {cto.technical_risk}")
        if cto.blocker:
            lines.append(f"- CTO / blocage: {cto.blocker}")
    if cfo:
        lines.append(
            f"- CFO / verdict: {cfo.verdict} (risque {cfo.risk_level}, "
            f"{'reversible' if cfo.reversible else 'irreversible'})"
        )
        if cfo.cost:
            lines.append(f"- CFO / cout: {cfo.cost}")
        if cfo.reason:
            lines.append(f"- CFO / raison: {cfo.reason}")
    if coo:
        lines.append(f"- COO / prochaine action: {coo.next_action or 'n/a'}")
        if coo.sequence:
            lines.append("- COO / sequence: " + " -> ".join(coo.sequence))
        if coo.owner:
            lines.append(f"- COO / execute: {coo.owner} ({'maintenant' if coo.execute_now else 'apres validation'})")
        if coo.follow_up:
            lines.append(f"- COO / verification: {coo.follow_up}")
    lines.append(
        "Synthetise comme le CEO: reponse claire + prochaine action concrete (celle du COO). "
        "Si le CFO impose une validation ou bloque, annonce-le sans pretendre l'action faite."
    )
    return "\n".join(lines)


def _officers_summary(
    ceo: CeoBrief,
    cto: CtoPlan | None,
    cfo: CfoVerdict | None,
    coo: "CooPlan | None" = None,
) -> str:
    parts = [f"CEO={ceo.complexity}"]
    if cto:
        parts.append(f"CTO={'faisable' if cto.feasible else 'bloque'}/{cto.technical_risk}")
    if cfo:
        parts.append(f"CFO={cfo.verdict}/{cfo.risk_level}")
    if coo:
        parts.append(f"COO={'execute' if coo.execute_now else 'prepare'}")
    return ", ".join(parts)


def _officers_charters(message: str) -> str:
    """Tranche Obsidian de chaque officier (compacte), lue avant de deliberer."""
    blocks = []
    for officer in ("ceo", "cto", "cfo", "coo"):
        try:
            context = build_board_officer_context(officer, message, max_chars=450)
        except ObsidianMemoryError:
            context = ""
        if context:
            blocks.append(context)
    return "\n\n".join(blocks)


async def deliberate_board(message: str, conversation_summary: str = "") -> dict[str, Any] | None:
    """Un seul appel au cerveau: les 4 officiers repondent chacun dans leur section."""
    charters = _officers_charters(message)
    user_prompt = (
        (f"{charters}\n\n" if charters else "")
        + (f"Contexte recent de la conversation:\n{conversation_summary}\n\n" if conversation_summary else "")
        + f"Demande de Victor:\n{message}\n\nRends le JSON du conseil."
    )
    try:
        payload = await ask_ollama_json(BOARD_SYSTEM_PROMPT, user_prompt, temperature=0.1)
    except OllamaClientError:
        return None
    return payload if isinstance(payload, dict) else None


async def run_board_deliberation(
    message: str,
    conversation_summary: str = "",
    trusted_actions: bool = False,
) -> BoardDeliberation:
    payload = await deliberate_board(message, conversation_summary=conversation_summary)
    if payload is None:
        # Cerveau indisponible: pas de deliberation, la reponse normale continue.
        # Les actions critiques restent protegees par la politique de securite d'Eva.
        return BoardDeliberation(objective=message.strip()[:300])

    ceo = ceo_from_payload(payload.get("ceo") or {}, message)

    base_trace: dict[str, Any] = {
        "title": "Conseil Eva (CEO / CTO / CFO)",
        "summary": ceo.objective,
        "selected": "Board",
        "status": "done",
        "confidence": 80,
        "evidence": [],
        "attempts": [],
        "memory": {"summary": "", "clusters": [], "count": 0},
        "skills": {"summary": "", "keys": []},
    }

    if ceo.is_trivial:
        trace = {**base_trace, "stages": [_ceo_stage(ceo)]}
        append_board_decision(ceo.objective, ceo.direct_answer, "CEO=trivial")
        return BoardDeliberation(
            objective=ceo.objective,
            direct_answer=ceo.direct_answer,
            officers_summary="CEO=trivial",
            trace=trace,
        )

    cto = cto_from_payload(payload.get("cto") or {}) if ceo.needs_cto else None
    cfo = cfo_from_payload(payload.get("cfo") or {}) if ceo.needs_cfo else None

    requires_confirmation = bool(cfo and (cfo.requires_confirmation or cfo.blocks))

    coo = None
    if ceo.needs_coo and not (cfo and cfo.blocks):
        # Securite: le COO n'execute jamais si le CFO n'a pas donne le feu vert.
        coo = coo_from_payload(payload.get("coo") or {}, cfo_clearance=not requires_confirmation)

    stages = [_ceo_stage(ceo)]
    if cto:
        stages.append(_cto_stage(cto))
    if cfo:
        stages.append(_cfo_stage(cfo))
    if coo:
        stages.append(_coo_stage(coo))
    confirmation_note = ""
    if cfo and cfo.blocks:
        confirmation_note = (
            f"⚠️ Le CFO bloque cette action (risque {cfo.risk_level}): "
            f"{cfo.reason or 'action critique non validee'}. Je prepare le plan sans l'executer."
        )
    elif requires_confirmation:
        confirmation_note = (
            f"⚠️ Le CFO demande ta validation avant d'agir (risque {cfo.risk_level}): "
            f"{cfo.reason or 'action sensible'}."
        )

    deliberation_context = _build_context(ceo, cto, cfo, coo)
    officers_summary = _officers_summary(ceo, cto, cfo, coo)
    append_board_decision(ceo.objective, confirmation_note or "deliberation board", officers_summary)

    return BoardDeliberation(
        objective=ceo.objective,
        deliberation_context=deliberation_context,
        requires_confirmation=requires_confirmation,
        confirmation_note=confirmation_note,
        officers_summary=officers_summary,
        trace={**base_trace, "stages": stages, "status": "partial" if requires_confirmation else "done"},
    )
