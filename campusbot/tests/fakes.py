"""A small fake AI so the search layers can be tested without network or keys."""

import math
import re
from types import SimpleNamespace

CONCEPTS = {  # words that mean the same thing land on the same axis
    "seat": ["seating", "sitting", "sit", "seat", "room", "hall", "allotment", "where"],
    "exam": ["exam", "exams", "examination", "mid", "test"],
    "time": ["timetable", "schedule", "dates", "when", "time"],
    "net": ["networks", "network", "cn", "osi", "tcp"],
    "design": ["design", "designing", "architecture"],
    "computer": ["computer", "computing"],
    "bank": ["bank", "questions", "question", "qb", "important"],
    "notes": ["notes", "material", "lecture"],
    "os": ["operating", "os", "process", "deadlock"],
}
AXES = list(CONCEPTS)


def fake_vec(text: str) -> list[float]:
    words = re.findall(r"[a-z]+", text.lower())
    v = [0.0] * (len(AXES) + 1)
    for w in words:
        for i, ax in enumerate(AXES):
            if w in CONCEPTS[ax]:
                v[i] += 1.0
    v[-1] = 0.15  # small shared component so nothing is exactly zero
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


class FakeAI:
    def __init__(self, embed=True, chat=None, ocr_text=None):
        self.cfg = SimpleNamespace(embed_model="fake-embed", embed_dim=len(AXES) + 1)
        self._embed, self._chat, self._ocr = embed, chat, ocr_text
        self.chat_calls, self.embed_calls = [], 0

    can_embed = property(lambda self: self._embed)
    can_ocr = property(lambda self: self._ocr is not None)
    can_chat = property(lambda self: self._chat is not None)
    enabled = property(lambda self: self._embed or self._chat is not None)

    def embed(self, texts, task="RETRIEVAL_DOCUMENT", dim=None, background=False):
        self.embed_calls += 1
        if not self._embed:
            return None
        vecs = [fake_vec(t) for t in texts]
        if dim:  # pad with zeros to the requested size (still length 1)
            vecs = [v + [0.0] * (dim - len(v)) for v in vecs]
        return vecs

    def chat_json(self, system, user):
        self.chat_calls.append(user)
        return self._chat(system, user) if callable(self._chat) else self._chat

    def ocr(self, data, mime):
        return self._ocr

    def status(self):
        return [("fake", True, "ok")]
