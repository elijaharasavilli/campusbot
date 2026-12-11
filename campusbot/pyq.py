"""🔁 Repeated questions: read every previous question paper of a subject and list the questions that came in more
than one paper, with the years. No AI: questions are cut out of the text with simple rules and grouped by fuzzy
matching, so it's free, instant and explainable ("came 3 times: 2022, 2023, 2024")."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .store import Doc

SAME_QUESTION = 85  # rapidfuzz token_set_ratio: same question with small wording changes
MIN_WORDS, MAX_WORDS = 3, 60  # "Define information retrieval" is a real 3-word question

_NUMBERING = re.compile(r"^\s*(?:q(?:uestion)?\s*\.?\s*)?(?:\d{1,2}|[ivx]{1,4}|[a-h])\s*[.):\]]\s*", re.I)
_PART = re.compile(r"^\s*\(?(?:[a-h]|[ivx]{1,4})\)\s*", re.I)
_MARKS = re.compile(r"[\(\[]\s*\d{1,2}\s*(?:m|marks?)?\s*[\)\]]\s*$|\b\d{1,2}\s*marks?\s*$|\bCO\d\b|\bBTL\s*\d\b|\bK\d\b",
                    re.I)
_ASK_WORDS = re.compile(r"^(?:explain|define|describe|discuss|compare|write|what|why|how|list|draw|derive|state|"
                        r"differentiate|distinguish|illustrate|give|find|prove|briefly|elaborate|outline|analy[sz]e|"
                        r"construct|design|show|calculate|solve|evaluate|mention|enumerate|justify|which|when|"
                        r"identify|summari[sz]e|sketch|implement|apply|classify)\b", re.I)
_YEAR = re.compile(r"\b(20[0-4]\d)\b")
_HEADER = re.compile(r"\b(time|max(?:imum)?\.?\s*marks|answer\s+all|reg(?:ister)?\.?\s*no|part\s*[-–]?\s*[abc]|"
                     r"semester|examination|university|instructions?)\b", re.I)


@dataclass
class Repeated:
    text: str  # the clearest wording seen
    papers: list[str] = field(default_factory=list)  # paper labels (years or titles), one per paper

    @property
    def times(self) -> int:
        return len(self.papers)


def paper_label(d: Doc) -> str:
    m = _YEAR.search(f"{d.title} {d.file_name}")
    if m:
        month = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", d.title, re.I)
        return f"{month.group(1).title()} {m.group(1)}" if month else m.group(1)
    return d.date.split()[-1] if d.date else f"#{d.id}"


def questions(body: str) -> list[str]:
    """The questions in one paper's text (numbered lines, lettered parts, or lines starting with explain/define…)."""
    out = []
    lines = [ln.strip() for ln in (body or "").splitlines()]
    for raw in lines:
        if not raw or _HEADER.search(raw) and len(raw.split()) < 12:
            continue
        numbered = bool(_NUMBERING.match(raw) or _PART.match(raw))
        line = _PART.sub("", _NUMBERING.sub("", raw))
        line = _MARKS.sub("", line).strip(" .:-–|")
        line = re.sub(r"\s+", " ", line)
        words = line.split()
        if not MIN_WORDS <= len(words) <= MAX_WORDS:
            continue
        if numbered or line.endswith("?") or _ASK_WORDS.match(line):
            out.append(line)
    return out


def _key(q: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", q.lower())


def repeated(papers: list[Doc], limit: int = 15) -> tuple[list[Repeated], int]:
    """(questions that appear in 2+ different papers, most repeated first; how many papers had questions)."""
    groups: list[tuple[str, Repeated, set[int]]] = []  # (match key, result, paper ids)
    used = 0
    for d in papers:
        qs = questions(d.body)
        if not qs:
            continue
        used += 1
        label = paper_label(d)
        for q in dict.fromkeys(qs):
            k = _key(q)
            best, score = None, 0
            for g in groups:
                s = fuzz.token_set_ratio(k, g[0])
                if s > score:
                    best, score = g, s
            if best is not None and score >= SAME_QUESTION and abs(len(k) - len(best[0])) <= max(len(k), len(best[0])):
                _k, rep, ids = best
                if d.id not in ids:
                    ids.add(d.id)
                    rep.papers.append(label)
                if len(q) < len(rep.text) and len(q.split()) >= MIN_WORDS:
                    rep.text = q  # the shortest full wording reads best
            else:
                groups.append((k, Repeated(q, [label]), {d.id}))
    found = [g[1] for g in groups if g[1].times >= 2]
    found.sort(key=lambda r: (-r.times, r.text.lower()))
    for r in found:
        r.papers = sorted(r.papers)
    return found[:limit], used


def subject_of(title: str) -> str:
    """'CN previous question paper Nov 2023' -> 'cn' (what to look for in other papers' titles)."""
    t = re.sub(r"\b(previous|old|question|questions|paper|papers|pyq|model|semester|sem|end|exam|examination|"
               r"university|nov|dec|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|regular|supply|supplementary|r\d{2}|"
               r"\d{4}|\d{1,2})\b", " ", title.lower())
    t = re.sub(r"[^a-z0-9 ]", " ", t)
    return re.sub(r"\s+", " ", t).strip()
