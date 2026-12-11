"""Layer 3: meaning search. Every file gets an embedding (a list of numbers that captures its meaning);
a search is embedded the same way and compared with every file.

At college scale (hundreds to a few thousand files) a plain in-memory matrix is fast (under 10 ms for
5,000 files) and works the same on SQLite and Postgres, so no vector database is needed."""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict

import numpy as np

from .ai import AI
from .config import Category
from .store import Doc, Store

log = logging.getLogger(__name__)


def doc_text(d: Doc, cat: Category) -> str:
    """What we embed for a file: title and labels first (most important), then the start of its text."""
    return f"{d.title}. Category: {cat.name}. Tags: {d.tags or '-'}. File: {d.file_name or '-'}.\n{(d.body or '')[:1500]}"


class SemanticIndex:
    def __init__(self, store: Store, ai: AI, categories: list[Category]):
        self.store, self.ai = store, ai
        self.categories = {c.key: c for c in categories}
        self._fallback = categories[-1]
        self._lock = threading.Lock()
        self._ids: list[int] = []
        self._mat: np.ndarray | None = None
        self._built_for = -1
        self._qcache: OrderedDict[str, np.ndarray] = OrderedDict()

    @property
    def model(self) -> str:
        return self.ai.cfg.embed_model

    @property
    def ready(self) -> bool:
        return self.ai.can_embed

    # ------------------------------------------------------------------ building
    def ensure(self, docs: list[Doc]) -> int:
        """Embed the given files (skips nothing; call with files that need it). Returns how many were saved."""
        if not self.ready or not docs:
            return 0
        texts = [doc_text(d, self.categories.get(d.category, self._fallback)) for d in docs]
        vecs = self.ai.embed(texts, "RETRIEVAL_DOCUMENT", background=True)
        if not vecs:
            return 0
        for d, v in zip(docs, vecs, strict=True):
            arr = np.asarray(v, dtype=np.float32)
            self.store.save_vector(d.id, self.model, arr.tobytes(), arr.shape[0])
        with self._lock:
            self._built_for = -1  # rebuild the matrix on next search
        return len(docs)

    def backfill(self, batch: int = 40, max_batches: int = 25) -> int:
        """Embed every file that has no vector yet (run in the background at start-up and after /reindex)."""
        total = 0
        for _ in range(max_batches):
            missing = self.store.missing_vectors(self.model)[:batch]
            if not missing:
                break
            n = self.ensure(missing)
            if n == 0:
                break
            total += n
        if total:
            log.info("meaning search: embedded %d file(s)", total)
        return total

    def _matrix(self) -> tuple[list[int], np.ndarray | None]:
        version = self.store.version
        with self._lock:
            if self._built_for == version and self._mat is not None:
                return self._ids, self._mat
        live = {d.id for d in self.store.all_docs()}
        raw = self.store.all_vectors(self.model)
        ids, rows = [], []
        dim = None
        for doc_id, blob in raw.items():
            if doc_id not in live:
                continue
            v = np.frombuffer(blob, dtype=np.float32)
            if dim is None:
                dim = v.shape[0]
            if v.shape[0] != dim:
                continue
            ids.append(doc_id)
            rows.append(v)
        mat = np.vstack(rows) if rows else None
        with self._lock:
            self._ids, self._mat, self._built_for = ids, mat, version
        return ids, mat

    # ------------------------------------------------------------------ searching
    def _query_vec(self, query: str) -> np.ndarray | None:
        key = query.strip().lower()
        with self._lock:
            if key in self._qcache:
                self._qcache.move_to_end(key)
                return self._qcache[key]
        vecs = self.ai.embed([query], "RETRIEVAL_QUERY")
        if not vecs:
            return None
        v = np.asarray(vecs[0], dtype=np.float32)
        with self._lock:
            self._qcache[key] = v
            while len(self._qcache) > 500:
                self._qcache.popitem(last=False)
        return v

    def search(self, query: str, k: int = 8) -> list[tuple[int, float]]:
        """[(doc id, cosine similarity)] best first. Empty when AI is off or not ready."""
        if not self.ready:
            return []
        ids, mat = self._matrix()
        if mat is None or not ids:
            return []
        q = self._query_vec(query)
        if q is None or q.shape[0] != mat.shape[1]:
            return []
        sims = mat @ q
        order = np.argsort(-sims)[:k]
        return [(ids[i], float(sims[i])) for i in order]
