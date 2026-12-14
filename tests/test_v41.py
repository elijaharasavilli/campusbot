"""CampusBot v4.1: class lists (roster), the academic schedule, class/exam timetables with a class picker, fee
reminders, and the morning brief."""

import json
from datetime import date
from pathlib import Path

from conftest import ADMIN, alltext, make_file
from test_v3 import CR, HOD, TEACHER, datas, make_team

from campusbot.core import User
from campusbot.roster import parse_roster

R1, R2, R3, OUT = User(31, "Ravi"), User(32, "Sita"), User(33, "Kiran"), User(34, "Outsider")
CLASS_LIST = "S.No Register No Name\n1 24JUCS201 Ravi Kumar\n2 24JUCS202 Sita Devi\n3 24JUCS203 Kiran Raj\n"


def notified(replies, uid) -> list[tuple[str, list[str]]]:
    """(text, button data) of every personal message sent to uid."""
    out = []
    for r in replies:
        for item in getattr(r, "items", []) or []:
            if item[0] == uid:
                btns = [b.data for row in getattr(item[2], "buttons", []) or [] for b in row]
                out.append((item[1], btns))
        if uid in (getattr(r, "user_ids", None) or []):
            out.append((r.text, []))
    return out


def class_link(brain, actor=TEACHER) -> str:
    out = brain.command(actor, "invite", "student")
    if "iv:ok" in datas(out):
        out = brain.button(actor, "iv:ok")
    import re

    return re.search(r"<code>join (\w+)</code>", alltext(out)).group(1)


# ------------------------------------------------------------------ roster parsing
def test_parse_roster_from_lines_excel_cells_and_headers():
    assert parse_roster(CLASS_LIST) == [("24JUCS201", "Ravi Kumar"), ("24JUCS202", "Sita Devi"),
                                        ("24JUCS203", "Kiran Raj")]
    cells = "Register No\nName\n24JUCS201\nRavi Kumar\n24JUCS202\nSita Devi"  # Excel: one cell per line
    assert parse_roster(cells) == [("24JUCS201", "Ravi Kumar"), ("24JUCS202", "Sita Devi")]
    assert parse_roster("24jucs201, ravi kumar\n24JUCS201 Ravi again") == [("24JUCS201", "Ravi Kumar")]
    assert parse_roster("CIA 1 timetable\nDBMS 12.01.2027") == []


def test_teacher_joins_then_gives_strength_and_list(brain):
    make_team(brain)
    out = brain.roster_start(TEACHER, brain.role(TEACHER.id).klass)
    assert "How many students" in alltext(out)
    assert "✅ 3 students" in alltext(brain.text(TEACHER, "3"))
    out = brain.upload(TEACHER, make_file("list.xlsx"), "", CLASS_LIST)
    assert "found <b>3</b> students (you said 3) ✅" in alltext(out)
    out = brain.button(TEACHER, "ro:ok")
    assert "Saved: <b>3</b> students" in alltext(out)
    assert brain._locked("CSE", 3, "B") and not brain._locked("CSE", 3, "A")
    assert "3 on the list" in alltext(brain.command(TEACHER, "roster", "")) and \
        "haven't joined" in alltext(brain.command(TEACHER, "notjoined", ""))


def _locked_class(brain):
    make_team(brain)
    brain.store.roster_add(parse_roster(CLASS_LIST), "CSE", 3, "B", TEACHER.id, replace=True)


def test_listed_student_is_placed_in_their_class_by_id(brain):
    _locked_class(brain)
    code = class_link(brain)
    out = brain.text(R1, f"join {code}")
    assert "ID" in alltext(out) and brain.store.profile(R1.id).section == ""  # not in the class until the ID matches
    out = brain.text(R1, "24JUCS201")
    assert "You're in <b>3rd year CSE-B</b> as <b>Ravi Kumar</b>" in alltext(out)
    p = brain.store.profile(R1.id)
    assert (p.branch, p.year, p.section, p.student_id) == ("CSE", 3, "B", "24JUCS201")
    assert brain.store.roster_entry("24JUCS201")["user_id"] == R1.id


def test_listed_student_without_a_link_is_placed_straight_away(brain):
    _locked_class(brain)
    out = brain.text(R2, "24JUCS202")
    assert "3rd year CSE-B" in alltext(out) and brain.store.profile(R2.id).section == "B"


def test_outsider_waits_for_the_class_teacher(brain):
    _locked_class(brain)
    code = class_link(brain)
    brain.text(OUT, f"join {code}")
    out = brain.text(OUT, "24JUCS299")
    assert "isn't on the <b>3rd year CSE-B</b> class list" in alltext(out)
    asks = notified(out, TEACHER.id)
    assert asks and f"ro:ap:{OUT.id}" in asks[0][1]
    assert brain.store.profile(OUT.id).section == ""
    assert notified(brain.button(CR, f"ro:ap:{OUT.id}"), OUT.id) == []  # a CR can't approve when there's a teacher?
    out = brain.button(TEACHER, f"ro:ap:{OUT.id}")
    assert "now in 3rd year CSE-B" in alltext(out) and "approved" in notified(out, OUT.id)[0][0]
    p = brain.store.profile(OUT.id)
    assert (p.section, p.student_id) == ("B", "24JUCS299") and brain.store.roster_entry("24JUCS299")


def test_outsider_refused_and_section_button_is_checked(brain):
    _locked_class(brain)
    brain.store.touch_user(OUT.id, OUT.name, "")
    brain.text(OUT, "24JUCS288")  # parses to CSE 3rd year, then asks the section
    out = brain.button(OUT, "sec:B")
    assert "isn't on the <b>3rd year CSE-B</b> class list" in alltext(out)
    assert brain.store.profile(OUT.id).section == ""
    out = brain.button(TEACHER, f"ro:no:{OUT.id}")
    assert "not in <b>3rd year CSE-B</b>" in notified(out, OUT.id)[0][0]
    assert "Already handled" in alltext(brain.button(TEACHER, f"ro:no:{OUT.id}"))
    assert brain.button(OUT, "sec:A")[0].text == "✓"  # section A has no list: open as before


def test_an_id_already_used_by_another_account(brain):
    _locked_class(brain)
    brain.text(R1, "24JUCS201")
    new_phone = User(41, "Ravi new phone")
    out = brain.text(new_phone, "24JUCS201")
    assert "already used by another Telegram account" in alltext(out)
    assert brain.store.profile(new_phone.id).section == ""
    out = brain.button(TEACHER, f"ro:ap:{new_phone.id}")
    assert brain.store.roster_entry("24JUCS201")["user_id"] == new_phone.id
    assert brain.store.profile(new_phone.id).section == "B" and brain.store.profile(R1.id).student_id == ""


def test_roster_add_remove_and_only_teachers_change_it(brain):
    _locked_class(brain)
    assert "Added 1" in alltext(brain.command(TEACHER, "roster", "add 24JUCS204 Meena"))
    assert "Removed 24JUCS204" in alltext(brain.command(TEACHER, "roster", "remove 24JUCS204"))
    assert "Only the class teacher" in alltext(brain.command(CR, "roster", "add 24JUCS205 X"))
    assert "Which class?" in alltext(brain.command(HOD, "roster", ""))
    assert "3 on the list" in alltext(brain.command(HOD, "roster", "3rd year CSE-B"))
    assert "Ravi Kumar" in alltext(brain.command(ADMIN, "notjoined", "3rd year CSE-B"))


# ------------------------------------------------------------------ academic schedule
SCHED = json.loads((Path(__file__).parent / "data" / "schedule_sample.json").read_text(encoding="utf-8"))


def _students(brain):
    """A: CSE 3rd year B (+ ID), B: CSE 3rd year A, C: ECE 3rd year; F: CSE 1st year B."""
    from test_v3 import A, B, C, students

    students(brain)
    F = User(25, "Fathima")
    brain.store.touch_user(F.id, F.name, "")
    brain.store.set_profile(F.id, student_id="26JUCS301", branch="CSE", year=1, section="B")
    return A, B, C, F


def _on(monkeypatch, day):
    import campusbot.core as core
    import campusbot.fees as fees
    import campusbot.finder as finder

    for mod in (core, finder):
        monkeypatch.setattr(mod, "local_today", lambda: day)
    monkeypatch.setattr(fees, "_today", lambda: day)


def test_schedule_answers_by_year_group(brain, monkeypatch):
    from campusbot import schedule

    schedule.save(brain.store, SCHED)
    A, _B, _C, F = _students(brain)
    _on(monkeypatch, date(2026, 12, 18))
    assert "holiday</b>: Christmas holidays" in alltext(brain.text(A, "is tomorrow holiday"))
    assert "College again on <b>Wed 6 Jan</b>" in alltext(brain.text(A, "repu selavu aa"))
    senior = alltext(brain.text(A, "cia eppudu"))
    first = alltext(brain.text(F, "cia eppudu"))
    assert "CIA I</b>: Mon 18 Jan" in senior and "CIA I</b>: Mon 22 Feb" in first
    assert "Pongal holidays" in alltext(brain.text(A, "holidays"))
    assert "Academic schedule" in alltext(brain.student_command(A, "schedule"))
    _on(monkeypatch, date(2027, 1, 29))
    assert "college day" in alltext(brain.text(A, "is tomorrow holiday"))  # a working Saturday


def test_schedule_drives_bus_days_and_evening_news(brain):
    from campusbot import bus, schedule

    assert bus.is_college_day(brain.store, date(2027, 1, 30)) is False  # no calendar: Saturdays are off
    schedule.save(brain.store, SCHED)
    assert bus.is_college_day(brain.store, date(2027, 1, 30)) is True  # the calendar says it's a working Saturday
    assert bus.is_college_day(brain.store, date(2026, 12, 21)) is False  # Christmas holidays
    A, B, C, F = _students(brain)
    news = {uid: txt for uid, txt, _ in schedule.reminder_items(brain, date(2027, 1, 15))}
    assert "CIA I</b> starts in 3 days" in news[A.id] and F.id not in news  # only II-IV years have CIA I then
    news = {uid: txt for uid, txt, _ in schedule.reminder_items(brain, date(2026, 12, 18))}
    assert "Christmas holidays" in news[A.id] and F.id not in news  # I years haven't started yet
    assert TEACHER.id not in news


def test_schedule_upload_with_check_before_saving(brain):
    from campusbot import schedule

    make_team(brain)
    out = brain.upload(HOD, make_file("cal.json"), "#schedule", json.dumps(SCHED))
    assert "Only the dean or the owner" in alltext(out)
    out = brain.upload(ADMIN, make_file("cal.json"), "#schedule", json.dumps(SCHED))
    assert "Working days: Nov 4, Dec 16, Jan 15" in alltext(out) and "sch:ok" in datas(out)
    assert schedule.get(brain.store) is None
    brain.button(ADMIN, "sch:ok")
    assert schedule.get(brain.store)["name"] == SCHED["name"]
    bad = dict(SCHED, holidays=[{"from": "2027-01-05", "to": "2027-01-01", "name": "x"}])
    assert "problems" in alltext(brain.upload(ADMIN, make_file("bad.json"), "#schedule", json.dumps(bad)))


# ------------------------------------------------------------------ timetables + the class picker
PERIODS = {"periods": [{"day": "Mon", "start": "09:00", "end": "09:50", "subject": "DBMS", "room": "LH 8"},
                       {"day": "Mon", "start": "09:50", "end": "10:40", "subject": "Computer Networks", "room": ""},
                       {"day": "Tue", "start": "09:00", "end": "11:30", "subject": "CN Lab", "room": "Lab 2"},
                       {"day": "Lunch", "start": "12:00", "end": "13:00", "subject": "Break"}]}


def _ai_brain(settings, store):
    from fakes import FakeAI

    from campusbot.core import Brain
    from campusbot.timetable import PERIODS_PROMPT

    def chat(system, user):
        return PERIODS if system == PERIODS_PROMPT else None
    return Brain(settings, store, FakeAI(embed=False, chat=chat))


def test_class_timetable_by_the_class_teacher(settings, store, monkeypatch):
    b = _ai_brain(settings, store)
    make_team(b)
    A, B, _C, _F = _students(b)
    out = b.upload(TEACHER, make_file("tt.pdf"), "Class timetable #tt", "Mon 9.00 DBMS 9.50 CN ...")
    text = alltext(out)
    assert "Class timetable of <b>3rd year CSE-B</b>" in text and "<b>Mon</b>: 09:00 DBMS · 09:50 Computer" in text
    assert "Lunch" not in text and "tc:" in " ".join(datas(out))
    doc_id = int([d for d in datas(out) if d.startswith("tc:")][0].split(":")[1])
    assert "now get their periods" in alltext(b.button(TEACHER, f"tc:{doc_id}:ok"))
    _on(monkeypatch, date(2026, 12, 14))  # a Monday
    today = alltext(b.text(A, "today"))
    assert "09:00-09:50 <b>DBMS</b> (LH 8)" in today and "Computer Networks" in today
    assert "CN Lab" in alltext(b.text(A, "tomorrow classes"))
    assert "isn't uploaded yet" in alltext(b.text(B, "today"))  # CSE-A has no timetable
    tt = b.text(A, "timetable")
    assert tt and tt[0].__class__.__name__ == "SendDoc"


def test_exam_or_class_question_and_hod_picker_stays_in_the_department(settings, store):
    b = _ai_brain(settings, store)
    make_team(b)
    A, B, C, F = _students(b)
    out = b.upload(HOD, make_file("x.pdf"), "Timetable #tt", "")
    assert "exam timetable or a class timetable" in alltext(out)
    doc = int([d for d in datas(out) if d.startswith("tk:")][0].split(":")[1])
    out = b.button(HOD, f"tk:{doc}:exam")
    assert "Which year of CSE?" in alltext(out) and "ECE" not in alltext(out)
    out = b.button(HOD, f"cp:{doc}:exam:CSE:3:")
    assert "Which section of CSE 3rd year?" in alltext(out) and f"cp:{doc}:exam:CSE:3:*" in datas(out)
    out = b.button(HOD, f"cp:{doc}:exam:CSE:3:*")
    assert "for <b>3rd year CSE</b>" in alltext(out)
    assert b.store.get(doc).audience == "class:CSE-3-"
    assert "Not your department" in alltext(b.button(HOD, f"cp:{doc}:exam:ECE:3:*"))


def test_caption_names_the_class_and_owner_picks_for_other_files(settings, store):
    b = _ai_brain(settings, store)
    make_team(b)
    out = b.upload(ADMIN, make_file("e.pdf"), "CIA 2 exam timetable CSE-B 1st year #tt", "")
    assert "Exam timetable for <b>1st year CSE-B</b>" in alltext(out)
    out = b.upload(HOD, make_file("n.pdf"), "DBMS notes #notes", "")
    assert "Which year of CSE?" in alltext(out)  # an HOD picks the year with one tap (optional)
    card = alltext(b.upload(ADMIN, make_file("q.pdf"), "CN question bank #qb", ""))
    assert "for everyone" in card
    doc = [d for d in b.store.all_docs() if d.title.startswith("CN question bank")][0]
    assert "Which branch" in alltext(b.button(ADMIN, f"cp:{doc.id}:-::0:"))
    b.button(ADMIN, f"cp:{doc.id}:-:CSE:2:*")
    assert b.store.get(doc.id).audience == "class:CSE-2-"


def test_morning_brief_on_college_days_only(settings, store):
    from campusbot import schedule
    from campusbot.timetable import brief_items

    b = _ai_brain(settings, store)
    make_team(b)
    schedule.save(b.store, SCHED)
    A, *_ = _students(b)
    out = b.upload(TEACHER, make_file("tt.pdf"), "Class timetable #tt", "...")
    doc_id = int([d for d in datas(out) if d.startswith("tc:")][0].split(":")[1])
    b.button(TEACHER, f"tc:{doc_id}:ok")
    assert brief_items(b, date(2027, 1, 18)) == []  # nobody turned it on
    assert "on" in alltext(b.student_command(A, "brief", "on"))
    msg = dict((u, t) for u, t, _ in brief_items(b, date(2027, 1, 18)))[A.id]  # a Monday, CIA I starts
    assert "DBMS" in msg and "CIA I is on" in msg
    assert brief_items(b, date(2027, 1, 14)) == []  # Pongal holidays
    b.student_command(A, "brief", "off")
    assert brief_items(b, date(2027, 1, 18)) == []


# ------------------------------------------------------------------ fees
def _fee_world(brain):
    from datetime import timedelta

    from campusbot import fees, schedule

    today = fees._today()
    due = today + timedelta(days=10)
    schedule.save(brain.store, {"name": "Test calendar", "working_days": {}, "holidays": [],
                                "events": [{"kind": "fee", "name": "Exam fee", "all": [due.isoformat()]}]})
    make_team(brain)
    return (*_students(brain), today, due, fees.open_fees(brain, today)[0])


def _btns(items, uid):
    return [b.data for u, _t, extra in items if u == uid for row in getattr(extra, "buttons", []) for b in row]


def _texts(items, uid):
    return "\n".join(t for u, t, _ in items if u == uid)


def test_fee_ask_pending_claim_and_the_teachers_check(brain):
    from datetime import timedelta

    from campusbot import fees

    A, B, C, F, today, due, fee = _fee_world(brain)
    asked = fees.ask_items(brain, today)
    assert {u for u, *_ in asked} == {A.id, B.id, C.id, F.id}  # students only, never staff
    assert f"fe:paid:{fee.h}" in _btns(asked, A.id) and f"fe:pend:{fee.h}" in _btns(asked, A.id)
    assert fees.ask_items(brain, today) == []  # asked once
    brain.button(A, f"fe:pend:{fee.h}")
    assert "is pending" in _texts(fees.remind_items(brain, today), A.id)
    assert "last day" in _texts(fees.remind_items(brain, due), A.id)
    out = brain.button(A, f"fe:paid:{fee.h}")
    assert "No more reminders" in alltext(out)
    assert A.id not in {u for u, *_ in fees.remind_items(brain, today)}  # waiting for the teacher: no reminders
    assert "Got it" in alltext(brain.text(A, "UTR 412345678901"))
    assert brain.store.fee_get(fee.key, A.id)["proof"] == "UTR 412345678901"
    check = fees.check_items(brain, today)
    assert "Said they paid (1)" in _texts(check, TEACHER.id) and f"fe:ok:{fee.h}:{A.id}" in _btns(check, TEACHER.id)
    assert "txn UTR 412345678901" in _texts(check, TEACHER.id)
    assert A.id not in {u for u, *_ in check} and B.id not in {u for u, *_ in check}  # students never see it
    out = brain.button(TEACHER, f"fe:no:{fee.h}:{A.id}")
    assert any("couldn't find your" in t for t in notified(out, A.id)[0][:1])
    assert A.id not in {u for u, *_ in fees.remind_items(brain, today)}  # reminders start the next day
    assert A.id in {u for u, *_ in fees.remind_items(brain, today + timedelta(days=1))}
    out = brain.button(TEACHER, f"fe:ok:{fee.h}:{A.id}")
    assert "confirmed" in notified(out, A.id)[0][0]
    assert A.id not in {u for u, *_ in fees.remind_items(brain, today + timedelta(days=1))}
    assert "already confirmed" in alltext(brain.button(A, f"fe:paid:{fee.h}"))
    assert "Not your class" in alltext(brain.button(TEACHER, f"fe:ok:{fee.h}:{C.id}"))  # ECE isn't theirs
    assert "paid (confirmed)" in alltext(brain.student_command(A, "fee"))


def test_receipt_photo_reaches_the_class_teacher(brain):
    from campusbot import fees
    from campusbot.core import Notify

    A, B, C, F, today, due, fee = _fee_world(brain)
    fees.ask_items(brain, today)
    brain.button(A, f"fe:paid:{fee.h}")
    assert "Got it" in alltext(brain.upload(A, make_file("r.jpg", kind="photo"), "", ""))
    assert f"fe:rc:{fee.h}:{A.id}" in _btns(fees.check_items(brain, today), TEACHER.id)
    shown = [r for r in brain.button(TEACHER, f"fe:rc:{fee.h}:{A.id}") if isinstance(r, Notify)]
    assert shown and shown[0].doc.receipt_file_id.startswith("FILE")


def test_office_list_marks_unpaid_even_after_i_paid(brain):
    from campusbot import fees

    A, B, C, F, today, due, fee = _fee_world(brain)
    fees.ask_items(brain, today)
    brain.button(A, f"fe:paid:{fee.h}")
    out = brain.upload(TEACHER, make_file("office.pdf"), "#fees", "Unpaid list\n24JUCS101 Asha\n24JUEC103 Chitra")
    assert "found <b>2</b> student IDs" in alltext(out)
    out = brain.button(TEACHER, f"fl:unpaid:{fee.h}")
    text = alltext(out)
    assert "1 student(s) marked as not paid" in text and "1 aren't in your class" in text
    assert brain.store.fee_get(fee.key, A.id)["status"] == "pending"
    assert any("couldn't find" in t for t, _ in notified(out, A.id))
    rest = [d for d in datas(out) if d.startswith("fl:rest:")]
    assert rest and "Marked 0 other" in alltext(brain.button(TEACHER, rest[0]))


def test_after_the_deadline_the_teacher_decides_who_keeps_getting_reminders(brain):
    from datetime import timedelta

    from campusbot import fees

    A, B, C, F, today, due, fee = _fee_world(brain)
    fees.ask_items(brain, today)
    assert fees.after_items(brain, due) == []  # not yet
    after = fees.after_items(brain, due + timedelta(days=1))
    assert "has passed" in _texts(after, TEACHER.id) and f"fe:rm:{fee.h}:CSE-3-B" in _btns(after, TEACHER.id)
    assert fees.after_items(brain, due + timedelta(days=2)) == []  # once per fee
    assert {u for u, *_ in fees.remind_items(brain, due + timedelta(days=2))} == set()  # nobody until the teacher says
    assert "every day at 6 PM" in alltext(brain.button(TEACHER, f"fe:rm:{fee.h}:CSE-3-B"))
    later = fees.remind_items(brain, due + timedelta(days=3))
    assert {u for u, *_ in later} == {A.id} and "deadline was" in _texts(later, A.id)  # only that class
    brain.button(TEACHER, f"fe:ok:{fee.h}:{A.id}")
    assert fees.remind_items(brain, due + timedelta(days=4)) == []


def test_saturday_report_dean_sees_all_hod_sees_own_department(brain):
    from test_v3 import DEAN

    from campusbot import fees

    A, B, C, F, today, due, fee = _fee_world(brain)
    fees.ask_items(brain, today)
    brain.button(A, f"fe:paid:{fee.h}")
    rep = fees.report_items(brain, today)
    hod, dean = _texts(rep, HOD.id), _texts(rep, DEAN.id)
    assert "3rd year CSE-B: 0 paid, 1 to check" in hod and "ECE" not in hod
    assert "<b>ECE</b>" in dean and "<b>CSE</b>" in dean


def test_unchecked_claims_for_two_check_days_tell_the_hod(brain):
    from datetime import timedelta

    from campusbot import fees

    A, B, C, F, today, due, fee = _fee_world(brain)
    fees.ask_items(brain, today)
    brain.button(A, f"fe:paid:{fee.h}")
    first = fees.check_items(brain, today + timedelta(days=3))
    assert "still unchecked" not in _texts(first, HOD.id)
    second = fees.check_items(brain, today + timedelta(days=7))
    assert "still unchecked after 2 check days" in _texts(second, HOD.id)


def test_telegram_sends_buttons_and_receipts_to_one_person(brain):
    import asyncio

    from campusbot.core import Button, WithButtons
    from campusbot.replies import ReceiptPhoto
    from campusbot.telegram_app import TelegramBot

    sent = []

    class Bot:
        async def send_message(self, uid, text, **kw):
            sent.append(("text", uid, text, kw.get("reply_markup")))

        async def send_photo(self, uid, photo, caption="", **kw):
            sent.append(("photo", uid, photo, caption))

    send = TelegramBot(brain).sender(Bot())
    assert asyncio.run(send(5, "Approve?", WithButtons([[Button("✅ Paid", "fe:ok:abc:5")]]))) == "ok"
    assert asyncio.run(send(6, "Receipt", ReceiptPhoto("PHOTO1"))) == "ok"
    kind, uid, text, markup = sent[0]
    assert (kind, uid) == ("text", 5) and markup.inline_keyboard[0][0].callback_data == "fe:ok:abc:5"
    assert sent[1][:3] == ("photo", 6, "PHOTO1")
