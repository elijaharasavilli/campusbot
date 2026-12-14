"""v4.1 class roster: each class teacher gives the bot the class strength and the list of student IDs with names.
A class with a list is locked: only students whose ID is on it join that class (one Telegram account per ID).
Anyone else is asked to wait while the class teacher approves (✅ adds them to the list) or refuses.
Classes without a list work exactly as before. Mixed into Brain, so `self` is the college's Brain."""

from __future__ import annotations

import re
import time

from .ids import ID_RE, Klass, clean_id, looks_like_id, parse_class
from .replies import Button, Notify, PersonalNotify, Reply, Text, Toast, User, WithButtons, esc
from .roles import TOP, Role

WAIT_KEY = "roster_wait"  # students waiting for a class teacher: {user id: {...}}
PENDING_CLASS_KEY = "pending_class"  # joined a locked class's link, ID not checked yet: {user id: "CSE-1-B"}
SIZE_KEY = "roster_size"  # the class strength each teacher gave: {"CSE-1-B": 62}
HEADER_WORDS = {"name", "names", "id", "ids", "s", "no", "sno", "sl", "roll", "register", "reg", "number", "student",
                "students", "list", "class", "section", "year", "of", "and", "the", "dept", "department"}


def class_key(dept: str, year: int, section: str) -> str:
    return f"{dept.upper()}-{int(year or 0)}-{(section or '').upper()}"


def parse_key(key: str) -> tuple[str, int, str]:
    dept, _, rest = key.partition("-")
    year, _, sec = rest.partition("-")
    return dept, int(year) if year.isdigit() else 0, sec


def _is_id(tok: str) -> bool:
    t = clean_id(tok)
    return bool(ID_RE.match(t)) or looks_like_id(t)


def parse_roster(text: str) -> list[tuple[str, str]]:
    """(ID, name) pairs from typed lines, an Excel/PDF's text or a photo read by AI. One student per line; a name on
    the line after a lonely ID (Excel cells) is joined to it."""
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    i = 0
    while i < len(lines):
        toks = re.split(r"[\s,;|\t]+", lines[i])
        ids = [clean_id(t) for t in toks if _is_id(t)]
        if not ids:
            i += 1
            continue
        sid = ids[0]
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z.']*", re.sub(re.escape(sid), " ", lines[i], flags=re.I))
                 if w.lower().strip(".") not in HEADER_WORDS and not _is_id(w)]
        name = " ".join(words).strip(" .")
        if not name and i + 1 < len(lines) and not any(_is_id(t) for t in re.split(r"[\s,;|\t]+", lines[i + 1])):
            nxt = [w for w in re.findall(r"[A-Za-z][A-Za-z.']*", lines[i + 1]) if w.lower() not in HEADER_WORDS]
            if nxt:
                name = " ".join(nxt).strip(" .")
                i += 1
        if sid not in seen:
            seen.add(sid)
            rows.append((sid, name.title()[:100]))
        i += 1
    return rows


class RosterMixin:
    pending_roster: dict[int, dict]

    # ------------------------------------------------------------------ helpers
    def _locked(self, dept: str, year: int, section: str) -> bool:
        if not (dept and year and section):
            return False
        return (dept.upper(), int(year), section.upper()) in self.store.roster_classes()

    def _class_approvers(self, dept: str, year: int, section: str) -> list[int]:
        """Who approves a student for a class (or checks fee claims): its class teacher, else the HOD, else the
        admins. CRs are students too, so they never see other students' fee or join details."""
        rows = self.store.all_roles()
        same = [r for r in rows if r["dept"].upper() == dept.upper() and r["year"] == year
                and r["section"].upper() == section.upper()]
        ids = [r["user_id"] for r in same if r["role"] == "teacher"]
        if ids:
            return ids
        hods = [r["user_id"] for r in rows if r["role"] == "hod" and r["dept"].upper() == dept.upper()]
        return hods or self.admin_ids()

    def _roster_class_of(self, actor: Role, arg: str) -> Klass | None:
        """The class a /roster command is about: a teacher's own class, or the one an HOD/admin names."""
        k = parse_class(arg) if arg else None
        if actor.name in ("teacher", "cr") and actor.dept and actor.year and actor.section:
            return Klass(actor.dept, actor.year, actor.section)
        if k and k.year and k.section and (actor.name in TOP or (actor.name == "hod" and k.dept == actor.dept)):
            return k
        return None

    # ------------------------------------------------------------------ the class teacher's side
    def roster_prompt(self, cls: Klass) -> str:
        return (f"📋 <b>Class list for {esc(cls.label)}</b>\n\nHow many students are in your class? Type the number "
                "(e.g. <code>62</code>).\n\nThen send me the student list: <b>ID and name</b> of each student, as "
                "Excel, PDF, a photo, or typed lines like <code>24JUCS201 Ravi Kumar</code>. Only students on the "
                "list can join your class.")

    def roster_start(self, user: User, cls: Klass) -> list[Reply]:
        self.pending_roster[user.id] = {"t": time.monotonic(), "stage": "count", "cls": cls}
        return [Text(self.roster_prompt(cls))]

    def roster_text(self, user: User, text: str) -> list[Reply] | None:
        """A typed class strength or typed list, while the teacher is setting up the list (None = not waiting)."""
        st = self.pending_roster.get(user.id)
        if not st or time.monotonic() - st["t"] > 1800:
            self.pending_roster.pop(user.id, None)
            return None
        st["t"] = time.monotonic()
        clean = text.strip()
        if clean.lower() in ("cancel", "stop") and not self.pending_invite.get(user.id):
            self.pending_roster.pop(user.id, None)
            return [Text("OK, stopped. Send /roster any time to set up the class list.")]
        if st["stage"] == "count" and re.fullmatch(r"\d{1,3}", clean):
            sizes = self.store.get_setting(SIZE_KEY, {}) or {}
            cls = st["cls"]
            sizes[class_key(cls.dept, cls.year, cls.section)] = int(clean)
            self.store.set_setting(SIZE_KEY, sizes)
            st["stage"] = "list"
            return [Text(f"✅ {int(clean)} students. Now send the list (ID and name): Excel, PDF, a photo, or typed "
                         "lines like <code>24JUCS201 Ravi Kumar</code>.")]
        rows = parse_roster(text)
        if rows:
            return self.roster_rows(user, rows)
        return None  # not a number or a list: let the message be handled normally

    def roster_waiting(self, user: User) -> bool:
        st = self.pending_roster.get(user.id)
        return bool(st) and time.monotonic() - st["t"] <= 1800

    def roster_file(self, user: User, body: str) -> list[Reply]:
        """The list arrived as a file or photo (its text already read)."""
        st = self.pending_roster.get(user.id)
        if not st:
            r = self.role(user.id)
            cls = self._roster_class_of(r, "") if r else None
            if not cls:
                return [Text("Only a class teacher can send a class list (HODs/admins: /roster 1st year CSE-B first).")]
            self.pending_roster[user.id] = st = {"t": time.monotonic(), "stage": "list", "cls": cls}
        rows = parse_roster(body)
        if not rows:
            return [Text("❌ I couldn't find any student IDs in that file. Send an Excel/PDF with an ID and a name on "
                         "each row, a clear photo, or type lines like <code>24JUCS201 Ravi Kumar</code>.")]
        return self.roster_rows(user, rows)

    def roster_rows(self, user: User, rows: list[tuple[str, str]]) -> list[Reply]:
        st = self.pending_roster[user.id]
        st.update(rows=rows, stage="confirm", t=time.monotonic())
        cls: Klass = st["cls"]
        size = (self.store.get_setting(SIZE_KEY, {}) or {}).get(class_key(cls.dept, cls.year, cls.section))
        head = f"📋 <b>{esc(cls.label)}</b>: I found <b>{len(rows)}</b> students"
        if size:
            head += f" (you said {size})" + (" ✅" if size == len(rows) else " ⚠️")
        sample = "\n".join(f"• {esc(sid)} {esc(name)}" for sid, name in rows[:8])
        more = f"\n… and {len(rows) - 8} more" if len(rows) > 8 else ""
        no_name = sum(1 for _, n in rows if not n)
        warn = f"\n⚠️ {no_name} without a name." if no_name else ""
        return [Text(f"{head}.\n\n{sample}{more}{warn}\n\nSave this as the class list?",
                     [[Button("✅ Save list", "ro:ok"), Button("✖️ Cancel", "ro:x")]])]

    def _save_roster(self, user: User) -> list[Reply]:
        st = self.pending_roster.pop(user.id, None)
        if not st or not st.get("rows"):
            return [Toast("Expired"), Text("That list has expired. Send it again.", edit=True)]
        cls: Klass = st["cls"]
        n = self.store.roster_add(st["rows"], cls.dept, cls.year, cls.section, user.id, replace=True)
        on_list = {sid for sid, _ in st["rows"]}
        linked, outsiders = 0, []
        for uid, p, _seen in self.store.audience_users():
            sid = (p.student_id or "").upper()
            if sid in on_list:
                self.store.roster_link(sid, uid)
                self.store.set_profile(uid, branch=cls.dept, year=cls.year, section=cls.section)
                linked += 1
            elif (p.branch.upper(), p.year, p.section.upper()) == (cls.dept.upper(), cls.year, cls.section.upper()):
                outsiders.append(f"{p.student_id or '(no ID)'}")
        lines = [f"✅ Saved: <b>{n}</b> students on the {esc(cls.label)} list. {linked} of them already joined.",
                 "Only students on this list can join your class now. /missing shows who hasn't joined yet."]
        if outsiders:
            lines.append(f"\n⚠️ {len(outsiders)} student(s) already in your class aren't on the list: "
                         f"{esc(', '.join(outsiders[:15]))}. If they aren't yours: <code>/remove ID</code>.")
        return [Toast("✅"), Text("\n".join(lines), edit=True)]

    def roster_cmd(self, user: User, arg: str) -> list[Reply]:
        """/roster (summary) · /roster 1st year CSE-B · /roster add 24JUCS201 Ravi Kumar · /roster remove 24JUCS201"""
        r = self.role(user.id)
        if not r:
            return [Text("Only college staff can see class lists.")]
        parts = (arg or "").strip().split(None, 1)
        sub = parts[0].lower() if parts else ""
        if sub in ("add", "remove", "new"):
            cls = self._roster_class_of(r, "") if r.name in ("teacher", "cr") else None
            st = self.pending_roster.get(user.id)
            cls = cls or (st or {}).get("cls")
            if r.name == "cr":
                return [Text("Only the class teacher can change the class list.")]
            if not cls:
                return [Text("Which class? First: <code>/roster 1st year CSE-B</code>")]
            if sub == "new":
                return self.roster_start(user, cls)
            rest = parts[1] if len(parts) > 1 else ""
            if sub == "remove":
                entry = self.store.roster_entry(clean_id(rest))
                if not entry or (entry["dept"], entry["year"], entry["section"]) != (cls.dept, cls.year, cls.section):
                    return [Text(f"{esc(rest)} isn't on the {esc(cls.label)} list.")]
                self.store.roster_remove(entry["student_id"])
                return [Text(f"🗑 Removed {esc(entry['student_id'])} from the {esc(cls.label)} list.")]
            rows = parse_roster(rest)
            if not rows:
                return [Text("Usage: <code>/roster add 24JUCS201 Ravi Kumar</code>")]
            n = self.store.roster_add(rows, cls.dept, cls.year, cls.section, user.id)
            return [Text(f"✅ Added {n} student(s) to the {esc(cls.label)} list.")]
        cls = self._roster_class_of(r, arg)
        if not cls:
            if r.name in ("hod", *TOP):
                return [Text("Which class? e.g. <code>/roster 1st year CSE-B</code>")]
            return [Text("Only class teachers and CRs have a class list.")]
        if r.name in ("hod", *TOP):
            self.pending_roster[user.id] = {"t": time.monotonic(), "stage": "list", "cls": cls}
        rows = self.store.roster_of(cls.dept, cls.year, cls.section)
        if not rows:
            if r.name == "cr":
                return [Text(f"{esc(cls.label)} has no class list yet. Your class teacher can send it.")]
            return self.roster_start(user, cls)
        size = (self.store.get_setting(SIZE_KEY, {}) or {}).get(class_key(cls.dept, cls.year, cls.section))
        joined = sum(1 for x in rows if x["user_id"])
        text = (f"📋 <b>{esc(cls.label)}</b>: {len(rows)} on the list" + (f" (class strength {size})" if size else "")
                + f", <b>{joined}</b> joined.\n\n/missing: who hasn't joined\n<code>/roster add 24JUCS201 Ravi</code>"
                  " · <code>/roster remove 24JUCS201</code>\n<code>/roster new</code>: send a whole new list")
        return [Text(text)]

    def missing_cmd(self, user: User, arg: str = "") -> list[Reply]:
        r = self.role(user.id)
        cls = self._roster_class_of(r, arg) if r else None
        if not cls:
            return [Text("Usage: <code>/missing</code> (class teachers), or <code>/missing 1st year CSE-B</code>.")]
        rows = [x for x in self.store.roster_of(cls.dept, cls.year, cls.section) if not x["user_id"]]
        if not self.store.roster_of(cls.dept, cls.year, cls.section):
            return [Text(f"{esc(cls.label)} has no class list yet: /roster")]
        if not rows:
            return [Text(f"🎉 Everyone on the {esc(cls.label)} list has joined.")]
        lines = [f"🙋 <b>{len(rows)}</b> from {esc(cls.label)} haven't joined yet (share the class join link in your "
                 "WhatsApp group):"] + [f"• {esc(x['student_id'])} {esc(x['name'])}" for x in rows[:80]]
        if len(rows) > 80:
            lines.append(f"… and {len(rows) - 80} more")
        return [Text("\n".join(lines))]

    # ------------------------------------------------------------------ the student's side
    def roster_join_gate(self, user: User, dept: str, year: int, section: str) -> list[Reply] | None:
        """A student opened a class's join link. Locked class: don't put them in it yet (None = not locked)."""
        if not self._locked(dept, year, section):
            return None
        waiting = self.store.get_setting(PENDING_CLASS_KEY, {}) or {}
        waiting[str(user.id)] = class_key(dept, year, section)
        self.store.set_setting(PENDING_CLASS_KEY, waiting)
        sid = self.store.profile(user.id).student_id
        if sid:
            return self.roster_check_id(user, sid) or self._ask_approval(user, sid, dept, year, section)
        return []

    def roster_check_id(self, user: User, sid: str) -> list[Reply] | None:
        """The student typed their ID. On a class list: they're placed in that class (or refused if another account
        already has it). Not on any list: None, unless they came through a locked class's link (then: approval)."""
        sid = clean_id(sid)
        entry = self.store.roster_entry(sid)
        waiting = self.store.get_setting(PENDING_CLASS_KEY, {}) or {}
        if entry:
            if entry["user_id"] and entry["user_id"] != user.id:
                self._set_wait(user, sid, entry["dept"], entry["year"], entry["section"], "move")
                cls = Klass(entry["dept"], entry["year"], entry["section"])
                msg = (f"🔁 {esc(user.name or 'A student')} says ID <b>{esc(sid)}</b> ({esc(entry['name'])}) is "
                       "theirs, but another Telegram account already joined with it (a new phone?).")
                return [Text(f"⚠️ ID {esc(sid)} is already used by another Telegram account. I've asked your class "
                             "teacher to check."),
                        PersonalNotify([(u, msg, WithButtons([[Button("✅ Move the ID to this account",
                                                                      f"ro:ap:{user.id}"),
                                                               Button("❌ No", f"ro:no:{user.id}")]]))
                                        for u in self._class_approvers(cls.dept, cls.year, cls.section)])]
            self.store.roster_link(sid, user.id)
            self.store.set_profile(user.id, student_id=sid, branch=entry["dept"], year=entry["year"],
                                   section=entry["section"])
            if str(user.id) in waiting:
                waiting.pop(str(user.id))
                self.store.set_setting(PENDING_CLASS_KEY, waiting)
            cls = Klass(entry["dept"], entry["year"], entry["section"])
            who = f" as <b>{esc(entry['name'])}</b>" if entry["name"] else ""
            return [Text(f"✅ ID <b>{esc(sid)}</b> saved. You're in <b>{esc(cls.label)}</b>{who}.")]
        key = waiting.get(str(user.id))
        if key:
            dept, year, section = parse_key(key)
            self.store.set_profile(user.id, student_id=sid)
            return self._ask_approval(user, sid, dept, year, section)
        return None

    def roster_section_gate(self, user: User, dept: str, year: int, section: str) -> list[Reply] | None:
        """A student picked a section. Locked class and their ID isn't on its list -> ask the teacher (None = OK)."""
        if not self._locked(dept, year, section):
            return None
        sid = self.store.profile(user.id).student_id
        entry = self.store.roster_entry(sid) if sid else None
        if entry and (entry["dept"], entry["year"], entry["section"]) == (dept.upper(), year, section.upper()):
            return None
        return self._ask_approval(user, sid or "", dept, year, section)

    def _set_wait(self, user: User, sid: str, dept: str, year: int, section: str, kind: str = "join") -> None:
        wait = self.store.get_setting(WAIT_KEY, {}) or {}
        wait[str(user.id)] = {"sid": sid, "dept": dept.upper(), "year": int(year), "section": section.upper(),
                              "name": (user.name or "")[:100], "kind": kind, "at": int(time.time())}
        self.store.set_setting(WAIT_KEY, wait)

    def _ask_approval(self, user: User, sid: str, dept: str, year: int, section: str) -> list[Reply]:
        cls = Klass(dept.upper(), year, section.upper())
        self._set_wait(user, sid, dept, year, section)
        who = esc(user.name or "A student") + (f" (ID <b>{esc(sid)}</b>)" if sid else " (no ID given)")
        msg = f"🙋 {who} wants to join <b>{esc(cls.label)}</b>, but isn't on your class list."
        buttons = WithButtons([[Button("✅ Add to my class", f"ro:ap:{user.id}"),
                                Button("❌ Not my student", f"ro:no:{user.id}")]])
        return [Text(f"⏳ Your ID isn't on the <b>{esc(cls.label)}</b> class list yet. I've asked your class teacher; "
                     "you'll get a message when they approve."),
                PersonalNotify([(u, msg, buttons) for u in self._class_approvers(cls.dept, cls.year, cls.section)])]

    def roster_button(self, user: User, parts: list[str]) -> list[Reply]:
        what = parts[1] if len(parts) > 1 else ""
        if what == "ok":
            return self._save_roster(user)
        if what == "x":
            self.pending_roster.pop(user.id, None)
            return [Toast("Cancelled"), Text("OK, the list wasn't saved.", edit=True)]
        if what not in ("ap", "no") or len(parts) < 3 or not parts[2].lstrip("-").isdigit():
            return [Toast("?")]
        uid = int(parts[2])
        wait = self.store.get_setting(WAIT_KEY, {}) or {}
        w = wait.get(str(uid))
        if not w:
            return [Toast("Already handled"), Text("✔️ Already handled.", edit=True)]
        actor = self.role(user.id)
        if not actor or not self._may_handle_student(actor, w["dept"], w["year"], w["section"]):
            return [Toast("Not your class")]
        wait.pop(str(uid))
        self.store.set_setting(WAIT_KEY, wait)
        pend = self.store.get_setting(PENDING_CLASS_KEY, {}) or {}
        if pend.pop(str(uid), None):
            self.store.set_setting(PENDING_CLASS_KEY, pend)
        cls = Klass(w["dept"], w["year"], w["section"])
        if what == "no":
            return [Toast("OK"), Text(f"❌ Not added: {esc(w['name'])} ({esc(w['sid'] or '-')}).", edit=True),
                    Notify([uid], f"❌ Your class teacher said you're not in <b>{esc(cls.label)}</b>. Please join "
                                  "with your own class's link, or talk to your class teacher.")]
        if w["sid"]:
            if w["kind"] == "move":
                old = self.store.roster_entry(w["sid"])
                if old and old["user_id"] and old["user_id"] != uid:
                    self.store.set_profile(old["user_id"], student_id="", section="")
            else:
                self.store.roster_add([(w["sid"], w["name"])], cls.dept, cls.year, cls.section, user.id)
            self.store.roster_link(w["sid"], uid)
        self.store.set_profile(uid, branch=cls.dept, year=cls.year, section=cls.section,
                               **({"student_id": w["sid"]} if w["sid"] else {}))
        return [Toast("✅"), Text(f"✅ {esc(w['name'])} ({esc(w['sid'] or '-')}) is now in {esc(cls.label)}.",
                                  edit=True),
                Notify([uid], f"✅ Your class teacher approved you. You're in <b>{esc(cls.label)}</b>.")]
