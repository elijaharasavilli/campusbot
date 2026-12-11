"""v3.4: the college bus — stops, the daily sheet, cropped proof, corrections, holidays."""

import asyncio
import io
from datetime import date, datetime, timedelta

import pytest
from conftest import ADMIN, alltext, make_file

from campusbot import bus
from campusbot.core import RunJob, User

TODAY = date(2026, 12, 10)  # a Thursday
A, B, C, STAFF = User(20, "Asha"), User(21, "Bala"), User(22, "Chitra"), User(23, "Teacher")

SHEET = [  # (sno, destination, stops, bus) like the real sheet
    (1, "THIRUVALLUR", ["POONAMALLEE", "KATTUPAKKAM", "PORUR", "RAMAPURAM", "BUTT ROAD"], "1"),
    (2, "PORUR", ["PORUR", "RAMAPURAM", "BUTT ROAD", "ALANDUR COURT", "THILLI GANGA NAGAR"], "1A"),
    (3, "ENNORE", ["ERNAVUR", "TOLL GATE", "BESANT NAGAR", "THIRUVANMIYUR DEPOT", "SHOLINGANALLUR TOLL"], "11A"),
    (4, "PERUNGUDI", ["THORAIPAKKAM JAIN COLLEGE", "METTUKUPPAM STOP", "PTC", "PONNIYAMAN KOVIL", "SATHYABAMA"], "43"),
]


def sheet_image(n_rows=4, header=True) -> bytes:
    """A clean table picture like the college's sheet: light grey lines between rows."""
    from PIL import Image, ImageDraw

    heights = [60, 140, 90, 120, 100, 80][:n_rows]
    top = 80 if header else 0
    h = top + sum(heights) + 20
    img = Image.new("RGB", (1200, h), "white")
    d = ImageDraw.Draw(img)
    y = 0
    if header:
        d.line([(0, 40), (1199, 40)], fill=(216, 216, 216))
        y = 40
        d.text((20, 50), "S.No DESTINATION ROUTE BUS NUMBER", fill="black")
        y = 80
    d.line([(0, y), (1199, y)], fill=(216, 216, 216))
    for i, hh in enumerate(heights):
        d.text((20, y + hh // 2), f"{i + 1}  ROW {i + 1}  PORUR, RAMAPURAM", fill="black")
        y += hh
        d.line([(0, y), (1199, y)], fill=(216, 216, 216))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


class SheetAI:
    """Fake Gemini: 'reads' the sheet."""

    def __init__(self, rows=SHEET, day="2026-12-10", boxes=False):
        self.rows, self.day, self.boxes, self.calls = rows, day, boxes, 0
        self.can_ocr = True

    def vision_json(self, data, mime, prompt):
        self.calls += 1
        return {"date": self.day, "drop_time": "03:20 PM",
                "rows": [{"sno": s, "destination": d, "stops": st, "bus": b} for s, d, st, b in self.rows]}

    def chat_json(self, system, user):
        return None


@pytest.fixture
def world(brain, monkeypatch):
    import campusbot.core as core
    import campusbot.finder as finder

    monkeypatch.setattr(core, "local_today", lambda: TODAY)
    monkeypatch.setattr(finder, "local_today", lambda: TODAY)
    brain.ai = SheetAI()
    for u, stops in ((A, "Porur"), (B, "Sholinganallur"), (C, ""), (STAFF, "Ponniamman Koil")):
        brain.store.touch_user(u.id, u.name, "")
        brain.store.set_profile(u.id, bus_stops=stops, lang="ta" if u is A else "en")
    return brain


def post_sheet(brain, user=ADMIN, uid="S1", data=None):
    return brain.upload(user, make_file(f"{uid}.jpg", kind="photo", uid=uid), "Bus routes #bus", "", False,
                        data or sheet_image())


def later(seconds=60):
    from datetime import UTC

    return datetime.now(UTC) + timedelta(seconds=seconds)


# ------------------------------------------------------------------ names and matching
def test_stop_matching():
    assert bus.matches("Porur", "PORUR") and bus.matches("porur junction", "PORUR")
    assert bus.matches("Sholinganallur", "SHOLINGANALLUR BUS STOP")
    assert bus.matches("Ponniamman Koil", "PONNIYAMAN KOVIL")  # typo + spelling
    assert bus.matches("K.K. Nagar", "KK NAGAR")
    assert not bus.matches("Nagar", "ANNA NAGAR") and not bus.matches("Porur", "PALLAVARAM")
    rows = [{"sno": s, "destination": d, "stops": st, "bus": b} for s, d, st, b in SHEET]
    assert bus.buses_label(bus.find_buses(["Porur"], rows)) == "1A,1"  # the Porur bus first  # a stop on two buses


def test_crop_rows_from_table_lines():
    data = sheet_image(4)
    rows = [{"sno": i, "destination": "X", "stops": [], "bus": str(i), "box": []} for i in range(1, 5)]
    bus.place_rows(data, rows)
    from PIL import Image

    h = Image.open(io.BytesIO(data)).height
    heights = [round((r["box"][1] - r["box"][0]) * h) for r in rows]
    assert [abs(x - y) <= 8 for x, y in zip(heights, [60, 140, 90, 120], strict=True)] == [True] * 4
    piece = bus.crop(data, rows[1]["box"])
    assert piece and Image.open(io.BytesIO(piece)).height == pytest.approx(146, abs=8)
    assert bus.crop(data, []) is None and bus.crop(b"not a picture", [0.1, 0.2]) is None


def test_read_page_cleans_ai_output():
    class AI:
        def vision_json(self, *a):
            return {"date": "2026-12-10", "rows": [{"sno": "2", "destination": " PORUR ", "stops": "PORUR, BUTT ROAD",
                                                    "bus": "1a.", "box": [100, 0, 200, 1000]},
                                                   {"sno": 3, "destination": "", "bus": "2"}, "junk"]}

    page = bus.read_page(AI(), b"x", "image/jpeg", TODAY)
    assert page.date == "2026-12-10" and page.rows == [{"sno": 2, "destination": "PORUR", "stops": ["PORUR", "BUTT ROAD"],
                                                         "bus": "1A", "box": [0.1, 0.2]}]
    assert bus.read_page(type("N", (), {"vision_json": lambda *a: None})(), b"x", "", TODAY) is None


# ------------------------------------------------------------------ the daily sheet
def test_sheet_goes_out_to_each_person(world):
    card = post_sheet(world)
    assert "4</b> routes" in alltext(card) and "about a minute" in alltext(card)
    assert world.store.all_docs()[0].category == "bus"
    assert bus.prepare(world, TODAY)[0] == []  # the album may still be arriving
    items, posters, summary = bus.prepare(world, TODAY, now=later())
    msgs = {uid: (text, photo) for uid, text, photo in items}
    assert posters == [ADMIN.id] and "4 routes" in summary
    a_text, a_photo = msgs[A.id]
    assert "பஸ் 1A</b>" in a_text and "பஸ் 1 " in a_text  # Porur route first, also Bus 1 and a_photo.file_id == "FILE" + a_photo.file_id[4:]
    assert len(a_photo.box) == 2  # their row, cut out of the photo
    assert "Bus 11A" in msgs[B.id][0] and "Bus 43" in msgs[STAFF.id][0]  # staff get theirs too
    assert C.id not in msgs  # no stop set
    assert bus.prepare(world, TODAY, now=later())[0] == []  # sent once


def test_changed_since_yesterday_and_corrections(world):
    world.store.bus_sent_set([(A.id, (TODAY - timedelta(days=1)).isoformat(), "2")])
    post_sheet(world)
    items, _, _ = bus.prepare(world, TODAY, now=later())
    assert "நேற்று: பஸ் 2" in dict((u, t) for u, t, _ in items)[A.id]  # "Changed! Yesterday: Bus 2"
    # a corrected photo for the same day: only people whose bus changed hear about it
    world.ai = SheetAI(rows=[(3, "ENNORE", ["ERNAVUR", "SHOLINGANALLUR TOLL"], "12")])
    post_sheet(world, uid="S2")
    items, _, summary = bus.prepare(world, TODAY, now=later())
    assert [u for u, _, _ in items] == [B.id]
    assert "Correction" in summary and "🔁" in items[0][1]
    assert "Bus 12" in items[0][1]


def test_old_sheet_is_held_and_can_be_forced(world):
    world.ai = SheetAI(day="2026-12-01")
    post_sheet(world)
    items, posters, summary = bus.prepare(world, TODAY, now=later())
    assert items == [] and "did NOT send" in summary and posters == [ADMIN.id]
    assert bus.prepare(world, TODAY, now=later())[2] == ""  # held, not re-sent automatically
    items, _, _ = bus.prepare(world, TODAY, force=True)
    assert len(items) == 3


def test_hold_and_send_now_buttons(world):
    post_sheet(world)
    assert isinstance(world.button(ADMIN, "bus:send")[1], RunJob)
    world.button(ADMIN, "bus:hold")
    assert bus.prepare(world, TODAY, now=later())[0] == []
    assert len(bus.prepare(world, TODAY, force=True)[0]) == 3


def test_not_a_sheet_and_no_ai(world):
    world.ai = SheetAI(rows=[])
    assert "couldn't read" in alltext(post_sheet(world))
    assert "as <b>photos</b>" in alltext(world.upload(ADMIN, make_file("x.pdf"), "routes #bus", "", False, None))


# ------------------------------------------------------------------ students
def test_setup_after_section_and_picking_stops(world):
    post_sheet(world)
    bus.prepare(world, TODAY, now=later())
    new = User(40, "New")
    world.text(new, "24JUCS301")
    out = world.button(new, "sec:A")
    assert "college bus" in alltext(out).lower() or "பஸ்" in alltext(out)
    pick = world.text(new, "poru")
    assert "Porur" in str(pick[0].buttons) and "sx" in str(pick[0].buttons)
    world.button(new, "bs:Porur")
    world.text(new, "sholing")  # second stop: pick from the list
    world.button(new, "bs:Sholinganallur Toll")
    assert world.store.profile(new.id).stops == ["Porur", "Sholinganallur Toll"]
    world.button(new, "bsd")
    assert new.id not in world.pending_bus
    today = alltext(world.mybus(new))
    assert "Bus 1A</b>" in today and "11A" in today


def test_a_search_is_not_taken_as_a_stop(world, upload):
    upload("CN question bank #qb", body="sliding window")
    new = User(41, "New")
    world.text(new, "24JUCS302")
    world.button(new, "sec:B")
    out = world.text(new, "cn qb")
    assert "CN question bank" in alltext(out)  # the file, not a bus-stop question
    out = world.text(new, "Pallavaram")  # nothing known: ask, don't save silently
    assert "Save as my bus stop" in str(out[0].buttons)
    assert "CN" not in "".join(world.store.profile(new.id).stops)


def test_no_bus_and_bus_words(world):
    world.button(C, "bsx")
    assert world.store.profile(C.id).bus_stops == "-"
    assert "no college bus" in alltext(world.text(C, "bus")).lower()
    assert "isn't posted yet" in alltext(world.text(A, "bus")) or "இன்னும்" in alltext(world.text(A, "bus"))
    assert "Porur" in alltext(world.text(B, "🚌 My bus")) or "Sholinganallur" in alltext(world.text(B, "🚌 My bus"))


def test_stop_not_on_todays_sheet_suggests_nearest(world):
    world.store.save_bus_rows((TODAY - timedelta(days=1)).isoformat(), [
        {"sno": 9, "destination": "GUINDY", "stops": ["SAIDAPET", "GUINDY", "ALANDUR COURT"], "bus": "9"}])
    world.store.set_profile(A.id, bus_stops="Guindy")
    post_sheet(world)
    items, _, _ = bus.prepare(world, TODAY, now=later())
    msg = dict((u, t) for u, t, _ in items)[A.id]
    assert "Guindy" in msg and "1A (Alandur Court)" in msg  # Alandur Court is next to Guindy on Bus 1A today


# ------------------------------------------------------------------ holidays
def test_friday_sheet_asks_about_saturday(world, monkeypatch):
    world.ai = SheetAI(day="2026-12-11")  # a Friday
    out = post_sheet(world)
    assert "Saturday" in alltext(out) and "busday:college:2026-12-12" in str(out[-1].buttons)
    world.button(ADMIN, "busday:college:2026-12-12")
    assert bus.is_college_day(world.store, date(2026, 12, 12))
    assert not bus.is_college_day(world.store, date(2026, 12, 13))  # Sunday
    assert not bus.is_college_day(world.store, date(2026, 12, 19))  # an unanswered Saturday


def test_nobus_asks_how_many_days(world):
    out = world.command(ADMIN, "nobus", "")
    assert "How many days" in alltext(out) and "nobus:5:2026-12-10" in str(out[0].buttons)
    done = alltext(world.button(ADMIN, "nobus:5:2026-12-10"))
    assert "5 day(s)" in done and "Tue 15 Dec" in done  # 10-14 off, back Tuesday
    assert "Tue 15 Dec" in alltext(world.text(A, "bus"))
    assert bus.no_sheet_reminder(world, TODAY) == []
    assert "3 day(s)" in alltext(world.command(ADMIN, "nobus", "3 days"))
    assert "Fri 18 Dec" in alltext(world.command(ADMIN, "nobus", "18.12"))


def test_no_sheet_reminder_only_on_college_days_in_term(world):
    assert bus.no_sheet_reminder(world, TODAY) == []  # no sheets for a week: vacation, don't nag
    world.store.save_bus_rows((TODAY - timedelta(days=1)).isoformat(),
                              [{"sno": 1, "destination": "X", "stops": [], "bus": "1"}])
    rem = bus.no_sheet_reminder(world, TODAY)
    assert [u for u, _, _ in rem] == [ADMIN.id] and "/nobus" in rem[0][1]
    assert bus.no_sheet_reminder(world, date(2026, 12, 13)) == []  # Sunday
    post_sheet(world)
    assert bus.no_sheet_reminder(world, TODAY) == []  # posted (still pending is enough)


def test_day_before_public_holiday_question(world):
    q = bus.holiday_question(world, date(2026, 12, 24))
    assert q == ([ADMIN.id], "2026-12-25", "Christmas")
    world.button(ADMIN, "busday:holiday:2026-12-25")
    assert bus.holiday_question(world, date(2026, 12, 24)) is None  # answered
    assert bus.holiday_question(world, TODAY) is None


# ------------------------------------------------------------------ Telegram delivery of the cropped proof
class PhotoBot:
    def __init__(self, sheet):
        self.sheet, self.photos, self.downloads, self.msgs = sheet, [], 0, []

    async def get_file(self, file_id):
        self.downloads += 1

        async def dl():
            return bytearray(self.sheet)
        return type("F", (), {"download_as_bytearray": staticmethod(dl)})()

    async def send_photo(self, uid, photo, caption, parse_mode):
        self.photos.append((uid, photo, caption))
        n = len(self.photos)
        size = type("P", (), {"file_id": f"CROP{n}"})()
        return type("M", (), {"photo": [size]})()

    async def send_message(self, uid, text, **kw):
        self.msgs.append((uid, text))


def test_telegram_sends_cropped_rows_and_reuses_them(world):
    from campusbot.telegram_app import TelegramBot

    post_sheet(world)
    tb, bot = TelegramBot(world), PhotoBot(sheet_image())
    sent = asyncio.run(_send_all(tb, bot))
    assert sent >= 3
    first = [p for u, p, _ in bot.photos if u == A.id][0]
    assert isinstance(first, bytes) and first[:2] == b"\xff\xd8"  # a cut-out JPEG, not the whole sheet's file id
    assert bot.downloads == 1  # the sheet photo is downloaded once for everyone
    assert any("Bus sheet" in m for _, m in bot.msgs)  # the admin gets the summary
    # a person on the same row later gets the cached Telegram copy
    asyncio.run(tb.send_bus_photo(bot, 99, "x", bus.BusPhoto(first_photo_id(world), tuple(row_box(world, 2)))))
    assert bot.photos[-1][1] in {f"CROP{i}" for i in range(1, 10)}


def test_full_photo_when_cropping_is_impossible(world):
    from campusbot.telegram_app import TelegramBot

    tb, bot = TelegramBot(world), PhotoBot(b"not an image")
    asyncio.run(tb.send_bus_photo(bot, 5, "x", bus.BusPhoto("SHEET", (0.1, 0.2))))
    assert bot.photos[0][1] == "SHEET"


async def _send_all(tb, bot):
    import campusbot.jobs as jobs

    orig = jobs.now_local
    jobs.now_local = lambda: datetime.combine(TODAY, datetime.min.time()).astimezone()
    try:
        await tb.send_bus(bot, force=True)
    finally:
        jobs.now_local = orig
    return len(bot.photos)


def first_photo_id(world):
    return world.store.bus_rows(TODAY.isoformat())[0]["file_id"]


def row_box(world, sno):
    return [r for r in world.store.bus_rows(TODAY.isoformat()) if r["sno"] == sno][0]["box"]


def test_telegram_photo_with_bus_caption_is_read_as_a_sheet(world):
    """The real adapter path: photo download -> table reading (no plain OCR) -> card with Send/Hold."""
    from types import SimpleNamespace

    from test_telegram_adapter import FileBot, make_context, make_update

    from campusbot.telegram_app import TelegramBot

    photo = [SimpleNamespace(file_id="PH1", file_unique_id="PU1", file_size=5000)]
    msg = SimpleNamespace(text=None, document=None, photo=photo, video=None, audio=None, caption="Today's bus #bus",
                          media_group_id=None)
    up = make_update(user_id=ADMIN.id)
    up.effective_message = msg
    tb, bot = TelegramBot(world), FileBot(sheet_image())
    world.ai.ocr = lambda *a: pytest.fail("a #bus photo must not go through plain OCR")
    ctx = make_context(bot)
    asyncio.run(tb.on_file(up, ctx))
    for task in ctx.tasks:  # background indexing isn't part of this test
        task.close()
    card = [k for k in bot.sent if k[0] == "message"][-1][2]
    assert "4</b> routes" in card["text"] and "bus:send" in str(card.get("reply_markup"))
    assert tb.last_data == {}  # nothing left behind
    assert world.store.bus_pages()[0]["rows"][0]["box"]  # rows were placed for cropping
