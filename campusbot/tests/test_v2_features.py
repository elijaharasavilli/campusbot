import sqlite3
from datetime import UTC

import pytest
from conftest import ADMIN, STUDENT, alltext, given_id, make_file
from fakes import FakeAI

from campusbot.core import Brain, PersonalNotify, SendDoc, User
from campusbot.finder import find_roll, seat_lookup
from campusbot.search import doc_audience
from campusbot.store import Store


def up(b, caption, body="", kind="document", name="f.pdf", uid=None):
    return b.upload(ADMIN, make_file(name, kind, uid), caption, body)


@pytest.fixture
def b(settings, store):
    return Brain(settings, store, FakeAI(embed=False))


# ---------------------------------------------------------------- seating lookup


SEATING = """MID-2 EXAMINATIONS SEATING PLAN
BLOCK A
ROOM NO: 204
21A91A0501 21A91A0502 21A91A0503
21A91A0504 21A91A0505
ROOM NO: 205
21A91A0506 21A91A0507
"""


def test_find_roll():
    assert find_roll("21A91A0501") == "21A91A0501"
    assert find_roll("my seat 21a91a05c3 pls") == "21A91A05C3"
    for not_roll in ("2024", "sem5", "9876543210", "cse2024", "dbms unit 3", "22-23"):
        assert find_roll(not_roll) is None, not_roll


def test_seat_from_room_heading(b):
    up(b, "Mid-2 seating plan #seating", SEATING)
    given_id(b, STUDENT)
    r = b.text(STUDENT, "21A91A0507")[0]
    assert "Room 205" in r.text and "21A91A0507" in r.text and r.buttons[0][0].data == "d:1"
    assert "Room 204" in b.text(STUDENT, "21a91a0502")[0].text


def test_seat_from_table_row_and_ranges():
    from datetime import datetime

    from campusbot.store import Doc

    def doc(i, body):
        return Doc(i, "f", "u", "document", "", "", 0, "plan", "seating", "", body, 1, datetime.now(UTC))

    table = "S.No | Roll No | Room | Seat\n1 | 21A91A0507 | Room 105 | Seat 12"
    h = seat_lookup("21A91A0507", [doc(1, table)])[0]
    assert h.room == "Room 105" and h.seat == "12"
    ranges = "21A91A0501 - 21A91A0560 : Hall B2\n21A91A0561 to 0599 Room 301\n21A91A05A0 - 21A91A05B5 Lab 3"
    assert seat_lookup("21A91A0530", [doc(2, ranges)])[0].room == "Hall B2"
    assert seat_lookup("21A91A0577", [doc(2, ranges)])[0].room == "Room 301"
    assert seat_lookup("21A91A05A9", [doc(2, ranges)])[0].room == "Lab 3"  # JNTU letters after 99
    assert seat_lookup("21A91A0600", [doc(2, ranges)]) == []
    assert seat_lookup("22A91A0530", [doc(2, ranges)]) == []  # other batch


def test_seat_not_found_and_roll_with_words(b):
    up(b, "Mid-2 seating plan #seating", SEATING)
    given_id(b, STUDENT)
    r = b.text(STUDENT, "21A91A0999")[0]
    assert "couldn't find" in r.text
    up(b, "21A91A0999 project report #other")
    out = b.text(STUDENT, "21A91A0999 project report")
    assert isinstance(out[0], SendDoc)  # roll + words: normal search


def test_photo_seating_plan_read_by_ai_is_searchable(b):
    up(b, "Mid-2 seating block C #seating", SEATING, kind="photo", name="")
    d = b.store.get(1)
    assert d.body  # in the real bot the adapter fills this via AI OCR
    assert "Room 204" in alltext(b.text(STUDENT, "21A91A0503"))  # first message: saved as their ID + seat shown


# ---------------------------------------------------------------- profile


def test_profile_flow_and_ranking(b):
    out = b.start(User(50))
    assert "ID number" in out[-1].text  # new students are asked for their ID
    assert "Tap your branch" in b.button(User(50), "pf:start")[0].text
    assert "Which year" in b.button(User(50), "pf:b:CSE")[0].text
    assert "Which section" in b.button(User(50), "pf:y:3")[0].text
    saved = b.button(User(50), "pf:s:A")
    assert "CSE · Year 3 · Sec A" in saved[1].text
    assert b.store.profile(50).branch == "CSE"
    assert b.button(User(50), "pf:b:XYZ")[0].text == "That button is out of date."
    up(b, "OS notes #notes #ece")
    up(b, "OS notes unit 1 #notes #cse #sem5")
    r = b.text(User(50), "os notes")[0]
    assert [int(x.data[2:]) for row in r.buttons for x in row if x.data.startswith("r:")][0] == 2


def test_doc_audience_parsing():
    from datetime import datetime

    from campusbot.store import Doc
    d = Doc(1, "f", "u", "document", "", "", 0, "t", "qb", "cse sem5 seca", "", 1, datetime.now(UTC))
    assert doc_audience(d, {"cse", "ece"}) == ({"cse"}, {3}, {"a"})


def test_alerts_respect_profile(b):
    for uid, branch in ((60, "CSE"), (61, "ECE"), (62, "")):
        b.start(User(uid))
        if branch:
            b.store.set_profile(uid, branch=branch, year=3)
        b.button(User(uid), "sub:qb")
    up(b, "CN question bank #qb #cse")
    note = [x for x in b.button(ADMIN, "a:send:1") if isinstance(x, PersonalNotify)][0]
    assert sorted(i[0] for i in note.items) == [60, 62]  # ECE student skipped; no-profile student gets everything


# ---------------------------------------------------------------- new versions


def test_new_version_replaces_old(b):
    up(b, "Mid-2 timetable #tt", "old dates")
    card = up(b, "Mid-2 Timetable #tt", "new dates")[0]
    assert "Replaces #1" in card.text
    assert b.store.get(1) is None and b.store.get(1, include_deleted=True).replaced_by == 2
    old_link = b.start(STUDENT, "d1")[0]
    assert isinstance(old_link, SendDoc) and old_link.doc.id == 2 and "newest version" in old_link.caption
    b.start(User(70))
    b.button(User(70), "sub:tt")
    note = [x for x in b.button(ADMIN, "a:send:2") if isinstance(x, PersonalNotify)][0]
    assert note.items[0][1].startswith("🔁 Updated")
    b.command(ADMIN, "restore", "1")
    assert b.store.get(1) is not None
    up(b, "Mid-2 timetable #circular")  # same title, other category: not a new version
    assert b.store.get(2) is not None


# ---------------------------------------------------------------- student view


def test_studentview_toggle(b):
    assert "only" in b.command(STUDENT, "studentview", "")[0].text
    assert "Student view is ON" in b.command(ADMIN, "studentview", "")[0].text
    assert not b.is_admin(ADMIN.id)
    assert "Only class reps" in up(b, "test #qb")[0].text
    assert "admins only" in b.command(ADMIN, "stats", "")[0].text
    assert "Back to admin view" in b.command(ADMIN, "studentview", "")[0].text
    assert b.is_admin(ADMIN.id)


def test_aistatus_and_stats_mention_ai(b):
    assert "AI status" in b.command(ADMIN, "aistatus", "")[0].text
    assert "AI search" in b.command(ADMIN, "stats", "")[0].text


# ---------------------------------------------------------------- database upgrade


def test_old_v1_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE docs (id INTEGER PRIMARY KEY, file_id VARCHAR(255) NOT NULL, file_unique_id VARCHAR(128) NOT NULL,
      kind VARCHAR(16) NOT NULL, file_name VARCHAR(255) NOT NULL, mime VARCHAR(128) NOT NULL, size BIGINT NOT NULL,
      title VARCHAR(300) NOT NULL, category VARCHAR(32) NOT NULL, tags VARCHAR(500) NOT NULL, body TEXT NOT NULL,
      uploaded_by BIGINT NOT NULL, created_at DATETIME NOT NULL, downloads INTEGER NOT NULL, deleted BOOLEAN NOT NULL);
    INSERT INTO docs VALUES (1,'F','U','document','a.pdf','',0,'Old file','qb','','',1,'2026-12-01 10:00:00',0,0);
    CREATE TABLE users (user_id BIGINT PRIMARY KEY, name VARCHAR(200) NOT NULL, username VARCHAR(100) NOT NULL,
      joined_at DATETIME NOT NULL, last_seen DATETIME NOT NULL, blocked_bot BOOLEAN NOT NULL);
    INSERT INTO users VALUES (5,'A','a','2026-12-01 10:00:00','2026-12-01 10:00:00',0);
    """)
    con.commit()
    con.close()
    s = Store(f"sqlite:///{path}")
    d = s.get(1)
    assert d.title == "Old file" and d.replaced_by is None and d.ocr is False
    assert s.profile(5).empty
    s.set_profile(5, branch="IT")
    assert s.profile(5).branch == "IT"
    Store(f"sqlite:///{path}")  # running the upgrade twice is safe
