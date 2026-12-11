"""Ask mode: a student asks a question; we find the most relevant passages in the uploaded files and an LLM
answers ONLY from those passages, citing which files it used.

Safety rules:
  * no passages found -> we say so (no answer from the model's own memory)
  * the model must reply with JSON naming the passages it used; answers that cite nothing are discarded
  * the reply always shows the source files so students can check
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field

import numpy as np

from .ai import AI
from .store import Doc, Store

log = logging.getLogger(__name__)

CHUNK_DIM = 256  # small vectors: thousands of passages stay light in memory
CHUNK_CHARS = 700
CHUNK_OVERLAP = 120
MAX_CHUNKS_PER_DOC = 60
MIN_SIM = 0.35

ANSWER_PROMPT = """You are a helpful study assistant for college students. Answer the student's question using ONLY
the numbered passages from their college's uploaded files. Rules:
- If the passages don't contain the answer, set "answer" to "" and "sources" to [].
- Never use outside knowledge, never guess dates, rooms, marks or rules.
- Simple English, at most 120 words. Use short bullet points with "- " when listing topics.
Reply ONLY with JSON: {"answer": "<text>", "sources": [<passage numbers you used>]}"""


def split_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text into overlapping passages, preferring to cut at line ends."""
    text = re.sub(r"[ \t]+", " ", text or "").strip()
    if not text:
        return []
    out, start = [], 0
    while start < len(text) and len(out) < MAX_CHUNKS_PER_DOC:
        end = min(len(text), start + size)
        if end < len(text):
            cut = text.rfind("\n", start + size // 2, end)
            if cut == -1:
                cut = text.rfind(". ", start + size // 2, end)
            if cut != -1:
                end = cut + 1
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out


@dataclass
class Answer:
    text: str
    docs: list[Doc] = field(default_factory=list)
    found: bool = True


class AskIndex:
    def __init__(self, store: Store, ai: AI):
        self.store, self.ai = store, ai
        self._lock = threading.Lock()
        self._built_for = -1
        self._docs: list[int] = []
        self._texts: list[str] = []
        self._mat: np.ndarray | None = None

    @property
    def model(self) -> str:
        return f"{self.ai.cfg.embed_model}@{CHUNK_DIM}"

    @property
    def ready(self) -> bool:
        return self.ai.can_embed and self.ai.can_chat

    def index_doc(self, d: Doc) -> int:
        if not self.ai.can_embed:
            return 0
        pieces = split_text(f"{d.title}\n{d.body}") if d.body else []
        if not pieces:
            self.store.save_chunks(d.id, self.model, [])
            return 0
        vecs = self.ai.embed(pieces, "RETRIEVAL_DOCUMENT", dim=CHUNK_DIM, background=True)
        if not vecs:
            return 0
        self.store.save_chunks(d.id, self.model, [(t, np.asarray(v, dtype=np.float32).tobytes())
                                                  for t, v in zip(pieces, vecs, strict=True)])
        with self._lock:
            self._built_for = -1
        return len(pieces)

    def backfill(self, max_docs: int = 200) -> int:
        if not self.ai.can_embed:
            return 0
        done = self.store.chunked_doc_ids(self.model)
        todo = [d for d in self.store.all_docs() if d.id not in done and d.body][:max_docs]
        n = 0
        for d in todo:
            got = self.index_doc(d)
            if got == 0 and d.body:
                break  # AI unavailable right now: try again later
            n += 1
        return n

    def _matrix(self):
        version = self.store.version
        with self._lock:
            if self._built_for == version:
                return self._docs, self._texts, self._mat
        live = {d.id for d in self.store.all_docs()}
        docs, texts, rows = [], [], []
        for doc_id, text, blob in self.store.all_chunks(self.model):
            if doc_id in live:
                v = np.frombuffer(blob, dtype=np.float32)
                if v.shape[0] == CHUNK_DIM:
                    docs.append(doc_id)
                    texts.append(text)
                    rows.append(v)
        mat = np.vstack(rows) if rows else None
        with self._lock:
            self._docs, self._texts, self._mat, self._built_for = docs, texts, mat, version
        return docs, texts, mat

    def passages(self, question: str, k: int = 5) -> list[tuple[int, str, float]]:
        docs, texts, mat = self._matrix()
        if mat is None:
            return []
        q = self.ai.embed([question], "RETRIEVAL_QUERY", dim=CHUNK_DIM)
        if not q:
            return []
        sims = mat @ np.asarray(q[0], dtype=np.float32)
        order = np.argsort(-sims)[: k * 3]
        out, per_doc = [], {}
        for i in order:
            s = float(sims[i])
            if s < MIN_SIM:
                break
            if per_doc.get(docs[i], 0) >= 2:  # at most 2 passages per file, so answers can cite several files
                continue
            per_doc[docs[i]] = per_doc.get(docs[i], 0) + 1
            out.append((docs[i], texts[i], s))
            if len(out) >= k:
                break
        return out

    def ask(self, question: str, lang: str = "en") -> Answer | None:
        """None = Ask mode is not available right now (no keys / AI down)."""
        if not self.ready:
            return None
        hits = self.passages(question)
        if not hits:
            return Answer("", [], found=False)
        listing = "\n\n".join(f"[{i + 1}] (file: {self.store.get(d).title if self.store.get(d) else '?'})\n{t}"
                              for i, (d, t, _s) in enumerate(hits))
        language = {"ta": "Tamil", "te": "Telugu", "hi": "Hindi"}.get(lang, "English")
        out = self.ai.chat_json(ANSWER_PROMPT + f"\nWrite the answer in {language}.",
                                f"Question: {question}\n\nPassages:\n{listing}")
        if out is None:
            return None
        answer = str(out.get("answer") or "").strip()
        nums = []
        for v in out.get("sources") or []:
            try:
                n = int(v)
            except (TypeError, ValueError):
                continue
            if 1 <= n <= len(hits) and n not in nums:
                nums.append(n)
        if not answer or not nums:
            return Answer("", [], found=False)
        seen, docs = set(), []
        for n in nums:
            d = self.store.get(hits[n - 1][0])
            if d and d.id not in seen:
                seen.add(d.id)
                docs.append(d)
        return Answer(answer[:1500], docs, found=True)
