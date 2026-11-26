import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.memory.vault_search as vs
from app.prompts.time_context import build_time_context


def _write(vault: Path, relative: str, text: str) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _vault(tmp_path: Path) -> Path:
    vs._CACHE.clear()
    vault = tmp_path / "vault"
    _write(vault, "30 - Projects/DreamLense.md", "# DreamLense\n\n## Tarifs\nLe pack equipe coute 490 euros pour 10 portraits.\n")
    _write(vault, "80 - Learning/Machine learning.md", "# Machine learning\n\n## Gradient\nLa descente de gradient ajuste les poids.\n")
    _write(vault, "90 - Inbox/Courses.md", "# Courses\n- lait\n- pain\n")
    _write(vault, "70 - Templates/Email Reply.md", "# Email Reply\n{{reponse}} tarifs DreamLense\n")
    _write(vault, "01 - Board/CEO/Decisions.md", "# CEO Decisions\n- Objectif: tarifs DreamLense\n")
    _write(vault, ".obsidian/workspace.md", "# tarifs DreamLense\n")
    return vault


def test_search_finds_user_note_by_meaning_words(tmp_path) -> None:
    vault = _vault(tmp_path)
    hits = vs.search_vault(vault, "c'est combien les tarifs de dreamlense ?")
    assert hits, "la note DreamLense doit etre retrouvee"
    assert hits[0].path == "30 - Projects/DreamLense.md"
    assert "490 euros" in hits[0].text


def test_search_skips_templates_board_and_hidden(tmp_path) -> None:
    vault = _vault(tmp_path)
    paths = {hit.path for hit in vs.search_vault(vault, "tarifs dreamlense", limit=10)}
    assert "70 - Templates/Email Reply.md" not in paths
    assert "01 - Board/CEO/Decisions.md" not in paths
    assert not any(path.startswith(".obsidian") for path in paths)


def test_accents_and_plurals_match(tmp_path) -> None:
    vault = _vault(tmp_path)
    hits = vs.search_vault(vault, "explique la descente de gradients")
    assert hits and hits[0].path == "80 - Learning/Machine learning.md"


def test_unrelated_query_returns_nothing_weak(tmp_path) -> None:
    vault = _vault(tmp_path)
    assert vs.search_vault(vault, "quel jour est on aujourd'hui") == []


def test_index_refreshes_when_note_changes(tmp_path) -> None:
    vault = _vault(tmp_path)
    assert vs.search_vault(vault, "kayak") == []
    _write(vault, "90 - Inbox/Vacances.md", "# Vacances\nReserver le kayak en juillet.\n")
    hits = vs.search_vault(vault, "kayak")
    assert hits and hits[0].path == "90 - Inbox/Vacances.md"


def test_vault_map_lists_notes(tmp_path) -> None:
    vault = _vault(tmp_path)
    vault_map = vs.build_vault_map(vault)
    assert "30 - Projects: DreamLense" in vault_map
    assert "Courses" in vault_map


def test_time_context_is_french_and_dated() -> None:
    context = build_time_context(datetime(2026, 11, 26, 9, 5))
    assert "jeudi 26 novembre 2026, 09h05" in context
    assert "2026-11-26" in context
