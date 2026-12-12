"""End to end: the REAL bot (python-telegram-bot polling, real handlers, real database) talks to a fake
Telegram server. This catches what unit tests can't: wrong API usage, bad HTML, too-long messages,
button data limits, and handlers that never answer."""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import threading
from dataclasses import replace

import pytest
from fake_telegram import BOT_USERNAME, FakeTelegram
from fakes import FakeAI
from test_extract import make_pdf

from campusbot.core import Brain
from campusbot.telegram_app import TelegramBot

ADMIN_ID, STUDENT_ID, STUDENT2_ID = 1, 2, 3
GROUP = -100500


class ErrorCatcher(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []

    def emit(self, record):
        self.records.append(self.format(record))


@contextlib.contextmanager
def running_bot(brain: Brain, fake: FakeTelegram):
    """Start the real Application in polling mode in a background thread."""
    tb = TelegramBot(brain)
    app = tb.build()
    stop = threading.Event()
    ready = threading.Event()
    failure: list[BaseException] = []

    async def main():
        await app.initialize()
        if app.post_init:
            await app.post_init(app)
        await app.start()
        await app.updater.start_polling(poll_interval=0.05, timeout=1, drop_pending_updates=False)
        ready.set()
        while not stop.is_set():
            await asyncio.sleep(0.05)
        await app.updater.stop()
        await app.stop()
        await app.shutdown()

    def runner():
        try:
            asyncio.run(main())
        except BaseException as e:  # noqa: BLE001
            failure.append(e)
            ready.set()

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    assert ready.wait(15), "bot did not start"
    if failure:
        raise failure[0]
    try:
        yield
    finally:
        stop.set()
        t.join(15)


@pytest.fixture
def world(settings, store):
    fake = FakeTelegram().start()
    s = replace(settings, telegram_api=fake.url, bot_username="", page_size=8)
    brain = Brain(s, store, FakeAI(embed=True, ocr_text="ROOM 301\n21A91A0611 21A91A0612"))
    catcher = ErrorCatcher()
    logging.getLogger().addHandler(catcher)
    try:
        with running_bot(brain, fake):
            yield fake, brain
    finally:
        logging.getLogger().removeHandler(catcher)
        fake.stop()
    assert not fake.errors, fake.errors
    assert not catcher.records, catcher.records


def to(chat):
    return lambda s: s.chat_id == chat


def test_full_student_and_admin_journey(world):
    fake, brain = world

    # the bot registered its command menu and learned its username (for share links)
    assert fake.commands and brain.s.bot_username == BOT_USERNAME

    # a student starts the bot: welcome + persistent menu + profile prompt
    fake.text(STUDENT_ID, "/start")
    welcome = fake.wait(lambda s: s.chat_id == STUDENT_ID and "Welcome" in s.text)
    assert welcome.keyboard and "You are an admin" not in welcome.text
    fake.wait(lambda s: s.chat_id == STUDENT_ID and "ID number" in s.text)

    # one-time setup: the student types their ID -> branch and year come from it, then a section button
    fake.text(STUDENT_ID, "24jucs224")
    fake.wait(lambda s: s.chat_id == STUDENT_ID and "24JUCS224" in s.text)
    fake.wait(lambda s: s.chat_id == STUDENT_ID and any(b.get("callback_data") == "sec:A" for b in s.buttons))
    fake.press(STUDENT_ID, "sec:A")
    fake.wait(lambda s: s.method == "answerCallbackQuery")
    end = __import__("time").monotonic() + 5
    while brain.store.profile(STUDENT_ID).section != "A" and __import__("time").monotonic() < end:
        __import__("time").sleep(0.05)
    p = brain.store.profile(STUDENT_ID)
    assert (p.student_id, p.branch, p.section) == ("24JUCS224", "CSE", "A")

    # the student turns on alerts for question banks
    fake.press(STUDENT_ID, "sub:qb")
    fake.wait(lambda s: s.method == "editMessageText" and "Alerts" in s.text)

    # the admin uploads a real PDF: the bot downloads it, reads the text and shows the card with a share link
    pdf = make_pdf(["Computer Networks question bank", "Sliding window protocol", "Unit 1 OSI model"])
    fake.document(ADMIN_ID, pdf, "cn_qb.pdf", "CN question bank unit 1-5 #qb #cse #sem5")
    card = fake.wait(lambda s: s.chat_id == ADMIN_ID and "✅ Saved" in s.text)
    assert "characters of text found inside" in card.text
    assert f"https://t.me/{BOT_USERNAME}?start=d1" in card.text

    # admin sends it to subscribers -> the CSE student gets the document
    fake.press(ADMIN_ID, "a:send:1")
    got = fake.wait(lambda s: s.method == "sendDocument" and s.chat_id == STUDENT_ID)
    assert "New" in got.text
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "Delivered to 1 user" in s.text)

    # the student searches: one clear match -> the file is sent straight away
    fake.text(STUDENT_ID, "cn qb")
    sent = fake.wait(lambda s: s.method == "sendDocument" and s.chat_id == STUDENT_ID and ("Not this" in str(s.buttons) or "Wrong file" in str(s.buttons)))
    assert sent.params["document"] == "DOC1"

    # text inside the PDF is searchable
    fake.text(STUDENT2_ID, "sliding window")
    fake.wait(lambda s: s.chat_id == STUDENT2_ID and s.method == "sendDocument")

    # a share link opens the file
    fake.text(STUDENT2_ID, "/start d1")
    fake.wait(lambda s: s.chat_id == STUDENT2_ID and s.method == "sendDocument" and "CN question bank" in s.text)

    # Ask mode without a chat model -> clear message (no crash)
    fake.text(STUDENT2_ID, "/ask what is the sliding window protocol")
    fake.wait(lambda s: s.chat_id == STUDENT2_ID and "Ask mode isn't switched on" in s.text)

    # nothing found -> friendly message
    fake.text(STUDENT2_ID, "quantum chromodynamics")
    fake.wait(lambda s: s.chat_id == STUDENT2_ID and "isn't uploaded yet" in s.text)


def test_photo_ocr_seat_lookup_versions_and_admin_tools(world):
    fake, brain = world
    # an admin sends a PHOTO of a seating plan: AI reads it, then a roll number finds the room
    fake.photo(ADMIN_ID, b"\xff\xd8fake-jpeg-bytes", "Mid-2 seating block C #seating")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "Reading its text" in s.text)
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "read by AI from the image" in s.text)
    fake.text(STUDENT_ID, "21A91A0612")
    seat = fake.wait(lambda s: s.chat_id == STUDENT_ID and "Room 301" in s.text)
    assert "21A91A0612" in seat.text

    # a new version of a timetable retires the old one
    fake.document(ADMIN_ID, make_pdf(["old dates"]), "tt.pdf", "Mid-2 timetable #tt")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "Mid-2 timetable" in s.text and "Saved" in s.text)
    fake.document(ADMIN_ID, make_pdf(["new dates"]), "tt2.pdf", "Mid-2 timetable #tt")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "Replaces #2" in s.text)

    # alias + admin commands answer with valid HTML
    for cmd, expect in (("/alias cd computer design", "now means"), ("/aliases", "Short forms"),
                        ("/stats", "CampusBot stats"), ("/missing", "No failed searches"),
                        ("/recent", "Last 10 files"), ("/aistatus", "AI status"), ("/adminhelp", "Admin guide"),
                        ("/admins", "Owners")):
        fake.text(ADMIN_ID, cmd)
        fake.wait(lambda s, e=expect: s.chat_id == ADMIN_ID and e in s.text)

    # a student can't use admin commands
    fake.text(STUDENT_ID, "/stats")
    fake.wait(lambda s: s.chat_id == STUDENT_ID and "admins only" in s.text)

    # student view
    fake.text(ADMIN_ID, "/studentview")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "Student view is ON" in s.text)
    fake.text(ADMIN_ID, "/studentview")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "Back to admin view" in s.text)


def test_groups_lists_paging_and_odd_input(world):
    fake, brain = world
    for i in range(10):
        fake.document(ADMIN_ID, make_pdf([f"dbms unit {i}"]), f"dbms{i}.pdf", f"DBMS unit {i + 1} notes #notes")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "DBMS unit 10 notes" in s.text)
    import time as _t
    end = _t.monotonic() + 10
    while brain.store.count_in() < 10 and _t.monotonic() < end:  # uploads are handled in parallel
        _t.sleep(0.05)
    assert brain.store.count_in() == 10

    # a list with paging; the next page edits the same message
    fake.text(STUDENT_ID, "dbms notes")
    lst = fake.wait(lambda s: s.chat_id == STUDENT_ID and "10</b> file(s)" in s.text)
    assert any(b.get("callback_data") == "s:1" for b in lst.buttons)
    fake.press(STUDENT_ID, "s:1")
    fake.wait(lambda s: s.method == "editMessageText" and "page 2/2" in s.text)

    # categories and latest from the menu
    fake.text(STUDENT_ID, "📒 Notes")
    fake.wait(lambda s: s.chat_id == STUDENT_ID and "Notes  ·  10 files" in s.text)
    fake.text(STUDENT_ID, "🆕 Latest")
    fake.wait(lambda s: s.chat_id == STUDENT_ID and "Newest files" in s.text)

    # in a class group: plain chat is ignored, /find works
    m = fake.mark()
    fake.text(STUDENT_ID, "hello everyone", chat_id=GROUP)
    fake.text(STUDENT_ID, "/find dbms unit 3", chat_id=GROUP)
    got = fake.wait(lambda s: s.chat_id == GROUP)
    assert all(s.chat_id != GROUP or "hello" not in s.text for s in fake.since(m))
    assert got.method in ("sendDocument", "sendMessage")

    # strange input never breaks the bot
    for weird in ("<b>hack</b>", "&&&", "a", "x" * 3000, "🔥🔥", "/start d999999", "/start garbage"):
        m = fake.mark()
        fake.text(STUDENT2_ID, weird)
        fake.wait(lambda s: s.chat_id == STUDENT2_ID, timeout=8)
    fake.press(STUDENT2_ID, "zzz:1")
    fake.wait(lambda s: s.method == "answerCallbackQuery" and "out of date" in str(s.params.get("text")))

    # a student sending a file in private gets a polite answer; nothing is saved
    fake.document(STUDENT_ID, b"hello", "mine.txt", "my notes", mime="text/plain")
    fake.wait(lambda s: s.chat_id == STUDENT_ID and "Only class reps" in s.text)
    assert brain.store.count_in() == 10


def test_album_upload_reuses_caption(world):
    fake, brain = world
    for i in range(3):
        fake.document(ADMIN_ID, make_pdf([f"page {i}"]), f"os{i}.pdf", "OS lab manual #lab" if i == 0 else "",
                      group="album1")
    fake.wait(lambda s: s.chat_id == ADMIN_ID and "#3" in s.text and "Saved" in s.text)
    titles = sorted(d.title for d in brain.store.all_docs())
    assert titles.count("OS lab manual") >= 1
    assert all(d.category == "lab" for d in brain.store.all_docs())


def test_io_helpers_are_importable():
    assert io and replace  # keep imports used


def test_webhook_mode_end_to_end(settings, store):
    """Cloud mode: Telegram posts updates to our web server; the bot answers through the Bot API."""
    import socket

    import httpx

    from campusbot.telegram_app import run_webhook, webhook_secret

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    fake = FakeTelegram().start()
    s = replace(settings, webhook_url="https://campusbot.example.com", port=port, telegram_api=fake.url,
                jobs_enabled=True)
    brain = Brain(s, store, FakeAI(embed=False))
    threading.Thread(target=run_webhook, args=(brain,), daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/health").status_code == 200:
                break
        except httpx.HTTPError:
            import time
            time.sleep(0.1)
    secret = webhook_secret(s)
    update = {"update_id": 1, "message": {"message_id": 1, "date": 0, "chat": {"id": 5, "type": "private"},
              "from": {"id": 5, "is_bot": False, "first_name": "R"}, "text": "/start",
              "entities": [{"type": "bot_command", "offset": 0, "length": 6}]}}
    assert httpx.post(f"{base}/telegram/{secret[:16]}", json=update).status_code == 403  # no secret header
    r = httpx.post(f"{base}/telegram/{secret[:16]}", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": secret})
    assert r.status_code == 200
    fake.wait(lambda m: m.chat_id == 5 and "Welcome" in m.text)
    # the owner pastes two commands in one message, as copied from a chat (with a no-break space)
    text = "/deptcode CS CSE, AIDS\u00a0ADS, AIML AML, CYS CSE, EC ECE\n/sections A B C D"
    owner = {"update_id": 2, "message": {"message_id": 2, "date": 0, "chat": {"id": 1, "type": "private"},
             "from": {"id": 1, "is_bot": False, "first_name": "E"}, "text": text,
             "entities": [{"type": "bot_command", "offset": 0, "length": 9},
                          {"type": "bot_command", "offset": text.index("/sections"), "length": 9}]}}
    httpx.post(f"{base}/telegram/{secret[:16]}", json=owner, headers={"X-Telegram-Bot-Api-Secret-Token": secret})
    fake.wait(lambda m: m.chat_id == 1 and "Department codes saved" in m.text and "EC</b> → <b>ECE" in m.text)
    fake.wait(lambda m: m.chat_id == 1 and "A B C D" in m.text.replace(",", ""))
    assert brain.store.get_setting("dept_codes")["AIDS"] == "ADS"
    # start-up work runs in cloud mode too: the command menu is set (and the scheduler is started)
    import time as _t
    for _ in range(100):
        if fake.commands:
            break
        _t.sleep(0.05)
    assert fake.commands and "myexams" in str(fake.commands[0])
    assert httpx.get(base + "/health").json()["ok"] is True
    assert not fake.errors
    fake.stop()


def test_many_colleges_end_to_end(settings, store):
    """v4 through the real Telegram app: a stranger is asked to join, the owner makes a student link and its QR
    poster (a real sendPhoto), and the stranger joins by typing the code."""
    import re

    from campusbot.hub import Hub

    fake = FakeTelegram().start()
    s = replace(settings, telegram_api=fake.url, bot_username="", page_size=8)
    hub = Hub(s, store, FakeAI(embed=True))
    catcher = ErrorCatcher()
    logging.getLogger().addHandler(catcher)
    try:
        with running_bot(hub, fake):
            fake.text(STUDENT_ID, "/start")
            fake.wait(lambda m: m.chat_id == STUDENT_ID and "join your college" in m.text.lower())
            fake.text(ADMIN_ID, "/invite student")
            fake.wait(lambda m: m.chat_id == ADMIN_ID and any(b.get("callback_data") == "iv:b:_all" for b in m.buttons))
            fake.press(ADMIN_ID, "iv:b:_all")
            link = fake.wait(lambda m: m.chat_id == ADMIN_ID and "Student join link" in m.text)
            code = re.search(r"join ([A-Z0-9]{8})", link.text).group(1)
            fake.text(ADMIN_ID, "/joinposter")
            poster = fake.wait(lambda m: m.method == "sendPhoto" and m.chat_id == ADMIN_ID)
            assert "Join poster" in poster.text
            fake.text(STUDENT_ID, f"join {code}")
            fake.wait(lambda m: m.chat_id == STUDENT_ID and "Welcome" in m.text)
            fake.wait(lambda m: m.chat_id == STUDENT_ID and "ID number" in m.text)
    finally:
        logging.getLogger().removeHandler(catcher)
        fake.stop()
    assert hub.college_of(STUDENT_ID) == 1
    assert not fake.errors, fake.errors
    assert not catcher.records, catcher.records
