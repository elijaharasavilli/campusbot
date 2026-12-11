"""Search benchmark: realistic, messy student searches over a sample college library.

  python evals/search_eval.py            # layers 1-2 only (no keys needed)
  python evals/search_eval.py --ai       # all 4 layers, using GEMINI_API_KEY / GROQ_API_KEY from .env

A search counts as correct when the expected file is the one sent, or is first in the list / "did you mean".
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from campusbot import config  # noqa: E402
from campusbot.core import Brain, FileInfo, SendDoc, User  # noqa: E402
from campusbot.store import Store  # noqa: E402

LIBRARY = [  # (key, caption, text inside)
    ("cn_qb", "Computer Networks question bank unit 1-5 #qb #cse #sem5", "OSI model TCP/IP sliding window routing"),
    ("cn_notes3", "CN unit 3 notes network layer #notes #cse #sem5", "IPv4 addressing subnetting routing algorithms"),
    ("dbms_qb", "DBMS question bank #qb #cse #sem4", "normalization ER model SQL transactions"),
    ("dbms_u3", "Database Management Systems unit-3 notes #notes #sem4", "functional dependencies BCNF 3NF"),
    ("os_pyq", "Operating Systems previous question paper 2024 #pyq #sem4", "deadlock scheduling paging"),
    ("os_lab", "OS lab manual #lab #sem4", "fork exec shell scripting experiments"),
    ("cd_qb", "Compiler Design question bank #qb #sem6", "lexical analysis parsing LR"),
    ("compd_qb", "Computer Design QB #qb #ece #sem5", "datapath pipelining cache design"),
    ("ml_notes", "Machine Learning complete notes #notes #aiml #sem6", "regression SVM decision trees"),
    ("ai_syl", "Artificial Intelligence syllabus R22 #syllabus #sem6", "search agents knowledge representation"),
    ("mid2_seat", "Mid-2 exam seating plan block A #seating", "ROOM 204\n21A91A0501 21A91A0502"),
    ("mid2_tt", "Mid-2 examinations timetable Dec 2026 #tt", "15 Dec CN 16 Dec DBMS 17 Dec OS"),
    ("sem_tt", "Semester end exams time table #tt", "January 2027 schedule"),
    ("holiday", "Sankranti holidays circular #circular", "college closed 13 to 17 January"),
    ("fees", "Fee payment last date notice #circular", "pay tuition fee before 20 Dec"),
    ("res_sem3", "3rd semester results R20 #results", "SGPA CGPA"),
    ("java_ppt", "Java OOP slides unit 2 inheritance #notes #sem3", "classes objects polymorphism"),
    ("ds_qb", "Data Structures important questions #qb #sem3", "stack queue linked list trees"),
    ("maths_m2", "Mathematics II model paper #pyq #sem2", "differential equations laplace"),
    ("eg_manual", "Engineering Graphics lab record format #lab #sem1", "projections drawing sheets"),
]

QUERIES = [  # (what a student types, expected file key)
    ("cn qb", "cn_qb"), ("computer networks question bank", "cn_qb"), ("netwroks qb", "cn_qb"),
    ("cn unit 3", "cn_notes3"), ("cn u3 notes", "cn_notes3"), ("subnetting", "cn_notes3"),
    ("dbms qb", "dbms_qb"), ("dbms unit 3", "dbms_u3"), ("dbms unt 3", "dbms_u3"), ("bcnf notes", "dbms_u3"),
    ("os pyq", "os_pyq"), ("operating systems 2024 paper", "os_pyq"), ("os lab manual", "os_lab"),
    ("cd qb", "cd_qb"), ("compiler design imp questions", "cd_qb"), ("ml notes", "ml_notes"),
    ("ai syllabus", "ai_syl"), ("seating", "mid2_seat"), ("mid 2 seating plan", "mid2_seat"),
    ("21A91A0502", "mid2_seat"), ("mid2 timetable", "mid2_tt"), ("exam dates", "mid2_tt"),
    ("sankranthi holidays", "holiday"), ("fee last date", "fees"), ("sem 3 results", "res_sem3"),
    ("java ppt", "java_ppt"), ("ds imp questions", "ds_qb"), ("m2 model paper", "maths_m2"),
    ("eg record", "eg_manual"), ("bro send dbms qb pdf pls", "dbms_qb"),
]


def build(ai_on: bool) -> tuple[Brain, dict[str, int]]:
    from dataclasses import replace

    from campusbot.ai import AIConfig
    s = config.load(".env") if ai_on else config.Settings(token="x:y", owner_ids=frozenset(), database_url="")
    s = replace(s, owner_ids=frozenset({1}), database_url="sqlite://", ai=s.ai if ai_on else AIConfig())
    if ai_on and not s.ai.gemini_key and not s.ai.groq_key:
        print("No GEMINI_API_KEY / GROQ_API_KEY in .env: running without AI.")
    brain = Brain(s, Store("sqlite://"))
    keys = {}
    for i, (key, caption, body) in enumerate(LIBRARY):
        brain.upload(User(1),
                     FileInfo(f"F{i}", f"U{i}", "document", f"{key}.pdf", "application/pdf", 1000), caption, body)
        keys[key] = i + 1
    if ai_on:
        brain.finder.semantic.backfill()
    return brain, keys


def first_id(replies) -> int | None:
    for r in replies:  # a roll number as the first message is saved as the student's ID, then the seat follows
        if isinstance(r, SendDoc):
            return r.doc.id
        for row in getattr(r, "buttons", None) or []:
            for b in row:
                if b.data and b.data[:2] in ("r:", "d:"):
                    return int(b.data.split(":")[1])
    return None


def run(ai_on: bool) -> float:
    brain, keys = build(ai_on)
    ok = 0
    t = time.monotonic()
    for i, (q, want) in enumerate(QUERIES):
        got = first_id(brain.text(User(1000 + i), q))
        good = got == keys[want]
        ok += good
        print(f"{'✔' if good else '✘'} {q:<38} → {'ok' if good else f'got #{got}, wanted #{keys[want]} ({want})'}")
    acc = ok / len(QUERIES)
    mode = "all 4 layers" if ai_on and brain.ai.enabled else "layers 1-2, no AI"
    print(f"\nAccuracy: {ok}/{len(QUERIES)} = {acc:.0%}  ({mode}) "
          f"in {time.monotonic() - t:.1f}s")
    return acc


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ai", action="store_true", help="use the AI layers (needs keys in .env)")
    sys.exit(0 if run(ap.parse_args().ai) >= 0.9 else 1)
