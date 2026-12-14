"""v3.3: exam calendar, evening reminders, weekly report, nightly backup, and the scheduler."""

import asyncio
from datetime import date, datetime, time, timedelta

import pytest
from conftest import ADMIN, alltext, make_file
from test_v3 import CR, DEAN, HOD, LAYOUT, TEACHER, A, B, C, make_team, students

from campusbot import jobs
from campusbot.core import PersonalNotify, RunJob
from campusbot.store import LOCAL_TZ

TODAY = date(2026, 12, 2)
TT = """SAMPLE UNIVERSITY - END SEMESTER EXAMINATIONS NOV/DEC 2026
III YEAR CSE
03.12.2026 FN  CS3591 Computer Networks
05.12.2026 AN  CS3501 Compiler Design
08.12.2026 FN  Professional Elective III"""


@pytest.fixture
def today(monkeypatch):
    import campusbot.core as core
    import campusbot.finder as finder

    monkeypatch.setattr(core, "local_today", lambda: TODAY)
    monkeypatch.setattr(finder, "local_today", lambda: TODAY)
    return TODAY


def at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(d, time(hh, mm), LOCAL_TZ)


# ------------------------------------------------------------------ reading exam dates
def test_read_exams_without_ai():
    got = jobs.read_exams(None, TT, TODAY)
    assert got[0] == ("2026-12-03", "FN", "CS3591 Computer Networks")
    assert ("2026-12-05", "AN", "CS3501 Compiler Design") in got and len(got) == 3


def test_read_exams_with_ai_and_bad_ai_output():
    class AI:
        def __init__(self, out):
            self.out = out

        def chat_json(self, system, user):
            return self.out

    good = AI({"exams": [{"date": "2026-12-03", "session": "fn", "subject": "Computer Networks"},
                         {"date": "2031-01-01", "session": "FN", "subject": "far future"},
                         {"date": "not a date", "subject": "x"}, "junk"]})
    assert jobs.read_exams(good, TT, TODAY) == [("2026-12-03", "FN", "Computer Networks")]
    assert len(jobs.read_exams(AI("nonsense"), TT, TODAY)) == 3  # falls back to the line reader
    assert jobs.read_exams(AI(None), "Holiday list: 25.12.2026 Christmas", TODAY) == []  # no exam words


# ------------------------------------------------------------------ calendar + /myexams + reminders
def setup_world(brain):
    make_team(brain)
    students(brain)  # A: CSE-3-B, B: CSE-3-A, C: ECE-3
    brain.store.set_profile(A.id, student_id="24JUCS224", lang="ta")
    seating = LAYOUT.replace("30.11.2026", "03.12.2026")
    brain.upload(ADMIN, make_file("seat.pdf"), "ESE seating 03.12 #seating", __import__("campusbot.extract", fromlist=["x"]).label_seats(seating))
    out = brain.upload(HOD, make_file("tt.pdf"), "ESE timetable III CSE #tt", TT)
    return out


def test_timetable_upload_fills_calendar(brain, today):
    out = setup_world(brain)
    assert "Exam calendar: found 3 exam(s)" in alltext(out) and "Thu 3 Dec" in alltext(out)
    mine = alltext(brain.myexams(A))
    assert "Computer Networks" in mine and "Lecture Hall 8" in mine and "Thu 3 Dec" in mine
    assert "Compiler Design" in alltext(brain.myexams(B))  # whole CSE department (HOD upload)
    assert "No coming exams" in alltext(brain.myexams(C))  # ECE: not their timetable
    # deleting the timetable removes its exams
    tt = [d for d in brain.store.all_docs() if d.category == "tt"][0]
    brain.store.delete_doc(tt.id)
    assert "Computer Networks" not in alltext(brain.myexams(A))


def test_evening_reminder_has_exam_and_seat_in_their_language(brain, today):
    setup_world(brain)
    items = {uid: text for uid, text, _ in jobs.reminder_items(brain, TODAY)}
    assert "நாளை" in items[A.id] and "Computer Networks (FN)" in items[A.id] and "Lecture Hall 8 · Row 5 · Seat 34" in items[A.id]
    assert "Computer Networks" in items[B.id] and "Seat" not in items[B.id]  # no ID saved -> exam only
    assert C.id not in items
    brain.mute(A, True)
    assert A.id not in {u for u, _, _ in jobs.reminder_items(brain, TODAY)}
    assert jobs.reminder_items(brain, date(2026, 12, 10)) == []  # nothing on 11 Dec


def test_weekly_report_per_role(brain, today):
    setup_world(brain)
    brain.store.log_search(A.id, "dbms unit 4", 0)
    brain.store.log_search(C.id, "ece lab", 0)
    items = {uid: text for uid, text, _ in jobs.report_items(brain, TODAY)}
    assert set(items) == {ADMIN.id, DEAN.id, HOD.id}  # owner, dean, HOD (not teachers/CRs)
    assert "CSE department" in items[HOD.id] and "dbms unit 4" in items[HOD.id] and "ece lab" not in items[HOD.id]
    assert "everyone" in items[DEAN.id] and "ece lab" in items[DEAN.id]
    assert "New files: <b>2</b>" in items[ADMIN.id]


# ------------------------------------------------------------------ schedule
def test_due_once_per_period_and_inside_window(brain):
    s = brain.store
    names = lambda now: [j.name for j in jobs.due(s, now) if j.name in ("reminder", "report", "backup")]  # noqa: E731
    mon = date(2026, 12, 7)
    assert names(at(mon, 18, 59)) == ["report", "backup"]  # Monday daytime: report window, no reminder yet
    assert names(at(mon, 1, 59)) == []
    assert "reminder" in names(at(mon, 19, 5))
    assert "report" in names(at(mon, 9, 30)) and "report" not in names(at(date(2026, 12, 8), 9, 30))
    assert names(at(mon, 23, 0)) == ["backup"]  # 23:00 is too late for a reminder
    job = {j.name: j for j in jobs.JOBS}["reminder"]
    jobs.mark_done(s, job, at(mon, 19, 5))
    assert "reminder" not in names(at(mon, 20, 0)) and "reminder" in names(at(mon + timedelta(days=1), 19, 1))
    brain.store.set_setting("job_times", {"reminder": "20:30"})
    assert "reminder" not in names(at(mon + timedelta(days=1), 20, 0))
    assert "reminder" in names(at(mon + timedelta(days=1), 20, 45))


def test_jobs_command(brain, today):
    setup_world(brain)
    out = alltext(brain.command(ADMIN, "jobs", ""))
    assert "Exam reminders" in out and "19:00" in out and "Coming exams in the calendar: 3" in out
    assert "20:15" in alltext(brain.command(ADMIN, "jobs", "reminder 20:15"))
    assert "20:15" in alltext(brain.command(DEAN, "jobs", ""))
    run = brain.command(ADMIN, "jobs", "run reminder")
    assert any(isinstance(x, PersonalNotify) for x in run)
    assert isinstance(brain.command(ADMIN, "jobs", "run backup")[1], RunJob)
    assert "owner and the dean" in alltext(brain.command(HOD, "jobs", ""))
    assert "owner and the dean" in alltext(brain.command(CR, "jobs", "run reminder"))


# ------------------------------------------------------------------ backup
def test_backup_and_restore_round_trip(brain, store, today, tmp_path):
    from campusbot.store import Store

    setup_world(brain)
    brain.command(TEACHER, "combine", "cnlab = 3rd year CSE-B, 3rd year CSE-A")
    data = store.backup()
    assert data[:2] == b"\x1f\x8b"  # gzip
    other = Store(f"sqlite:///{tmp_path / 'restored.db'}")
    counts = other.restore(data)
    assert counts["docs"] == 2 and counts["exams"] == 3 and counts["roles"] == 4
    assert other.profile(A.id).student_id == "24JUCS224" and "cnlab" in other.get_setting("groups")
    assert [d.title for d in other.all_docs()] == [d.title for d in store.all_docs()]
    new = other.add_doc(file_id="x", file_unique_id="ux", kind="document", file_name="", mime="", size=1,
                        title="after restore", category="notes", tags="", body="", uploaded_by=1)
    assert new.id > max(d.id for d in store.all_docs())  # numbering continues
    with pytest.raises(ValueError, match="already has"):
        other.restore(data)
    with pytest.raises(ValueError, match="not a CampusBot backup"):
        other.restore(__import__("gzip").compress(b'{"x": 1}'))


def test_backup_cli(tmp_path, monkeypatch, brain, store):
    from campusbot.backup import main

    db = tmp_path / "cli.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.chdir(tmp_path)
    assert main(["save", "b.json.gz"]) == 0 and (tmp_path / "b.json.gz").exists()
    assert main(["restore", "b.json.gz"]) == 0  # empty database: fine
    assert main(["nonsense"]) == 2


# ------------------------------------------------------------------ the Telegram side
class Bot:
    def __init__(self):
        self.docs, self.msgs = [], []

    async def send_document(self, chat_id, document, filename, caption):
        self.docs.append((chat_id, filename, document))

    async def send_message(self, chat_id, text, **kw):
        self.msgs.append((chat_id, text))


def test_telegram_runs_jobs_and_sends_backup(brain, today):
    from campusbot.telegram_app import TelegramBot

    setup_world(brain)
    tb, bot = TelegramBot(brain), Bot()
    assert asyncio.run(tb.send_backup(bot, report_to=ADMIN.id))
    chat, name, data = bot.docs[0]
    assert chat == ADMIN.id and name.startswith("campusbot-backup-") and data[:2] == b"\x1f\x8b"
    sent = []

    async def fake_tg(uid, text, doc):
        sent.append(uid)
        return "ok"
    brain.outbox.register("tg", fake_tg)
    brain.outbox.pause = 0
    import campusbot.jobs as j

    orig = j.now_local
    j.now_local = lambda: at(TODAY, 19, 1)
    try:
        asyncio.run(tb.run_job(bot, {x.name: x for x in jobs.JOBS}["reminder"]))
    finally:
        j.now_local = orig
    assert A.id in sent and B.id in sent
    assert any("exam reminders" in m for _, m in bot.msgs)  # the owner gets a summary


def test_scheduler_tick(brain, monkeypatch):
    from campusbot.telegram_app import TelegramBot

    tb = TelegramBot(brain)
    tb.first_tick = 0
    ran = []

    async def fake_run(bot, job, brain=None):
        ran.append(job.name)
    tb.run_job = fake_run
    monkeypatch.setattr(jobs, "now_local", lambda: at(date(2026, 12, 7), 19, 10))
    real_sleep = asyncio.sleep

    async def stop_after_first(n):
        if n == tb.tick:
            raise asyncio.CancelledError
        await real_sleep(0)
    monkeypatch.setattr(asyncio, "sleep", stop_after_first)
    app = type("App", (), {"bot": None})()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(tb.scheduler(app))
    # Monday 19:10 (busremind's window is over; brief is mornings only; feecheck is Wed/Sat; feereport Saturday)
    assert sorted(ran) == ["backup", "calendar", "feeafter", "feeask", "feeremind", "holidayask", "reminder", "report"]
    assert brain.store.get_setting("job_runs")["reminder"] == "2026-12-07"


def test_restore_over_the_same_database_with_force(brain, store, today):
    """Also runs on Postgres in CI (resets the id counters there)."""
    setup_world(brain)
    data = store.backup()
    before = [(d.id, d.title) for d in store.all_docs()]
    counts = store.restore(data, force=True)
    assert counts["docs"] == 2 and [(d.id, d.title) for d in store.all_docs()] == before
    new = store.add_doc(file_id="x", file_unique_id="ux", kind="document", file_name="", mime="", size=1,
                        title="next", category="notes", tags="", body="", uploaded_by=1)
    assert new.id > max(i for i, _ in before)
    assert "Computer Networks" in alltext(brain.myexams(A))
