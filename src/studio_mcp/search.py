"""Local document search: page-aware chunking + Okapi BM25.

Keyword search is the right default for "find it in my documents": invoice
numbers, names, clause titles and error codes are exactly what people search
for, and BM25 needs no model download, no GPU and no network. Chunks never
cross a PDF page boundary, so every hit carries a page citation the model can
quote back ("contract.pdf, p. 4").

The index lives in memory. With a cache directory it is also persisted as one
JSON file holding extracted page text keyed by path, size and mtime, so a
restart re-reads only files that changed.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .errors import StudioError
from .pdf_tools import iter_page_text
from .safety import Sandbox

INDEXABLE_SUFFIXES = (".pdf", ".txt", ".md", ".markdown")
CACHE_VERSION = 1

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were will with".split()  # noqa: E501
)


def stem(token: str) -> str:
    """Conservative suffix stripping: plurals and common verb endings only."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    return [stem(t) for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


class BM25:
    """Okapi BM25 over a fixed list of token lists."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.tfs = [Counter(d) for d in docs]
        self.lengths = [len(d) for d in docs]
        self.avgdl = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        self.df: Counter[str] = Counter()
        for tf in self.tfs:
            self.df.update(tf.keys())

    def idf(self, term: str) -> float:
        n, df = len(self.tfs), self.df.get(term, 0)
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def scores(self, query_tokens: list[str]) -> list[float]:
        terms = set(query_tokens)
        out: list[float] = []
        for tf, dl in zip(self.tfs, self.lengths):
            total = 0.0
            for term in terms:
                f = tf.get(term, 0)
                if f:
                    denom = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1.0))
                    total += self.idf(term) * f * (self.k1 + 1) / denom
            out.append(total)
        return out


@dataclass
class Chunk:
    doc_id: str
    page: int | None  # 1-based PDF page; None for text files
    line: int | None  # 1-based start line for text files; None for PDFs
    text: str


def chunk_text(text: str, max_words: int = 160, overlap: int = 30) -> list[tuple[int, str]]:
    """Split text into overlapping word windows, returning ``(start_line, chunk)``.

    Paragraph boundaries are preferred: words are accumulated paragraph by
    paragraph and a window is only cut mid-paragraph when one paragraph alone
    exceeds ``max_words``.
    """
    if overlap >= max_words:
        raise ValueError("overlap must be smaller than max_words")
    words: list[tuple[str, int]] = []  # (word, line number)
    for lineno, line in enumerate(text.splitlines(), start=1):
        words.extend((w, lineno) for w in line.split())
        if not line.strip():
            words.append(("\n", lineno))  # paragraph marker
    chunks: list[tuple[int, str]] = []
    start = 0
    n = len(words)
    while start < n:
        end = min(start + max_words, n)
        if end < n:
            # back up to the last paragraph break in the second half of the window
            for k in range(end, start + max_words // 2, -1):
                if words[k - 1][0] == "\n":
                    end = k
                    break
        body = " ".join(w for w, _ in words[start:end] if w != "\n").strip()
        if body:
            first_line = next((ln for w, ln in words[start:end] if w != "\n"), words[start][1])
            chunks.append((first_line, body))
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


@dataclass
class Document:
    doc_id: str
    path: str  # resolved absolute path
    display: str  # path relative to its root, for citations
    kind: str  # "pdf" | "text"
    size: int
    mtime: float
    pages: list[str] = field(default_factory=list)  # one entry per PDF page; one entry for text files

    @property
    def uri(self) -> str:
        return f"doc://{self.doc_id}"

    def full_text(self) -> str:
        if self.kind != "pdf":
            return self.pages[0] if self.pages else ""
        return "\n\n".join(f"--- page {i} ---\n{t.strip()}" for i, t in enumerate(self.pages, start=1))


def doc_id_for(path: Path) -> str:
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:12]


def _snippet(text: str, query: str, width: int = 320) -> str:
    lowered = text.lower()
    positions = [
        lowered.find(w) for w in _TOKEN_RE.findall(query.lower()) if len(w) > 2 and w not in _STOPWORDS
    ]
    positions = [p for p in positions if p >= 0]
    centre = min(positions) if positions else 0
    start = max(0, centre - width // 3)
    end = min(len(text), start + width)
    snippet = text[start:end].strip()
    return ("..." if start > 0 else "") + snippet + ("..." if end < len(text) else "")


class DocumentIndex:
    def __init__(self, cache_dir: Path | None = None, max_words: int = 160, overlap: int = 30) -> None:
        self.docs: dict[str, Document] = {}
        self.cache_dir = cache_dir
        self.max_words = max_words
        self.overlap = overlap
        self._chunks: list[Chunk] = []
        self._bm25: BM25 | None = None

    # -- building ---------------------------------------------------------

    def _read(self, path: Path, display: str) -> Document:
        st = path.stat()
        if path.suffix.lower() == ".pdf":
            pages = [text for _, text in iter_page_text(path)]
            kind = "pdf"
        else:
            pages = [path.read_text(encoding="utf-8", errors="replace")]
            kind = "text"
        return Document(doc_id_for(path), str(path), display, kind, st.st_size, st.st_mtime, pages)

    def index_folder(
        self, folder: Path, sandbox: Sandbox, *, recursive: bool = True, max_files: int = 2000
    ) -> dict:
        added = updated = unchanged = 0
        skipped: list[dict[str, str]] = []
        seen = 0
        for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            if not recursive:
                dirnames[:] = []
            for name in sorted(filenames):
                if name.startswith(".") or not name.lower().endswith(INDEXABLE_SUFFIXES):
                    continue
                seen += 1
                if seen > max_files:
                    skipped.append({"file": name, "reason": f"over the {max_files}-file limit"})
                    continue
                raw = Path(dirpath) / name
                try:
                    path = sandbox.read_file(raw, suffixes=INDEXABLE_SUFFIXES)
                except StudioError as exc:
                    skipped.append({"file": str(raw.relative_to(folder)), "reason": str(exc)})
                    continue
                did = doc_id_for(path)
                st = path.stat()
                existing = self.docs.get(did)
                if existing and existing.size == st.st_size and existing.mtime == st.st_mtime:
                    unchanged += 1
                    continue
                try:
                    doc = self._read(path, sandbox.display(path))
                except StudioError as exc:
                    skipped.append({"file": sandbox.display(path), "reason": str(exc)})
                    continue
                if existing:
                    updated += 1
                else:
                    added += 1
                self.docs[did] = doc
        self._invalidate()
        self.save()
        return {
            "folder": sandbox.display(folder) or ".",
            "added": added,
            "updated": updated,
            "unchanged": unchanged,
            "skipped": skipped[:50],
            "documents": len(self.docs),
            "chunks": len(self.chunks),
        }

    def _invalidate(self) -> None:
        self._chunks = []
        self._bm25 = None

    @property
    def chunks(self) -> list[Chunk]:
        if not self._chunks and self.docs:
            for doc in self.docs.values():
                for page_no, page_text in enumerate(doc.pages, start=1):
                    for line, text in chunk_text(page_text, self.max_words, self.overlap):
                        if doc.kind == "pdf":
                            self._chunks.append(Chunk(doc.doc_id, page_no, None, text))
                        else:
                            self._chunks.append(Chunk(doc.doc_id, None, line, text))
        return self._chunks

    # -- querying ---------------------------------------------------------

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        tokens = tokenize(query)
        if not tokens or not self.chunks:
            return []
        if self._bm25 is None:
            self._bm25 = BM25([tokenize(c.text) for c in self.chunks])
        scores = self._bm25.scores(tokens)
        ranked = sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i])[:top_k]
        results: list[dict[str, Any]] = []
        for i in ranked:
            chunk = self.chunks[i]
            doc = self.docs[chunk.doc_id]
            where = f"p. {chunk.page}" if chunk.page is not None else f"line {chunk.line}"
            results.append(
                {
                    "rank": len(results) + 1,
                    "score": round(scores[i], 3),
                    "file": doc.display,
                    "page": chunk.page,
                    "line": chunk.line,
                    "citation": f"{doc.display}, {where}",
                    "uri": doc.uri,
                    "snippet": _snippet(chunk.text, query),
                }
            )
        return results

    def list(self) -> list[dict[str, Any]]:
        return [
            {
                "uri": d.uri,
                "file": d.display,
                "kind": d.kind,
                "pages": len(d.pages) if d.kind == "pdf" else None,
                "chars": sum(len(p) for p in d.pages),
            }
            for d in sorted(self.docs.values(), key=lambda d: d.display)
        ]

    def get(self, doc_id: str) -> Document:
        doc = self.docs.get(doc_id)
        if doc is None:
            raise StudioError(f"No indexed document with id {doc_id!r}; run index_folder first.")
        return doc

    # -- persistence ------------------------------------------------------

    @property
    def cache_file(self) -> Path | None:
        return self.cache_dir / "index.json" if self.cache_dir else None

    def save(self) -> None:
        if self.cache_file is None:
            return
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": CACHE_VERSION, "documents": [asdict(d) for d in self.docs.values()]}
        tmp = self.cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, self.cache_file)

    def load(self, sandbox: Sandbox) -> int:
        """Load a persisted index, keeping only documents still inside the sandbox and unchanged."""
        if self.cache_file is None or not self.cache_file.is_file():
            return 0
        try:
            payload = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if payload.get("version") != CACHE_VERSION:
            return 0
        for raw in payload.get("documents", []):
            doc = Document(**raw)
            try:
                path = sandbox.read_file(doc.path, suffixes=INDEXABLE_SUFFIXES)
            except StudioError:
                continue
            st = path.stat()
            if st.st_size == doc.size and st.st_mtime == doc.mtime:
                doc.display = sandbox.display(path)
                self.docs[doc.doc_id] = doc
        self._invalidate()
        return len(self.docs)
