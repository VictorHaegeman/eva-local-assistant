"""Recherche dans TOUT le vault Obsidian de Victor, à chaque message.

Avant, Eva ne lisait que quelques notes fixes générées par elle-même: les notes de
Victor n'étaient jamais cherchées au moment de répondre. Ce module indexe toutes les
notes du vault (découpées par sections) et retrouve les plus pertinentes avec BM25,
l'algorithme classique des moteurs de recherche: 100 % local, gratuit, rapide, et sans
dépendre d'Ollama ni d'un service d'embeddings.

L'index est gardé en mémoire et reconstruit seulement quand un fichier du vault change.
"""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MANAGED_MARKER = "<!-- eva:managed -->"

# Dossiers sans valeur de contexte: modèles à trous, archives, guides internes d'Eva,
# et la salle du conseil (lue par le board lui-même, et son journal s'auto-référencerait).
SKIP_DIRS = {"00 - Eva", "01 - Board", "70 - Templates", "99 - Archive"}
# Une section doit peser au moins ce ratio du meilleur score (évite le hors-sujet).
MIN_RELATIVE_SCORE = 0.35
MIN_ABSOLUTE_SCORE = 1.0
MAX_CHUNK_CHARS = 900
MAX_NOTE_BYTES = 400_000

STOPWORDS = frozenset(
    """
    a au aux avec ce ces cet cette c ca dans de des du elle elles en est et eu il ils
    je j la le les leur leurs lui ma mais me mes moi mon ne nos notre nous on ou par pas
    pour qu que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous y d l m n s t
    ete etre avoir fait faire plus tres tout tous toute toutes comme quoi quel quelle quels
    quelles est sont suis es sommes etes ai as avons avez ont si oui non bien aussi donc
    alors car cela ceci celui celle ici la-bas quand comment pourquoi peux peut veux veut
    dois doit faut fais the an and or of to in on for is are be it this that with as at
    by from what how
    """.split()
)


@dataclass(frozen=True)
class VaultChunk:
    path: str
    title: str
    heading: str
    text: str


@dataclass(frozen=True)
class VaultHit:
    path: str
    title: str
    heading: str
    text: str
    score: float


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _stem(token: str) -> str:
    # Racinisation légère FR/EN: pluriels simples.
    if len(token) > 4 and token.endswith(("s", "x")):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]{2,}", _normalize(text))
    return [_stem(token) for token in tokens if token not in STOPWORDS]


def _clean_note_text(raw: str) -> str:
    text = raw.replace(MANAGED_MARKER, "")
    # Retire le front-matter YAML.
    if text.lstrip().startswith("---"):
        parts = text.lstrip().split("---", 2)
        if len(parts) == 3:
            text = parts[2]
    # Liens Obsidian [[cible|alias]] -> alias, [[cible]] -> cible.
    text = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    return text.strip()


def _split_long(text: str) -> list[str]:
    if len(text) <= MAX_CHUNK_CHARS:
        return [text]
    pieces: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if current and len(current) + len(paragraph) + 2 > MAX_CHUNK_CHARS:
            pieces.append(current)
            current = ""
        while len(paragraph) > MAX_CHUNK_CHARS:
            pieces.append(paragraph[:MAX_CHUNK_CHARS])
            paragraph = paragraph[MAX_CHUNK_CHARS:]
        current = f"{current}\n\n{paragraph}" if current else paragraph
    if current:
        pieces.append(current)
    return pieces


def chunk_note(relative_path: str, raw: str) -> list[VaultChunk]:
    title = Path(relative_path).stem
    text = _clean_note_text(raw)
    if not text:
        return []

    chunks: list[VaultChunk] = []
    heading = ""
    buffer: list[str] = []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        buffer.clear()
        if len(body) < 3:
            return
        for piece in _split_long(body):
            chunks.append(VaultChunk(path=relative_path, title=title, heading=heading, text=piece))

    for line in text.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if match:
            flush()
            heading = match.group(2).strip()
            continue
        buffer.append(line)
    flush()
    return chunks


def iter_vault_notes(vault: Path) -> list[Path]:
    if not vault.exists():
        return []
    notes: list[Path] = []
    for path in vault.rglob("*.md"):
        try:
            relative = path.relative_to(vault)
        except ValueError:
            continue
        if any(part.startswith(".") for part in relative.parts):
            continue
        if relative.parts and relative.parts[0] in SKIP_DIRS:
            continue
        notes.append(path)
    return sorted(notes)


class VaultIndex:
    """Index BM25 des sections de notes, avec bonus titre / intertitre."""

    def __init__(self, chunks: list[VaultChunk]) -> None:
        self.chunks = chunks
        self.doc_tokens = [Counter(tokenize(chunk.text)) for chunk in chunks]
        self.title_tokens = [set(tokenize(chunk.title)) for chunk in chunks]
        self.heading_tokens = [set(tokenize(chunk.heading)) for chunk in chunks]
        self.doc_lengths = [sum(tokens.values()) for tokens in self.doc_tokens]
        self.avg_length = (sum(self.doc_lengths) / len(self.doc_lengths)) if self.doc_lengths else 0.0
        document_frequency: Counter[str] = Counter()
        for index, tokens in enumerate(self.doc_tokens):
            document_frequency.update(set(tokens) | self.title_tokens[index] | self.heading_tokens[index])
        total = max(len(chunks), 1)
        self.idf = {
            term: math.log(1 + (total - freq + 0.5) / (freq + 0.5))
            for term, freq in document_frequency.items()
        }

    def search(self, query: str, limit: int = 6) -> list[VaultHit]:
        query_terms = set(tokenize(query))
        if not query_terms or not self.chunks:
            return []
        k1, b = 1.5, 0.75
        scored: list[tuple[float, int]] = []
        for index, tokens in enumerate(self.doc_tokens):
            score = 0.0
            length_norm = 1 - b + b * (self.doc_lengths[index] / self.avg_length if self.avg_length else 1)
            for term in query_terms:
                idf = self.idf.get(term)
                if idf is None:
                    continue
                frequency = tokens.get(term, 0)
                if frequency:
                    score += idf * (frequency * (k1 + 1)) / (frequency + k1 * length_norm)
                if term in self.title_tokens[index]:
                    score += 2.0 * idf
                if term in self.heading_tokens[index]:
                    score += 1.0 * idf
            if score > 0:
                scored.append((score, index))
        scored.sort(reverse=True)
        if scored:
            floor = max(MIN_ABSOLUTE_SCORE, scored[0][0] * MIN_RELATIVE_SCORE)
            scored = [item for item in scored if item[0] >= floor]

        hits: list[VaultHit] = []
        per_note: Counter[str] = Counter()
        for score, index in scored:
            chunk = self.chunks[index]
            # Max 2 sections par note pour couvrir plusieurs notes.
            if per_note[chunk.path] >= 2:
                continue
            per_note[chunk.path] += 1
            hits.append(VaultHit(chunk.path, chunk.title, chunk.heading, chunk.text, round(score, 3)))
            if len(hits) >= limit:
                break
        return hits


_CACHE: dict[str, tuple[tuple, VaultIndex]] = {}


def _signature(notes: list[Path]) -> tuple:
    signature = []
    for path in notes:
        try:
            stat = path.stat()
        except OSError:
            continue
        signature.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


def get_vault_index(vault: Path) -> VaultIndex:
    notes = iter_vault_notes(vault)
    signature = _signature(notes)
    cached = _CACHE.get(str(vault))
    if cached and cached[0] == signature:
        return cached[1]

    chunks: list[VaultChunk] = []
    for path in notes:
        try:
            if path.stat().st_size > MAX_NOTE_BYTES:
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        relative = path.relative_to(vault).as_posix()
        chunks.extend(chunk_note(relative, raw))

    index = VaultIndex(chunks)
    _CACHE[str(vault)] = (signature, index)
    return index


def search_vault(vault: Path, query: str, limit: int = 6) -> list[VaultHit]:
    return get_vault_index(vault).search(query, limit=limit)


def build_vault_map(vault: Path, max_chars: int = 1400) -> str:
    """Carte compacte du vault: dossiers -> titres de notes, pour qu'Eva sache ce qui existe."""
    by_folder: dict[str, list[str]] = {}
    for path in iter_vault_notes(vault):
        relative = path.relative_to(vault)
        folder = relative.parts[0] if len(relative.parts) > 1 else "(racine)"
        by_folder.setdefault(folder, []).append(path.stem)
    if not by_folder:
        return ""

    lines: list[str] = []
    used = 0
    for folder in sorted(by_folder):
        titles = by_folder[folder]
        shown = ", ".join(titles[:12])
        extra = f" (+{len(titles) - 12})" if len(titles) > 12 else ""
        line = f"- {folder}: {shown}{extra}"
        if used + len(line) > max_chars:
            lines.append("- ...")
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines)
