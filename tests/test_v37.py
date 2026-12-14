"""v3.7: typed questions go to Ask mode, daily-chat Tenglish style, 🔁 repeated questions, personal pop-ups for
seating plans and timetables (like the bus) and asking again gives your own info, ⭐ My files, 📩 file requests."""

import time
from datetime import timedelta

from conftest import ADMIN, STUDENT, make_file
from fakes import FakeAI

from campusbot.core import MYFILES, Brain, Notify, PersonalNotify, SendDoc, Text, User
from campusbot.finder import local_today
from campusbot.i18n import ai_language
from campusbot.pyq import questions, repeated, subject_of

NOTES = "Information retrieval finds documents that satisfy an information need from large collections. " * 6


def up(b, caption, body="", user=ADMIN, name="f.pdf"):
    return b.upload(user, make_file(name), caption, body)


def datas(reply):
    return [btn.data for row in reply.buttons for btn in row if btn.data]


def chat_answer(system, user):
    return {"answer": "IR ante information retrieval.", "sources": [1]}


# ---------------------------------------------------------------- typed questions, daily-chat style


def test_typed_question_goes_to_ask_mode_but_searches_stay_searches(settings, store):
    b = Brain(settings, store, FakeAI(embed=False, chat=chat_answer))
    up(b, "IR M1 - Course Material #notes", NOTES)
    r = b.text(STUDENT, "IR ante enti")[0]
    assert isinstance(r, Text) and "Mee college files nundi" in r.text  # an answer, not the PDF
    assert isinstance(b.text(STUDENT, "ir")[0], SendDoc)  # a plain search still sends the file
    assert isinstance(b.text(STUDENT, "ir notes kavali")[0], SendDoc)
    assert isinstance(b.text(STUDENT, "what is information retrieval")[0], Text)
    off = Brain(settings, store, FakeAI(embed=False))  # no chat AI: it stays a search
    assert isinstance(off.text(STUDENT, "IR ante enti")[0], SendDoc)


def test_daily_chat_style_instruction():
    tel = ai_language("tel")
    assert "technical terms" in tel and "daily chat" in tel and "Never use Telugu script" in tel
    assert "vethiki istundi" in tel  # a real Tenglish example sentence
    assert "Never use Devanagari script" in ai_language("hil")


# ---------------------------------------------------------------- 🔁 repeated questions

PAPER_2022 = """B.E. Degree Examination Nov 2022
Time: 3 hours  Maximum marks: 100
PART A
1. Define information retrieval. (2)
2. What is an inverted index? (2)
3. Explain the Boolean retrieval model with an example. (16)
4. List the components of a search engine.
"""
PAPER_2023 = """B.E. Degree Examination May 2023
1. Define Information Retrieval (2)
2) Explain the boolean retrieval model with a suitable example. [16]
3. Differentiate data retrieval and information retrieval.
"""
PAPER_2024 = """Model exam 2024
Q1. What is an inverted index ?
Q2. Explain the Boolean retrieval model with an example (16 marks)
Q3. Write short notes on web crawlers.
"""


def test_question_extraction_and_grouping():
    qs = questions(PAPER_2022)
    assert "Define information retrieval" in qs and not any("Maximum marks" in q for q in qs)
    from campusbot.store import Doc

    now = local_today()
    import datetime as dt

    docs = [Doc(i, f"F{i}", f"U{i}", "document", "p.pdf", "", 0, f"IR previous paper {y}", "pyq", "", body, 1,
                dt.datetime.combine(now, dt.time()))
            for i, (y, body) in enumerate([(2022, PAPER_2022), (2023, PAPER_2023), (2024, PAPER_2024)], 1)]
    found, used = repeated(docs)
    assert used == 3
    top = found[0]
    assert "boolean retrieval model" in top.text.lower() and top.times == 3 and top.papers == ["2022", "2023", "2024"]
    texts = [r.text.lower() for r in found]
    assert any("define information retrieval" in x for x in texts) and any("inverted index" in x for x in texts)
    assert not any("web crawlers" in x for x in texts)  # came only once
    assert subject_of("IR previous question paper Nov 2023") == "ir"


def test_repeated_questions_from_search_and_from_a_paper(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "IR previous paper Nov 2022 #pyq", PAPER_2022)
    up(b, "IR previous paper May 2023 #pyq", PAPER_2023)
    up(b, "IR model paper 2024 #pyq", PAPER_2024)
    up(b, "CN previous paper 2023 #pyq", "1. Explain the OSI model in detail.")
    r = b.text(STUDENT, "ir repeated questions")[0]
    assert "Repeated questions: IR" in r.text and "3×" in r.text and "Nov 2022" in r.text
    opened = b.button(STUDENT, "d:1")[0]
    assert "rq:1" in datas(opened)
    again = b.button(STUDENT, "rq:1")[0]
    assert "Repeated questions" in again.text and "3×" in again.text
    few = b.text(STUDENT, "cn repeated")[0]
    assert "at least 2 previous papers" in few.text


# ---------------------------------------------------------------- personal pop-ups and asking again

SEATING = """DATE: {day} FN
LECTURE HALL 8
ROW 1   ROW 2
1 24JUCS224   2 24JUCS225
"""


def test_seating_upload_sends_each_student_their_own_seat_after_a_minute(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    b.text(STUDENT, "24JUCS224")
    day = (local_today() + timedelta(days=2)).strftime("%d.%m.%Y")
    out = up(b, "CIA 2 seating #seating", SEATING.format(day=day))
    auto = out[-1]
    assert "In about a minute" in auto.text and datas(auto) == ["a:sendnow:1", "a:hold:1"]
    assert b.due_sends() == []  # not yet
    b.pending_sends[1] = (time.monotonic() - 1, ADMIN.id, "seats")
    sent = b.due_sends()
    note = [x for x in sent if isinstance(x, PersonalNotify)][0]
    assert note.items[0][0] == STUDENT.id and "Hall 8" in note.items[0][1] and "24JUCS224" in note.items[0][1]
    assert any(isinstance(x, Notify) and x.user_ids == [ADMIN.id] for x in sent)  # the uploader hears it went out
    assert b.due_sends() == []  # only once


def test_hold_stops_it_and_nosend_skips_it(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    b.text(STUDENT, "24JUCS224")
    day = (local_today() + timedelta(days=2)).strftime("%d.%m.%Y")
    up(b, "CIA 2 seating #seating", SEATING.format(day=day))
    held = b.button(ADMIN, "a:hold:1")
    assert "Held" in held[1].text and 1 not in b.pending_sends
    now = b.button(ADMIN, "a:sendnow:1")
    assert any(isinstance(x, PersonalNotify) for x in now)
    out = up(b, "CIA 3 seating #seating #nosend", SEATING.format(day=day).replace("FN", "AN"))
    assert not any("In about a minute" in getattr(x, "text", "") for x in out)


def test_timetable_upload_sends_each_class_its_exams(settings, store):
    def chat(system, user):
        d1 = (local_today() + timedelta(days=3)).isoformat()
        d2 = (local_today() + timedelta(days=4)).isoformat()
        return {"exams": [{"date": d1, "session": "FN", "subject": "Computer Networks"},
                          {"date": d2, "session": "AN", "subject": "DBMS"}]}

    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    b.text(STUDENT, "24JUCS224")
    out = up(b, "CIA 2 exam timetable #tt", "CIA 2 exam timetable: Computer Networks, DBMS, exam dates below")
    assert "Which branch" in out[-1].text  # v4.1: the owner picks who it's for (here: the whole college)
    out = b.button(ADMIN, [bt.data for row in out[-1].buttons for bt in row if bt.data.endswith(":*:0:")][0])
    assert any("each get their own exam dates" in getattr(x, "text", "") for x in out)
    b.pending_sends[1] = (time.monotonic() - 1, ADMIN.id, "tt")
    note = [x for x in b.due_sends() if isinstance(x, PersonalNotify)][0]
    assert note.items[0][0] == STUDENT.id and "Computer Networks" in note.items[0][1] and "DBMS" in note.items[0][1]


def test_asking_again_gives_your_own_seat_and_exams_not_the_file(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    b.text(STUDENT, "24JUCS224")
    day = (local_today() + timedelta(days=2)).strftime("%d.%m.%Y")
    up(b, "CIA 2 seating #seating", SEATING.format(day=day))
    for q in ("my seat", "seat ekkada", "na seat enti", "seating"):
        r = b.text(STUDENT, q)[0]
        assert isinstance(r, Text) and "Hall 8" in r.text, q
        assert "all:0" in datas(r)  # 📄 Show the files is still there
    files = b.button(STUDENT, "all:0")[0]
    assert "file(s)" in files.text
    tt = b.text(STUDENT, "exams eppudu")[0]
    assert isinstance(tt, Text) and "all:0" in datas(tt)
    staff = b.text(ADMIN, "seating")[0]  # staff have no student ID: they get the files
    assert isinstance(staff, SendDoc)


# ---------------------------------------------------------------- ⭐ my files, 📩 requests


def test_save_files_and_my_files(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "CN qb #qb")
    up(b, "DBMS qb #qb")
    opened = b.button(STUDENT, "d:2")[0]
    assert "sv:2" in datas(opened)
    assert "Saved to My files" in b.button(STUDENT, "sv:2")[0].text
    b.button(STUDENT, "sv:1")
    mine = b.text(STUDENT, MYFILES)[0]
    assert datas(mine) == ["d:1", "d:2"]  # newest saves first
    assert "Removed" in b.button(STUDENT, "sv:1")[0].text
    assert datas(b.my_files(STUDENT)[0]) == ["d:2"]
    assert "No saved files" in b.my_files(User(42))[0].text


def test_request_a_missing_file_and_get_it_when_uploaded(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    b.text(STUDENT, "24JUCS224")
    b.command(ADMIN, "setrole", "24JUCS224 cr 3rd year CSE")  # this student is also their class rep (any staff)
    none = b.text(User(7), "compiler design lab manual")[0]
    assert "req" in datas(none)
    out = b.button(User(7), "req")
    assert "Requested" in out[1].text and isinstance(out[2], Notify)
    assert "already asked" in b.button(User(7), "req")[1].text
    assert "compiler design lab manual" in b.command(ADMIN, "requests", "")[0].text
    saved = up(b, "Compiler Design lab manual #lab")
    got = [x for x in saved if isinstance(x, PersonalNotify)][0]
    assert got.items[0][0] == 7 and got.items[0][2].id == 1 and "is here" in got.items[0][1]
    assert "1 student(s) who asked" in saved[0].text
    assert "No open file requests" in b.command(ADMIN, "requests", "")[0].text
