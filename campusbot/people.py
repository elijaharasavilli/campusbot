"""v4 people tools for one college: the named invite wizard, join links (whole college, department or class),
the QR join poster, the team list, renaming staff, removing or moving people, the yearly /promote and the
college settings page. Mixed into Brain, so `self` is the college's Brain."""

from __future__ import annotations

import re
import secrets
import time

from .ids import Klass, parse_class
from .replies import Button, Notify, Reply, SendPhoto, Text, Toast, User, esc
from .roles import ADMIN_TITLES, INVITES, PLATFORM, RANK, TOP, Role, can_assign, ordinal

WIZARD_SECONDS = 900  # an unfinished invite is forgotten after 15 minutes
ROLE_BUTTONS = {"trusted": "🛡 Trusted admin (every college)", "dean": "🎓 College admin", "hod": "🏛 HOD",
                "teacher": "👩‍🏫 Class teacher", "cr": "🙋 CR", "student": "🎒 Students (join link)"}
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_code(n: int = 7) -> str:
    return "".join(secrets.choice(CODE_CHARS) for _ in range(n))


def scope_words(dept: str, year: int, section: str) -> str:
    """Who a student link is for, in words."""
    if not dept:
        return "the whole college"
    if not year:
        return f"{dept} department"
    cls = f"{dept}-{section}" if section else dept
    return f"{cls} {ordinal(year)} year"


class PeopleMixin:
    pending_invite: dict[int, dict]

    # ------------------------------------------------------------------ helpers
    def known_branches(self) -> list[str]:
        """Branches this college uses: from its ID codes, its students and its staff."""
        found = {v.upper() for v in (self.store.get_setting("dept_codes", {}) or {}).values()}
        found |= {p.branch.upper() for _, p, _ in self.store.audience_users() if p.branch}
        found |= {r["dept"].upper() for r in self.store.all_roles() if r.get("dept")}
        return sorted(x for x in found if x)

    def sections(self) -> list[str]:
        return self.store.get_setting("sections", ["A", "B", "C", "D"]) or ["A", "B", "C", "D"]

    def last_year(self) -> int:
        return int(self.store.get_setting("years", 4) or 4)

    def bot_link(self, code: str) -> str | None:
        return f"https://t.me/{self.s.bot_username}?start=inv_{code}" if self.s.bot_username else None

    def _invite_lines(self, code: str, who: str, once: bool) -> list[str]:
        how = "works once, for 7 days" if once else "works for everyone you share it with, until you turn it off (/links)"
        lines = [f"✉️ <b>{esc(who)}</b> ({how})", ""]
        link = self.bot_link(code)
        if link:
            lines.append(f"Telegram: {link}")
        lines.append(f"WhatsApp or Telegram: send <code>join {code}</code> to the bot")
        return lines

    # ------------------------------------------------------------------ the invite wizard
    def invite(self, user: User, arg: str = "") -> list[Reply]:
        actor = self.role(user.id)
        if not actor:
            return [Text("Only college staff can invite people.")]
        allowed = list(INVITES.get(actor.name, ()))
        if actor.name == "owner" and getattr(self, "hub", None) is not None:
            allowed.insert(0, "trusted")
        st: dict = {"t": time.monotonic(), "by": actor}
        parts = (arg or "").strip().split(None, 1)
        if parts and parts[0].lower() in allowed:  # "/invite hod CSE": skip the questions already answered
            st["role"] = parts[0].lower()
            k = parse_class(parts[1]) if len(parts) > 1 else None
            if k:
                st.update(dept=k.dept, year=k.year, section=k.section)
                if st["role"] == "hod":
                    st.update(year=0, section="")
            self.pending_invite[user.id] = st
            return self._wizard(user)
        self.pending_invite[user.id] = st
        rows = [[Button(ROLE_BUTTONS[r], f"iv:r:{r}")] for r in allowed]
        rows.append([Button("✖️ Cancel", "iv:x")])
        return [Text("✉️ <b>Who do you want to invite?</b>", rows)]

    def _wizard(self, user: User) -> list[Reply]:
        """Ask the next thing the invite still needs, or show the confirm card."""
        st = self.pending_invite.get(user.id)
        if not st:
            return [Text("That invite has expired. Start again with /invite.")]
        actor: Role = st["by"]
        role = st.get("role")
        cancel = [Button("✖️ Cancel", "iv:x")]
        if role != "student" and not st.get("name"):
            st["wait"] = "name"
            what = {"trusted": "trusted admin", "dean": "college admin", "hod": "HOD", "teacher": "class teacher",
                    "cr": "CR"}[role]
            return [Text(f"✍️ What is the {what}'s <b>name</b>? (e.g. <code>Rohit</code>)", [cancel])]
        if role == "trusted":
            return self._confirm(user)
        if role == "dean":
            if not st.get("title"):
                st["wait"] = "title"
                rows = [[Button(x, f"iv:t:{x}") for x in ADMIN_TITLES]]
                rows.append([Button("✍️ Type another title", "iv:t:_")])
                return [Text(f"🎓 What is <b>{esc(st['name'])}</b>'s title?", [*rows, cancel])]
            return self._confirm(user)
        # a branch is needed for HOD / class teacher / CR, and for a student link below the whole college
        if actor.name in ("hod", "teacher", "cr"):
            st.setdefault("dept", actor.dept)
        if actor.name in ("teacher", "cr"):
            st.setdefault("year", actor.year)
            st.setdefault("section", actor.section)
        if "dept" not in st:
            st["wait"] = "branch"
            rows = [[Button(b, f"iv:b:{b}") for b in self.known_branches()[i:i + 4]]
                    for i in range(0, len(self.known_branches()), 4)]
            if role == "student":
                rows.insert(0, [Button("🏫 Whole college", "iv:b:_all")])
            rows.append([Button("✍️ Type the branch", "iv:b:_")])
            q = "Which <b>branch</b>?" if role != "student" else "Who is this join link for?"
            return [Text(f"🏛 {q} (e.g. <code>CSE</code>)", [*rows, cancel])]
        if role == "hod" or not st["dept"]:
            return self._confirm(user)
        if "year" not in st:
            st.pop("wait", None)
            n = self.last_year()
            rows = [[Button(f"{ordinal(y)} year", f"iv:y:{y}") for y in range(1, n + 1)]]
            if role == "student":
                rows.insert(0, [Button(f"🏛 Whole {st['dept']} department", "iv:y:0")])
            return [Text(f"📅 Which <b>year</b> of {esc(st['dept'])}?", [*rows, cancel])]
        if not st["year"]:
            return self._confirm(user)
        if "section" not in st:
            secs = self.sections()
            rows = [[Button(f"{st['dept']}-{x}", f"iv:s:{x}") for x in secs[i:i + 4]] for i in range(0, len(secs), 4)]
            if role == "student":
                rows.insert(0, [Button("All sections", "iv:s:_all")])
            return [Text(f"🔤 Which <b>section</b> of {esc(st['dept'])} {ordinal(st['year'])} year?", [*rows, cancel])]
        return self._confirm(user)

    def _target(self, st: dict) -> Klass | None:
        if not st.get("dept"):
            return None
        return Klass(st["dept"], st.get("year", 0) or 0, st.get("section", "") or "")

    def _confirm(self, user: User) -> list[Reply]:
        st = self.pending_invite[user.id]
        st.pop("wait", None)
        role, actor = st["role"], st["by"]
        k = self._target(st)
        if role not in ("trusted",) and not can_assign(actor, role, k):
            self.pending_invite.pop(user.id, None)
            return [Text(f"As {esc(actor.display)} you can't invite that. /invite to start again.")]
        if role == "student":  # student links are made straight away (no name needed)
            return self._student_link(user, st.get("dept", ""), st.get("year", 0) or 0, st.get("section", "") or "")
        new = Role(role, st.get("dept", ""), st.get("year", 0) or 0, st.get("section", ""), st["name"],
                   st.get("title", ""))
        note = ""
        if role in ("teacher", "hod"):
            clash = [r for r in self.store.all_roles() if r["role"] == role and r["dept"] == new.dept
                     and (role == "hod" or (r["year"], r["section"]) == (new.year, new.section))]
            if clash:
                who = clash[0].get("name") or clash[0].get("tg_name") or str(clash[0]["user_id"])
                note = (f"\n\n⚠️ {esc(new.job)} already has someone: <b>{esc(who)}</b>. Make a second one anyway?")
        return [Text(f"✉️ Invite <b>{esc(new.display)}</b>?{note}",
                     [[Button("✅ Make the link", "iv:ok"), Button("✖️ Cancel", "iv:x")]])]

    def _make_staff_invite(self, user: User) -> list[Reply]:
        st = self.pending_invite.pop(user.id, None)
        if not st or not st.get("role") or not st.get("name"):
            return [Text("That invite has expired. Start again with /invite.")]
        role = st["role"]
        code = new_code()
        if role == "trusted":
            hub = getattr(self, "hub", None)
            if hub is None or not self.is_owner(user.id):
                return [Text("Only the owner can add trusted admins.")]
            if len(hub.store.platform_admins()) >= hub.max_trusted:
                return [Text(f"There are already {hub.max_trusted} trusted admins. Remove one first (/untrust).")]
            hub.store.scoped(0).create_invite(code, "trusted", "", 0, "", user.id, name=st["name"])
            who = Role("trusted", person=st["name"]).display
            return [Text("\n".join(self._invite_lines(code, f"Invite for {who}", True)))]
        self.store.create_invite(code, role, st.get("dept", ""), st.get("year", 0) or 0, st.get("section", "") or "",
                                 user.id, name=st["name"], title=st.get("title", ""))
        who = Role(role, st.get("dept", ""), st.get("year", 0) or 0, st.get("section", "") or "", st["name"],
                   st.get("title", "")).display
        return [Text("\n".join(self._invite_lines(code, f"Invite for {who}", True) +
                               ["", f"Send it to {esc(st['name'])} only: it works once."]))]

    def _student_link(self, user: User, dept: str, year: int, section: str) -> list[Reply]:
        """A join link for students (whole college, a department or a class); reused if one is already live."""
        self.pending_invite.pop(user.id, None)
        inv = self.store.student_link(dept, year, section)
        code = inv["code"] if inv else new_code(8)
        if not inv:
            self.store.create_invite(code, "student", dept, year, section, user.id, multi=True)
        who = scope_words(dept, year, section)
        lines = self._invite_lines(code, f"Student join link for {who}", False)
        if dept and year:
            lines += ["", "Students who join with it are put in this class: they only type their ID number."]
        return [Text("\n".join(lines), [[Button("🖼 Printable QR poster", f"jp:{code}")]])]

    def invite_button(self, user: User, parts: list[str]) -> list[Reply]:
        st = self.pending_invite.get(user.id)
        what = parts[1] if len(parts) > 1 else ""
        if what == "x":
            self.pending_invite.pop(user.id, None)
            return [Toast("Cancelled"), Text("OK, no invite made.", edit=True)]
        if not st or time.monotonic() - st["t"] > WIZARD_SECONDS:
            self.pending_invite.pop(user.id, None)
            return [Toast("Expired"), Text("That invite has expired. Start again with /invite.")]
        st["t"] = time.monotonic()
        val = parts[2] if len(parts) > 2 else ""
        if what == "ok":
            return [Toast("✉️"), *self._make_staff_invite(user)]
        if what == "r":
            actor = self.role(user.id)
            ok = actor is not None and (val in INVITES.get(actor.name, ()) or (
                val == "trusted" and self.is_owner(user.id) and getattr(self, "hub", None) is not None))
            if not ok:
                return [Toast("Not allowed")]
            st.clear()
            st.update(t=time.monotonic(), by=actor, role=val)
        elif what == "t":
            if val == "_":
                st["wait"] = "title"
                return [Text("✍️ Type the title (e.g. <code>Vice Principal</code>):")]
            st["title"] = val
        elif what == "b":
            if val == "_":
                st["wait"] = "branch"
                return [Text("✍️ Type the branch (e.g. <code>CSE</code>):")]
            st["dept"] = "" if val == "_all" else val.upper()
        elif what == "y":
            st["year"] = int(val) if val.isdigit() else 0
        elif what == "s":
            st["section"] = "" if val == "_all" else val.upper()
        return self._wizard(user)

    def invite_text(self, user: User, text: str) -> list[Reply] | None:
        """A typed answer for the wizard (a name, a title or a branch), or None if the wizard isn't waiting."""
        st = self.pending_invite.get(user.id)
        if not st or not st.get("wait"):
            return None
        if time.monotonic() - st["t"] > WIZARD_SECONDS:
            self.pending_invite.pop(user.id, None)
            return None
        text = re.sub(r"\s+", " ", text).strip()
        if text.lower() in ("cancel", "stop", "no"):
            self.pending_invite.pop(user.id, None)
            return [Text("OK, no invite made.")]
        wait = st.pop("wait")
        st["t"] = time.monotonic()
        if wait == "name":
            name = re.sub(r"[<>]", "", text)[:60]
            if len(name) < 2:
                st["wait"] = "name"
                return [Text("Please type their name (at least 2 letters).")]
            st["name"] = name
        elif wait == "title":
            st["title"] = re.sub(r"[<>]", "", text)[:40]
        elif wait == "branch":
            b = re.sub(r"[^A-Za-z&]", "", text).upper()[:10]
            if not b:
                st["wait"] = "branch"
                return [Text("Please type the branch letters, e.g. <code>CSE</code>.")]
            st["dept"] = b
        return self._wizard(user)

    # ------------------------------------------------------------------ joining
    def join(self, user: User, code: str) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        bad = [Text("❌ This invite doesn't work: it was already used, expired after 7 days, was turned off, "
                    "or has a typo. Ask for a new one.")]
        found = self.store.find_invite(code.strip())
        if not found or (self.cid is not None and found.get("college_id") != self.cid) or found["role"] == "trusted":
            return bad
        now = self.real_role(user.id)
        if found["role"] != "student" and now is not None and RANK.get(now.name, 9) <= RANK.get(found["role"], 9):
            return [Text(f"You're already {esc(now.display)}. This invite is for someone else: please forward it "
                         "to them (it still works).")]
        inv = self.store.take_invite(found["code"], user.id)
        if not inv:
            return bad
        lang = self.lang(user)
        if inv["role"] == "student":
            fields: dict = {}
            if inv["dept"]:
                fields["branch"] = inv["dept"]
            if inv["year"]:
                fields["year"] = inv["year"]
            if inv["section"]:
                fields["section"] = inv["section"]
            from .i18n import t

            who = scope_words(inv["dept"], inv["year"], inv["section"])
            out: list[Reply] = [Text(t("welcome", lang, college=esc(self.college_name), n=self.store.count_in()),
                                     keyboard=self.keyboard())]
            gate = self.roster_join_gate(user, inv["dept"], inv["year"], inv["section"])  # v4.1: class list check
            if gate is not None:
                if gate:
                    return out + gate
                out.append(Text(f"🎒 You opened the <b>{esc(who)}</b> link.\n\n" + t("ask_id", lang)))
                return out
            if fields:
                self.store.set_profile(user.id, **fields)
            if not self.store.profile(user.id).student_id:
                out.append(Text(f"🎒 You joined <b>{esc(who)}</b>.\n\n" + t("ask_id", lang)))
            return out
        name = inv.get("name") or user.name or ""
        self.store.set_role(user.id, inv["role"], inv["dept"], inv["year"], inv["section"], inv["created_by"],
                            name=name, title=inv.get("title", ""))
        self._roles_changed()
        r = Role(inv["role"], inv["dept"], inv["year"], inv["section"], name, inv.get("title", ""))
        from .roles import audience_label

        return [Text(f"🎉 Welcome, <b>{esc(r.display)}</b>!\n\nSend me any file with a caption (e.g. "
                     f"<code>CIA 1 timetable</code>) to share it with <b>{esc(audience_label(r.audience()))}</b>. "
                     "/invite to bring in your people, /adminhelp shows everything you can do.",
                     keyboard=self.keyboard()),
                Notify([inv["created_by"]], f"✅ {esc(r.display)} joined."),
                *(self.roster_start(user, r.klass) if r.name == "teacher" and r.year and r.section else [])]

    # ------------------------------------------------------------------ links and posters
    def links(self, user: User) -> list[Reply]:
        r = self.role(user.id)
        if not r:
            return [Text("This is for staff.")]
        mine = self.store.student_links(None if r.name in TOP else user.id)
        if not mine:
            return [Text("No student join links yet. Make one with /invite → 🎒 Students, or /joinposter.")]
        lines = ["🔗 <b>Student join links</b>"]
        rows = []
        for inv in mine[:20]:
            who = scope_words(inv["dept"], inv["year"], inv["section"])
            state = "off" if inv["off"] else "on"
            lines.append(f"<code>{inv['code']}</code> · {esc(who)} · {inv['uses']} joined · {state}")
            rows.append([Button(f"{'✅ Turn on' if inv['off'] else '🚫 Turn off'} {inv['code']}",
                                f"lk:{'on' if inv['off'] else 'off'}:{inv['code']}"),
                         Button("🖼 Poster", f"jp:{inv['code']}")])
        return [Text("\n".join(lines), rows)]

    def link_button(self, user: User, parts: list[str]) -> list[Reply]:
        r = self.role(user.id)
        code = parts[2] if len(parts) > 2 else ""
        inv = self.store.find_invite(code)
        if not r or not inv or (self.cid is not None and inv["college_id"] != self.cid) or \
                (r.name not in TOP and inv["created_by"] != user.id):
            return [Toast("Not yours")]
        self.store.set_invite_off(inv["code"], parts[1] == "off")
        return [Toast("Turned off" if parts[1] == "off" else "Turned on"), *self.links(user)]

    def joinposter(self, user: User, code: str = "") -> list[Reply]:
        """🖼 A printable QR poster for a student join link (the person's own class/department/college by default)."""
        r = self.role(user.id)
        if not r:
            return [Text("Ask your CR or class teacher for the join poster.")]
        if code:
            inv = self.store.find_invite(code)
            if not inv or not inv["multi"] or (self.cid is not None and inv["college_id"] != self.cid):
                return [Text("I can't find that join link.")]
        else:
            dept, year, sec = ("", 0, "") if r.name in TOP else (r.dept, r.year, r.section)
            if r.name == "hod":
                year, sec = 0, ""
            inv = self.store.student_link(dept, year, sec)
            if not inv:
                c = new_code(8)
                self.store.create_invite(c, "student", dept, year, sec, user.id, multi=True)
                inv = self.store.find_invite(c)
        if not self.s.bot_username:
            return [Text(f"Students can send <code>join {inv['code']}</code> to the bot.")]
        from .poster import make_poster

        who = scope_words(inv["dept"], inv["year"], inv["section"])
        png = make_poster(self.college_name, who, self.bot_link(inv["code"]), inv["code"])
        return [SendPhoto(png, f"🖼 Join poster for <b>{esc(who)}</b>. Print it or share it in your class group. "
                               f"Code: <code>{inv['code']}</code>", f"join-poster-{inv['code']}.png")]

    # ------------------------------------------------------------------ the team
    def staff_role(self, row: dict) -> Role:
        return Role(row["role"], row["dept"], row["year"], row["section"], row.get("name") or "", row.get("title") or "")

    def team(self, user: User) -> list[Reply]:
        rows = self.store.all_roles()
        order = {"dean": 0, "hod": 1, "teacher": 2, "cr": 3}
        rows.sort(key=lambda r: (order.get(r["role"], 9), r["dept"], r["year"], r["section"]))
        lines = [f"👥 <b>Team · {esc(self.college_name)}</b>"]
        hub = getattr(self, "hub", None)
        if hub is None:
            lines.append("👑 Owner: " + ", ".join(map(str, sorted(self.s.owner_ids))))
        for r in rows:
            role = self.staff_role(r)
            tg = r.get("tg_name") or r.get("username") or ""
            extra = f" · {esc(tg)}" if tg and tg != role.person else ""
            lines.append(f"{esc(role.title)}{extra} · <code>{r['user_id']}</code>")
        legacy = sorted(self.store.extra_admins() - {r["user_id"] for r in rows})
        if legacy:
            lines.append("🛠 Admins: " + ", ".join(map(str, legacy)))
        if len(rows) == 0 and not legacy:
            lines.append("No staff yet. Invite people with /invite.")
        lines.append("\nRename someone: <code>/staffname 123456789 Rohit</code>")
        return [Text("\n".join(lines))]

    def staffname(self, user: User, arg: str) -> list[Reply]:
        actor = self.role(user.id)
        parts = (arg or "").strip().split(None, 1)
        if not actor or len(parts) < 2:
            return [Text("Usage: <code>/staffname 123456789 Rohit</code> (their number from /team, then the name)")]
        uid = self._find_user(parts[0])
        target = self.real_role(uid) if uid is not None else None
        if uid is None or not target or target.name in PLATFORM:
            return [Text("I can't find that staff member. /team shows everyone's number.")]
        if uid == user.id and actor.name not in TOP:
            return [Text("Ask the person who invited you to change your name.")]
        if not can_assign(actor, target.name, target.klass) and actor.name not in TOP:
            return [Text("You can only rename people below you.")]
        name = re.sub(r"[<>]", "", parts[1]).strip()[:60]
        self.store.rename_role(uid, name)
        self._roles_changed()
        return [Text(f"✅ Now shown as <b>{esc(Role(target.name, target.dept, target.year, target.section, name, target.label).display)}</b>.")]

    # ------------------------------------------------------------------ remove / move / promote
    def _may_handle_student(self, actor: Role, branch: str, year: int, section: str) -> bool:
        if actor.name in TOP:
            return True
        if actor.name == "hod":
            return branch.upper() == actor.dept.upper()
        if actor.name == "teacher":
            return (branch.upper(), year, section.upper()) == (actor.dept.upper(), actor.year, actor.section.upper())
        return False

    def remove_person(self, user: User, arg: str) -> list[Reply]:
        actor = self.role(user.id)
        uid = self._find_user(arg or "") if arg else None
        if not actor or uid is None:
            return [Text("Usage: <code>/remove 24JUCS224</code> (their ID number, or their number from /team)")]
        if uid == user.id:
            return [Text("You can't remove yourself.")]
        target = self.real_role(uid)
        if target:
            if target.name in PLATFORM or not (actor.name in TOP or can_assign(actor, target.name, target.klass)):
                return [Text("You can't remove that person.")]
        else:
            p = self.store.profile(uid)
            if not self._may_handle_student(actor, p.branch, p.year, p.section):
                return [Text("That student isn't in your department or class.")]
        if self.cid is not None and self.store.college_of(uid) != self.cid:
            return [Text("That person isn't in your college.")]
        self.store.leave_college(uid)
        self._roles_changed()
        return [Text(f"✅ Removed <code>{esc(arg.strip())}</code> from {esc(self.college_name)}."),
                Notify([uid], f"ℹ️ Your access to <b>{esc(self.college_name)}</b> on CampusBot was removed. "
                              "If this is a mistake, ask your college for a new join link.")]

    def move_student(self, user: User, arg: str) -> list[Reply]:
        actor = self.role(user.id)
        parts = (arg or "").strip().split(None, 1)
        if not actor or len(parts) < 2:
            return [Text("Usage: <code>/move 24JUCS224 2nd year CSE-B</code>")]
        uid = self._find_user(parts[0])
        k = parse_class(parts[1])
        if uid is None or not k or not k.year:
            return [Text("Usage: <code>/move 24JUCS224 2nd year CSE-B</code> (I need their ID and the new class)")]
        p = self.store.profile(uid)
        if not (self._may_handle_student(actor, p.branch, p.year, p.section)
                and self._may_handle_student(actor, k.dept, k.year, k.section)) or actor.name == "teacher":
            return [Text("Only the college admin, or the HOD of both departments, can move students.")]
        self.store.set_profile(uid, branch=k.dept, year=k.year, section=k.section)
        return [Text(f"✅ Moved <code>{esc(parts[0])}</code> to <b>{esc(k.label)}</b>."),
                Notify([uid], f"ℹ️ You were moved to <b>{esc(k.label)}</b>.")]

    def promote(self, user: User, confirm: bool = False) -> list[Reply]:
        r = self.role(user.id)
        if not r or r.name not in TOP:
            return [Text("/promote is for the college admin.")]
        n = self.last_year()
        if not confirm:
            return [Text(f"🎓 <b>New academic year?</b>\n\nEvery student moves up one year. Students in their "
                         f"{ordinal(n)} year graduate: they stop getting class alerts (they can still search).\n\n"
                         "Change the number of years with <code>/years 5</code>. Go ahead?",
                         [[Button("✅ Yes, promote everyone", "pm:yes"), Button("✖️ Not now", "pm:no")]])]
        moved, done = self.store.promote(n)
        return [Text(f"✅ Done. {moved} student(s) moved up a year, {done} graduated. 🎉", edit=True)]

    # ------------------------------------------------------------------ college settings page
    def college_page(self, user: User) -> list[Reply]:
        r = self.role(user.id)
        if not r or r.name not in (*TOP, "hod"):
            return [Text("This is for the college admin and HODs.")]
        codes = {"CS": "CSE", **(self.store.get_setting("dept_codes", {}) or {})}
        hub = getattr(self, "hub", None)
        lines = [f"⚙️ <b>{esc(self.college_name)}</b>" + (f" (#{self.cid})" if self.cid else "")]
        st = self.store.stats()
        lines.append(f"👥 {st['users']} people · 📁 {st['files']} files · 🔎 {st['searches']} searches")
        if hub is not None and self.cid:
            info = hub.store.college(self.cid) or {}
            used = hub.ai_used_today(self.cid)
            lines.append(f"🧠 AI today: {used}/{info.get('ai_limit', 0)} questions"
                         + (" · ⏸ PAUSED" if info.get("paused") else ""))
        lines.append("🪪 ID letters → branch: " + esc(", ".join(f"{k}→{v}" for k, v in sorted(codes.items()))))
        lines.append("🔤 Sections: " + esc(" ".join(self.sections())) + f" · 📅 Years: {self.last_year()}")
        lines.append("🏛 Branches: " + esc(", ".join(self.known_branches()) or "none yet"))
        link = self.store.student_link("", 0, "")
        if link:
            lines.append(f"🔗 College join code: <code>{link['code']}</code> ({link['uses']} joined)")
        staff = [self.staff_role(x).title for x in self.store.all_roles() if x["role"] in ("dean", "hod")]
        if staff:
            lines += ["", "<b>Admins</b>", *[esc(x) for x in staff]]
        lines += ["", "Change: <code>/deptcode AD ADS</code> · <code>/sections A B C</code> · <code>/years 4</code> · "
                      "/invite · /links · /joinposter · /team · /promote"]
        return [Text("\n".join(lines))]
