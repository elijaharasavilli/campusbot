"""CampusBot v3: student IDs, roles + invites, class audiences, notices, seat alerts, languages, outbox."""

import asyncio
from datetime import date

from conftest import ADMIN, STUDENT, alltext, given_id, make_file

from campusbot.core import Notify, PersonalNotify, SendDoc, Text, User
from campusbot.i18n import T, detect, t
from campusbot.ids import Klass, looks_like_id, parse_class, parse_id, year_of_batch
from campusbot.outbox import Outbox, channel_of
from campusbot.roles import Role, can_assign, can_manage, in_audience

DEAN, HOD, TEACHER, CR = User(10, "Dean"), User(11, "Hod"), User(12, "Teacher"), User(13, "Cr")
A, B, C = User(20, "Asha"), User(21, "Bala"), User(22, "Chitra")


def code_of(replies) -> str:
    txt = alltext(replies)
    return txt.split("join ")[1].split("<")[0].strip()


def datas(replies) -> list[str]:
    return [b.data for r in replies for row in getattr(r, "buttons", []) or [] for b in row if b.data]


def invite(brain, actor, args, name):
    """v4: /invite asks the person's name (and a college admin's title), then shows a confirm card."""
    out = brain.command(actor, "invite", args)
    if "<b>name</b>" in alltext(out):
        out = brain.text(actor, name)
    if "iv:t:Dean" in datas(out):
        out = brain.button(actor, "iv:t:Dean")
    if "iv:ok" in datas(out):
        out = brain.button(actor, "iv:ok")
    return out


def make_team(brain):
    """Owner invites a dean, the dean invites a CSE HOD, the HOD a 3rd year CSE-B teacher, the teacher a CR."""
    for actor, who, args in ((ADMIN, DEAN, "dean"), (DEAN, HOD, "hod CSE"), (HOD, TEACHER, "teacher 3rd year CSE-B"),
                             (TEACHER, CR, "cr 3rd year CSE-B")):
        out = invite(brain, actor, args, who.name)
        assert "Invite for" in alltext(out), alltext(out)
        joined = brain.text(who, f"join {code_of(out)}")
        assert "Welcome" in joined[0].text, joined[0].text
        assert isinstance(joined[1], Notify) and joined[1].user_ids == [actor.id]


def students(brain):
    """A: CSE 3rd year B; B: CSE 3rd year A; C: ECE 3rd year (no section)."""
    for u, sid, sec in ((A, "24JUCS101", "B"), (B, "24JUCS102", "A"), (C, "24JUEC103", "")):
        brain.store.touch_user(u.id, u.name, u.username)
        brain.store.set_profile(u.id, student_id=sid, branch="CSE" if "CS" in sid else "ECE", year=3, section=sec)


# ------------------------------------------------------------------ ids
def test_parse_student_id_and_year():
    sid = parse_id("24 jucs 224", today=date(2026, 12, 11))
    assert (sid.raw, sid.batch, sid.college, sid.dept, sid.year) == ("24JUCS224", 24, "JU", "CSE", 3)
    assert parse_id("24JUAD015", {"AD": "ADS"}, today=date(2026, 12, 11)).dept == "ADS"
    assert parse_id("24JUXYZ15").dept == "XYZ"  # unknown codes still work as the department name
    assert year_of_batch(24, date(2026, 6, 1)) == 2 and year_of_batch(24, date(2026, 7, 1)) == 3
    assert not parse_id("21A91A0507").parsed  # other formats are still saved, just not decoded


def test_looks_like_id():
    for yes in ("24JUCS224", "24 JUCS 224", "24jucs224", "21A91A0507"):
        assert looks_like_id(yes), yes
    for no in ("cn qb", "2024 cia 1 timetable", "dbms unit 3", "12345678", "hello"):
        assert not looks_like_id(no), no


def test_parse_class():
    for text in ("3rd year CSE-B", "CSE-3B", "3 CSE B", "CSE III B", "cse 3 b"):
        k = parse_class(text)
        assert k and (k.dept, k.year, k.section) == ("CSE", 3, "B"), text
    assert Klass("CSE", 3, "B").label == "3rd year CSE-B"
    assert parse_class("ADS").dept == "ADS"


# ------------------------------------------------------------------ roles
def test_role_rules():
    owner, dean, hod = Role("owner"), Role("dean"), Role("hod", "CSE")
    teacher = Role("teacher", "CSE", 3, "B")
    cse3b, ece3a = Klass("CSE", 3, "B"), Klass("ECE", 3, "A")
    assert can_assign(owner, "dean", None) and not can_assign(dean, "dean", None)
    assert can_assign(hod, "teacher", cse3b) and not can_assign(hod, "teacher", ece3a)
    assert can_assign(teacher, "cr", cse3b) and not can_assign(teacher, "cr", Klass("CSE", 3, "A"))
    assert not can_assign(Role("cr", "CSE", 3, "B"), "cr", cse3b)
    assert can_manage(hod, "class:CSE-3-B", 99, 11) and not can_manage(hod, "", 99, 11)
    assert can_manage(teacher, "class:CSE-3-B", 99, 12) and not can_manage(teacher, "dept:CSE", 99, 12)
    assert in_audience("class:CSE-3-B", "CSE", 3, "B") and not in_audience("class:CSE-3-B", "CSE", 3, "A")
    assert in_audience("class:CSE-3-B", "CSE", 3, "")  # no section yet: still gets class alerts
    assert in_audience("dept:CSE", "cse", 1, "") and not in_audience("dept:CSE", "ECE", 3, "")


def test_invites_chain_team_and_one_time_codes(brain):
    make_team(brain)
    assert brain.real_role(CR.id).title.startswith("🎓") or "CR" in brain.real_role(CR.id).title.upper()
    team = brain.command(ADMIN, "team", "")[0].text
    for name in ("Dean", "Hod", "Teacher", "Cr"):
        assert name in team
    # an HOD can't invite for another department, a CR can only make student links
    assert "can't invite" in alltext(invite(brain, HOD, "teacher 3rd year ECE-A", "Ravi"))
    assert datas(brain.command(CR, "invite", "cr 3rd year CSE-B")) == ["iv:r:student", "iv:x"]
    # codes work once
    out = invite(brain, ADMIN, "cr 2nd year ADS-A", "Xavier")
    code = code_of(out)
    assert "Welcome, <b>Xavier (ADS-A 2nd year CR)</b>" in brain.start(User(30, "X"), f"inv_{code}")[0].text
    assert "doesn't work" in brain.text(User(31, "Y"), f"join {code}")[0].text
    assert "doesn't work" in brain.text(User(31, "Y"), "join ZZZZZZZ")[0].text


def test_owner_sets_and_removes_roles_by_student_id(brain):
    students(brain)
    out = brain.command(ADMIN, "setrole", "24JUCS101 cr 3rd year CSE-B")
    assert "is now" in out[0].text and isinstance(out[1], Notify) and out[1].user_ids == [A.id]
    assert brain.real_role(A.id).name == "cr"
    assert "I don't know" in brain.command(ADMIN, "setrole", "24JUCS999 cr CSE-3B")[0].text
    assert "Removed" in brain.command(ADMIN, "removerole", "24JUCS101")[0].text
    assert brain.real_role(A.id) is None
    assert "for admins only" in brain.command(A, "setrole", "24JUCS102 dean")[0].text


# ------------------------------------------------------------------ student setup
def test_first_message_id_sets_branch_year_and_section(brain):
    out = brain.start(A)
    assert "ID number" in out[-1].text
    out = brain.text(A, "24jucs101")
    assert "24JUCS101" in out[0].text and "3rd year CSE" in out[0].text or "CSE" in out[0].text
    assert any(b.data == "sec:B" for row in out[1].buttons for b in row)
    assert "B" in str(brain.button(A, "sec:B"))
    p = brain.store.profile(A.id)
    assert (p.student_id, p.branch, p.section) == ("24JUCS101", "CSE", "B") and p.year in (2, 3, 4)
    # later, typing an ID is a seat lookup, not a new ID
    assert "24JUCS555" not in str(brain.store.profile(A.id).student_id)
    brain.text(A, "24JUCS555")
    assert brain.store.profile(A.id).student_id == "24JUCS101"
    # /myid shows it, /myid NEW changes it
    assert "24JUCS101" in alltext(brain.myid(A))
    brain.myid(A, "24JUCS777")
    assert brain.store.profile(A.id).student_id == "24JUCS777"


def test_deptcode_setting_maps_new_ids(brain):
    assert "ADS" in brain.command(ADMIN, "deptcode", "AD ADS")[0].text
    brain.text(B, "24JUAD050")
    assert brain.store.profile(B.id).branch == "ADS"
    assert "Only the owner or the dean" in (make_team(brain) or brain.command(HOD, "deptcode", "XX YY")[0].text)
    brain.command(ADMIN, "sections", "A B C D E")
    assert brain.store.get_setting("sections") == ["A", "B", "C", "D", "E"]


# ------------------------------------------------------------------ class audiences
def test_cr_upload_goes_to_their_class_only(brain):
    make_team(brain)
    students(brain)
    card = brain.upload(CR, make_file("cn.pdf"), "CN unit 2 notes #notes", "sliding window")[0]
    d = brain.store.all_docs()[0]
    assert d.audience == "class:CSE-3-B" and "3rd year CSE-B" in card.text
    sent = [x for x in brain.button(CR, f"a:send:{d.id}") if isinstance(x, PersonalNotify)][0]
    assert [i[0] for i in sent.items] == [A.id]  # not CSE-A, not ECE
    # a CR can't touch files of other classes; the HOD can manage the class file
    brain.upload(ADMIN, make_file("all.pdf"), "Holiday list #circular", "")
    other = [x for x in brain.store.all_docs() if x.audience == ""][0]
    assert "can't" in alltext(brain.command(CR, "delete", str(other.id))).lower() or \
        brain.store.get(other.id) is not None
    assert brain.store.get(other.id) is not None


def test_hod_dept_and_dean_all_tags(brain):
    make_team(brain)
    students(brain)
    brain.upload(HOD, make_file("a.pdf"), "CSE dept circular #circular", "")
    brain.upload(HOD, make_file("b.pdf"), "College fest #circular #all", "")
    auds = sorted(d.audience for d in brain.store.all_docs())
    assert auds == ["", "dept:CSE"]
    brain.upload(TEACHER, make_file("c.pdf"), "Try #all #notes", "")  # teachers can't widen to everyone
    assert "class:CSE-3-B" in [d.audience for d in brain.store.all_docs()]


def test_notice_reaches_class_in_each_language(brain):
    make_team(brain)
    students(brain)
    brain.store.set_profile(A.id, lang="ta")
    out = brain.command(TEACHER, "notice", "CIA 1 postponed to Monday")
    assert "1 student" in out[0].text
    items = out[1].items
    assert [i[0] for i in items] == [A.id] and "CIA 1 postponed" in items[0][1]
    assert T["notice"]["ta"].split("{")[0].strip()[:3] in items[0][1]
    out = brain.command(DEAN, "notice", "College closed tomorrow #all")
    assert sorted(i[0] for i in out[1].items) == sorted([A.id, B.id, C.id, CR.id, HOD.id, TEACHER.id]) or \
        {A.id, B.id, C.id} <= {i[0] for i in out[1].items}
    assert "Usage" in brain.command(DEAN, "notice", "")[0].text


def test_muted_students_get_nothing(brain):
    make_team(brain)
    students(brain)
    brain.mute(A, True)
    out = brain.command(TEACHER, "notice", "test")
    assert "No students" in out[0].text
    brain.mute(A, False)
    assert len(brain.command(TEACHER, "notice", "test")[1].items) == 1


# ------------------------------------------------------------------ seat alerts
SEATING = "ROOM 204\n24JUCS101 24JUCS102\nROOM 305\n24JUEC103"


def test_seat_alerts_tell_each_student_their_room(brain):
    students(brain)
    brain.upload(ADMIN, make_file("seat.pdf"), "CIA 1 seating #seating", SEATING)
    d = brain.store.all_docs()[0]
    assert "Tell each student their seat (3)" in str(brain._card(d, "").buttons)
    out = brain.button(ADMIN, f"a:seats:{d.id}")
    items = {i[0]: i[1] for i in [x for x in out if isinstance(x, PersonalNotify)][0].items}
    assert "204" in items[A.id] and "204" in items[B.id] and "305" in items[C.id]
    # /myseat uses the saved ID
    assert "204" in alltext(brain.myseat(A))
    assert "ID number" in alltext(brain.myseat(User(40, "New")))


# ------------------------------------------------------------------ languages
def test_detect_language():
    assert detect("வினா வங்கி") == "ta" and detect("ప్రశ్న బ్యాంక్") == "te" and detect("प्रश्न बैंक") == "hi"
    assert detect("cn qb") == "en" and detect("🔥") is None and detect("") is None


def test_every_text_has_all_four_languages():
    native, mixed = {"ta", "te", "hi"}, {"tel", "tal", "hil"}  # mixed = Tenglish/Tanglish/Hinglish in English letters
    for key, langs in T.items():
        assert "en" in langs and (set(langs) >= native or set(langs) >= mixed), key
        for lang in (x for x in langs if x != "en"):
            names = {x.split("}")[0] for x in langs["en"].split("{")[1:]}
            for n in names:
                assert "{" + n + "}" in langs[lang], (key, lang, n)
    assert t("muted", "xx") == t("muted", "en")  # unknown language falls back to English
    assert t("muted", "tel") == t("muted", "en")  # Tenglish falls back to English letters, never Telugu script


def test_replies_follow_the_language_of_each_message(brain, upload):
    given_id(brain, STUDENT)
    upload("CN question bank #qb", body="sliding window")
    out = brain.text(STUDENT, "கணினி வலையமைப்பு ஜஜஜ")  # Tamil, nothing matches
    assert brain.store.profile(STUDENT.id).lang == "ta"
    assert any("஀" <= ch <= "௿" for ch in alltext(out))
    out = brain.text(STUDENT, "வினா வங்கி")  # "question bank" in Tamil finds the file
    assert any(isinstance(x, SendDoc) for x in out) or "CN question bank" in alltext(out)
    brain.text(STUDENT, "cn qb")  # short Tanglish words keep the last language
    assert brain.store.profile(STUDENT.id).lang == "ta"
    brain.text(STUDENT, "cn question bank please")
    assert brain.store.profile(STUDENT.id).lang == "en"
    brain.text(STUDENT, "प्रश्न बैंक")
    assert brain.store.profile(STUDENT.id).lang == "hi"


# ------------------------------------------------------------------ outbox
def test_outbox_routes_and_counts(store):
    assert channel_of(5) == "tg" and channel_of(-919876543210) == "wa"
    sent, reports = [], []

    async def tg(uid, text, doc):
        if uid == 1:
            reports.append(text)
            return "ok"
        sent.append(("tg", uid))
        return {2: "ok", 3: "blocked"}.get(uid, "fail")

    async def wa(uid, text, doc):
        sent.append(("wa", uid))
        return "skip"

    store.touch_user(3, "Blocked", None)
    box = Outbox(store, pause=0)
    box.register("tg", tg)
    box.register("wa", wa)
    counts = asyncio.run(box.deliver([(2, "hi", None), (3, "hi", None), (4, "hi", None), (-91, "hi", None)],
                                     report_to=1))
    assert counts == {"ok": 1, "blocked": 1, "skip": 1, "fail": 1}
    assert ("wa", -91) in sent and "Delivered to 1" in reports[0] and "WhatsApp" in reports[0]


def test_outbox_without_sender_skips(store):
    box = Outbox(store, pause=0)
    assert asyncio.run(box.deliver([(-5, "x", None)])) == {"ok": 0, "blocked": 0, "skip": 1, "fail": 0}


def test_student_cannot_use_admin_powers(brain):
    students(brain)
    assert isinstance(brain.command(A, "notice", "hi")[0], Text)
    assert "for admins only" in brain.command(A, "notice", "hi")[0].text
    assert "Only class reps" in brain.upload(A, make_file(), "x #notes", "")[0].text


def test_cr_cannot_blast_college_files(brain):
    make_team(brain)
    students(brain)
    brain.upload(ADMIN, make_file("all.pdf"), "Fee circular #circular", "")
    d = brain.store.all_docs()[0]
    out = brain.button(CR, f"a:send:{d.id}")
    assert not any(isinstance(x, PersonalNotify) for x in out) and "only" in out[0].text
    assert any(isinstance(x, PersonalNotify) for x in brain.button(DEAN, f"a:send:{d.id}"))


def test_college_wide_tools_need_dean_or_owner(brain):
    make_team(brain)
    for name in ("broadcast", "stats", "aistatus"):
        assert "owner and the dean" in brain.command(CR, name, "hi")[0].text
        assert "owner and the dean" in brain.command(HOD, name, "hi")[0].text
    assert "HODs" in brain.command(TEACHER, "alias", "cd computer design")[0].text
    assert "now means" in brain.command(HOD, "alias", "cd computer design")[0].text
    assert "Sending to" in brain.command(DEAN, "broadcast", "hello")[0].text
    assert "/alias" not in brain.admin_help(CR)[0].text and "/alias" in brain.admin_help(HOD)[0].text


# ------------------------------------------------------------------ real-style seating tables (a real university ESE format)
LAYOUT = """                                   SAMPLE UNIVERSITY
HALL NO - LECTURE HALL 8                    DATE: 30.11.2026 FN                 TOTAL NO. OF STUDENTS - 50
                                              BOARD
S. NO    DOOR- ROW 1       S. NO        ROW 2         S. NO     MID- ROW 3       S. NO        ROW 5
   1   24JUCS187              8      25JUBCA154         15   24JUCS195             33   24JUCS222
   2   24JUCS188              9      25JUBCA155         16   24JUCS196             34   24JUCS224
                                                        22   24JUCS211             40   24JUCS233
                                   SAMPLE UNIVERSITY
HALL NO - LECTURE HALL 9                    DATE: 30.11.2026 FN                 TOTAL NO. OF STUDENTS - 36
S. NO    DOOR- ROW 1       S. NO        ROW 2         S. NO     MID- ROW 3       S. NO        ROW 5
   1   24JUCS238             10      24JUBCA130         19   24JUCS248             37   24JUTCS402
"""


def test_seating_table_gives_hall_row_and_seat():
    from campusbot.extract import label_seats
    from campusbot.finder import seat_lookup
    from campusbot.store import Doc

    body = label_seats(LAYOUT)
    d = Doc(1, "f", "u", "document", "ese.pdf", "", 1, "ESE seating", "seating", "", body, 1, None)
    expect = {"24JUCS224": "Lecture Hall 8 · Row 5 · Seat 34", "24JUCS187": "Lecture Hall 8 · Row 1 (door side) · Seat 1",
              "24JUCS211": "Lecture Hall 8 · Row 3 (mid side) · Seat 22", "25JUBCA155": "Lecture Hall 8 · Row 2 · Seat 9",
              "24JUTCS402": "Lecture Hall 9 · Row 5 · Seat 37"}
    for roll, where in expect.items():
        assert seat_lookup(roll, [d], date(2026, 11, 29))[0].where == where, roll
    assert seat_lookup("24JUCS22", [d], date(2026, 11, 29)) == []  # no partial matches inside 24JUCS224
    h = seat_lookup("24JUCS224", [d], date(2026, 11, 30))[0]
    assert h.day == date(2026, 11, 30) and h.session == "FN" and h.when == "Mon 30 Nov 2026 · FN"


def plan(doc_id, day_text, hall, title="ESE seating"):
    from campusbot.extract import label_seats
    from campusbot.store import Doc

    text = LAYOUT.replace("30.11.2026", day_text).replace("LECTURE HALL 8", hall)
    return Doc(doc_id, f"f{doc_id}", f"u{doc_id}", "document", "ese.pdf", "", 1, title, "seating", "",
               label_seats(text), 1, None)


def test_finished_exams_are_never_shown():
    from campusbot.finder import last_past_seat, seat_lookup

    nov30, dec3 = plan(1, "30.11.2026", "LECTURE HALL 8"), plan(2, "03.12.2026", "LECTURE HALL 2")
    docs = [dec3, nov30]
    # 2 Dec: 30 Nov is over -> only the 3 Dec plan
    hits = seat_lookup("24JUCS224", docs, date(2026, 12, 2))
    assert [h.room for h in hits] == ["Lecture Hall 2"] and hits[0].day == date(2026, 12, 3)
    # 30 Nov (exam day itself): both, the soonest first
    assert [h.room for h in seat_lookup("24JUCS224", docs, date(2026, 11, 30))] == ["Lecture Hall 8", "Lecture Hall 2"]
    # 4 Dec: everything is over
    assert seat_lookup("24JUCS224", docs, date(2026, 12, 4)) == []
    assert last_past_seat("24JUCS224", docs, date(2026, 12, 4)).day == date(2026, 12, 3)


def test_one_pdf_with_several_exam_days():
    from campusbot.extract import label_seats
    from campusbot.finder import seat_lookup
    from campusbot.store import Doc

    two_days = LAYOUT + "\n" + LAYOUT.replace("30.11.2026", "02.12.2026").replace("LECTURE HALL 8", "LECTURE HALL 5")
    d = Doc(1, "f", "u", "document", "ese.pdf", "", 1, "ESE seating week", "seating", "", label_seats(two_days), 1, None)
    assert [h.room for h in seat_lookup("24JUCS224", [d], date(2026, 12, 1))] == ["Lecture Hall 5"]
    assert len(seat_lookup("24JUCS224", [d], date(2026, 11, 30))) == 2


def test_undated_plans_still_work_but_dated_upcoming_wins():
    from campusbot.finder import seat_lookup

    undated = plan(1, "", "LECTURE HALL 1")
    assert seat_lookup("24JUCS224", [undated], date(2026, 12, 2))[0].room == "Lecture Hall 1"
    assert [h.room for h in seat_lookup("24JUCS224", [undated, plan(2, "03.12.2026", "LECTURE HALL 2")],
                                        date(2026, 12, 2))] == ["Lecture Hall 2"]
    assert plan(3, "", "LECTURE HALL 3", title="CIA 2 seating 5.12")  # a date in the title also counts
    assert seat_lookup("24JUCS224", [plan(3, "", "LECTURE HALL 3", title="CIA 2 seating 5.12")],
                       date(2026, 12, 2))[0].day == date(2026, 12, 5)


def test_bot_says_old_plan_is_over(brain, monkeypatch):
    import campusbot.core as core
    import campusbot.finder as finder

    monkeypatch.setattr(finder, "local_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(core, "local_today", lambda: date(2026, 12, 2))
    students(brain)
    brain.store.set_profile(A.id, student_id="24JUCS224")
    brain.upload(ADMIN, make_file("s1.pdf"), "ESE seating 30.11 #seating", plan(1, "30.11.2026", "LECTURE HALL 8").body)
    out = alltext(brain.myseat(A))
    assert "is over" in out and "30 Nov" in out and "Hall 8" not in out
    brain.upload(ADMIN, make_file("s2.pdf"), "ESE seating 03.12 #seating", plan(2, "03.12.2026", "LECTURE HALL 2").body)
    out = alltext(brain.myseat(A))
    assert "Lecture Hall 2" in out and "3 Dec" in out and "Hall 8" not in out
    d2 = [d for d in brain.store.all_docs() if "03.12" in d.title][0]
    d1 = [d for d in brain.store.all_docs() if "30.11" in d.title][0]
    assert "skipped" in alltext(brain.button(ADMIN, f"a:seats:{d1.id}"))  # finished plan: no alerts
    note = [x for x in brain.button(ADMIN, f"a:seats:{d2.id}") if isinstance(x, PersonalNotify)][0]
    assert "Lecture Hall 2" in dict((i[0], i[1]) for i in note.items)[A.id]


def test_longer_and_prefixed_department_codes():
    today = date(2026, 12, 11)
    assert parse_id("23JURAIML101", today=today).dept_code == "RAIML"
    assert parse_id("24JUTCS402", today=today).dept == "CSE"  # T + CS
    assert parse_id("24JULAIML101", {"AIML": "AML"}, today=today).dept == "AML"
    assert [parse_id(f"{b}JUCS101", today=today).year for b in (23, 24, 25, 26)] == [4, 3, 2, 1]


def test_deptcode_many_lines_at_once(brain):
    out = brain.command(ADMIN, "deptcode", "CS CSE\n/deptcode AIDS ADS\n/deptcode AIML AML\n/deptcode CYS CSE\n/deptcode EC ECE")
    assert "AIDS</b> → <b>ADS" in out[0].text
    assert brain.store.get_setting("dept_codes") == {"CS": "CSE", "AIDS": "ADS", "AIML": "AML", "CYS": "CSE", "EC": "ECE"}
    brain.command(ADMIN, "deptcode", "BT BIO, PMB PHARMA")
    assert brain.store.get_setting("dept_codes")["PMB"] == "PHARMA"
    assert "Usage" in brain.command(ADMIN, "deptcode", "CS")[0].text


# ------------------------------------------------------------------ combined classes
def test_combined_classes_reach_every_class_in_the_group(brain):
    make_team(brain)  # TEACHER + CR are 3rd year CSE-B
    students(brain)  # A: CSE-3-B, B: CSE-3-A, C: ECE-3
    out = brain.command(TEACHER, "combine", "cnlab = 3rd year CSE-B, 3rd year CSE-A")
    assert "#cnlab" in out[0].text and "2 student(s)" in out[0].text
    assert "cnlab" in brain.command(CR, "groups", "")[0].text
    # the CR of CSE-B can post to the combined class (their class is in it)
    card = brain.upload(CR, make_file("lab.pdf"), "CN lab manual #lab #cnlab", "experiments")[0]
    d = brain.store.all_docs()[0]
    assert d.audience == "classes:CSE-3-B|CSE-3-A" and "#cnlab" not in d.title and "CSE-B + 3rd year CSE-A" in card.text
    sent = [x for x in brain.button(CR, f"a:send:{d.id}") if isinstance(x, PersonalNotify)][0]
    assert sorted(i[0] for i in sent.items) == sorted([A.id, B.id])  # not ECE
    note = brain.command(TEACHER, "notice", "#cnlab Lab moved to Room 204")
    assert sorted(i[0] for i in note[1].items) == sorted([A.id, B.id]) and "#cnlab" not in note[1].items[0][1]
    # the HOD of CSE can manage it; another class's teacher can't use the group
    assert can_manage(brain.real_role(HOD.id), d.audience, CR.id, HOD.id)
    other = User(70, "Other teacher")
    brain.store.set_role(other.id, "teacher", "ECE", 3, "A", ADMIN.id)
    brain._roles_changed()
    brain.upload(other, make_file("x.pdf"), "ECE notes #notes #cnlab", "")
    assert [x.audience for x in brain.store.all_docs() if x.title == "ECE notes"] == ["class:ECE-3-A"]


def test_combine_rules(brain):
    make_team(brain)
    assert "one of these classes must be yours" in brain.command(TEACHER, "combine", "x1 = 2nd year ADS-A, 2nd year ADS-B")[0].text
    assert "category tag" in brain.command(TEACHER, "combine", "qb = 3rd year CSE-B, 3rd year CSE-A")[0].text
    assert "at least two" in brain.command(TEACHER, "combine", "solo = 3rd year CSE-B")[0].text
    assert "couldn't read" in brain.command(TEACHER, "combine", "g1 = 3rd year CSE-B, banana")[0].text
    assert "Only class teachers" in brain.command(CR, "combine", "g2 = 3rd year CSE-B, 3rd year CSE-A")[0].text
    brain.command(TEACHER, "combine", "g3 = 3rd year CSE-B, 3rd year CSE-A")
    assert "Only the person who made it" in brain.command(HOD, "uncombine", "g3")[0].text
    assert "Removed" in brain.command(DEAN, "uncombine", "g3")[0].text
    assert "No combined classes" in brain.command(DEAN, "groups", "")[0].text


def test_combined_audience_helpers():
    from campusbot.roles import atoms, audience_label, audience_tags, can_post_to, combined

    aud = combined(["CSE-3-A", "CYS-3-A", "CSE-3-A"])
    assert aud == "classes:CSE-3-A|CYS-3-A" and atoms(aud) == ["class:CSE-3-A", "class:CYS-3-A"]
    assert audience_label(aud) == "3rd year CSE-A + 3rd year CYS-A" and audience_tags(aud) == ["seca", "year3"]
    assert in_audience(aud, "CYS", 3, "A") and not in_audience(aud, "CYS", 3, "B")
    assert can_post_to(Role("cr", "CYS", 3, "A"), aud) and not can_post_to(Role("cr", "CYS", 3, "B"), aud)
    assert combined(["CSE-3-A"]) == "class:CSE-3-A"


# ------------------------------------------------------------------ class stats + department refresh
def test_class_stats_for_each_role(brain):
    make_team(brain)
    students(brain)
    brain.store.set_profile(A.id, lang="ta")
    t_out = brain.command(TEACHER, "classstats", "")[0].text
    assert "3rd year CSE-B" in t_out and "<b>1</b>" in t_out and "ta 1" in t_out
    h_out = brain.command(HOD, "classstats", "")[0].text
    assert "CSE department" in h_out and "<b>2</b>" in h_out
    assert "<b>3</b>" in brain.command(DEAN, "classstats", "")[0].text
    assert "for admins only" in brain.command(A, "classstats", "")[0].text


def test_deptcode_moves_students_who_joined_earlier(brain):
    brain.text(A, "24JUAIDS050")
    assert brain.store.profile(A.id).branch == "AIDS"
    out = brain.command(ADMIN, "deptcode", "AIDS ADS")[0].text
    assert "Updated the department of 1 student" in out and brain.store.profile(A.id).branch == "ADS"


# ------------------------------------------------------------------ AI features (with a fake model)
def test_notice_is_translated_for_each_language(brain, monkeypatch):
    make_team(brain)
    students(brain)
    brain.store.set_profile(A.id, lang="ta")
    asked = []

    def fake_chat(system, user):
        asked.append((system, user))
        return {"ta": "CIA 1 திங்கள்கிழமைக்கு மாற்றப்பட்டது", "xx": "ignored"}

    monkeypatch.setattr(brain.ai, "chat_json", fake_chat)
    out = brain.command(TEACHER, "notice", "CIA 1 postponed to Monday")
    msg = dict((i[0], i[1]) for i in out[1].items)[A.id]
    assert "திங்கள்கிழமைக்கு" in msg and "CIA 1 postponed to Monday" in msg  # translation + the original
    assert len(asked) == 1 and '"ta" (Tamil)' in asked[0][0]


def test_notice_without_ai_sends_the_original(brain):
    make_team(brain)
    students(brain)
    brain.store.set_profile(A.id, lang="te")
    out = brain.command(TEACHER, "notice", "Lab at 2 PM")
    assert "Lab at 2 PM" in out[1].items[0][1]


def test_ai_files_uploads_without_caption(brain, monkeypatch):
    monkeypatch.setattr(brain.ai, "chat_json", lambda s, u: {"title": "CIA 1 Timetable 3rd year", "category": "tt"})
    out = brain.upload(ADMIN, make_file("scan001.pdf"), "", "CIA 1 time table Monday DBMS Tuesday CN")
    d = brain.store.all_docs()[0]
    assert d.title == "CIA 1 Timetable 3rd year" and d.category == "tt" and "AI read the file" in out[0].text
    # a caption title always wins; a made-up category is ignored
    monkeypatch.setattr(brain.ai, "chat_json", lambda s, u: {"title": "Something else", "category": "banana"})
    brain.upload(ADMIN, make_file("b.pdf"), "DBMS unit 3", "normalization")
    d = [x for x in brain.store.all_docs() if x.file_name == "b.pdf"][0]
    assert d.title == "DBMS unit 3" and d.category in ("other", "notes")


def test_every_command_in_the_help_texts_is_wired_up(brain):
    """A command the help mentions but the Telegram app doesn't route is a silent dead end for staff."""
    import re as _re

    from telegram.ext import CommandHandler

    from campusbot.i18n import T
    from campusbot.telegram_app import TelegramBot

    make_team(brain)
    app = TelegramBot(brain).build()
    wired = {c for group in app.handlers.values() for h in group if isinstance(h, CommandHandler) for c in h.commands}
    texts = [alltext(brain.admin_help(u)) for u in (ADMIN, DEAN, HOD, TEACHER, CR)]
    texts += [v for lang in T.values() for v in lang.values()]
    mentioned = {m for txt in texts for m in _re.findall(r"(?<![\w<])/([a-z]{3,})\b", txt)}
    assert mentioned and mentioned <= wired, sorted(mentioned - wired)


def test_several_commands_in_one_message():
    from campusbot.core import split_commands

    assert split_commands("/deptcode CS CSE, AIDS ADS, AIML AML, CYS CSE, EC ECE\n/sections A B C D") == [
        ("deptcode", "CS CSE, AIDS ADS, AIML AML, CYS CSE, EC ECE"), ("sections", "A B C D")]
    assert split_commands("/notice Lab moved\nto Room 204\nat 2 PM") == [("notice", "Lab moved\nto Room 204\nat 2 PM")]
    assert split_commands("/stats@test_campus_bot") == [("stats", "")]
