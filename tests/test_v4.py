"""CampusBot v4: one bot, many colleges. Walls between colleges, the role hierarchy (owner → trusted admins →
college admin → HOD → class teacher → CR → students), the named invite wizard, join links and posters,
new-college requests, AI limits, pause, promote/remove/move, files for every college, and upgrading a v3.7 database."""

import importlib.util
import os
import subprocess
from datetime import UTC, datetime, timedelta

import pytest
from conftest import ADMIN, alltext, make_file
from fakes import FakeAI

from campusbot.core import Notify, PersonalNotify, SendPhoto, User
from campusbot.hub import Hub
from campusbot.i18n import ai_language, t
from campusbot.store import Store, invites

ROHIT, MEENA, PRIYA, KUMAR, ASHA = (User(10, "rohit_tg"), User(11, "meena_tg"), User(12, "priya_tg"),
                                    User(13, "kumar_tg"), User(14, "asha_tg"))
S1, S2, STRANGER, TRUST = User(21, "Stu One"), User(22, "Stu Two"), User(30, "New Person"), User(40, "Tara")

NOTES_A = ("Computer networks unit 3. The network layer moves packets between networks. IPv4 addressing uses "
           "32 bit addresses. Subnetting splits a network. Routing algorithms pick the path. ") * 4
NOTES_B = ("Operating systems unit 2. A process is a program in execution. Deadlock happens when processes wait "
           "for each other forever. Scheduling decides which process runs next. ") * 4


def seen(replies) -> str:
    """Texts, captions and button labels."""
    labels = [b.label for r in replies for row in getattr(r, "buttons", []) or [] for b in row]
    return alltext(replies) + "\n" + "\n".join(labels)


def datas(replies) -> list[str]:
    return [b.data for r in replies for row in getattr(r, "buttons", []) or [] for b in row if b.data]


def code_in(replies) -> str:
    import re

    return re.search(r"join ([A-Z0-9]{6,})", alltext(replies)).group(1)


def invite(hub, actor, args="", name="", title=None, steps=()):
    """Walk the invite wizard: the role (from args), the name, then any buttons, then ✅."""
    out = hub.command(actor, "invite", args)
    if "<b>name</b>" in alltext(out):
        out = hub.text(actor, name)
    if title and f"iv:t:{title}" in datas(out):
        out = hub.button(actor, f"iv:t:{title}")
    for step in steps:
        assert step in datas(out), (step, datas(out), alltext(out))
        out = hub.button(actor, step)
    if "iv:ok" in datas(out):
        out = hub.button(actor, "iv:ok")
    return out


@pytest.fixture
def hub(settings, store):
    return Hub(settings, store, FakeAI(chat={"answer": "- the network layer moves packets", "sources": [1]}))


@pytest.fixture
def two(hub):
    """College 1 'Sample University' (admin Meena) and college 2 'ABC Engineering College' (admin Rohit),
    each with one student."""
    assert "Sample University" in alltext(hub.command(ADMIN, "renamecollege", "1 Sample University"))
    assert "Added" in alltext(hub.command(ADMIN, "addcollege", "ABC Engineering College"))
    out = invite(hub, ADMIN, "dean", "Rohit", "Dean")
    assert "Invite for Rohit (Dean)" in alltext(out)
    assert "Welcome, <b>Rohit (Dean)</b>" in alltext(hub.start(ROHIT, f"inv_{code_in(out)}"))
    hub.command(ADMIN, "go", "1")
    out = invite(hub, ADMIN, "dean", "Meena", "Principal")
    assert "Welcome, <b>Meena (Principal)</b>" in alltext(hub.start(MEENA, f"inv_{code_in(out)}"))
    for admin, student, sid in ((MEENA, S1, "24JUCS101"), (ROHIT, S2, "24ABCS202")):
        out = hub.command(admin, "invite", "student")
        out = hub.button(admin, "iv:b:_all")  # a whole-college student link
        hub.start(student, f"inv_{code_in(out)}")
        hub.text(student, sid)
    return hub


# ------------------------------------------------------------------ walls between colleges
def test_each_college_sees_only_its_own_files(two):
    hub = two
    assert hub.college_of(S1.id) == 1 and hub.college_of(S2.id) == 2
    hub.upload(MEENA, make_file("cn3.pdf"), "CN unit 3 notes #notes", NOTES_A)
    hub.upload(ROHIT, make_file("os2.pdf"), "OS unit 2 notes #notes", NOTES_B)
    assert "CN unit 3" in seen(hub.text(S1, "cn notes")) and "OS unit 2" not in seen(hub.latest(S1, 0))
    assert "OS unit 2" in seen(hub.latest(S2, 0)) and "CN unit 3" not in seen(hub.latest(S2, 0))
    assert "CN unit 3" not in seen(hub.text(S2, "cn unit 3 notes"))
    # a college admin can't touch another college's file by its number
    cn = hub.brain(1).store.latest()[0]
    assert "No file" in alltext(hub.command(ROHIT, "delete", str(cn.id)))
    assert hub.brain(1).store.get(cn.id) is not None
    # the same file uploaded in both colleges is two separate files
    same = make_file("syllabus.pdf", uid="SAME")
    assert "Saved" in alltext(hub.upload(MEENA, same, "Syllabus #syllabus", "x"))
    assert "Saved" in alltext(hub.upload(ROHIT, same, "Syllabus #syllabus", "x"))
    # Ask mode only reads the asker's college's passages
    for b in hub.brains():
        b.backfill(rounds=1, pause=0)
    a = hub.brain(2).asker.passages("network layer packets", 5)
    assert all(hub.store.get(doc_id).college_id == 2 for doc_id, *_ in a)


def test_notices_staff_and_stats_stay_inside_a_college(two):
    hub = two
    out = hub.command(MEENA, "notice", "College closed tomorrow")
    people = [uid for r in out if isinstance(r, PersonalNotify) for uid, *_ in r.items]
    assert S1.id in people and S2.id not in people and ROHIT.id not in people
    team = alltext(hub.command(MEENA, "team", ""))
    assert "Meena (Principal)" in team and "Rohit (Dean)" not in team
    assert "people" in alltext(hub.command(ROHIT, "settings", ""))
    st = hub.brain(2).store.stats()
    assert st["users"] == 2  # Rohit and his student (the owner sits in college 1 now)


# ------------------------------------------------------------------ the hierarchy and the invite wizard
def test_invite_chain_with_names_titles_branches_and_classes(two):
    hub = two
    out = invite(hub, MEENA, "hod", "Priya", steps=("iv:b:_",))  # branch typed
    out = hub.text(MEENA, "cse") if "Type the branch" in alltext(out) else out
    if "iv:ok" in datas(out):
        out = hub.button(MEENA, "iv:ok")
    assert "Invite for Priya (CSE HOD)" in alltext(out)
    assert "Welcome, <b>Priya (CSE HOD)</b>" in alltext(hub.start(PRIYA, f"inv_{code_in(out)}"))
    # the HOD invites a class teacher: their branch is fixed, the bot asks year and section
    out = invite(hub, PRIYA, "teacher", "Kumar", steps=("iv:y:1", "iv:s:B"))
    assert "Kumar (CSE-B 1st year class teacher)" in alltext(out)
    hub.start(KUMAR, f"inv_{code_in(out)}")
    # a second class teacher for the same class: the bot warns first
    out = hub.command(PRIYA, "invite", "teacher 1st year CSE-B")
    out = hub.text(PRIYA, "Someone")
    assert "already has someone" in alltext(out) and "Kumar" in alltext(out)
    hub.button(PRIYA, "iv:x")
    # the teacher invites a CR (their own class, no questions but the name)
    out = invite(hub, KUMAR, "cr", "Asha")
    assert "Asha (CSE-B 1st year CR)" in alltext(out)
    hub.start(ASHA, f"inv_{code_in(out)}")
    # the CR can only make student links; the teacher can't invite a teacher or an HOD
    assert datas(hub.command(ASHA, "invite", "")) == ["iv:r:student", "iv:x"]
    assert set(datas(hub.command(KUMAR, "invite", ""))) == {"iv:r:cr", "iv:r:student", "iv:x"}
    assert "iv:r:hod" not in datas(hub.command(PRIYA, "invite", ""))
    assert "iv:r:dean" not in datas(hub.command(MEENA, "invite", ""))  # only the owner/trusted add college admins
    # display names everywhere: team list and "uploaded by"
    team = alltext(hub.command(MEENA, "team", ""))
    for who in ("Priya (CSE HOD)", "Kumar (CSE-B 1st year class teacher)", "Asha (CSE-B 1st year CR)"):
        assert who in team
    card = alltext(hub.upload(KUMAR, make_file("lab.pdf"), "CN lab manual #lab", "x"))
    assert "Uploaded by Kumar (CSE-B 1st year class teacher)" in card
    # renaming: the inviter (or above) can, the person can't rename themselves
    assert "Kumaravel" in alltext(hub.command(PRIYA, "staffname", f"{KUMAR.id} Kumaravel"))
    assert "Ask the person" in alltext(hub.command(ASHA, "staffname", f"{ASHA.id} Boss"))


def test_class_link_puts_students_in_their_class_and_links_can_be_turned_off(two):
    hub = two
    hub.command(MEENA, "invite", "teacher 2nd year ECE-A")
    hub.text(MEENA, "Lakshmi")
    out = hub.button(MEENA, "iv:ok")
    teacher = User(50, "lakshmi_tg")
    hub.start(teacher, f"inv_{code_in(out)}")
    link = invite(hub, teacher, "student")
    assert "ECE-A 2nd year" in alltext(link)
    kid = User(51, "Kid")
    hub.start(kid, f"inv_{code_in(link)}")
    p = hub.store.profile(kid.id)
    assert (p.branch, p.year, p.section) == ("ECE", 2, "A") and hub.college_of(kid.id) == 1
    # a multi-use link keeps working…
    hub.start(User(52, "Kid2"), f"inv_{code_in(link)}")
    assert hub.college_of(52) == 1
    # …until it's turned off
    lst = hub.command(teacher, "links", "")
    off = [d for d in datas(lst) if d.startswith("lk:off:")][0]
    hub.button(teacher, off)
    assert "doesn't work" in alltext(hub.start(User(53, "Kid3"), f"inv_{off.split(':')[2]}"))
    assert hub.college_of(53) == 0


def test_staff_links_work_once_and_expire(two, store):
    hub = two
    out = invite(hub, MEENA, "hod", "Ravi", steps=("iv:b:_",))
    out = hub.text(MEENA, "ECE")
    out = hub.button(MEENA, "iv:ok")
    code = code_in(out)
    assert "Welcome" in alltext(hub.start(User(60, "a"), f"inv_{code}"))
    assert "doesn't work" in alltext(hub.start(User(61, "b"), f"inv_{code}"))
    out = invite(hub, MEENA, "hod", "Old", steps=("iv:b:_",))
    hub.text(MEENA, "MECH")
    code = code_in(hub.button(MEENA, "iv:ok"))
    with store.engine.begin() as c:
        c.execute(invites.update().where(invites.c.code == code).values(
            created_at=datetime.now(UTC) - timedelta(days=8)))
    assert "doesn't work" in alltext(hub.start(User(62, "c"), f"inv_{code}"))


def test_trusted_admins_only_by_the_owner_and_at_most_three(two):
    hub = two
    out = invite(hub, ADMIN, "trusted", "Tara")
    assert "Invite for Tara (Trusted admin)" in alltext(out)
    welcome = hub.start(TRUST, f"inv_{code_in(out)}")
    assert "Welcome, <b>Tara (Trusted admin)</b>" in alltext(welcome)
    assert any(isinstance(r, Notify) and r.user_ids == [ADMIN.id] for r in welcome)
    # a trusted admin manages every college, but can't add trusted admins
    assert "ABC Engineering College" in alltext(hub.command(TRUST, "colleges", ""))
    assert "iv:r:trusted" not in datas(hub.command(TRUST, "invite", "")) and "iv:r:dean" in datas(hub.command(TRUST, "invite", ""))
    assert "Only the owner" in alltext(hub.command(TRUST, "untrust", str(TRUST.id)))
    assert hub.brain(2).real_role(TRUST.id).name == "trusted"
    for i in range(2):
        hub.start(User(70 + i, f"t{i}"), f"inv_{code_in(invite(hub, ADMIN, 'trusted', f'T{i}'))}")
    assert len(hub.store.platform_admins()) == 3
    assert "already 3" in alltext(invite(hub, ADMIN, "trusted", "Fourth"))
    # the owner removes one
    assert "Removed" in alltext(hub.command(ADMIN, "untrust", str(TRUST.id)))
    hub._trusted_at = 0
    assert hub.brain(2).real_role(TRUST.id) is None


# ------------------------------------------------------------------ joining, new colleges, pause, AI limits
def test_strangers_join_with_a_code_or_ask_for_their_college(two):
    hub = two
    assert t("join_first", "en")[:20] in alltext(hub.text(STRANGER, "cn qb"))
    assert "h:new" in datas(hub.start(STRANGER))
    out = hub.button(STRANGER, "h:new")
    assert "full name" in alltext(out)
    hub.text(STRANGER, "XYZ Institute of Technology")
    hub.text(STRANGER, "Suresh")
    out = hub.button(STRANGER, "h:rt:Director")
    note = [r for r in out if isinstance(r, Notify)][0]
    assert ADMIN.id in note.user_ids and "XYZ Institute" in note.text
    dash = hub.command(ADMIN, "colleges", "")
    ok = [d for d in datas(dash) if d.startswith("h:ok:")][0]
    out = hub.button(ADMIN, ok)
    assert "Added" in alltext(out) and "Suresh (Director)" in alltext(out)
    cid = hub.college_of(STRANGER.id)
    assert cid == 3 and hub.brain(cid).real_role(STRANGER.id).display == "Suresh (Director)"
    # someone with a typed code joins the right college
    code = code_in(invite(hub, ROHIT, "student", steps=("iv:b:_all",)))
    walker = User(-919876543210, "wa")  # a WhatsApp user types the code
    assert "Welcome" in alltext(hub.text(walker, f"join {code}")) and hub.college_of(walker.id) == 2


def test_pause_a_college_and_the_daily_ai_limit(two):
    hub = two
    hub.upload(ROHIT, make_file("os2.pdf"), "OS unit 2 notes #notes", NOTES_B)
    hub.command(ADMIN, "pausecollege", "2")
    assert "paused" in alltext(hub.text(S2, "os notes"))
    assert "paused" not in alltext(hub.text(S1, "cn notes"))
    hub.command(ADMIN, "resumecollege", "2")
    assert "paused" not in alltext(hub.text(S2, "os notes"))
    hub.command(ADMIN, "ailimit", "2 1")
    hub.brain(2).backfill(rounds=1, pause=0)
    first = alltext(hub.ask(S2, "what is a deadlock in operating systems?"))
    second = alltext(hub.ask(S2, "what is process scheduling in operating systems?"))
    assert "AI limit" not in first and "AI limit for your college is used up" in second
    assert hub.ai_used_today(2) == 1 and hub.ai_used_today(1) == 0
    assert "AI 1/1 today" in alltext(hub.command(ADMIN, "colleges", ""))


# ------------------------------------------------------------------ people tools
def test_promote_remove_and_move(two):
    hub = two
    b1 = hub.brain(1)
    hub.store.set_profile(S1.id, branch="CSE", year=4, section="A")
    s3 = User(23, "Third")
    hub.store.set_college_of(s3.id, 1)
    hub.store.set_profile(s3.id, branch="CSE", year=2, section="A", student_id="24JUCS303")
    out = hub.command(MEENA, "promote", "")
    assert "pm:yes" in datas(out)
    assert "1 student(s) moved up a year, 1 graduated" in alltext(hub.button(MEENA, "pm:yes"))
    assert hub.store.profile(s3.id).year == 3
    assert S1.id not in {u for u, *_ in b1.store.audience_users()}  # graduated: no more class alerts
    assert "Moved" in alltext(hub.command(MEENA, "move", "24JUCS303 3rd year ECE-B"))
    assert hub.store.profile(s3.id).branch == "ECE"
    assert "isn't in your college" in alltext(hub.command(MEENA, "remove", "24ABCS202")) or \
        "can't" in alltext(hub.command(MEENA, "remove", "24ABCS202")) or hub.college_of(S2.id) == 2
    assert hub.college_of(S2.id) == 2
    out = hub.command(MEENA, "remove", "24JUCS303")
    assert "Removed" in alltext(out) and hub.college_of(s3.id) == 0
    assert t("join_first", "en")[:20] in alltext(hub.text(s3, "hello"))


def test_join_poster_is_a_png_with_the_college_link(two):
    out = two.command(MEENA, "joinposter", "")
    photo = [r for r in out if isinstance(r, SendPhoto)][0]
    assert photo.data[:8] == b"\x89PNG\r\n\x1a\n" and len(photo.data) > 20_000
    assert "whole college" in photo.caption


def test_a_file_for_every_college(two):
    hub = two
    out = hub.upload(ADMIN, make_file("rules.pdf"), "Anna University exam rules #circular #allcolleges", "x")
    assert "Shared with every college" in alltext(out)
    d = hub.store.latest()[0]
    assert d.college_id == 0
    assert "Anna University exam rules" in seen(hub.latest(S1, 0)) and "Anna University exam rules" in seen(hub.latest(S2, 0))
    assert "can't change" in alltext(hub.command(ROHIT, "delete", str(d.id)))
    assert "a:del" not in " ".join(datas(hub.brain(2).send_doc(ROHIT, d.id)))


def test_owner_is_also_a_student_and_sees_the_settings(two, settings):
    hub = two
    hub.command(ADMIN, "go", "1")
    hub.myid(ADMIN, "24JUCS224")  # staff (the owner too) can have their own student ID
    hub.upload(MEENA, make_file("seat.pdf"), "CIA 1 seating #seating", "ROOM 204\n24JUCS224 24JUCS101")
    assert "Room 204" in alltext(hub.text(ADMIN, "my seat"))
    page = alltext(hub.command(MEENA, "settings", ""))
    assert "Sample University" in page and "AI today" in page


# ------------------------------------------------------------------ small fixes
def test_star_opens_my_files_and_mixed_languages_keep_their_own_words(two):
    assert t("myfiles_none", "en") in alltext(two.text(S1, "⭐"))
    assert "never Telugu words like 'ante'" in ai_language("tal")
    assert "'matlab' or 'yaani'" in ai_language("hil")
    assert "/myfiles" in t("help", "en") and "repeated questions" in t("help", "en")


# ------------------------------------------------------------------ upgrading a v3.7 database
OLD = "154d660"  # v3.7.0


def _old_store_module(tmp_path):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        src = subprocess.run(["git", "show", f"{OLD}:campusbot/store.py"], cwd=root, capture_output=True,
                             check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git history not available")
    path = tmp_path / "old_store.py"
    path.write_bytes(src)
    import sys

    spec = importlib.util.spec_from_file_location("old_store", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["old_store"] = mod  # dataclasses look their module up while being made
    spec.loader.exec_module(mod)
    return mod


def test_upgrade_from_v37_keeps_everything_in_the_first_college(tmp_path, settings):
    old = _old_store_module(tmp_path)
    url = os.environ.get("CAMPUSBOT_TEST_DB")
    if url:
        from sqlalchemy import create_engine

        from campusbot.config import db_url
        from campusbot.store import meta
        url = db_url(url)
        eng = create_engine(url)
        meta.drop_all(eng)
        old.meta.drop_all(eng)
        eng.dispose()
    else:
        url = f"sqlite:///{tmp_path / 'v37.db'}"
    s = old.Store(url)
    d = s.add_doc(file_id="F", file_unique_id="U", kind="document", file_name="cn.pdf", mime="", size=1, title="CN QB",
                  category="qb", tags="", body="x", uploaded_by=1)
    s.touch_user(5, "Old Student", "")
    s.set_profile(5, student_id="24JUCS224", branch="CSE", year=3)
    s.set_role(6, "hod", "CSE", by=1)
    s.set_setting("dept_codes", {"AD": "ADS"})
    s.set_alias("cd", "compiler design", 1)
    s.save_bus_rows("2026-12-10", [{"sno": 1, "bus": "22", "destination": "Porur", "stops": ["Porur"]}])
    s.engine.dispose()

    new = Store(url)
    Store(url)  # running the upgrade twice is safe
    hub = Hub(settings, new, FakeAI())
    assert [c["id"] for c in new.colleges()] == [1]
    one = new.scoped(1)
    assert [x.title for x in one.all_docs()] == ["CN QB"] and one.get(d.id).college_id == 1
    assert new.college_of(5) == 1 and one.get_setting("dept_codes") == {"AD": "ADS"}
    assert one.aliases() == {"cd": "compiler design"} and one.bus_rows("2026-12-10")[0]["bus"] == "22"
    assert hub.brain(1).real_role(6).name == "hod"
    assert "CN QB" in alltext(hub.text(User(5, "Old Student"), "cn qb"))
    two = new.scoped(2)
    assert two.all_docs() == [] and two.aliases() == {} and two.get_setting("dept_codes") is None


def test_every_command_the_v4_help_mentions_is_wired_up(two):
    import re as _re

    from telegram.ext import CommandHandler

    from campusbot.telegram_app import TelegramBot

    app = TelegramBot(two).build()
    wired = {c for group in app.handlers.values() for h in group if isinstance(h, CommandHandler) for c in h.commands}
    texts = [alltext(two.admin_help(u)) for u in (ADMIN, MEENA)] + [alltext(two.command(ADMIN, "colleges", "")),
                                                                     alltext(two.command(MEENA, "settings", ""))]
    mentioned = {m for txt in texts for m in _re.findall(r"(?<![\w<])/([a-z]{3,})\b", txt)}
    assert mentioned and mentioned <= wired, sorted(mentioned - wired)


def test_scheduler_runs_jobs_for_every_college_and_one_backup(two, monkeypatch):
    import asyncio

    from campusbot import jobs
    from campusbot.telegram_app import TelegramBot

    hub = two
    tb = TelegramBot(hub)
    tb.first_tick = 0
    ran = []

    async def fake_run(bot, job, brain=None):
        ran.append((job.name, brain.cid))

    async def no_bus(*a, **k):
        return None

    tb.run_job, tb.send_bus = fake_run, no_bus
    monday_evening = datetime(2026, 12, 14, 19, 10, tzinfo=jobs.LOCAL_TZ)
    monkeypatch.setattr(jobs, "now_local", lambda: monday_evening)
    real_sleep = asyncio.sleep

    async def stop(_s):
        if ran or stop.n:
            raise asyncio.CancelledError
        stop.n += 1
        await real_sleep(0)
    stop.n = 0
    monkeypatch.setattr(asyncio, "sleep", stop)
    app = type("App", (), {"bot": None})()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(tb.scheduler(app))
    assert ("reminder", 1) in ran and ("reminder", 2) in ran
    assert [c for name, c in ran if name == "backup"] == [1]


def test_staff_cant_lose_their_role_by_tapping_a_lower_invite_and_switching_college_clears_the_old_id(two):
    hub = two
    invite(hub, MEENA, "hod", "Ravi", steps=("iv:b:_",))
    hub.text(MEENA, "ECE")
    code = code_in(hub.button(MEENA, "iv:ok"))
    assert "already" in alltext(hub.start(MEENA, f"inv_{code}"))  # Meena stays the college admin
    assert hub.brain(1).real_role(MEENA.id).name == "dean"
    assert "Welcome" in alltext(hub.start(User(80, "ravi"), f"inv_{code}"))  # the link still works for Ravi
    # a student who joins another college starts fresh there
    link = code_in(invite(hub, ROHIT, "student", steps=("iv:b:_all",)))
    assert hub.store.profile(S1.id).student_id == "24JUCS101"
    hub.start(S1, f"inv_{link}")
    assert hub.college_of(S1.id) == 2 and hub.store.profile(S1.id).student_id == ""


def test_a_pre_v4_backup_restores_into_the_first_college(two, tmp_path):
    import gzip
    import json

    hub = two
    hub.upload(MEENA, make_file("cn3.pdf"), "CN unit 3 notes #notes", NOTES_A)
    dump = json.loads(gzip.decompress(hub.store.backup()))
    for rows in dump["tables"].values():  # make it look like a v3.7 backup
        for r in rows:
            r.pop("college_id", None)
    for name in ("colleges", "platform", "ai_usage", "college_requests"):
        dump["tables"].pop(name, None)
    other = Store(f"sqlite:///{tmp_path / 'restored.db'}")
    other.restore(gzip.compress(json.dumps(dump).encode()), force=True)
    assert [c["id"] for c in other.colleges()] == [1]
    assert {d.college_id for d in other.all_docs()} == {1}
    assert other.college_of(S2.id) == 1  # every person of an old backup is in the first college
