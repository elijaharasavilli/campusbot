import pytest
from conftest import ADMIN, STUDENT, make_file

from campusbot.core import ALERTS, LATEST, PersonalNotify, SendDoc, Text, Toast, User


def texts(replies):
    return [r for r in replies if isinstance(r, Text)]


def all_buttons(reply):
    return [b for row in reply.buttons for b in row]


def test_start_menu_and_deep_link(brain, upload):
    r = brain.start(STUDENT)
    assert "Welcome to <b>Test College CampusBot</b>" in r[0].text and r[0].keyboard
    assert "admin" not in r[0].text.lower()
    assert "You are 👑 Owner" in brain.start(ADMIN)[1].text
    assert "ID number" in brain.start(STUDENT)[-1].text  # still asked until they type it
    upload("Seating plan #seating")
    sent = brain.start(STUDENT, "d1")
    assert isinstance(sent[0], SendDoc) and sent[0].doc.id == 1
    assert "removed" in brain.start(STUDENT, "d99")[0].text


def test_admin_upload_card_share_link_and_duplicate(brain, upload):
    r = upload("CN question bank unit 1-5 #qb #sem5", body="osi model")
    card = r[0]
    assert "✅ Saved" in card.text and "#qb" not in card.text.split("\n")[2]
    assert "https://t.me/test_campus_bot?start=d1" in card.text
    assert "characters of text found inside" in card.text
    assert any(b.data == "a:send:1" for b in all_buttons(card))
    again = brain.upload(ADMIN, make_file(uid="U-same"), "", "")
    dup = brain.upload(ADMIN, make_file(uid="U-same"), "", "")
    assert "Already saved" in dup[0].text and len(brain.store.all_docs()) == 2
    assert again


def test_unknown_category_shows_picker(brain, upload):
    r = upload("Random stuff")
    assert "pick one" in r[0].text
    pick = [b for b in all_buttons(r[0]) if b.data == "a:cat:1:qb"]
    assert pick
    out = brain.button(ADMIN, "a:cat:1:qb")
    assert isinstance(out[0], Toast) and brain.store.get(1).category == "qb"


def test_photo_without_caption_gets_a_title(brain, upload):
    r = upload("", name="", kind="photo")
    assert "Photo" in brain.store.get(1).title and "No text found" in r[0].text


def test_student_cannot_upload_or_use_admin_commands(brain, upload):
    r = upload("hack", user=STUDENT)
    assert "Only class reps" in r[0].text and brain.store.all_docs() == []
    assert "admins only" in brain.command(STUDENT, "stats", "")[0].text
    assert brain.button(STUDENT, "a:del:1")[0].text == "Admins only."


def test_search_paging_and_logging(brain, upload):
    for i in range(7):
        upload(f"DBMS unit {i + 1} notes #notes")
    r = brain.text(STUDENT, "dbms notes")[0]
    assert r.text.startswith("🔎 <b>7</b> file(s)") and "page 1/3" in r.text
    assert [b.data for b in r.buttons[-2]] == ["s:1"] and [b.data for b in r.buttons[-1]] == ["sa"]
    p2 = brain.button(STUDENT, "s:1")[0]
    assert p2.edit and "page 2/3" in p2.text and [b.data for b in p2.buttons[-2]] == ["s:0", "s:2"]
    assert brain.button(User(77), "s:1")[0].text.startswith("That search expired")
    none = brain.text(STUDENT, "quantum physics")[0]
    assert "isn't uploaded yet" in none.text
    brain.text(User(3), "quantum physics")
    assert brain.store.missing_searches()[0] == ("quantum physics", 2)
    assert "Type at least 2 letters" in brain.text(STUDENT, "a")[0].text


def test_download_counts_and_admin_buttons_on_files(brain, upload):
    upload("OS previous paper 2024 #pyq")
    s = brain.button(STUDENT, "d:1")[0]
    assert isinstance(s, SendDoc) and "Previous Papers" in s.caption
    assert [b.url for b in all_buttons(s)][0].startswith("https://t.me/share/url?url=")
    assert not any(b.data and b.data.startswith("a:") for b in all_buttons(s))
    a = brain.button(ADMIN, "d:1")[0]
    assert any(b.data == "a:del:1" for b in all_buttons(a))
    assert brain.store.get(1).downloads == 2


def test_category_browse_latest_and_menu_buttons(brain, upload):
    for i in range(4):
        upload(f"Seating plan room {i} #seating")
    upload("Timetable mid 2 #tt")
    r = brain.text(STUDENT, "🪑 Exam Seating")[0]
    assert "4 files" in r.text and r.buttons[-1][0].data == "c:seating:1"
    assert brain.button(STUDENT, "c:seating:1")[0].edit
    assert "nothing here yet" in brain.text(STUDENT, "🏆 Results")[0].text
    latest = brain.text(STUDENT, LATEST)[0]
    assert all_buttons(latest)[0].data == "d:5"  # newest first


def test_alerts_and_notify(brain, upload):
    r = brain.text(STUDENT, ALERTS)[0]
    assert "Alerts" in r.text
    out = brain.button(STUDENT, "sub:qb")
    assert out[0].text == "On: Question Banks" and "✅ 📚 Question Banks" in [b.label for b in all_buttons(out[1])]
    brain.button(User(5, "Sita"), "sub:qb")
    upload("CN qb #qb")
    n = brain.button(ADMIN, "a:send:1")
    note = [x for x in n if isinstance(x, PersonalNotify)][0]
    assert sorted(i[0] for i in note.items) == [2, 5] and note.items[0][2].id == 1
    assert brain.button(STUDENT, "sub:qb")[0].text == "Off: Question Banks"
    upload("Results #results")
    assert "Sending to 2 student(s)" in brain.button(ADMIN, "a:send:2")[0].text  # class alerts reach everyone it fits


def test_rename_flow_delete_undo_and_commands(brain, upload):
    upload("old name #notes")
    assert "Send the new title" in brain.button(ADMIN, "a:ren:1")[0].text
    r = brain.text(ADMIN, "Compiler Design Unit 2 notes")[0]
    assert "Renamed" in r.text and brain.store.get(1).title == "Compiler Design Unit 2 notes"
    ask = brain.button(ADMIN, "a:del:1")[0]  # asks first
    assert "Delete <b>" in ask.text and brain.store.get(1) is not None
    assert [b.data for b in ask.buttons[0]] == ["a:delok:1", "a:delno:1"]
    d = brain.button(ADMIN, "a:delok:1")[1]
    assert "Deleted" in d.text and brain.store.get(1) is None
    assert brain.text(STUDENT, "compiler")[0].text.startswith("😕")
    brain.button(ADMIN, "a:undo:1")
    assert brain.store.get(1) is not None
    assert "Renamed" in brain.command(ADMIN, "rename", "1 CD unit 2")[0].text
    assert "Usage" in brain.command(ADMIN, "setcat", "1 nope")[0].text
    assert "Category changed" in brain.command(ADMIN, "setcat", "#1 qb")[0].text
    assert "Deleted" in brain.command(ADMIN, "delete", "1")[0].text
    assert "Restored" in brain.command(ADMIN, "restore", "1")[0].text
    assert "No file #9" in brain.command(ADMIN, "delete", "9")[0].text
    assert "Usage" in brain.command(ADMIN, "delete", "abc")[0].text


def test_stats_missing_recent_broadcast(brain, upload):
    upload("CN qb #qb")
    brain.start(STUDENT)
    brain.button(STUDENT, "d:1")
    brain.text(STUDENT, "physics")
    st = brain.command(ADMIN, "stats", "")[0].text
    assert "Users: 1" in st and "Files: 1" in st and "Downloads: 1" in st and "Question Banks: 1" in st
    assert "physics" in brain.command(ADMIN, "missing", "")[0].text
    assert "#1" in brain.command(ADMIN, "recent", "")[0].buttons[0][0].label
    b = brain.command(ADMIN, "broadcast", "Exams <tomorrow>")
    assert b[1].user_ids == [2] and "&lt;tomorrow&gt;" in b[1].text
    assert "Usage" in brain.command(ADMIN, "broadcast", "")[0].text


def test_admin_management_owner_only(brain):
    helper = User(50, "Helper")
    assert "admins only" in brain.command(helper, "addadmin", "60")[0].text  # not even an admin
    assert "Added" in brain.command(ADMIN, "addadmin", "50")[0].text
    assert brain.is_admin(50)
    assert "Only the owner" in brain.command(helper, "addadmin", "60")[0].text  # admin, not owner
    assert "Already an admin" in brain.command(ADMIN, "addadmin", "50")[0].text
    assert "50" in brain.command(ADMIN, "admins", "")[0].text
    assert "Removed" in brain.command(ADMIN, "removeadmin", "50")[0].text
    assert not brain.is_admin(50)
    assert "Usage" in brain.command(ADMIN, "addadmin", "abc")[0].text


def test_rate_limit(settings, store):
    from dataclasses import replace

    from campusbot.core import Brain
    b = Brain(replace(settings, rate_per_min=3), store)
    outs = [b.text(STUDENT, "anything here")[0].text for _ in range(4)]
    assert "Too many" in outs[-1] and "Too many" not in outs[0]
    assert all("Too many" not in b.text(ADMIN, "x y")[0].text for _ in range(5))  # admins are not limited


def test_bad_buttons_are_safe(brain):
    for data in ["", "d", "d:x", "c:qb", "a:del", "zzz:1", "s:notanumber"]:
        out = brain.button(STUDENT, data)
        assert isinstance(out[0], (Toast, Text))


def test_html_is_escaped(brain, upload):
    upload("<b>bold</b> & <script> #notes")
    sent = brain.button(STUDENT, "d:1")[0]
    assert "&lt;script&gt;" in sent.caption and "<script>" not in sent.caption
    res = brain.text(STUDENT, "<script>")
    shown = res[0].caption if isinstance(res[0], SendDoc) else res[0].text
    assert "<script>" not in shown


@pytest.mark.parametrize("url,expected", [
    ("", "sqlite:///campusbot.db"),
    ("postgres://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
])
def test_db_url(url, expected):
    from campusbot.config import db_url
    assert db_url(url) == expected


def test_load_settings_from_env_file(tmp_path, monkeypatch):
    from campusbot import config
    for k in ("TELEGRAM_BOT_TOKEN", "ADMIN_IDS", "COLLEGE_NAME", "DATABASE_URL", "WEBHOOK_URL", "RENDER_EXTERNAL_URL"):
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / ".env"
    env.write_text('TELEGRAM_BOT_TOKEN="123:ABC"\nADMIN_IDS=11, 22\n# comment\nCOLLEGE_NAME=KITS\n', encoding="utf-8")
    s = config.load(str(env))
    assert s.token == "123:ABC" and s.owner_ids == {11, 22} and s.college == "KITS"
    assert s.database_url == "sqlite:///campusbot.db" and s.webhook_url == ""


def test_rename_can_be_cancelled_and_expires(brain, upload):
    upload("old name #notes")
    brain.button(ADMIN, "a:ren:1")
    assert "not changed" in brain.text(ADMIN, "cancel")[0].text
    brain.button(ADMIN, "a:ren:1")
    doc_id, _ = brain.pending_rename[ADMIN.id]
    import time
    brain.pending_rename[ADMIN.id] = (doc_id, time.monotonic() - 1000)  # pressed long ago
    brain.text(ADMIN, "cn qb")  # a normal search now, not a rename
    assert brain.store.get(1).title == "old name"
