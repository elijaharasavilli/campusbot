"""Ask mode: a student asks a question; we find the most relevant passages in the uploaded files and an LLM
answers ONLY from those passages, citing which files it used.

Finding passages uses two searches together (hybrid retrieval):
  * keywords (BM25): exact words like "information retrieval" or "BCNF" always count, and it needs no AI
  * meaning (Gemini embeddings): finds passages that say the same thing in other words or another language
Their two rankings are merged with reciprocal rank fusion, so a passage that both agree on comes first.

Safety rules:
  * no passages found -> we say so (no answer from the model's own memory)
  * the model must reply with JSON naming the passages it used; answers that cite nothing are discarded
  * the reply always shows the source files so students can check
"""

from __future__ import annotations

import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .ai import AI
from .i18n import ai_language
from .search import STOPWORDS, normalize
from .store import Doc, Store

log = logging.getLogger(__name__)

CHUNK_DIM = 256  # small vectors: thousands of passages stay light in memory
CHUNK_CHARS = 700
CHUNK_OVERLAP = 120
MAX_CHUNKS_PER_DOC = 150  # about 100,000 characters: a whole unit's course material
MIN_SIM = 0.35
RRF_K = 60  # reciprocal rank fusion constant (the usual value)
QUESTION_WORDS = STOPWORDS | {
    "how", "why", "when", "which", "who", "whom", "whose", "explain", "define", "definition", "meaning", "does",
    "do", "did", "are", "was", "were", "be", "been", "about", "tell", "list", "and", "or", "from", "this", "that",
    "it", "its", "by", "as", "at", "there", "their", "these", "those", "between", "into", "of", "means", "mean",
    "briefly", "short", "note", "notes", "answer", "question", "questions", "detail", "details", "describe",
}

ANSWER_PROMPT = """You are a helpful study assistant for college students. Answer the student's question using ONLY
the numbered passages from their college's uploaded files. If an earlier question and answer are given, the student
is asking a follow-up: continue from that answer (more detail, an example, simpler words), still using ONLY the
passages. Rules:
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


def terms(text: str) -> list[str]:
    """Content words of a question or passage (lowercase, unit/sem spellings unified, filler words dropped)."""
    return [w for w in normalize(text).split() if w not in QUESTION_WORDS and (len(w) > 1 or w.isdigit())]


class KeywordIndex:
    """BM25 over the same passages Ask mode uses. Rebuilt only for files that changed (cheap)."""

    K1, B = 1.5, 0.75

    def __init__(self) -> None:
        self._per_doc: dict[int, tuple[tuple, list[tuple[str, Counter, int]]]] = {}
        self._flat: list[tuple[int, str, Counter, int]] = []
        self._df: Counter = Counter()
        self._avg = 1.0

    @staticmethod
    def _sig(d: Doc) -> tuple:
        return (d.title, len(d.body or ""), (d.body or "")[:64], (d.body or "")[-64:])

    def build(self, docs: list[Doc]) -> None:
        fresh: dict[int, tuple[tuple, list[tuple[str, Counter, int]]]] = {}
        for d in docs:
            if not d.body:
                continue
            sig = self._sig(d)
            old = self._per_doc.get(d.id)
            if old and old[0] == sig:
                fresh[d.id] = old
                continue
            pieces = []
            for text in split_text(f"{d.title}\n{d.body}"):
                words = terms(text)
                pieces.append((text, Counter(words), max(1, len(words))))
            fresh[d.id] = (sig, pieces)
        self._per_doc = fresh
        self._flat = [(doc_id, text, tf, n) for doc_id, (_sig, pieces) in fresh.items() for text, tf, n in pieces]
        self._df = Counter()
        for _d, _t, tf, _n in self._flat:
            self._df.update(tf.keys())
        self._avg = (sum(n for *_x, n in self._flat) / len(self._flat)) if self._flat else 1.0

    def search(self, question: str, k: int = 20, doc_id: int | None = None) -> list[tuple[int, str, float]]:
        q = list(dict.fromkeys(terms(question)))
        if not q or not self._flat:
            return []
        n_all = len(self._flat)
        idf = {w: math.log(1 + (n_all - self._df[w] + 0.5) / (self._df[w] + 0.5)) for w in q if self._df[w]}
        if not idf:
            return []
        need = max(1, math.ceil(len(idf) / 2))  # at least half of the (known) question words must appear
        phrase = " ".join(q)
        out = []
        for d, text, tf, n in self._flat:
            if doc_id is not None and d != doc_id:
                continue
            hit = [w for w in idf if tf[w]]
            if len(hit) < need:
                continue
            score = sum(idf[w] * tf[w] * (self.K1 + 1) / (tf[w] + self.K1 * (1 - self.B + self.B * n / self._avg))
                        for w in hit)
            if len(q) > 1 and phrase in normalize(text):
                score *= 1.5  # the exact phrase ("information retrieval") is a strong sign
            out.append((d, text, score))
        out.sort(key=lambda x: -x[2])
        return out[:k]


@dataclass
class Answer:
    text: str
    docs: list[Doc] = field(default_factory=list)
    found: bool = True
    related: list[Doc] = field(default_factory=list)  # files that may have the answer (shown when not found)


class AskIndex:
    def __init__(self, store: Store, ai: AI):
        self.store, self.ai = store, ai
        self._lock = threading.Lock()
        self._built_for = -1
        self._docs: list[int] = []
        self._texts: list[str] = []
        self._mat: np.ndarray | None = None
        self.keywords = KeywordIndex()
        self._kw_for = -1

    @property
    def model(self) -> str:
        return f"{self.ai.cfg.embed_model}@{CHUNK_DIM}"

    @property
    def ready(self) -> bool:
        """Answering needs a chat model. Meaning search is a bonus: keywords work without embeddings."""
        return self.ai.can_chat

    def _keyword_index(self) -> KeywordIndex:
        version = self.store.version
        with self._lock:
            if self._kw_for != version:
                self.keywords.build(self.store.all_docs())
                self._kw_for = version
            return self.keywords

    def status(self) -> tuple[int, int, int]:
        """(files with text, files with meaning-search passages, files with only keyword search)"""
        with_text = [d for d in self.store.all_docs() if d.body]
        done = self.store.chunked_doc_ids(self.model) if self.ai.can_embed else set()
        meaning = sum(1 for d in with_text if d.id in done)
        return len(with_text), meaning, len(with_text) - meaning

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

    def _meaning(self, question: str, k: int, doc_id: int | None) -> list[tuple[int, str, float]]:
        if not self.ai.can_embed:
            return []
        docs, texts, mat = self._matrix()
        if mat is None:
            return []
        q = self.ai.embed([question], "RETRIEVAL_QUERY", dim=CHUNK_DIM)
        if not q:
            return []
        sims = mat @ np.asarray(q[0], dtype=np.float32)
        out = []
        for i in np.argsort(-sims):
            s = float(sims[i])
            if s < MIN_SIM or len(out) >= k:
                break
            if doc_id is None or docs[i] == doc_id:
                out.append((docs[i], texts[i], s))
        return out

    def passages(self, question: str, k: int = 5, doc_id: int | None = None) -> list[tuple[int, str, float]]:
        """Best passages from keyword + meaning search merged (reciprocal rank fusion).
        At most 2 per file (so answers can cite several files), unless we only look at one file."""
        fused: dict[tuple[int, str], float] = {}
        for ranked in (self._keyword_index().search(question, k * 4, doc_id), self._meaning(question, k * 4, doc_id)):
            for rank, (d, text, _s) in enumerate(ranked):
                fused[(d, text)] = fused.get((d, text), 0.0) + 1.0 / (RRF_K + rank + 1)
        cap = k if doc_id is not None else 2
        out, per_doc = [], {}
        for (d, text), score in sorted(fused.items(), key=lambda x: -x[1]):
            if per_doc.get(d, 0) >= cap:
                continue
            per_doc[d] = per_doc.get(d, 0) + 1
            out.append((d, text, round(score, 4)))
            if len(out) >= k:
                break
        return out

    def ask(self, question: str, lang: str = "en", doc_id: int | None = None,
            history: tuple[str, str] | None = None) -> Answer | None:
        """None = Ask mode is not available right now (no keys / AI down). doc_id = only this file.
        history = (earlier question, earlier answer) for a follow-up like "explain more"."""
        if not self.ready:
            return None
        search_for = f"{history[0]} {question}" if history else question  # a follow-up keeps the topic
        hits = self.passages(search_for, 6 if doc_id is not None else 5, doc_id)
        if not hits:
            return Answer("", [], found=False)
        related = []
        for d_id in dict.fromkeys(h[0] for h in hits):
            d = self.store.get(d_id)
            if d:
                related.append(d)
        listing = "\n\n".join(f"[{i + 1}] (file: {self.store.get(d).title if self.store.get(d) else '?'})\n{t}"
                              for i, (d, t, _s) in enumerate(hits))
        earlier = (f"Earlier question: {history[0]}\nEarlier answer: {history[1][:1200]}\n\n" if history else "")
        out = self.ai.chat_json(ANSWER_PROMPT + f"\nWrite the answer in {ai_language(lang)}.",
                                f"{earlier}Question: {question}\n\nPassages:\n{listing}")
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
            return Answer("", [], found=False, related=related[:3])
        seen, docs = set(), []
        for n in nums:
            d = self.store.get(hits[n - 1][0])
            if d and d.id not in seen:
                seen.add(d.id)
                docs.append(d)
        return Answer(answer[:1500], docs, found=True)
