"""The college bus: every student gets their own bus number each day.

Bus numbers change every day, a student's drop point doesn't. So the bot keeps each person's stop(s) and, when an
admin posts the day's route sheet (photos with #bus), it reads the table with AI, finds the bus for every stop and
sends each person their bus with a cropped picture of their row as proof.

  student  sets their stop once (asked after their ID; /mybus to change; several stops allowed; or "no bus")
  admin    posts the sheet photos with #bus -> ~40 s later (when the album is complete) everyone gets their bus
           a later photo for the same day = a correction: only people whose bus changed get a message
  Friday   the bot asks the admin whether Saturday is a college day; /nobus marks holidays (asks how many days)
  14:30    if no sheet is posted on a college day, admins are reminded (never on Sundays/holidays/vacations)
  17:00    the day before a public holiday, admins are asked whether college is closed
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from rapidfuzz import fuzz

AUTO_SEND_AFTER = 40  # seconds after the last photo of an album before sending (all pages read by then)

SHEET_PROMPT = """This is a photo of a page of a college bus route sheet (a table: S.No, destination, route, bus number).
Reply ONLY with JSON:
{"date": "YYYY-MM-DD" or null, "drop_time": "03:20 PM" or null,
 "rows": [{"sno": <S.No as a number>, "destination": "<destination>", "stops": ["<stop>", ...],
           "bus": "<bus number exactly as printed, like 11A>", "box": [ymin, xmin, ymax, xmax]}]}
Dates on the sheet are day-first (10/12/2026 = 10 December 2026). Include every row on the page, top to bottom.
Copy names exactly as printed; split the route on commas. "box" is the row's position in the photo, 0-1000."""

# Tamil Nadu public holidays (G.O. for 2027; 2026's remaining ones). The bot asks admins the day before each.
PUBLIC_HOLIDAYS = {
    "2026-12-25": "Christmas",
    "2027-01-01": "New Year's Day", "2027-01-15": "Pongal", "2027-01-16": "Thiruvalluvar Day",
    "2027-01-17": "Uzhavar Thirunal", "2027-01-22": "Thaipusam", "2027-01-26": "Republic Day",
    "2027-03-10": "Ramzan (Eid ul-Fitr)", "2027-03-26": "Good Friday", "2027-04-07": "Telugu New Year",
    "2027-04-14": "Tamil New Year / Ambedkar Jayanti", "2027-04-19": "Mahavir Jayanti", "2027-05-01": "May Day",
    "2027-05-17": "Bakrid", "2027-06-15": "Muharram", "2027-08-15": "Independence Day",
    "2027-08-25": "Krishna Jayanthi", "2027-09-04": "Vinayakar Chathurthi", "2027-10-02": "Gandhi Jayanthi",
    "2027-10-08": "Ayudha Pooja", "2027-10-09": "Vijayadasami", "2027-10-28": "Deepavali",
    "2027-12-25": "Christmas",
}

GENERIC = {"NAGAR", "ROAD", "STOP", "BUS", "KOIL", "KOVIL", "STATION", "COLLEGE", "HOSPITAL", "SIGNAL", "SCHOOL",
           "BRIDGE", "MARKET", "THEATRE", "THEATER", "OFFICE", "CHURCH", "BUS STOP", "TOLL", "GATE", "COLONY"}
BUS_WORDS = {"BUS", "MY BUS", "BUS NUMBER", "BUS NO", "WHICH BUS", "TODAY BUS", "BUS TODAY", "பஸ்", "பேருந்து",
             "బస్", "బస్సు", "बस", "मेरी बस"}


# --------------------------------------------------------------------------- names and matching
def norm(s: str) -> str:
    s = (s or "").upper().replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def key(s: str) -> str:
    return norm(s).replace(" ", "")


def pretty(s: str) -> str:
    return " ".join(w if len(w) <= 2 or not w.isalpha() else w.capitalize() for w in norm(s).split())


def _has_words(big: list[str], small: list[str]) -> bool:
    n = len(small)
    return any(big[i:i + n] == small for i in range(len(big) - n + 1)) if n else False


def matches(stop: str, place: str) -> bool:
    """Is the student's stop this place on a route? Typos and 'BUS STOP' / 'SIGNAL' suffixes are fine."""
    a, b = key(stop), key(place)
    if not a or not b:
        return False
    if a == b:
        return True
    wa, wb = norm(stop).split(), norm(place).split()
    if norm(stop) not in GENERIC and len(a) >= 4 and _has_words(wb, wa):
        return True  # "Sholinganallur" on "SHOLINGANALLUR BUS STOP"
    if norm(place) not in GENERIC and len(b) >= 5 and _has_words(wa, wb):
        return True  # "Porur junction" typed, route says "PORUR"
    return min(len(a), len(b)) >= 5 and fuzz.ratio(a, b) >= 88  # PONNIYAMAN / PONNIAMMAN


def places(row: dict) -> list[str]:
    return [row["destination"], *row["stops"]]


def known_stops(store, today: date) -> list[str]:
    """Every stop name seen on sheets in the last 90 days (the stop list builds itself)."""
    seen: dict[str, str] = {}
    for row in store.bus_rows_between((today - timedelta(days=90)).isoformat(), "9999-12-31"):
        for p in places(row):
            seen.setdefault(key(p), pretty(p))
    return sorted(seen.values())


def suggest(store, text: str, today: date, limit: int = 8) -> list[str]:
    q = norm(text)
    if len(key(q)) < 3:
        return []
    scored = []
    for name in known_stops(store, today):
        n = norm(name)
        if n == q:
            s = 200
        elif n.startswith(q) or matches(q, n):
            s = 150 - len(n) / 100
        else:
            s = max(fuzz.partial_ratio(q, n), fuzz.ratio(q, n))
        if s >= 80:
            scored.append((s, name))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [name for _, name in scored[:limit]]


# --------------------------------------------------------------------------- reading a sheet photo
@dataclass
class Page:
    date: str  # YYYY-MM-DD or ""
    drop_time: str
    rows: list[dict]  # {sno, destination, stops, bus, box: [y0, y1] fractions of the photo height}


def looks_like_sheet(caption: str, text: str) -> bool:
    if re.search(r"(?i)#bus\b", caption or ""):
        return True
    up = (text or "").upper()
    return "BUS NUMBER" in up and "ROUTE" in up and "DESTINATION" in up


def read_page(ai, data: bytes, mime: str, today: date) -> Page | None:
    out = ai.vision_json(data, mime or "image/jpeg", SHEET_PROMPT) if ai is not None else None
    if not isinstance(out, dict) or not isinstance(out.get("rows"), list):
        return None
    day = ""
    try:
        d = date.fromisoformat(str(out.get("date") or "")[:10])
        if abs((d - today).days) <= 60:
            day = d.isoformat()
    except ValueError:
        pass
    rows = []
    for i, r in enumerate(out["rows"]):
        if not isinstance(r, dict):
            continue
        bus = re.sub(r"[^A-Za-z0-9-]", "", str(r.get("bus") or "")).upper()[:12]
        dest = re.sub(r"\s+", " ", str(r.get("destination") or "")).strip()[:120]
        stops = r.get("stops") or []
        if isinstance(stops, str):
            stops = stops.split(",")
        stops = [re.sub(r"\s+", " ", str(x)).strip(" .,") for x in stops if str(x).strip(" .,")][:40]
        if not bus or not dest:
            continue
        try:
            sno = int(r.get("sno"))
        except (TypeError, ValueError):
            sno = 1000 + i
        box = r.get("box")
        y = [box[0] / 1000, box[2] / 1000] if isinstance(box, list) and len(box) == 4 and \
            all(isinstance(v, (int, float)) for v in box) and 0 <= box[0] < box[2] <= 1000 else []
        rows.append({"sno": sno, "destination": dest, "stops": stops, "bus": bus, "box": y})
    if not rows:
        return None
    return Page(day, str(out.get("drop_time") or "")[:20], rows)


def row_bands(data: bytes) -> tuple[int, list[tuple[int, int]]]:
    """Table rows found from the horizontal lines of the sheet: (photo height, [(top, bottom) pixels])."""
    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("L")
    g = np.asarray(img, dtype=np.uint8)
    line_rows = np.where((g < 246).mean(axis=1) > 0.85)[0]  # a table line crosses (almost) the whole width
    groups: list[list[int]] = []
    for y in line_rows:
        if groups and y - groups[-1][-1] <= 3:
            groups[-1].append(int(y))
        else:
            groups.append([int(y)])
    edges = [(gr[0], gr[-1]) for gr in groups]
    bands = [(edges[i][1] + 1, edges[i + 1][0]) for i in range(len(edges) - 1) if edges[i + 1][0] - edges[i][1] > 20]
    return g.shape[0], bands


def place_rows(data: bytes, rows: list[dict]) -> None:
    """Give every row its [top, bottom] (fractions of the height) for cropping: table lines first, AI boxes second."""
    try:
        height, bands = row_bands(data)
    except Exception:  # noqa: BLE001 - not an image we can open: rows keep the AI's boxes (or none)
        return
    if not height:
        return
    boxed = all(r.get("box") for r in rows)
    for i, r in enumerate(rows):
        band = None
        if boxed:  # the band that contains the middle of the AI's box
            mid = (r["box"][0] + r["box"][1]) / 2 * height
            band = next((b for b in bands if b[0] <= mid <= b[1]), None)
        elif len(bands) >= len(rows):  # no AI boxes: the last N bands are the N rows (titles/headers are on top)
            band = bands[len(bands) - len(rows) + i]
        if band:
            r["box"] = [max(0.0, (band[0] - 3) / height), min(1.0, (band[1] + 3) / height)]


def crop(data: bytes, box: list[float]) -> bytes | None:
    """The row as its own small JPEG, or None (then the full photo is sent)."""
    if not box or len(box) != 2 or not 0 <= box[0] < box[1] <= 1:
        return None
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(data)).convert("RGB")
        top, bottom = int(box[0] * img.height), int(box[1] * img.height)
        if bottom - top < 12:
            return None
        out = io.BytesIO()
        img.crop((0, top, img.width, bottom)).save(out, "JPEG", quality=88)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - a picture problem must never stop the bus message itself
        return None


# --------------------------------------------------------------------------- what each person is told
@dataclass(frozen=True)
class BusPhoto:
    """The proof picture for a message: the sheet photo (Telegram file id) and the row to cut out of it."""

    file_id: str
    box: tuple[float, ...] = ()


def find_buses(stops: list[str], rows: list[dict]) -> list[tuple[str, dict]]:
    """[(stop, row)] for every route that passes one of the person's stops (a stop can be on several buses)."""
    out = []
    for stop in stops:
        hits = [row for row in rows if any(matches(stop, p) for p in places(row))]
        hits.sort(key=lambda r, s=stop: not matches(s, r["destination"]))  # the bus that ends at their stop first
        out += [(stop, row) for row in hits]
    return out


def nearest(store, stop: str, today_rows: list[dict], today: date) -> list[tuple[str, str]]:
    """When a stop isn't on today's sheet: buses that go through the stops next to it on earlier sheets."""
    past = store.bus_rows_between((today - timedelta(days=90)).isoformat(), (today - timedelta(days=1)).isoformat())
    near: list[str] = []
    for row in past:
        ps = places(row)
        for i, p in enumerate(ps):
            if matches(stop, p):
                near += ps[max(0, i - 2):i] + ps[i + 1:i + 3]
    seen, out = set(), []
    for n in near:
        for row in today_rows:
            if row["bus"] not in seen and any(matches(n, p) for p in places(row)):
                seen.add(row["bus"])
                out.append((row["bus"], pretty(n)))
    return out[:3]


def buses_label(found: list[tuple[str, dict]]) -> str:
    return ",".join(dict.fromkeys(r["bus"] for _, r in found))


def person_message(brain, uid: int, prof, rows: list[dict], day: date, before: str | None,
                   same_day: str | None, today: date) -> tuple[str, BusPhoto | None, str] | None:
    """(text, photo, buses) for one person, or None when nothing needs saying (e.g. a correction that doesn't
    change their bus)."""
    from .core import esc
    from .i18n import t

    lang = prof.lang
    stops = prof.stops
    found = find_buses(stops, rows)
    label = buses_label(found)
    if same_day is not None and same_day == label:
        return None  # a correction that doesn't touch this person
    drop = next((r.get("drop_time") for r in rows if r.get("drop_time")), "")
    head = t("bus_head", lang, day=day.strftime("%a %d %b").replace(" 0", " "), drop=f" · {drop}" if drop else "")
    lines = [head]
    if same_day is not None:
        lines.insert(0, t("bus_correction", lang))
    by_stop: dict[str, list[dict]] = {}
    for stop, row in found:
        by_stop.setdefault(stop, []).append(row)

    for stop in stops:
        hits = by_stop.get(stop)
        if hits:
            first = hits[0]
            also = [h["bus"] for h in hits[1:] if h["bus"] != first["bus"]]
            lines.append(t("bus_line", lang, stop=esc(pretty(stop)), bus=esc(first["bus"]),
                           route=esc(pretty(first["destination"]))) +
                         (t("bus_also", lang, buses=esc(", ".join(dict.fromkeys(also)))) if also else ""))
        else:
            near = nearest(brain.store, stop, rows, today)
            tip = ", ".join(f"{b} ({esc(p)})" for b, p in near)
            lines.append(t("bus_missing", lang, stop=esc(pretty(stop))) + (t("bus_near", lang, buses=tip) if tip else ""))
    if label and before and before != label and same_day is None:
        lines.append(t("bus_changed", lang, old=esc(before.replace(",", ", "))))
    photo = None
    if found and found[0][1].get("file_id"):
        photo = BusPhoto(found[0][1]["file_id"], tuple(found[0][1].get("box") or ()))
    return "\n".join(lines), photo, label


def riders(store) -> list[tuple[int, object]]:
    return [(uid, p) for uid, p, _ in store.audience_users() if p.stops]


# --------------------------------------------------------------------------- sending a day's sheet
def ready_pages(store, now: datetime, force: bool = False) -> list[dict]:
    """Pending pages, once the album is complete (no new page for AUTO_SEND_AFTER seconds)."""
    pages = store.bus_pages(("pending",) if not force else ("pending", "held"))
    if not pages:
        return []
    newest = max(_aware(p["uploaded_at"]) for p in pages)
    if not force and (now - newest).total_seconds() < AUTO_SEND_AFTER:
        return []
    return pages


def sheet_day(pages: list[dict], today: date) -> date:
    days = [p["date_read"] for p in pages if p["date_read"]]
    return date.fromisoformat(days[0]) if days else today


def prepare(brain, today: date, force: bool = False, now: datetime | None = None) -> tuple[list, list[int], str]:
    """Turn ready pages into the day's routes and everyone's message.
    Returns (items for the outbox, admins to tell, summary for them)."""
    from .store import _now

    now = now or _now()
    pages = ready_pages(brain.store, now, force)
    if not pages:
        return [], [], ""
    posters = sorted({p["posted_by"] for p in pages})
    day = sheet_day(pages, today)
    if day not in (today, today + timedelta(days=1)) and not force:
        brain.store.set_bus_page_status([p["doc_id"] for p in pages], "held")
        return [], posters, (f"⚠️ The bus sheet you posted is dated <b>{day.strftime('%a %d %b')}</b>, but today is "
                             f"{today.strftime('%a %d %b')}. I did NOT send it. If it's right, tap 🚌 Send now on it.")
    drop = next((p["drop_time"] for p in pages if p["drop_time"]), "")
    rows = []
    for p in pages:
        for r in p["rows"]:
            rows.append({**r, "file_id": p["file_id"], "drop_time": drop})
    brain.store.save_bus_rows(day.isoformat(), rows)
    brain.store.set_bus_page_status([p["doc_id"] for p in pages], "sent")
    all_rows = brain.store.bus_rows(day.isoformat())
    before = brain.store.bus_sent_before(day.isoformat())
    already = brain.store.bus_sent_on(day.isoformat())
    items, sent, missing = [], [], 0
    for uid, prof in riders(brain.store):
        msg = person_message(brain, uid, prof, all_rows, day, before.get(uid), already.get(uid), today)
        if msg is None:
            continue
        text, photo, label = msg
        items.append((uid, text, photo))
        sent.append((uid, day.isoformat(), label))
        missing += 0 if label else 1
    brain.store.bus_sent_set(sent)
    kind = "Correction" if already else "Bus sheet"
    summary = (f"🚌 {kind} for <b>{day.strftime('%a %d %b')}</b>: {len(all_rows)} routes. Sending each person their "
               f"bus: <b>{len(items)}</b> message(s)" + (f" ({missing} with a stop not on today's sheet)" if missing else "")
               + ".")
    return items, posters, summary


def _aware(dt: datetime) -> datetime:
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# --------------------------------------------------------------------------- holidays and reminders
def day_status(store, day: date) -> str:
    """'holiday' | 'college' | '' (not set) for a day, from /nobus, the Friday question and the day-before question."""
    return (store.get_setting("bus_days", {}) or {}).get(day.isoformat(), "")


def set_days(store, start: date, n: int, status: str) -> list[date]:
    days = store.get_setting("bus_days", {}) or {}
    out = [start + timedelta(days=i) for i in range(max(1, min(n, 60)))]
    for d in out:
        days[d.isoformat()] = status
    cutoff = (start - timedelta(days=120)).isoformat()
    store.set_setting("bus_days", {k: v for k, v in days.items() if k >= cutoff})
    return out


def is_college_day(store, day: date) -> bool:
    status = day_status(store, day)
    if status:
        return status == "college"
    from . import schedule  # v4.1: the college calendar knows working Saturdays and every holiday

    working = schedule.is_working_day(schedule.get(store), day)
    if working is not None:
        return working
    if day.weekday() == 6:  # Sunday
        return False
    if day.weekday() == 5:  # Saturday: only when an admin said so
        return False
    return day.isoformat() not in PUBLIC_HOLIDAYS


def reopen_day(store, day: date) -> date | None:
    """First college day after a run of holidays (for 'No bus today, back on Mon 15 Dec')."""
    for i in range(1, 30):
        d = day + timedelta(days=i)
        if is_college_day(store, d):
            return d
    return None


def no_sheet_reminder(brain, today: date) -> list[tuple[int, str, None]]:
    """14:30: on a college day with no sheet yet, remind admins who posted sheets recently (and the owner)."""
    if not is_college_day(brain.store, today):
        return []
    if brain.store.bus_rows(today.isoformat()) or brain.store.bus_pages(("pending", "held")):
        return []
    week = brain.store.bus_rows_between((today - timedelta(days=7)).isoformat(), today.isoformat())
    if not week:
        return []  # no sheets for a week: vacation or exams, so don't nag
    from datetime import UTC, time

    since = datetime.combine(today - timedelta(days=14), time(0), UTC)
    who = brain.store.bus_posters(since) | set(brain.top_ids())
    text = ("🚌 Today's bus sheet isn't posted yet. Send the photos with <code>#bus</code>, or if there's no college "
            "bus today send <code>/nobus</code>.")
    return [(uid, text, None) for uid in sorted(who)]


def holiday_question(brain, today: date) -> tuple[list[int], str, str] | None:
    """17:00: tomorrow is a public holiday nobody has answered for yet -> (admins, date, holiday name)."""
    tomorrow = today + timedelta(days=1)
    name = PUBLIC_HOLIDAYS.get(tomorrow.isoformat())
    if not name or day_status(brain.store, tomorrow):
        return None
    from . import schedule

    if schedule.covered(schedule.get(brain.store), tomorrow):
        return None  # the college calendar already says whether tomorrow is a working day
    from datetime import UTC, time

    since = datetime.combine(today - timedelta(days=30), time(0), UTC)
    who = brain.store.bus_posters(since) | set(brain.top_ids())
    return sorted(who), tomorrow.isoformat(), name


def today_for(brain, uid: int, today: date) -> str:
    """The answer to 'bus' / /mybus: today's bus (or why there's none)."""
    from .core import esc
    from .i18n import t

    p = brain.store.profile(uid)
    lang = p.lang
    if p.bus_stops == "-":
        return t("bus_not_rider", lang)
    if not p.stops:
        return t("bus_ask", lang)
    rows = brain.store.bus_rows(today.isoformat())
    if not rows:
        if not is_college_day(brain.store, today):
            back = reopen_day(brain.store, today)
            return t("bus_holiday", lang, back=back.strftime("%a %d %b") if back else "-")
        return t("bus_not_yet", lang, stops=esc(", ".join(pretty(s) for s in p.stops)))
    msg = person_message(brain, uid, p, rows, today, None, None, today)
    return msg[0] if msg else t("bus_not_yet", lang, stops=esc(", ".join(pretty(s) for s in p.stops)))


def parse_date_arg(text: str, today: date) -> date | None:
    """'/nobus 15.12' or '/nobus 15 Dec' -> that date (only a date written with a separator or a month name)."""
    from .finder import parse_date

    if not re.search(r"\d{1,2}\s*[./-]\s*\d{1,2}|\d{1,2}\s*[a-z]{3}", text or "", re.I):
        return None
    return parse_date(text, today)
