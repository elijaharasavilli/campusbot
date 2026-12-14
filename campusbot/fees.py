"""v4.1 fee reminders. The fee (name + due date) comes from the college calendar (an event of kind "fee").

Before the deadline
  10:00  every student who hasn't been asked: "Have you paid?" [✅ I paid] [⏳ Pending]
  18:00  daily reminder to everyone not paid and not waiting for a check ("Today is the last day" on the due date)
  "I paid" -> no more reminders; the class teacher checks it (optional receipt photo or transaction ID)
  Wed + Sat 20:00  each class teacher: the students who said "I paid" ([✅ Paid] [❌ Not paid]) + how many pending.
         ❌ -> reminders again from the next day. A teacher who leaves claims unchecked on 2 check days -> the HOD is told.
  The teacher can upload the office's paid / unpaid list (#fees) any day: IDs are matched.
After the deadline
  the next day 10:00  each class teacher: still unpaid students, "did they pay?" and "remind them daily until they
         pay?" Yes -> daily 18:00 reminders to only those students until the teacher marks them paid.
Saturday 20:30  the dean gets every department and year; each HOD gets their own department.

A student's fee status is seen only by them, their class teacher, their HOD, the dean and the owner.
Mixed into Brain, so `self` is the college's Brain; the *_items functions build the scheduled messages."""

from __future__ import annotations

import re
import time
import zlib
from datetime import UTC, date, datetime, timedelta

from .i18n import t
from .ids import Klass, clean_id
from .replies import Button, Notify, PersonalNotify, ReceiptPhoto, Reply, Text, Toast, User, WithButtons, esc
from .roster import class_key, parse_key, parse_roster
from .store import LOCAL_TZ

OPEN_BEFORE = 30  # days before the due date the bot starts asking
OPEN_AFTER = 120  # days after it the fee is forgotten
MISSES_KEY = "fee_misses"  # {fee hash: {class key: missed check days in a row}}
AFTER_KEY = "fee_after_done"  # fees whose after-deadline question was sent
ROWS_PER_MESSAGE = 20


class Fee:
    def __init__(self, name: str, due: date):
        self.name, self.due = name, due
        self.key = f"{due.isoformat()} {name}"[:80]
        self.h = format(zlib.crc32(self.key.encode()), "08x")

    def __repr__(self) -> str:
        return f"Fee({self.key})"


def open_fees(brain, today: date) -> list[Fee]:
    from . import schedule

    out = []
    for it in schedule.items(schedule.get(brain.store)):
        if it.kind == "fee" and it.start - timedelta(days=OPEN_BEFORE) <= today <= it.start + timedelta(days=OPEN_AFTER):
            out.append(Fee(it.name, it.start))
    return out


def fee_by_hash(brain, h: str, today: date) -> Fee | None:
    return next((f for f in open_fees(brain, today) if f.h == h), None)


def students(brain) -> list[tuple[int, object]]:
    """Students who can get fee messages: joined, not staff, with an ID or a class."""
    staff = {r["user_id"] for r in brain.store.all_roles()}
    return [(uid, p) for uid, p, _seen in brain.store.audience_users()
            if uid not in staff and (p.student_id or (p.branch and p.year))]


def _today() -> date:
    return datetime.now(LOCAL_TZ).date()


def _local_day(dt) -> date | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(LOCAL_TZ).date()


def _who(p, uid: int, names: dict[str, str]) -> str:
    sid = (p.student_id or "").upper()
    name = names.get(sid) or ""
    return f"{name} ({sid})" if name and sid else name or sid or f"#{uid}"


def _ask_buttons(f: Fee, lang: str) -> WithButtons:
    return WithButtons([[Button(t("fee_btn_paid", lang), f"fe:paid:{f.h}"),
                         Button(t("fee_btn_pending", lang), f"fe:pend:{f.h}")]])


# --------------------------------------------------------------------------- scheduled messages
def ask_items(brain, today: date) -> list:
    """10:00: ask every student who hasn't been asked about each open fee (before its due date)."""
    out = []
    for f in open_fees(brain, today):
        if today > f.due:
            continue
        rows = brain.store.fee_rows(f.key)
        for uid, p in students(brain):
            if uid in rows:
                continue
            brain.store.fee_set(f.key, uid, status="asked")
            out.append((uid, t("fee_ask", p.lang, fee=esc(f.name), due=f.due.strftime("%d %b")),
                        _ask_buttons(f, p.lang)))
    return out


def remind_items(brain, today: date) -> list:
    """18:00: everyone who hasn't paid and isn't waiting for the teacher's check (after the deadline: only the
    students the teacher said to keep reminding). Not on the day a teacher just said ❌ (reminders start next day)."""
    out = []
    for f in open_fees(brain, today):
        rows = brain.store.fee_rows(f.key)
        for uid, p in students(brain):
            row = rows.get(uid)
            if row is None or row["status"] not in ("asked", "pending"):
                continue
            if today > f.due and not row["remind_after"]:
                continue
            if row["updated_by"] and _local_day(row["updated_at"]) == today:
                continue  # a teacher changed it today: the reminders start tomorrow
            key = "fee_last" if today == f.due else "fee_remind" if today < f.due else "fee_late"
            out.append((uid, t(key, p.lang, fee=esc(f.name), due=f.due.strftime("%d %b")),
                        WithButtons([[Button(t("fee_btn_paid", p.lang), f"fe:paid:{f.h}")]])))
    return out


def _by_class(brain, f: Fee) -> dict[str, list[tuple[int, object, dict]]]:
    rows = brain.store.fee_rows(f.key)
    out: dict[str, list] = {}
    for uid, p in students(brain):
        if uid in rows:
            out.setdefault(class_key(p.branch, p.year, p.section), []).append((uid, p, rows[uid]))
    return out


def check_items(brain, today: date, now: datetime | None = None) -> list:
    """Wednesday + Saturday 20:00: each class teacher checks the students who said "I paid"."""
    now = now or datetime.now(UTC)
    out = []
    misses_all = brain.store.get_setting(MISSES_KEY, {}) or {}
    for f in open_fees(brain, today):
        misses = misses_all.setdefault(f.h, {})
        for key, members in _by_class(brain, f).items():
            dept, year, sec = parse_key(key)
            claimed = [(uid, p, r) for uid, p, r in members if r["status"] == "claimed"]
            pending = sum(1 for _, _, r in members if r["status"] in ("asked", "pending"))
            old = [x for x in claimed if x[2]["claimed_at"] is not None
                   and _local_day(x[2]["claimed_at"]) is not None and _local_day(x[2]["claimed_at"]) < today - timedelta(days=2)]
            misses[key] = misses.get(key, 0) + 1 if old else 0
            if not claimed and not pending:
                continue
            approvers = brain._class_approvers(dept, year, sec) if dept else brain.admin_ids()
            label = Klass(dept, year, sec).label if dept else "students without a class"
            names = {r["student_id"]: r["name"] for r in brain.store.roster_of(dept, year, sec)} if dept else {}
            head = (f"💰 <b>{esc(f.name)}</b> (due {f.due.strftime('%d %b')}), {esc(label)}\n"
                    f"⏳ Still pending: <b>{pending}</b>\n")
            if not claimed:
                for a in approvers:
                    out.append((a, head + "Nobody is waiting for your check today.", None))
                continue
            for i in range(0, len(claimed), ROWS_PER_MESSAGE):
                chunk = claimed[i:i + ROWS_PER_MESSAGE]
                lines = [head + f"🧾 Said they paid ({len(claimed)}), please check:"]
                rows_b = []
                for uid, p, r in chunk:
                    who = _who(p, uid, names)
                    proof = r["proof"]
                    extra = " · 📷 receipt sent" if proof.startswith("photo:") else f" · txn {esc(proof)}" if proof else ""
                    lines.append(f"• {esc(who)}{extra}")
                    rows_b.append([Button(f"✅ {who[:24]}", f"fe:ok:{f.h}:{uid}"), Button("❌ Not paid", f"fe:no:{f.h}:{uid}")])
                    if proof.startswith("photo:"):
                        rows_b.append([Button(f"📷 Receipt of {who[:20]}", f"fe:rc:{f.h}:{uid}")])
                for a in approvers:
                    out.append((a, "\n".join(lines), WithButtons(rows_b)))
            if misses[key] >= 2 and dept:
                hods = [r["user_id"] for r in brain.store.all_roles() if r["role"] == "hod" and r["dept"] == dept]
                for hd in hods or brain.top_ids():
                    out.append((hd, f"⚠️ {esc(label)}: {len(old)} fee claim(s) for <b>{esc(f.name)}</b> are still "
                                    f"unchecked after {misses[key]} check days. Please remind the class teacher.", None))
    brain.store.set_setting(MISSES_KEY, misses_all)
    return out


def after_items(brain, today: date) -> list:
    """The day after the deadline (once per fee): each class teacher gets the students who still haven't paid."""
    done = set(brain.store.get_setting(AFTER_KEY, []) or [])
    out = []
    for f in open_fees(brain, today):
        if today <= f.due or f.key in done:
            continue
        done.add(f.key)
        for key, members in _by_class(brain, f).items():
            unpaid = [(uid, p, r) for uid, p, r in members if r["status"] in ("asked", "pending", "claimed")]
            if not unpaid:
                continue
            dept, year, sec = parse_key(key)
            names = {r["student_id"]: r["name"] for r in brain.store.roster_of(dept, year, sec)} if dept else {}
            label = Klass(dept, year, sec).label if dept else "students without a class"
            lines = [f"💰 The deadline for <b>{esc(f.name)}</b> ({f.due.strftime('%d %b')}) has passed. "
                     f"{esc(label)}: <b>{len(unpaid)}</b> not confirmed as paid. Did they pay?"]
            rows_b = []
            for uid, p, r in unpaid[:40]:
                who = _who(p, uid, names)
                lines.append(f"• {esc(who)}" + (" (said they paid)" if r["status"] == "claimed" else ""))
                rows_b.append([Button(f"✅ {who[:30]} paid", f"fe:ok:{f.h}:{uid}")])
            rows_b.append([Button("🔔 Remind the rest daily until they pay", f"fe:rm:{f.h}:{key}")])
            rows_b.append([Button("🔕 Don't remind them", f"fe:st:{f.h}:{key}")])
            for a in (brain._class_approvers(dept, year, sec) if dept else brain.admin_ids()):
                out.append((a, "\n".join(lines), WithButtons(rows_b)))
    brain.store.set_setting(AFTER_KEY, sorted(done))
    return out


def report_items(brain, today: date) -> list:
    """Saturday 20:30: the dean gets every department and year, each HOD their own department."""
    out = []
    roles = brain.store.all_roles()
    for f in open_fees(brain, today):
        by_dept: dict[str, list[str]] = {}
        totals: dict[str, list[int]] = {}
        for key, members in sorted(_by_class(brain, f).items()):
            dept, year, sec = parse_key(key)
            paid = sum(1 for *_, r in members if r["status"] == "paid")
            claimed = sum(1 for *_, r in members if r["status"] == "claimed")
            pending = len(members) - paid - claimed - sum(1 for *_, r in members if r["status"] == "stopped")
            label = Klass(dept, year, sec).label if dept else "no class"
            by_dept.setdefault(dept or "-", []).append(
                f"• {esc(label)}: {paid} paid, {claimed} to check, <b>{pending}</b> pending")
            tot = totals.setdefault(dept or "-", [0, 0, 0])
            tot[0] += paid
            tot[1] += claimed
            tot[2] += pending
        if not by_dept:
            continue
        head = f"📊 <b>{esc(f.name)}</b> (due {f.due.strftime('%d %b')}), week report"
        for dept, lines in by_dept.items():
            for hd in [r["user_id"] for r in roles if r["role"] == "hod" and r["dept"] == dept]:
                out.append((hd, head + f"\n<b>{esc(dept)}</b>\n" + "\n".join(lines), None))
        whole = [head] + [f"<b>{esc(d)}</b>: {a} paid, {b} to check, <b>{c}</b> pending\n" + "\n".join(by_dept[d])
                          for d, (a, b, c) in sorted(totals.items())]
        for top in brain.top_ids():
            out.append((top, "\n\n".join(whole), None))
    return out


# --------------------------------------------------------------------------- buttons, uploads, proof
class FeeMixin:
    pending_fee_proof: dict[int, tuple[float, str]]
    pending_fee_list: dict[int, dict]

    def fee_button(self, user: User, parts: list[str]) -> list[Reply]:
        what = parts[1] if len(parts) > 1 else ""
        f = fee_by_hash(self, parts[2], _today()) if len(parts) > 2 else None
        lang = self.lang(user)
        if f is None:
            return [Toast(t("expired", lang))]
        if what in ("paid", "pend"):
            row = self.store.fee_get(f.key, user.id)
            if row and row["status"] == "paid":
                return [Toast("✅"), Text(t("fee_already_paid", lang), edit=True)]
            if what == "pend":
                self.store.fee_set(f.key, user.id, status="pending")
                return [Toast("⏳"), Text(t("fee_pending_ok", lang, fee=esc(f.name), due=f.due.strftime("%d %b")),
                                          [[Button(t("fee_btn_paid", lang), f"fe:paid:{f.h}")]], edit=True)]
            self.store.fee_set(f.key, user.id, status="claimed", claimed_at=datetime.now(UTC), remind_after=False)
            self.pending_fee_proof[user.id] = (time.monotonic(), f.key)
            return [Toast("🧾"), Text(t("fee_claimed", lang), edit=True)]
        actor = self.role(user.id)
        if not actor:
            return [Toast("Only staff")]
        if what in ("rm", "st"):  # after the deadline: remind the rest daily, or stop
            key = ":".join(parts[3:])
            dept, year, sec = parse_key(key)
            if dept and not self._may_handle_student(actor, dept, year, sec):
                return [Toast("Not your class")]
            n = 0
            for uid, _p, r in _by_class(self, f).get(key, []):
                if r["status"] in ("asked", "pending", "claimed"):
                    if what == "rm":
                        self.store.fee_set(f.key, uid, by=user.id, status="pending", remind_after=True)
                    else:
                        self.store.fee_set(f.key, uid, by=user.id, status="stopped")
                    n += 1
            msg = (f"🔔 OK: {n} student(s) get a reminder every day at 6 PM until you mark them paid."
                   if what == "rm" else f"🔕 OK: no more fee messages to {n} student(s).")
            return [Toast("✅"), Text(msg)]
        if len(parts) < 4 or not parts[3].lstrip("-").isdigit():
            return [Toast("?")]
        uid = int(parts[3])
        p = self.store.profile(uid)
        if not self._may_handle_student(actor, p.branch, p.year, p.section):
            return [Toast("Not your class")]
        row = self.store.fee_get(f.key, uid) or {}
        who = esc(p.student_id or f"#{uid}")
        if what == "rc":
            proof = row.get("proof", "")
            if not proof.startswith("photo:"):
                return [Toast("No receipt")]
            return [Toast("📷"), Notify([user.id], f"🧾 Receipt from {who}", doc=ReceiptPhoto(proof[6:]))]
        if what == "ok":
            if row.get("status") == "paid":
                return [Toast("Already paid")]
            self.store.fee_set(f.key, uid, by=user.id, status="paid", remind_after=False)
            return [Toast(f"✅ {who}"), Notify([uid], t("fee_confirmed", p.lang, fee=esc(f.name)))]
        if what == "no":
            self.store.fee_set(f.key, uid, by=user.id, status="pending", proof="")
            return [Toast(f"❌ {who}"), Notify([uid], t("fee_rejected", p.lang, fee=esc(f.name)))]
        return [Toast("?")]

    def fee_proof(self, user: User, text: str = "", photo_id: str = "") -> list[Reply] | None:
        """The receipt photo or transaction ID right after "I paid" (None = not waiting for one)."""
        got = self.pending_fee_proof.get(user.id)
        if not got or time.monotonic() - got[0] > 900:
            self.pending_fee_proof.pop(user.id, None)
            return None
        if text and not re.search(r"\d{5,}|[A-Z0-9]{8,}", text.upper()):
            return None  # not a transaction ID: an ordinary message
        self.pending_fee_proof.pop(user.id, None)
        proof = f"photo:{photo_id}" if photo_id else re.sub(r"\s+", " ", text).strip()[:120]
        self.store.fee_set(got[1], user.id, proof=proof)
        return [Text(t("fee_proof_ok", self.lang(user)))]

    # ------------------------------------------------------------------ the office's paid / unpaid list
    def fee_list_upload(self, user: User, body: str) -> list[Reply]:
        fs = open_fees(self, _today())
        if not fs:
            return [Text("💰 There's no open fee in the college calendar right now.")]
        ids = [sid for sid, _ in parse_roster(body)]
        if not ids:
            return [Text("❌ I couldn't find any student IDs in that list.")]
        f = min(fs, key=lambda x: abs((x.due - _today()).days))
        self.pending_fee_list[user.id] = {"t": time.monotonic(), "ids": ids, "fee": f.key}
        return [Text(f"💰 <b>{esc(f.name)}</b>: I found <b>{len(ids)}</b> student IDs. Is this the list of students "
                     "who <b>paid</b>, or who <b>haven't paid</b>?",
                     [[Button("✅ They paid", f"fl:paid:{f.h}"), Button("⏳ They haven't paid", f"fl:unpaid:{f.h}")],
                      [Button("✖️ Cancel", f"fl:x:{f.h}")]])]

    def fee_list_button(self, user: User, parts: list[str]) -> list[Reply]:
        st = self.pending_fee_list.pop(user.id, None)
        what = parts[1] if len(parts) > 1 else ""
        if what == "x":
            return [Toast("Cancelled"), Text("OK, nothing changed.", edit=True)]
        actor = self.role(user.id)
        f = fee_by_hash(self, parts[2], _today()) if len(parts) > 2 else None
        if what == "rest" and actor and f:
            key = ":".join(parts[3:])
            dept, year, sec = parse_key(key)
            if not self._may_handle_student(actor, dept, year, sec):
                return [Toast("Not your class")]
            if not st or st.get("fee") != f.key or time.monotonic() - st["t"] > 1800:
                return [Toast("Expired"), Text("That has expired. Send the unpaid list again.", edit=True)]
            self.pending_fee_list[user.id] = st  # more classes from the same list can still be tapped
            n = 0
            for uid, _p, r in _by_class(self, f).get(key, []):
                if uid in st.get("unpaid", ()):
                    continue  # on the unpaid list: never marked paid here
                if r["status"] in ("asked", "pending", "claimed"):
                    self.store.fee_set(f.key, uid, by=user.id, status="paid", remind_after=False)
                    n += 1
            return [Toast("✅"), Text(f"✅ Marked {n} other student(s) of {esc(Klass(dept, year, sec).label)} as paid.",
                                      edit=True)]
        if not st or not actor or not f or time.monotonic() - st["t"] > 1800:
            return [Toast("Expired"), Text("That list has expired. Send it again.", edit=True)]
        by_id = self.store.users_with_ids()
        done, skipped, unknown, out_msgs, unpaid_uids = 0, 0, [], [], []
        classes = set()
        for sid in st["ids"]:
            uid = by_id.get(clean_id(sid))
            if uid is None:
                unknown.append(sid)
                continue
            p = self.store.profile(uid)
            if not self._may_handle_student(actor, p.branch, p.year, p.section):
                skipped += 1
                continue
            classes.add(class_key(p.branch, p.year, p.section))
            if what == "paid":
                self.store.fee_set(f.key, uid, by=user.id, status="paid", remind_after=False)
                out_msgs.append((uid, t("fee_confirmed", p.lang, fee=esc(f.name)), None))
            else:
                self.store.fee_set(f.key, uid, by=user.id, status="pending", remind_after=_today() > f.due, proof="")
                unpaid_uids.append(uid)
                out_msgs.append((uid, t("fee_rejected", p.lang, fee=esc(f.name)), None))
            done += 1
        lines = [f"✅ {done} student(s) marked as {'paid' if what == 'paid' else 'not paid'}."]
        if unknown:
            lines.append(f"🙈 {len(unknown)} ID(s) haven't joined the bot: {esc(', '.join(unknown[:15]))}")
        if skipped:
            lines.append(f"⛔ {skipped} aren't in your class (skipped).")
        buttons = []
        if what == "unpaid":
            lines.append("Reminders for them start tomorrow at 6 PM.")
            self.pending_fee_list[user.id] = {"t": time.monotonic(), "fee": f.key, "unpaid": set(unpaid_uids)}
            buttons = [[Button(f"✅ Mark everyone else in {Klass(*parse_key(k)).label[:30]} as paid",
                               f"fl:rest:{f.h}:{k}")] for k in sorted(classes)[:4]]
        return [Toast("✅"), Text("\n".join(lines), buttons, edit=True)] + ([PersonalNotify(out_msgs)] if out_msgs else [])

    def fee_status(self, user: User) -> list[Reply]:
        """/fee for a student: their own status."""
        lang = self.lang(user)
        fs = open_fees(self, _today())
        if not fs:
            return [Text(t("fee_none", lang))]
        lines = []
        rows_b = []
        for f in fs:
            r = self.store.fee_get(f.key, user.id) or {"status": "asked"}
            word = {"paid": "✅ paid (confirmed)", "claimed": "🧾 you said paid, waiting for your class teacher's check",
                    "stopped": "-", "pending": "⏳ pending", "asked": "⏳ pending"}[r["status"]]
            lines.append(f"💰 <b>{esc(f.name)}</b>, due {f.due.strftime('%d %b')}: {word}")
            if r["status"] in ("asked", "pending"):
                rows_b.append([Button(t("fee_btn_paid", lang), f"fe:paid:{f.h}")])
        return [Text("\n".join(lines), rows_b)]
