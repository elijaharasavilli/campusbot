"""Things the bot does on its own, on a schedule (India time):

  reminder  every evening (19:00): each student gets tomorrow's exams and their seat
  report    every Monday (09:00): each HOD / the dean / the owner gets the week's numbers
  backup    every night (02:00): the whole database, gzipped, sent to the storage channel (or the owner)
  busremind 14:30 on college days: admins are reminded if the day's bus sheet isn't posted yet
  holidayask 17:00 the day before a public holiday: admins are asked whether college is closed

A job runs once per day (once per week for the report). If the server was asleep at the exact time, it runs when it
wakes up, as long as it's still inside the job's window (a reminder at 23:30 would be useless, so it stops at 22:30).
Which jobs already ran is kept in the database, so a restart never sends anything twice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .finder import parse_date, seat_lookup
from .i18n import t
from .roles import Role, audience_label, can_post_to, in_audience
from .store import LOCAL_TZ


@dataclass(frozen=True)
class Job:
    name: str
    at: time
    until: time
    weekday: int | None = None  # 0 = Monday; None = every day
    label: str = ""


JOBS = (
    Job("reminder", time(19, 0), time(22, 30), None, "⏰ Exam reminders (evening before)"),
    Job("report", time(9, 0), time(21, 0), 0, "📊 Weekly report to HODs/dean (Monday)"),
    Job("backup", time(2, 0), time(23, 59), None, "💾 Database backup (every night)"),
    Job("busremind", time(14, 30), time(16, 0), None, "🚌 Remind admins if no bus sheet by 2:30 PM"),
    Job("holidayask", time(17, 0), time(21, 0), None, "📅 Ask admins the day before a public holiday"),
)


def now_local() -> datetime:
    return datetime.now(LOCAL_TZ)


def period_key(job: Job, now: datetime) -> str:
    if job.weekday is not None:
        y, w, _ = now.isocalendar()
        return f"{y}-W{w:02d}"
    return now.date().isoformat()


def job_time(store, job: Job) -> time:
    """The owner can move a job: /jobs reminder 20:00"""
    hhmm = (store.get_setting("job_times", {}) or {}).get(job.name)
    if hhmm and re.fullmatch(r"\d{1,2}:\d{2}", hhmm):
        h, m = map(int, hhmm.split(":"))
        if 0 <= h < 24 and 0 <= m < 60:
            return time(h, m)
    return job.at


def due(store, now: datetime | None = None) -> list[Job]:
    now = now or now_local()
    runs = store.get_setting("job_runs", {}) or {}
    out = []
    for job in JOBS:
        if job.weekday is not None and now.weekday() != job.weekday:
            continue
        start = job_time(store, job)
        length = datetime.combine(now.date(), job.until) - datetime.combine(now.date(), job.at)
        end = min(datetime.combine(now.date(), start) + length, datetime.combine(now.date(), time(23, 59)))
        if not (start <= now.time() <= end.time()):
            continue
        if runs.get(job.name) != period_key(job, now):
            out.append(job)
    return out


def mark_done(store, job: Job, now: datetime | None = None) -> None:
    now = now or now_local()
    runs = store.get_setting("job_runs", {}) or {}
    runs[job.name] = period_key(job, now)
    store.set_setting("job_runs", runs)


# --------------------------------------------------------------------------- exam calendar

EXAM_PROMPT = """You read an exam timetable or circular from a college in India. List every exam that has a date.
Reply ONLY with JSON: {"exams": [{"date": "YYYY-MM-DD", "session": "FN" or "AN" or "", "subject": "<subject name and code if given>"}]}
Dates in the text are day-first (03.12.2026 = 3 December 2026). FN = forenoon/morning, AN = afternoon.
Only exams (not holidays or events). If there are no dated exams, reply {"exams": []}."""

EXAM_WORDS = re.compile(r"\b(exam|exams|examination|cia|cat|iat|model|semester|ese|internal|test|assessment)\b", re.I)


def read_exams(ai, body: str, today: date) -> list[tuple[str, str, str]]:
    """[(YYYY-MM-DD, FN/AN/'', subject)] from a timetable's text. AI first; a simple line reader if AI is off."""
    if not body.strip() or not EXAM_WORDS.search(body):
        return []
    lo, hi = today - timedelta(days=30), today + timedelta(days=240)
    found: list[tuple[str, str, str]] = []
    out = ai.chat_json(EXAM_PROMPT, body[:6000]) if ai is not None else None
    for e in (out or {}).get("exams", []) if isinstance(out, dict) else []:
        if not isinstance(e, dict):
            continue
        try:
            day = date.fromisoformat(str(e.get("date", ""))[:10])
        except ValueError:
            continue
        session = str(e.get("session") or "").upper()[:2]
        subject = re.sub(r"\s+", " ", str(e.get("subject") or "")).strip()[:120]
        if lo <= day <= hi and subject:
            found.append((day.isoformat(), session if session in ("FN", "AN") else "", subject))
    if not found:  # no AI (or it found nothing): one exam per line that has a date and some words
        for line in body.splitlines():
            day = parse_date(line, today)
            if not day or not lo <= day <= hi:
                continue
            words = re.sub(r"\d{1,2}\s*[./-]\s*\d{1,2}(\s*[./-]\s*\d{2,4})?", " ", line)
            words = re.sub(r"\b(FN|AN|forenoon|afternoon|date|day|mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", " ", words,
                           flags=re.I)
            words = re.sub(r"[|:\-–]+", " ", words)
            subject = re.sub(r"\s+", " ", words).strip(" .,")
            if len(re.findall(r"[A-Za-z]", subject)) >= 3:
                m = re.search(r"\b(FN|AN|forenoon|afternoon)\b", line, re.I)
                session = "" if not m else ("FN" if m.group(1).lower() in ("fn", "forenoon") else "AN")
                found.append((day.isoformat(), session, subject[:120]))
    seen, unique = set(), []
    for e in sorted(found):
        if e not in seen:
            seen.add(e)
            unique.append(e)
    return unique[:80]


def pretty_day(day: str | date) -> str:
    d = date.fromisoformat(day) if isinstance(day, str) else day
    return d.strftime("%a %d %b").replace(" 0", " ")


# --------------------------------------------------------------------------- job builders (pure: return messages)

def reminder_items(brain, today: date) -> list[tuple[int, str, None]]:
    """Every student with an exam or a seat tomorrow gets one message in their language."""
    tomorrow = today + timedelta(days=1)
    docs = brain.store.all_docs()
    seating = [d for d in docs if d.category == "seating" and d.body]
    events = brain.store.exams_between(tomorrow.isoformat(), tomorrow.isoformat())
    items = []
    for uid, p, _seen in brain.store.audience_users():
        if p.muted:
            continue
        lines = []
        for d, _day, session, subject in events:
            if p.branch and in_audience(d.audience, p.branch, p.year, p.section) or (not d.audience):
                lines.append(f"📝 {subject}" + (f" ({session})" if session else ""))
        if p.student_id and seating:
            for h in seat_lookup(p.student_id, seating, today):
                if h.day == tomorrow:
                    lines.append(f"🪑 {h.where}" + (f" ({h.session})" if h.session else ""))
        if lines:
            lines = list(dict.fromkeys(lines))[:8]
            items.append((uid, t("reminder", p.lang, day=pretty_day(tomorrow), lines="\n".join(lines)), None))
    return items


def my_exams_text(brain, uid: int, lang: str, today: date) -> str:
    p = brain.store.profile(uid)
    events = brain.store.exams_between(today.isoformat(), (today + timedelta(days=120)).isoformat())
    mine = [(d, day, s, sub) for d, day, s, sub in events
            if not d.audience or (p.branch and in_audience(d.audience, p.branch, p.year, p.section))]
    seats = {}
    if p.student_id:
        for h in seat_lookup(p.student_id, brain.store.all_docs(), today):
            if h.day:
                seats.setdefault(h.day.isoformat(), h)
    if not mine and not seats:
        return t("myexams_none", lang)
    from .core import esc

    lines = [t("myexams_head", lang), ""]
    days = sorted({day for _, day, _, _ in mine} | set(seats))[:15]
    for day in days:
        parts = [f"{esc(sub)}" + (f" ({s})" if s else "") for _, dd, s, sub in mine if dd == day]
        lines.append(f"📅 <b>{pretty_day(day)}</b>" + (f": {' · '.join(parts)}" if parts else ""))
        if day in seats:
            lines.append(f"    🪑 {esc(seats[day].where)}")
    return "\n".join(lines)


def report_items(brain, today: date) -> list[tuple[int, str, None]]:
    """Monday report: each HOD gets their department, the dean and the owner get the whole college."""
    since = datetime.combine(today - timedelta(days=7), time(0, 0), LOCAL_TZ)
    people = brain.store.audience_users()
    joined = brain.store.joined_since()
    docs = brain.store.all_docs()
    # without a hub the owner gets the whole-college report; with many colleges the owner uses /colleges instead
    readers: list[tuple[int, Role]] = [] if getattr(brain, "hub", None) is not None else \
        [(uid, Role("owner")) for uid in brain.s.owner_ids if uid > 0]
    owners = {x for x, _ in readers}
    for row in brain.store.all_roles():
        if row["role"] in ("dean", "hod") and row["user_id"] not in owners:
            readers.append((row["user_id"], Role(row["role"], row["dept"], row["year"], row["section"])))
    items = []
    for uid, r in readers:
        aud = r.audience()
        mine = [(u, p) for u, p, _ in people if p.student_id and in_audience(aud, p.branch, p.year, p.section)]
        new = [u for u, _ in mine if joined.get(u) and _aware(joined[u]) >= since]
        top = r.name in ("owner", "trusted", "dean")
        files = [d for d in docs if (top or (d.audience and can_post_to(r, d.audience))) and d.created_at
                 and _aware(d.created_at) >= since]
        missing = brain.store.missing_since(since, {u for u, _ in mine} if not top else None)
        lines = [f"📊 <b>Weekly report · {audience_label(aud)}</b>",
                 f"{pretty_day(today - timedelta(days=7))} – {pretty_day(today - timedelta(days=1))}", "",
                 f"🪪 Students in the bot: <b>{len(mine)}</b> (+{len(new)} this week)",
                 f"📁 New files: <b>{len(files)}</b>",
                 f"⬇️ Downloads so far of all your files: {sum(d.downloads for d in docs if top or (d.audience and can_post_to(r, d.audience)))}"]
        if missing:
            lines += ["", "🕳 <b>Searched this week but not found</b> (upload these!):"]
            lines += [f"{n}× <code>{_esc(q)}</code>" for q, n in missing]
        else:
            lines += ["", "🎉 Every search this week found something."]
        items.append((uid, "\n".join(lines), None))
    return items


def _aware(dt: datetime) -> datetime:
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _esc(s: str) -> str:
    from .core import esc

    return esc(s)


def backup_target(brain) -> int:
    """Where the nightly backup goes: the storage channel if set, else the first owner."""
    chat = brain.s.whatsapp.storage_chat_id
    if chat:
        return chat
    owners = sorted(u for u in brain.s.owner_ids if u > 0)
    return owners[0] if owners else 0


def backup_name(now: datetime | None = None) -> str:
    return f"campusbot-backup-{(now or now_local()).strftime('%Y-%m-%d-%H%M')}.json.gz"


def bus_reminder_items(brain, today: date) -> list[tuple[int, str, None]]:
    from .bus import no_sheet_reminder

    return no_sheet_reminder(brain, today)
