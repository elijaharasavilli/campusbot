"""v4.1 timetables. When a timetable is uploaded the bot asks:
  1. 📝 Exam timetable or 📚 Class timetable?   (skipped when the caption says it)
  2. Which class?  CR / class teacher: their own class. HOD: their department's years and sections.
     Dean / owner / trusted admin: branch -> year -> section (or a whole year, department or the college).
Exam timetable: dates go into the exam calendar of that class only, then the usual pop-up and reminders.
Class timetable: kept as that class's weekly timetable. AI reads the periods; the uploader checks them before
students see them. Students: `timetable`, `today`, `tomorrow`, and an optional 7:30 morning brief.
The same class picker (🎯 Class) works for any file an HOD or admin uploads.
Mixed into Brain, so `self` is the college's Brain."""

from __future__ import annotations

import re
import time
from datetime import date, timedelta

from .ids import Klass
from .replies import Button, Reply, SendDoc, Text, Toast, User, esc, short
from .roles import TOP, audience_label, audience_tags, ordinal
from .roster import class_key, parse_key

TT_KEY = "class_timetables"  # {"CSE-1-B": {"doc": 12, "periods": [...], "ok": true}}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
CLASS_WORDS = re.compile(r"\b(class|weekly|period|periods|time\s*table\s*(for\s+)?(the\s+)?week|regular)\b", re.I)
EXAM_TT_WORDS = re.compile(r"\b(exam|exams|examination|ese|cia|cat|iat|model|semester|sem|internal|internals|test|assessment|practical|practicals|viva)\b", re.I)
BRIEF = "brief"  # the subscription name of the morning brief

PERIODS_PROMPT = """You read a college's weekly class timetable (India). Reply ONLY with JSON:
{"periods": [{"day": "Mon" | "Tue" | "Wed" | "Thu" | "Fri" | "Sat", "start": "HH:MM", "end": "HH:MM",
              "subject": "<subject as written>", "room": "<room or lab if written, else empty>"}]}
Use 24-hour times taken from the column headings (8.45 = 08:45, 1.30 in the afternoon = 13:30). Leave out breaks,
lunch and empty cells. A subject spanning several periods (a lab) is one entry with its full start and end.
If there are no times, give "start": "" and "end": "" and keep the order of the periods."""


def _hhmm(x: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", x or "")
    if not m:
        return ""
    h, mi = int(m.group(1)), int(m.group(2))
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else ""


COMMON_BRANCHES = {"CSE", "IT", "AIML", "AIDS", "ADS", "AI", "DS", "CYS", "CSBS", "ECE", "EEE", "EIE", "MECH", "CIVIL",
                   "BME", "CHEM", "BIOTECH", "MBA", "MCA", "BCA", "BSC", "BCOM"}


def find_class(caption: str, branches: set[str] | None = None) -> Klass | None:
    """A class written anywhere in a caption: 'CIA 2 timetable CSE-B 1st year', 'ESE timetable III CSE',
    'III year ECE B class timetable'. Only real branch names count (the college's own plus common ones)."""
    known = {b.upper() for b in (branches or set())} | COMMON_BRANCHES
    text = re.sub(r"#\w+", " ", caption or "").upper()
    dept, sec = "", ""
    for m in re.finditer(r"\b([A-Z]{2,7})(?:\s*[-/]\s*|\s+)?([A-H])?\b", text):
        if m.group(1) in known:
            dept = m.group(1)
            if m.group(2) and not re.match(r"\s*[-/]?\s*[A-H]\s*(ST|ND|RD|TH)", text[m.end(1):]):
                sec = m.group(2)
            break
    if not dept:
        return None
    if not sec:
        m = re.search(r"\b(?:SEC(?:TION)?\s*([A-H])|([A-H])\s*SEC(?:TION)?)\b", text)
        if m:
            sec = m.group(1) or m.group(2)
    year = 0
    m = re.search(r"\b([1-4])\s*(?:ST|ND|RD|TH)\b|\bYEAR\s*([1-4])\b|\b([1-4])\s*(?:YR|YEAR)\b", text)
    if m:
        year = int(next(g for g in m.groups() if g))
    else:
        m = re.search(r"\b(IV|III|II|I)\b(?=\s*(?:YEAR|YR|[A-Z]{2,7}\b))", text)
        if m:
            year = {"I": 1, "II": 2, "III": 3, "IV": 4}[m.group(1)]
    return Klass(dept, year, sec) if year else None


def clean_periods(out) -> list[dict]:
    rows = []
    for p in (out or {}).get("periods", []) if isinstance(out, dict) else []:
        if not isinstance(p, dict):
            continue
        day = str(p.get("day", ""))[:3].title()
        subject = re.sub(r"\s+", " ", str(p.get("subject") or "")).strip()[:60]
        if day not in DAYS or not subject:
            continue
        rows.append({"day": day, "start": _hhmm(str(p.get("start") or "")), "end": _hhmm(str(p.get("end") or "")),
                     "subject": subject, "room": str(p.get("room") or "").strip()[:20]})
    return rows


def day_lines(periods: list[dict], day: date) -> list[str]:
    name = DAYS[day.weekday()]
    out = []
    for p in periods:
        if p["day"] != name:
            continue
        when = f"{p['start']}" + (f"-{p['end']}" if p["end"] else "") if p["start"] else ""
        room = f" ({p['room']})" if p["room"] else ""
        out.append(f"{'🕘 ' + when + ' ' if when else '• '}<b>{esc(p['subject'])}</b>{esc(room)}")
    return out


def week_text(periods: list[dict]) -> str:
    lines = []
    for name in DAYS[:6]:
        todays = [p for p in periods if p["day"] == name]
        if todays:
            lines.append(f"<b>{name}</b>: " + " · ".join(
                (f"{p['start']} " if p["start"] else "") + esc(p["subject"]) for p in todays))
    return "\n".join(lines)


class TimetableMixin:
    tt_data: dict[int, tuple[bytes, str]]

    # ------------------------------------------------------------------ storage
    def class_tts(self) -> dict:
        return self.store.get_setting(TT_KEY, {}) or {}

    def class_tt(self, dept: str, year: int, section: str) -> dict | None:
        tt = self.class_tts().get(class_key(dept, year, section))
        if tt and self.store.get(tt.get("doc", 0)):
            return tt
        return None

    def _save_class_tt(self, key: str, doc_id: int, periods: list[dict], ok: bool, by: int) -> None:
        tts = self.class_tts()
        tts[key] = {"doc": doc_id, "periods": periods, "ok": ok, "by": by, "at": int(time.time())}
        self.store.set_setting(TT_KEY, tts)

    # ------------------------------------------------------------------ upload: which kind, which class
    def tt_kind_from(self, caption: str) -> str:
        """'class' | 'exam' | '' (ask) from the caption."""
        if CLASS_WORDS.search(caption or "") and not EXAM_TT_WORDS.search(caption or ""):
            return "class"
        if EXAM_TT_WORDS.search(caption or ""):
            return "exam"
        return ""

    def tt_upload(self, user: User, d, caption: str, data: bytes | None, mime: str) -> list[Reply]:
        """A timetable was just saved (audience from the uploader's role). Ask what's still unknown."""
        if data:
            self.tt_data[d.id] = (data, mime)
            while len(self.tt_data) > 30:
                self.tt_data.pop(next(iter(self.tt_data)))
        kind = self.tt_kind_from(caption)
        if not kind:
            return [Text(f"🗓 <b>{esc(short(d.title, 60))}</b>: is it an exam timetable or a class timetable?",
                         [[Button("📝 Exam timetable", f"tk:{d.id}:exam"),
                           Button("📚 Class timetable", f"tk:{d.id}:class")]])]
        return self._tt_class_step(user, d.id, kind, caption)

    def _tt_class_step(self, user: User, doc_id: int, kind: str, caption: str = "") -> list[Reply]:
        r = self.role(user.id)
        d = self.store.get(doc_id)
        if not r or not d:
            return [Text("File not found.")]
        if r.name in ("teacher", "cr"):  # their own class, always
            return self._tt_finish(user, doc_id, kind, r.audience())
        k = find_class(caption, set(self.known_branches())) if caption else None
        if k and k.year and (r.name in TOP or k.dept == r.dept) and (k.section or kind == "exam"):
            aud = f"class:{k.dept}-{k.year}-{k.section}"
            return self._tt_finish(user, doc_id, kind, aud)
        return self.class_picker(user, doc_id, kind)

    # ------------------------------------------------------------------ the class picker (🎯 Class)
    def class_picker(self, user: User, doc_id: int, kind: str = "", dept: str = "", year: int = 0,
                     edit: bool = False) -> list[Reply]:
        """kind: 'exam' / 'class' (a timetable) or '' (any file). Buttons: cp:<doc>:<kind>:<dept>:<year>:<sec>"""
        r = self.role(user.id)
        if not r:
            return [Toast("Staff only")]
        k = kind or "-"
        if r.name == "hod":
            dept = r.dept
        rows: list[list[Button]] = []
        if not dept:  # dean / owner: pick the branch
            branches = self.known_branches()
            rows = [[Button(b, f"cp:{doc_id}:{k}:{b}:0:") for b in branches[i:i + 4]] for i in range(0, len(branches), 4)]
            if kind != "class":
                rows.append([Button("🏫 Whole college", f"cp:{doc_id}:{k}:*:0:")])
            head = "🎯 Which branch is it for?"
        elif not year:
            last = self.last_year()
            rows = [[Button(f"{dept} {ordinal(y)} year", f"cp:{doc_id}:{k}:{dept}:{y}:") for y in range(1, last + 1)][i:i + 2]
                    for i in range(0, last, 2)]
            if kind != "class":
                rows.append([Button(f"🏛 Whole {dept} department", f"cp:{doc_id}:{k}:{dept}:0:*")])
            head = f"🎯 Which year of {esc(dept)}?"
        else:
            secs = self.sections()
            rows = [[Button(f"{dept}-{s}", f"cp:{doc_id}:{k}:{dept}:{year}:{s}") for s in secs[i:i + 4]]
                    for i in range(0, len(secs), 4)]
            if kind != "class":
                rows.append([Button(f"👥 All sections of {ordinal(year)} year", f"cp:{doc_id}:{k}:{dept}:{year}:*")])
            head = f"🎯 Which section of {esc(dept)} {ordinal(year)} year?"
        if kind == "class":
            head += " (a class timetable is for one class)"
        return [Text(head, rows, edit=edit)]

    def class_pick_button(self, user: User, parts: list[str]) -> list[Reply]:
        # cp:<doc>:<kind>:<dept>:<year>:<sec>
        if len(parts) < 6 or not parts[1].isdigit():
            return [Toast("?")]
        doc_id, kind, dept, year, sec = int(parts[1]), parts[2], parts[3], parts[4], parts[5]
        kind = "" if kind == "-" else kind
        r = self.role(user.id)
        d = self.store.get(doc_id)
        if not r or not d:
            return [Toast("File not found")]
        y = int(year) if year.isdigit() else 0
        if dept == "*":
            aud = ""
        elif not y and sec == "*":
            aud = f"dept:{dept}"
        elif y and sec == "*":
            aud = f"class:{dept}-{y}-"
        elif y and sec:
            aud = f"class:{dept}-{y}-{sec}"
        else:
            return [Toast("…"), *self.class_picker(user, doc_id, kind, dept, y, edit=True)]
        from .roles import can_post_to

        if not can_post_to(r, aud) or (r.name == "hod" and not aud):
            return [Toast("Not your department")]
        return [Toast("✓"), *self._tt_finish(user, doc_id, kind, aud, edit=True)]

    def _tt_finish(self, user: User, doc_id: int, kind: str, aud: str, edit: bool = False) -> list[Reply]:
        """Set who the file is for; then an exam timetable fills the calendar and a class timetable is read."""
        d = self.store.get(doc_id)
        if not d:
            return [Text("File not found.")]
        old = set(audience_tags(d.audience))  # the old audience's tags go; everything else stays
        tags = [x for x in (d.tags or "").split() if x not in old]
        tags = list(dict.fromkeys(tags + audience_tags(aud)))
        d = self.store.update_doc(doc_id, audience=aud, tags=" ".join(tags))
        self.finder.index_new(d)
        who = audience_label(aud)
        if kind == "exam":
            from .jobs import pretty_day, read_exams

            events = read_exams(self.ai, d.body or "", self._today())
            self.store.set_exams(d.id, events)
            lines = [f"📝 Exam timetable for <b>{esc(who)}</b>."]
            if events:
                first = events[0]
                lines.append(f"📅 Exam calendar: found {len(events)} exam(s), first <b>{esc(first[2])}</b> on "
                             f"{pretty_day(first[0])}. Only these students see them in /myexams and get the reminders.")
            else:
                lines.append("I couldn't read any exam dates from it; students can still open the file.")
            out: list[Reply] = [self._card(d, "\n".join(lines), edit=edit)]
            auto = self._schedule_personal(user, d, "")
            if auto:
                out.append(auto)
            return out
        if kind == "class":
            dept, yr, sec = _class_of(aud)
            if not (dept and yr and sec):
                return self.class_picker(user, doc_id, "class", dept, yr, edit=edit)
            return self._read_class_tt(user, d, dept, yr, sec, edit)
        return [self._card(d, f"🎯 Now for <b>{esc(who)}</b>.", edit=edit)]

    def _today(self) -> date:
        from .core import local_today

        return local_today()

    def _read_class_tt(self, user: User, d, dept: str, year: int, sec: str, edit: bool) -> list[Reply]:
        periods: list[dict] = []
        got = self.tt_data.pop(d.id, None)
        if got and got[1].startswith("image/") and getattr(self.ai, "can_ocr", False):
            periods = clean_periods(self.ai.vision_json(got[0], got[1], PERIODS_PROMPT))
        if not periods and d.body:
            periods = clean_periods(self.ai.chat_json(PERIODS_PROMPT, d.body[:8000]))
        key = class_key(dept, year, sec)
        cls = Klass(dept, year, sec).label
        self._save_class_tt(key, d.id, periods, ok=False, by=user.id)
        if not periods:
            self._save_class_tt(key, d.id, [], ok=True, by=user.id)
            return [self._card(d, f"📚 Saved as the class timetable of <b>{esc(cls)}</b>. I couldn't read the "
                                  "periods, so students get the file itself when they ask for today's classes.",
                               edit=edit)]
        return [self._card(d, f"📚 Class timetable of <b>{esc(cls)}</b>.", edit=edit),
                Text(f"🤖 This is what I read. Is it right?\n\n{week_text(periods)}",
                     [[Button("✅ Yes, use it", f"tc:{d.id}:ok"), Button("❌ No, just share the file", f"tc:{d.id}:no")]])]

    def tt_confirm_button(self, user: User, parts: list[str]) -> list[Reply]:
        if len(parts) < 3 or not parts[1].isdigit():
            return [Toast("?")]
        doc_id = int(parts[1])
        tts = self.class_tts()
        key = next((k for k, v in tts.items() if v.get("doc") == doc_id), None)
        if not key:
            return [Toast("Expired")]
        dept, year, sec = parse_key(key)
        r = self.role(user.id)
        from .roles import can_post_to

        if not r or not can_post_to(r, f"class:{key}"):
            return [Toast("Not your class")]
        if parts[2] == "ok":
            tts[key]["ok"] = True
            msg = (f"✅ Done. {Klass(dept, year, sec).label} students now get their periods with "
                   "<code>today</code> / <code>tomorrow</code> and in the morning brief.")
        else:
            tts[key]["periods"], tts[key]["ok"] = [], True
            msg = "✅ OK: students get the timetable file itself (no AI reading)."
        self.store.set_setting(TT_KEY, tts)
        d = self.store.get(doc_id)
        n = len(self.recipients(d)) if d else 0
        return [Toast("✅"), Text(msg, [[Button(f"📣 Send it to the class ({n})", f"a:send:{doc_id}")]] if n else [],
                                  edit=True)]

    # ------------------------------------------------------------------ students
    def my_class_tt(self, user: User):
        p = self.store.profile(user.id)
        if not (p.branch and p.year and p.section):
            return p, None
        return p, self.class_tt(p.branch, p.year, p.section)

    def day_classes(self, user: User, offset: int = 0) -> list[Reply]:
        """`today` / `tomorrow`: the student's periods that day (and the timetable file), or why there's no college."""
        from . import schedule

        p, tt = self.my_class_tt(user)
        day = self._today() + timedelta(days=offset)
        word = "Today" if offset == 0 else "Tomorrow"
        data = schedule.get(self.store)
        reason = schedule.day_off_reason(data, day, schedule.group_of(p.year)) if data else (
            "Sunday" if day.weekday() == 6 else "")
        if reason:
            back = schedule.next_working_day(data, day, schedule.group_of(p.year)) if data else None
            tail = f" College again on <b>{schedule.pretty(back)}</b>." if back else ""
            return [Text(f"🏖 {word} ({schedule.pretty(day)}): no college, {esc(reason)}.{tail}")]
        if not (p.branch and p.year and p.section):
            return [Text("📚 Tell me your class first: type your ID number (and pick your section).")]
        if not tt:
            return [Text(f"📚 Your class timetable ({esc(Klass(p.branch, p.year, p.section).label)}) isn't uploaded "
                         "yet. Ask your CR or class teacher to send it.")]
        lines = day_lines(tt["periods"], day) if tt.get("ok") else []
        head = f"📚 <b>{word}, {schedule.pretty(day)}</b>"
        exams = [e for e in self.store.exams_between(day.isoformat(), day.isoformat())
                 if not e[0].audience or _fits(e[0].audience, p)]
        extra = "".join(f"\n📝 Exam: <b>{esc(sub)}</b>" + (f" ({s})" if s else "") for _, _, s, sub in exams[:4])
        d = self.store.get(tt["doc"])
        if lines:
            out: list[Reply] = [Text("\n".join([head, *lines]) + extra)]
            return out
        body = (head + extra + "\n(The periods are in the timetable below.)") if d else head + extra
        return [SendDoc(d, body)] if d else [Text(body)]

    def class_timetable(self, user: User) -> list[Reply] | None:
        """`timetable`: the student's class timetable (file) plus their coming exams; None if there's none."""
        p, tt = self.my_class_tt(user)
        if not tt:
            return None
        d = self.store.get(tt["doc"])
        if not d:
            return None
        from .jobs import my_exams_text

        cap = f"📚 Class timetable, {Klass(p.branch, p.year, p.section).label}"
        if tt.get("ok") and tt.get("periods"):
            cap += "\n\n" + week_text(tt["periods"])
        return [SendDoc(d, cap[:1000]), Text(my_exams_text(self, user.id, self.lang(user), self._today()))]

    def brief_toggle(self, user: User, arg: str = "") -> list[Reply]:
        on_now = BRIEF in self.store.subscriptions(user.id)
        want = {"on": True, "off": False}.get(arg.strip().lower(), not on_now)
        if want != on_now:
            self.store.toggle_sub(user.id, BRIEF)
        if want:
            return [Text("🌅 Morning brief is <b>on</b>: at 7:30 on college days you get today's classes and what's "
                         "coming. <code>/brief off</code> to stop.")]
        return [Text("🌅 Morning brief is off. <code>/brief on</code> to start it again.")]


def _class_of(aud: str) -> tuple[str, int, str]:
    if not aud.startswith("class:"):
        return (aud[5:], 0, "") if aud.startswith("dept:") else ("", 0, "")
    dept, year, sec = parse_key(aud[6:])
    return dept, year, sec


def _fits(aud: str, p) -> bool:
    from .roles import in_audience

    return bool(p.branch) and in_audience(aud, p.branch, p.year, p.section)


def brief_items(brain, today: date) -> list:
    """07:30: students who turned the brief on get today's classes, exams and what's coming (college days only)."""
    from . import schedule

    data = schedule.get(brain.store)
    staff = {r["user_id"] for r in brain.store.all_roles()}
    out = []
    for uid, p in brain.store.subscribers(BRIEF):
        if uid in staff or p.muted:
            continue
        group = schedule.group_of(p.year)
        if data and schedule.day_off_reason(data, today, group):
            continue
        if not data and today.weekday() == 6:
            continue
        lines = [f"🌅 <b>Good morning!</b> {schedule.pretty(today)}"]
        tt = brain.class_tt(p.branch, p.year, p.section) if p.branch and p.year and p.section else None
        if tt and tt.get("ok") and tt.get("periods"):
            todays = day_lines(tt["periods"], today)
            lines += todays or ["No classes in your timetable today."]
        exams = [e for e in brain.store.exams_between(today.isoformat(), today.isoformat())
                 if not e[0].audience or _fits(e[0].audience, p)]
        lines += [f"📝 Exam today: <b>{esc(sub)}</b>" + (f" ({s})" if s else "") for _, _, s, sub in exams[:4]]
        for it in schedule.items(data, group) if data else []:
            left = (it.start - today).days
            if it.kind == "exam" and 0 < left <= 7:
                lines.append(f"⏳ {esc(it.name)} in {left} day{'s' if left != 1 else ''}")
            elif it.kind == "exam" and it.start <= today <= it.end:
                lines.append(f"📝 {esc(it.name)} is on")
            elif it.kind == "holiday" and left == 1:
                lines.append(f"🏖 Tomorrow: {esc(it.name)}")
        if len(lines) > 1:
            out.append((uid, "\n".join(dict.fromkeys(lines)), None))
    return out
