"""v4: one bot, many colleges.

The Hub sits in front of one Brain per college. Every message is routed to the Brain of the college the person
belongs to, and that Brain sees only its own college's data (Store.scoped). People who haven't joined a college yet
are asked for their college's join link or code, or can ask to add their college (/newcollege).

    👑 owner (ADMIN_IDS)     every college · adds or removes trusted admins
    🛡 trusted admins (≤ 3)   every college · approve new colleges · AI limits · pause · /colleges
    🎓 college admin → 🏛 HOD → 👩‍🏫 class teacher → 🙋 CR → students   (inside one college)
"""

from __future__ import annotations

import re
import threading
import time
from datetime import timedelta

from .ai import AI
from .config import Settings
from .core import Brain
from .finder import local_today
from .i18n import t
from .outbox import Outbox
from .replies import Button, Notify, PersonalNotify, Reply, Text, Toast, User, esc, short
from .roles import ADMIN_TITLES, MAX_TRUSTED, Role
from .store import Doc, Store, _now

# methods the adapters call with a User first: routed to that person's college
ROUTED = ("help", "admin_help", "latest", "alerts", "search", "upload", "ask", "my_files", "repeated_questions",
          "language_menu", "voice", "popular", "myid", "mybus", "myexams", "myseat", "profile_menu", "mute")
REQUEST_SECONDS = 900


class Hub:
    max_trusted = MAX_TRUSTED

    def __init__(self, settings: Settings, store: Store, ai: AI | None = None):
        self.s = settings
        self.store = store  # the whole database
        self.ai = ai or AI(settings.ai)
        self.outbox = Outbox(store)
        self._brains: dict[int, Brain] = {}
        self._lock = threading.Lock()
        self._trusted: dict[int, str] = {}
        self._trusted_at = float("-inf")
        self._colleges: dict[int, dict] = {}
        self._colleges_at = float("-inf")
        self.pending_request: dict[int, dict] = {}  # /newcollege form, per person

    # ------------------------------------------------------------------ colleges and brains
    def colleges(self, fresh: bool = False) -> dict[int, dict]:
        if fresh or time.monotonic() - self._colleges_at > 30:
            self._colleges = {c["id"]: c for c in self.store.colleges()}
            self._colleges_at = time.monotonic()
        return self._colleges

    def college_name(self, cid: int) -> str:
        c = self.colleges().get(cid)
        return c["name"] if c else self.s.college

    def brain(self, cid: int) -> Brain:
        with self._lock:
            b = self._brains.get(cid)
            if b is None:
                b = Brain(self.s, self.store.scoped(cid), self.ai, hub=self, outbox=self.outbox)
                self._brains[cid] = b
            return b

    def brains(self, include_paused: bool = False) -> list[Brain]:
        return [self.brain(cid) for cid, c in sorted(self.colleges(fresh=True).items())
                if include_paused or not c.get("paused")]

    @property
    def primary(self) -> Brain:
        """The first college's brain: shared helpers (captions, share links) and whole-bot jobs (the backup)."""
        ids = sorted(self.colleges())
        return self.brain(ids[0] if ids else 1)

    def trusted(self) -> dict[int, str]:
        """user id -> name of the trusted admins (re-read at most every 30 s)."""
        if time.monotonic() - self._trusted_at > 30:
            self._trusted = {uid: (r.get("name") or "") for uid, r in self.store.platform_admins().items()}
            self._trusted_at = time.monotonic()
        return self._trusted

    def is_owner(self, user_id: int) -> bool:
        return user_id in self.s.owner_ids

    def is_platform(self, user_id: int) -> bool:
        return self.is_owner(user_id) or user_id in self.trusted()

    def college_of(self, user_id: int) -> int:
        """The person's college (0 = none yet). The owner and trusted admins are always in one (the first, until
        they /go to another)."""
        cid = self.store.college_of(user_id)
        if cid and cid not in self.colleges() and cid not in self.colleges(fresh=True):
            cid = 0  # their college was removed
        if not cid and self.is_platform(user_id) and self.colleges():
            cid = min(self.colleges())
            self.store.set_college_of(user_id, cid)
        return cid

    def brain_for(self, user_id: int) -> Brain | None:
        cid = self.college_of(user_id)
        return self.brain(cid) if cid else None

    def paused(self, cid: int) -> bool:
        return bool((self.colleges().get(cid) or {}).get("paused"))

    # ------------------------------------------------------------------ AI limits
    def ai_take(self, cid: int) -> bool:
        limit = int((self.colleges().get(cid) or {}).get("ai_limit", 300))
        return self.store.ai_take(cid, local_today().isoformat(), limit)

    def ai_used_today(self, cid: int) -> int:
        return self.store.ai_used(cid, local_today().isoformat())

    # ------------------------------------------------------------------ routing
    def __getattr__(self, name: str):
        if name in ROUTED:
            def call(user: User, *a, **k):
                b, stop = self._gate(user)
                return stop if b is None else getattr(b, name)(user, *a, **k)
            return call
        raise AttributeError(name)

    def _gate(self, user: User) -> tuple[Brain | None, list[Reply]]:
        """The person's college brain, or (None, what to tell them instead)."""
        self.store.touch_user(user.id, user.name, user.username)
        cid = self.college_of(user.id)
        if not cid:
            return None, self.welcome_stranger(user)
        if self.paused(cid) and not self.is_platform(user.id):
            return None, [Text(f"⏸ CampusBot for <b>{esc(self.college_name(cid))}</b> is paused for now. "
                               "Ask your college admin.")]
        return self.brain(cid), []

    def welcome_stranger(self, user: User) -> list[Reply]:
        lang = self.store.profile(user.id).lang or "en"
        return [Text(t("join_first", lang), [[Button("🏫 My college isn't here yet", "h:new")]])]

    # helpers the adapters use with an id or a file
    def is_admin(self, user_id: int) -> bool:
        b = self.brain_for(user_id)
        return b.is_admin(user_id) if b else False

    def is_top(self, user_id: int) -> bool:
        b = self.brain_for(user_id)
        return b.is_top(user_id) if b else False

    def find_duplicate(self, user: User, file_unique_id: str) -> Doc | None:
        b = self.brain_for(user.id)
        return b.store.find_duplicate(file_unique_id) if b else None

    def doc_brain(self, doc_id: int) -> Brain:
        d = self.store.get(doc_id, include_deleted=True)
        return self.brain(d.college_id) if d and d.college_id else self.primary

    def after_upload(self, doc_id: int) -> None:
        self.doc_brain(doc_id).after_upload(doc_id)

    def caption(self, d: Doc) -> str:
        return self.primary.caption(d)

    def share_link(self, d: Doc) -> str | None:
        return self.primary.share_link(d)

    @property
    def ai_ready(self) -> bool:
        return self.primary.asker.ready

    def backfill(self, rounds: int = 40, pause: float = 15.0) -> None:
        for b in self.brains():
            b.backfill(rounds, pause)

    # ------------------------------------------------------------------ entry points
    def start(self, user: User, arg: str = "") -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        arg = (arg or "").strip()
        if arg.startswith("inv_"):
            return self.join(user, arg[4:])
        if re.fullmatch(r"d\d+", arg):  # a share link: open it in the file's own college
            d = self.store.get(int(arg[1:]))
            mine = self.college_of(user.id)
            if d and mine and d.college_id in (0, mine):
                return self.brain(mine).start(user, arg)
            if not mine:
                return self.welcome_stranger(user)
            return [Text("This file belongs to another college.")]
        b, stop = self._gate(user)
        return stop if b is None else b.start(user, arg)

    def join(self, user: User, code: str) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        inv = self.store.find_invite(code)
        if not inv:
            return [Text("❌ I don't know that code. Check it, or ask for a new link.")]
        if inv["role"] == "trusted":
            return self._join_trusted(user, inv)
        cid = int(inv["college_id"] or 0)
        if cid not in self.colleges(fresh=True):
            return [Text("❌ That college isn't on CampusBot any more.")]
        if self.paused(cid):
            return [Text(f"⏸ CampusBot for <b>{esc(self.college_name(cid))}</b> is paused for now.")]
        mine = self.store.college_of(user.id)
        if mine and mine != cid:
            if self.is_platform(user.id):
                return [Text("You manage every college already: use /go to switch college.")]
            other = self.brain(mine).real_role(user.id)
            if other is not None:
                return [Text(f"You're {esc(other.display)} at {esc(self.college_name(mine))}. Ask the owner to "
                             "move you to another college.")]
        before = self.store.college_of(user.id)
        if before and before != cid and inv["role"] == "student":  # a new college: their old ID/class don't apply
            self.store.set_profile(user.id, student_id="", branch="", year=0, section="")
        self.store.set_college_of(user.id, cid)
        out = self.brain(cid).join(user, code)
        if out and "doesn't work" in getattr(out[0], "text", ""):
            self.store.set_college_of(user.id, before)  # a bad code changes nothing
        return out

    def _join_trusted(self, user: User, inv: dict) -> list[Reply]:
        if not self.store.take_invite(inv["code"], user.id):
            return [Text("❌ This invite doesn't work any more. Ask the owner for a new one.")]
        if len(self.store.platform_admins()) >= self.max_trusted:
            return [Text(f"❌ There are already {self.max_trusted} trusted admins.")]
        self.store.add_platform_admin(user.id, inv["name"] or user.name, inv["created_by"])
        self._trusted_at = float("-inf")
        if not self.store.college_of(user.id):
            self.store.set_college_of(user.id, min(self.colleges(fresh=True) or {1: None}))
        who = Role("trusted", person=inv["name"] or user.name).display
        return [Text(f"🛡 Welcome, <b>{esc(who)}</b>! You can now manage every college:\n"
                     "/colleges · /addcollege · /go 2 · /invite (college admins and below) · /ailimit · /adminhelp"),
                Notify([inv["created_by"]], f"✅ {esc(who)} is now a trusted admin.")]

    def text(self, user: User, text: str) -> list[Reply]:
        text = (text or "").strip()
        if not text:
            return []
        self.store.touch_user(user.id, user.name, user.username)
        form = self._request_text(user, text)
        if form is not None:
            return form
        m = re.fullmatch(r"(?i)(?:join\s+)?([A-Za-z0-9]{6,12})", text)
        if not self.college_of(user.id):
            if m and self.store.find_invite(m.group(1)):
                return self.join(user, m.group(1))
            return self.welcome_stranger(user)
        if m and text.lower().startswith("join"):
            return self.join(user, m.group(1))
        b, stop = self._gate(user)
        return stop if b is None else b.text(user, text)

    def button(self, user: User, data: str) -> list[Reply]:
        if data.startswith("h:"):
            return self.hub_button(user, data.split(":"))
        b, stop = self._gate(user)
        return stop if b is None else b.button(user, data)

    def command(self, user: User, name: str, arg: str) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        arg = (arg or "").strip()
        if name in ("newcollege", "addmycollege"):
            return self.new_college_request(user)
        if name == "join":
            return self.join(user, arg) if arg else [Text("Usage: <code>/join ABC1234</code>")]
        if self.is_platform(user.id):
            out = self.platform_command(user, name, arg)
            if out is not None:
                return out
        b, stop = self._gate(user)
        return stop if b is None else b.command(user, name, arg)

    # ------------------------------------------------------------------ the platform (owner + trusted admins)
    def platform_command(self, user: User, name: str, arg: str) -> list[Reply] | None:
        if name == "colleges":
            return self.dashboard(user)
        if name in ("go", "switch"):
            return self.go(user, arg)
        if name == "addcollege":
            name_ = re.sub(r"[<>]", "", arg).strip()
            if len(name_) < 3:
                return [Text("Usage: <code>/addcollege ABC Engineering College</code>")]
            cid = self.store.add_college(name_, user.id)
            self.colleges(fresh=True)
            self.store.set_college_of(user.id, cid)
            return [Text(f"🏫 Added <b>{esc(name_)}</b> (#{cid}) and switched you into it.\n\nNext: invite its "
                         "college admin with /invite → 🎓 College admin.")]
        if name == "renamecollege":
            m = re.match(r"(\d+)\s+(.{3,})$", arg)
            if not m or int(m.group(1)) not in self.colleges(fresh=True):
                return [Text("Usage: <code>/renamecollege 1 Sample University</code>")]
            self.store.update_college(int(m.group(1)), name=re.sub(r"[<>]", "", m.group(2)).strip()[:120])
            self.colleges(fresh=True)
            return [Text(f"✅ College #{m.group(1)} is now <b>{esc(self.college_name(int(m.group(1))))}</b>.")]
        if name == "ailimit":
            m = re.match(r"(\d+)\s+(\d+)$", arg)
            if not m or int(m.group(1)) not in self.colleges(fresh=True):
                return [Text("Usage: <code>/ailimit 2 500</code> (college number, AI questions a day; 0 = AI off)")]
            cid, n = int(m.group(1)), min(int(m.group(2)), 100_000)
            self.store.update_college(cid, ai_limit=n)
            self.colleges(fresh=True)
            return [Text(f"✅ {esc(self.college_name(cid))}: {n} AI questions a day.")]
        if name in ("pausecollege", "resumecollege"):
            if not arg.isdigit() or int(arg) not in self.colleges(fresh=True):
                return [Text(f"Usage: <code>/{name} 2</code>")]
            return self._pause(int(arg), name == "pausecollege")
        if name in ("trusted", "untrust"):
            return self.trusted_cmd(user, name, arg)
        return None

    def trusted_cmd(self, user: User, name: str, arg: str) -> list[Reply]:
        if name == "trusted":
            rows = self.store.platform_admins()
            lines = [f"🛡 <b>Trusted admins</b> ({len(rows)}/{self.max_trusted})"]
            lines += [f"{esc(r['name'] or '-')} · <code>{uid}</code>" for uid, r in rows.items()] or ["none yet"]
            if self.is_owner(user.id):
                lines.append("\nAdd one: /invite → 🛡 Trusted admin · remove: <code>/untrust 123456789</code>")
            return [Text("\n".join(lines))]
        if not self.is_owner(user.id):
            return [Text("Only the owner can remove trusted admins.")]
        if not arg.lstrip("-").isdigit():
            return [Text("Usage: <code>/untrust 123456789</code> (the number from /trusted)")]
        ok = self.store.remove_platform_admin(int(arg))
        self._trusted_at = float("-inf")
        return [Text("✅ Removed." if ok else "That person isn't a trusted admin.")]

    def go(self, user: User, arg: str) -> list[Reply]:
        if not arg.isdigit() or int(arg) not in self.colleges(fresh=True):
            return self.dashboard(user)
        cid = int(arg)
        self.store.set_college_of(user.id, cid)
        return [Text(f"↪️ You're now in <b>{esc(self.college_name(cid))}</b> (#{cid}). Everything you do now "
                     "(uploads, /invite, /notice, /settings) is for this college.",
                     keyboard=self.brain(cid).keyboard())]

    def _pause(self, cid: int, on: bool) -> list[Reply]:
        self.store.update_college(cid, paused=on)
        self.colleges(fresh=True)
        word = "⏸ Paused" if on else "▶️ Resumed"
        return [Text(f"{word}: <b>{esc(self.college_name(cid))}</b>. " +
                     ("Its people see a 'paused' message; nothing is deleted." if on else "Everything works again."))]

    def dashboard(self, user: User) -> list[Reply]:
        since = _now() - timedelta(days=7)
        mine = self.store.college_of(user.id)
        lines = ["🏫 <b>Colleges on CampusBot</b>", ""]
        rows = []
        for cid, c in sorted(self.colleges(fresh=True).items()):
            n = self.store.college_numbers(cid, since)
            used = self.ai_used_today(cid)
            here = " ← you" if cid == mine else ""
            pause = " · ⏸ paused" if c["paused"] else ""
            lines.append(f"<b>#{cid} {esc(c['name'])}</b>{here}{pause}\n"
                         f"   👥 {n['people']} people ({n['staff']} staff) · 📁 {n['files']} files · "
                         f"🔎 {n['searches_7d']} searches this week · 🧠 AI {used}/{c['ai_limit']} today")
            rows.append([Button(f"↪️ #{cid} {short(c['name'], 18)}", f"h:go:{cid}"),
                         Button("▶️ Resume" if c["paused"] else "⏸ Pause", f"h:{'rs' if c['paused'] else 'pz'}:{cid}")])
        for r in self.store.open_college_requests():
            lines.append(f"\n📨 <b>Request #{r['id']}</b>: {esc(r['college'])} · {esc(r['name'])} ({esc(r['title'])})")
            rows.append([Button(f"✅ Approve #{r['id']}", f"h:ok:{r['id']}"), Button("✖️ Reject", f"h:no:{r['id']}")])
        lines += ["", "/addcollege Name · /go 2 · /ailimit 2 500 · /renamecollege 2 Name · /trusted",
                  "Share a file with every college: add <code>#allcolleges</code> to its caption."]
        return [Text("\n".join(lines), rows)]

    def hub_button(self, user: User, parts: list[str]) -> list[Reply]:
        what = parts[1] if len(parts) > 1 else ""
        if what == "new":
            return [Toast("🏫"), *self.new_college_request(user)]
        if what == "rt":  # request form: a title button
            return self._request_title(user, parts[2] if len(parts) > 2 else "")
        if not self.is_platform(user.id):
            return [Toast("Not allowed")]
        arg = parts[2] if len(parts) > 2 else ""
        if what == "go" and arg.isdigit():
            return [Toast("↪️"), *self.go(user, arg)]
        if what in ("pz", "rs") and arg.isdigit() and int(arg) in self.colleges(fresh=True):
            return [Toast("OK"), *self._pause(int(arg), what == "pz")]
        if what in ("ok", "no") and arg.isdigit():
            return self.decide_request(user, int(arg), what == "ok")
        return [Toast("?")]

    # ------------------------------------------------------------------ "add my college" requests
    def new_college_request(self, user: User) -> list[Reply]:
        self.pending_request[user.id] = {"t": time.monotonic(), "wait": "college"}
        return [Text("🏫 <b>Add your college to CampusBot</b>\n\nWhat is your college's full name?")]

    def _request_text(self, user: User, text: str) -> list[Reply] | None:
        st = self.pending_request.get(user.id)
        if not st or not st.get("wait") or time.monotonic() - st["t"] > REQUEST_SECONDS:
            self.pending_request.pop(user.id, None)
            return None
        if text.lower() in ("cancel", "stop", "no"):
            self.pending_request.pop(user.id, None)
            return [Text("OK, cancelled.")]
        clean = re.sub(r"[<>]", "", text).strip()
        st["t"] = time.monotonic()
        if st["wait"] == "college":
            if len(clean) < 4:
                return [Text("Please type the college's full name.")]
            st.update(college=clean[:120], wait="name")
            return [Text("✍️ Your name?")]
        if st["wait"] == "name":
            st.update(name=clean[:60], wait="title")
            rows = [[Button(x, f"h:rt:{x}") for x in ADMIN_TITLES]]
            return [Text("🎓 Your title? (tap one, or type it)", rows)]
        if st["wait"] == "title":
            return self._request_title(user, clean[:40])
        return None

    def _request_title(self, user: User, title: str) -> list[Reply]:
        st = self.pending_request.pop(user.id, None)
        if not st or "name" not in st or not title:
            return [Text("That form expired. Send /newcollege to start again.")]
        rid = self.store.add_college_request(user.id, st["college"], st["name"], title)
        who = sorted({*{u for u in self.s.owner_ids if u > 0}, *self.trusted()})
        note = (f"📨 <b>New college request #{rid}</b>\n🏫 {esc(st['college'])}\n👤 {esc(st['name'])} ({esc(title)}) · "
                f"<code>{user.id}</code>\n\nApprove or reject in /colleges.")
        return [Text("✅ Thanks! Your request was sent. You'll get a message here when it's approved."),
                Notify(who, note)]

    def decide_request(self, user: User, rid: int, approve: bool) -> list[Reply]:
        r = self.store.college_request(rid)
        if not r or not self.store.close_college_request(rid, "ok" if approve else "no", user.id):
            return [Toast("Already handled")]
        if not approve:
            return [Toast("Rejected"), Text(f"✖️ Request #{rid} rejected."),
                    Notify([r["user_id"]], "ℹ️ Your request to add your college wasn't approved. Reply here if you "
                                           "think this is a mistake.")]
        cid = self.store.add_college(r["college"], user.id)
        self.colleges(fresh=True)
        b = self.brain(cid)
        b.store.set_role(r["user_id"], "dean", by=user.id, name=r["name"], title=r["title"])
        b._roles_changed()
        who = Role("dean", person=r["name"], label=r["title"]).display
        return [Toast("Approved"), Text(f"✅ Added <b>{esc(r['college'])}</b> (#{cid}) with {esc(who)} as its admin."),
                PersonalNotify([(r["user_id"], f"🎉 <b>{esc(r['college'])}</b> is on CampusBot! You are "
                                               f"<b>{esc(who)}</b>.\n\nStart here: /settings (your college), "
                                               "/invite (HODs, teachers, CRs, students), /joinposter (a QR poster "
                                               "for students), /adminhelp.", None)])]
