"""v4.1 academic schedule: the college calendar (working days, holidays, CIA and semester exams, reopening, fee date,
events), with separate dates for I year and for II-IV years.

Kept per college in the database (setting "academic_schedule"), never in the code. Loaded once with
`python -m campusbot.schedule import schedule.json` (or an admin uploads the PDF/photo with #schedule: AI reads it,
the admin checks it and taps ✅). Students ask "is tomorrow holiday", "holidays", "cia eppudu", "/schedule".

Format:
{"name": "...", "working_days": {"2027-01": [6, 7, 8, ...]},
 "holidays": [{"from": "2027-01-14", "to": "2027-01-17", "name": "Pongal holidays"}],
 "events": [{"kind": "exam" | "holiday" | "reopening" | "fee" | "event", "name": "CIA I",
             "first": ["2027-02-22", "2027-02-26"], "senior": ["2027-01-18", "2027-01-25"], "all": [...]}]}
One date = that day; two dates = from..to (both included). "first" = I year, "senior" = II, III and IV years,
"all" = everyone.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta

KEY = "academic_schedule"
KINDS = ("exam", "holiday", "reopening", "fee", "event")
GROUP_WORDS = {"first": "I year", "senior": "II, III & IV years"}


@dataclass(frozen=True)
class Item:
    kind: str
    name: str
    start: date
    end: date
    group: str  # first | senior | all

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end

    def when(self) -> str:
        if self.start == self.end:
            return pretty(self.start)
        return f"{pretty(self.start)} to {pretty(self.end)}"


def pretty(d: date) -> str:
    return d.strftime("%a %d %b").replace(" 0", " ")


def group_of(year: int) -> str:
    """I year students follow the 'first' dates; everyone else the 'senior' ones; unknown year -> ''."""
    if year == 1:
        return "first"
    if year >= 2:
        return "senior"
    return ""


# --------------------------------------------------------------------------- loading and checking
def _d(s) -> date:
    return date.fromisoformat(str(s)[:10])


def validate(data) -> list[str]:
    """Problems with a schedule (empty list = fine)."""
    errs: list[str] = []
    if not isinstance(data, dict):
        return ["not a JSON object"]
    wd = data.get("working_days", {})
    if not isinstance(wd, dict):
        errs.append("working_days must be an object like {\"2027-01\": [6, 7]}")
    else:
        for month, days in wd.items():
            if not re.fullmatch(r"\d{4}-\d{2}", str(month)) or not isinstance(days, list):
                errs.append(f"working_days: bad month {month!r}")
                continue
            for x in days:
                try:
                    date(int(month[:4]), int(month[5:]), int(x))
                except (TypeError, ValueError):
                    errs.append(f"working_days {month}: bad day {x!r}")
    for h in data.get("holidays", []) or []:
        try:
            if _d(h["from"]) > _d(h["to"]) or not str(h.get("name", "")).strip():
                errs.append(f"holiday {h!r}: dates in the wrong order or no name")
        except (KeyError, TypeError, ValueError):
            errs.append(f"holiday {h!r}: needs from, to and name")
    for e in data.get("events", []) or []:
        if not isinstance(e, dict) or e.get("kind") not in KINDS or not str(e.get("name", "")).strip():
            errs.append(f"event {e!r}: needs a kind ({', '.join(KINDS)}) and a name")
            continue
        if not any(e.get(g) for g in ("first", "senior", "all")):
            errs.append(f"event {e['name']!r}: no dates")
        for g in ("first", "senior", "all"):
            ds = e.get(g) or []
            try:
                if not isinstance(ds, list) or len(ds) > 2 or (len(ds) == 2 and _d(ds[0]) > _d(ds[1])):
                    errs.append(f"event {e['name']!r} ({g}): give one date or a from/to pair")
                for x in ds:
                    _d(x)
            except (TypeError, ValueError):
                errs.append(f"event {e['name']!r} ({g}): bad date")
    return errs


def get(store) -> dict | None:
    data = store.get_setting(KEY)
    return data if isinstance(data, dict) and data.get("working_days") is not None else None


def save(store, data: dict) -> None:
    errs = validate(data)
    if errs:
        raise ValueError("; ".join(errs[:5]))
    store.set_setting(KEY, data)


def items(data: dict | None, group: str = "") -> list[Item]:
    """Every dated thing in the schedule that applies to this group ('' = both groups), soonest first."""
    if not data:
        return []
    out: list[Item] = []
    for h in data.get("holidays", []) or []:
        out.append(Item("holiday", h["name"], _d(h["from"]), _d(h["to"]), "all"))
    for e in data.get("events", []) or []:
        for g in ("all", "first", "senior"):
            ds = e.get(g) or []
            if not ds or (group and g not in ("all", group)):
                continue
            out.append(Item(e["kind"], e["name"], _d(ds[0]), _d(ds[-1]), g))
    return sorted(out, key=lambda x: (x.start, x.end, x.name))


# --------------------------------------------------------------------------- what kind of day is it?
def covered(data: dict | None, day: date) -> bool:
    return bool(data) and day.strftime("%Y-%m") in (data.get("working_days") or {})


def is_working_day(data: dict | None, day: date) -> bool | None:
    """True/False from the schedule; None when the schedule doesn't cover that month."""
    if not covered(data, day):
        return None
    return day.day in set((data or {}).get("working_days", {}).get(day.strftime("%Y-%m"), []))


def day_off_reason(data: dict | None, day: date, group: str = "") -> str:
    """Why there's no college that day: a holiday name, 'Sunday', 'Revision holidays'... ('' = a college day)."""
    for it in items(data, group):
        if it.kind == "holiday" and it.covers(day) and (it.group in ("all", group) or not group):
            return it.name
    if is_working_day(data, day) is False:
        return "Sunday" if day.weekday() == 6 else "Saturday" if day.weekday() == 5 else "No college"
    return ""


def next_working_day(data: dict | None, day: date, group: str = "") -> date | None:
    for i in range(1, 60):
        d = day + timedelta(days=i)
        if is_working_day(data, d) is None:
            return None
        if is_working_day(data, d) and not day_off_reason(data, d, group):
            return d
    return None


# --------------------------------------------------------------------------- answers for students
def tomorrow_text(data: dict | None, today: date, group: str) -> str:
    day = today + timedelta(days=1)
    if not covered(data, day):
        return "📅 I don't have the college calendar for that day yet."
    reason = day_off_reason(data, day, group)
    if not reason:
        what = [it for it in items(data, group) if it.covers(day) and it.kind in ("exam", "event", "fee")]
        extra = "".join(f"\n• {it.name}" for it in what[:4])
        return f"🏫 Tomorrow ({pretty(day)}) is a <b>college day</b>." + extra
    back = next_working_day(data, day, group)
    tail = f"\nCollege again on <b>{pretty(back)}</b>." if back else ""
    return f"🏖 Tomorrow ({pretty(day)}) is a <b>holiday</b>: {reason}.{tail}"


def holidays_text(data: dict | None, today: date, group: str) -> str:
    coming = [it for it in items(data, group) if it.kind == "holiday" and it.end >= today][:10]
    if not coming:
        return "🏖 No more holidays in the college calendar."
    lines = ["🏖 <b>Coming holidays</b>"] + [f"• {it.when()}: {it.name}" for it in coming]
    return "\n".join(lines)


def exams_text(data: dict | None, today: date, group: str) -> str:
    coming = [it for it in items(data, group) if it.kind == "exam" and it.end >= today][:10]
    if not coming:
        return "📝 No more exams in the college calendar."
    head = "📝 <b>Exam dates</b>" + (f" ({GROUP_WORDS[group]})" if group else "")
    lines = [head]
    for it in coming:
        left = (it.start - today).days
        soon = " (on now)" if it.start <= today else f" (in {left} day{'s' if left != 1 else ''})" if left <= 30 else ""
        lines.append(f"• <b>{it.name}</b>{_for(it, group)}: {it.when()}{soon}")
    return "\n".join(lines)


def _for(it: Item, group: str) -> str:
    """' (I year)' when the student's year is unknown and the dates differ by year."""
    return f" ({GROUP_WORDS[it.group]})" if not group and it.group in GROUP_WORDS else ""


def overview_text(data: dict | None, today: date, group: str) -> str:
    if not data:
        return "📅 The college calendar isn't loaded yet."
    lines = [f"📅 <b>{data.get('name') or 'College calendar'}</b>" + (f" ({GROUP_WORDS[group]})" if group else "")]
    coming = [it for it in items(data, group) if it.end >= today][:12]
    for it in coming:
        icon = {"exam": "📝", "holiday": "🏖", "reopening": "🏫", "fee": "💰", "event": "🎉"}[it.kind]
        lines.append(f"{icon} {it.when()}: {it.name}{_for(it, group)}")
    if not group:
        lines.append("\nSet your year (/myid) to see your own dates: I year and II-IV years differ.")
    return "\n".join(lines)


HOLIDAY_WORDS = {"holiday", "holidays", "leave", "leaves", "selavu", "sela", "chutti", "chhutti", "vidumurai",
                 "vacation", "off"}
EXAM_CAL_WORDS = {"cia", "cia1", "cia2", "cia3", "model", "endsem", "semester", "sem", "internal", "internals"}
CAL_WORDS = {"schedule", "calendar", "calender", "academic"}
TOMORROW_WORDS = {"tomorrow", "tmrw", "tmr", "repu", "naalai", "nalai", "kal"}


def intent(words: list[str]) -> str:
    """'tomorrow' | 'holidays' | 'exams' | 'overview' | '' from a short message."""
    ws = set(words)
    if ws & HOLIDAY_WORDS and ws & TOMORROW_WORDS:
        return "tomorrow"
    if ws & {"college"} and ws & TOMORROW_WORDS:
        return "tomorrow"
    if ws & HOLIDAY_WORDS:
        return "holidays"
    if ws & EXAM_CAL_WORDS and not ws & {"paper", "papers", "question", "questions", "qb", "bank", "notes", "pdf"}:
        return "exams"
    if ws & CAL_WORDS:
        return "overview"
    return ""


def answer(data: dict | None, kind: str, today: date, group: str) -> str:
    if not data:
        return "📅 The college calendar isn't loaded yet."
    return {"tomorrow": tomorrow_text, "holidays": holidays_text, "exams": exams_text}.get(
        kind, overview_text)(data, today, group)


# --------------------------------------------------------------------------- reminders (pure: return messages)
def reminders_for(data: dict | None, today: date, group: str) -> list[str]:
    """Evening messages for one student: a holiday starting tomorrow, college reopening tomorrow, exams in 3 days."""
    if not data:
        return []
    out = []
    tomorrow = today + timedelta(days=1)
    if _not_started(data, tomorrow, group):  # I years before their first day: only "college opens tomorrow"
        return [f"🏫 <b>{it.name}</b> tomorrow ({pretty(it.start)}). See you in college!"
                for it in items(data, group) if it.kind == "reopening" and it.start == tomorrow]
    for it in items(data, group):
        if it.kind == "holiday" and it.start == tomorrow:
            back = next_working_day(data, it.end, group)
            till = f" (till {pretty(it.end)})" if it.end != it.start else ""
            again = f" College again on {pretty(back)}." if back else ""
            out.append(f"🏖 Tomorrow is a holiday: <b>{it.name}</b>{till}.{again}")
        elif it.kind == "reopening" and it.start == tomorrow:
            out.append(f"🏫 <b>{it.name}</b> tomorrow ({pretty(it.start)}). See you in college!")
        elif it.kind == "exam" and it.start == today + timedelta(days=3):
            out.append(f"📝 <b>{it.name}</b> starts in 3 days ({it.when()}). Prepare well!")
    return list(dict.fromkeys(out))


def _not_started(data: dict, day: date, group: str) -> bool:
    """True before this group's first reopening date (e.g. I years before 6 Jan)."""
    opens = [it.start for it in items(data, group) if it.kind == "reopening" and it.group in (group, "all")]
    return bool(group) and bool(opens) and all(d > day for d in opens)


def reminder_items(brain, today: date) -> list[tuple[int, str, None]]:
    """17:30 every day: each student gets the calendar news for their own year group."""
    data = get(brain.store)
    if not data:
        return []
    staff = {r["user_id"] for r in brain.store.all_roles()}
    out = []
    for uid, p, _seen in brain.store.audience_users():
        if p.muted or uid in staff or not (p.branch or p.student_id):
            continue
        msgs = reminders_for(data, today, group_of(p.year))
        if msgs:
            out.append((uid, "\n\n".join(msgs), None))
    return out


# --------------------------------------------------------------------------- reading an uploaded schedule (AI)
PROMPT = """You read a college's academic schedule (calendar) from India. Reply ONLY with JSON in this format:
{"name": "<title, e.g. Academic schedule 2026-27, even semester>",
 "working_days": {"YYYY-MM": [day numbers listed as working days]},
 "holidays": [{"from": "YYYY-MM-DD", "to": "YYYY-MM-DD", "name": "<holiday>"}],
 "events": [{"kind": "exam" | "holiday" | "reopening" | "fee" | "event", "name": "<name>",
             "first": [dates for I year], "senior": [dates for II, III and IV years], "all": [dates for everyone]}]}
Each date list has one date, or two dates meaning from..to. Use "first"/"senior" when the schedule gives separate
columns for I year and the other years, otherwise "all". Exams (CIA, model, practical, viva, end semester) are kind
"exam"; revision holidays are kind "holiday"; semester reopening is "reopening"; a fee payment date is "fee";
university events and celebrations are "event". Holidays that apply to everyone go in "holidays".
Dates in the text are day-first. Don't invent anything that isn't written."""


def read_schedule(ai, body: str) -> dict | None:
    """AI reads an uploaded schedule; None if it couldn't (or AI is off)."""
    if ai is None or not body.strip():
        return None
    out = ai.chat_json(PROMPT, body[:12000])
    if not isinstance(out, dict) or validate(out):
        return None
    return out


def summary(data: dict) -> str:
    """What the bot understood, for the admin to check before saving."""
    wd = data.get("working_days", {}) or {}
    months = ", ".join(f"{date(int(m[:4]), int(m[5:]), 1).strftime('%b')} {len(v)}" for m, v in sorted(wd.items()))
    hol = data.get("holidays", []) or []
    lines = [f"📅 <b>{data.get('name') or 'Academic schedule'}</b>",
             f"🏫 Working days: {months or '-'}",
             f"🏖 {len(hol)} holidays" + (f", first {pretty(_d(hol[0]['from']))}: {hol[0]['name']}" if hol else "")]
    for e in (data.get("events", []) or [])[:14]:
        parts = []
        for g, label in (("first", "I yr"), ("senior", "II-IV"), ("all", "all")):
            ds = e.get(g) or []
            if ds:
                parts.append(f"{label} " + " to ".join(pretty(_d(x)) for x in ds))
        lines.append(f"• {e['name']}: " + "; ".join(parts))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """python -m campusbot.schedule import schedule.json [--college 1]"""
    import argparse

    from .config import load
    from .store import Store

    ap = argparse.ArgumentParser(prog="python -m campusbot.schedule")
    ap.add_argument("action", choices=["import", "show"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--college", type=int, default=1, help="college number (1 = your first college)")
    a = ap.parse_args(argv)
    store = Store(load().database_url).scoped(a.college)
    if a.action == "show":
        data = get(store)
        print(summary(data) if data else "No schedule loaded.")
        return 0
    if not a.file:
        print("Give the JSON file: python -m campusbot.schedule import schedule.json")
        return 2
    with open(a.file, encoding="utf-8") as f:
        data = json.load(f)
    errs = validate(data)
    if errs:
        print("Not saved. Problems:\n" + "\n".join(f"- {e}" for e in errs))
        return 1
    save(store, data)
    print(re.sub(r"<[^>]+>", "", summary(data)))
    print("\nSaved for college", a.college)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
