"""The bot's brain. It knows nothing about Telegram: it takes simple inputs and returns simple replies,
so the same logic can later power a WhatsApp bot or a website."""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict, deque
from datetime import date, timedelta

from . import bus
from .ai import AI
from .ask import AskIndex
from .config import Settings
from .fees import FeeMixin
from .finder import Finder, find_roll, last_past_seat, local_today, seat_lookup
from .i18n import LANG_NAMES, ai_language, detect, t
from .ids import Klass, looks_like_id, parse_class, parse_id
from .outbox import Outbox
from .people import PeopleMixin
from .replies import (  # noqa: F401 - re-exported: the adapters and tests import these from core
    Button,
    FileInfo,
    Notify,
    PersonalNotify,
    Reply,
    RunJob,
    SendDoc,
    SendPhoto,
    Text,
    Toast,
    User,
    WithButtons,
    esc,
    short,
)
from .roles import (
    ROLES,
    Role,
    audience_label,
    audience_tags,
    can_assign,
    can_manage,
    can_post_to,
    combined,
    in_audience,
    needs_scope,
)
from .roster import RosterMixin, parse_roster
from .search import Searcher, normalize, parse_caption, profile_fit
from .store import Doc, Profile, Store
from .timetable import TimetableMixin


def human_size(n: int) -> str:
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


LATEST = "🆕 Latest"
ALERTS = "🔔 Alerts"
HELP = "ℹ️ Help"
PROFILE = "🪪 My ID"
MYBUS = "🚌 My bus"
POPULAR = "🔥 Popular"
MYFILES = "⭐ My files"
AUTO_SEND_SECONDS = 60  # a seating plan / timetable goes to each student this long after upload (⏸ Hold to stop)
SEAT_WORDS = {"seat", "seats", "seating", "myseat", "sitting", "hall", "bench", "room"}
EXAM_WORDS = {"timetable", "timetables", "exams", "exam", "schedule", "tt", "myexams", "dates", "time", "table"}
PERSONAL_FILLER = {"my", "me", "na", "naa", "naaku", "mee", "en", "enoda", "ennoda", "mera", "meri", "mere", "ekkada",
                   "enga", "kahan", "where", "is", "eppudu", "eppo", "kab", "when", "kavali", "venum", "chahiye",
                   "what", "enti", "enna", "kya", "hai", "number", "no", "details", "info", "plan", "date", "and",
                   "the", "of", "show", "send", "pls", "please", "bro", "for", "cheppu", "sollu", "batao", "list"}
TODAY_WORDS = {"today", "todays", "inniki", "eeroju", "eroju", "ivala", "indru", "inniku", "aaj", "classes", "class",
               "periods", "period"}  # v4.1: "today", "today classes", "inniki classes"
TOMORROW_WORDS = {"tomorrow", "tmrw", "tmr", "repu", "naalai", "nalai", "kal"}
TT_ONLY = {"timetable", "timetables", "tt", "time", "table", "class", "classes"}
TYPED_QUESTION_WORDS = {"what", "why", "how", "explain", "define", "definition", "difference", "meaning",
                        "ante", "enti", "emiti", "ela", "enduku", "enna", "epdi", "eppadi", "yen", "kya", "kaise", "kyu",
                        "kyun", "matlab", "samjhao"}
FOLLOW_WORDS = {  # "explain more" after an answer: continue the same topic
    "more", "explain", "elaborate", "example", "examples", "detail", "details", "detailed", "simple", "simpler",
    "simply", "again", "clearly", "inka", "inkaa", "vivaramga", "detailga", "malli", "innum", "vilakkam",
    "vilakkama", "thirumba", "aur", "samjhao", "phir", "udaharan", "eg"}
QUESTION_WORDS = {  # a voice note that is a question (not a file search)
    "what", "why", "how", "explain", "define", "definition", "difference", "meaning", "when", "which", "who",
    "ante", "enti", "emiti", "ela", "enduku", "enna", "epdi", "eppadi", "yen", "kya", "kaise", "kyu", "kyun",
    "matlab", "samjhao", "batao", "cheppu", "sollu"}
CANCEL_WORDS = {"cancel", "stop", "no", "exit", "quit", "ரத்து", "రద్దు", "रद्द"}
SEND_ALL_MAX = 10  # 📥 Send all: at most this many files at once
MISS_ALERT_AT = 3  # tell admins when this many searches for the same thing found nothing


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[int, deque] = {}
        self.lock = threading.Lock()

    def allow(self, user_id: int) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits.setdefault(user_id, deque())
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            return True


def dept_code_words(text: str) -> list[str]:
    """'CS CSE, AIDS→ADS; AIML = AML' -> ['CS', 'CSE', 'AIDS', 'ADS', 'AIML', 'AML'].

    Tolerant of whatever a phone keyboard or a copy-paste adds: invisible characters, arrows, '=', ':', line breaks,
    bullets, a repeated '/deptcode', or the bot's @name."""
    import unicodedata

    clean = "".join(" " if unicodedata.category(ch) in ("Cf", "Zs", "Zl", "Zp") else ch for ch in text or "")
    clean = re.sub(r"(?i)/?deptcode(@\w+)?", " ", clean)
    return [w.upper() for w in re.findall(r"[A-Za-z]{1,10}", clean)]


def split_commands(text: str) -> list[tuple[str, str]]:
    """'/deptcode CS CSE\n/sections A B C D' -> [('deptcode', 'CS CSE'), ('sections', 'A B C D')].

    Staff often paste several commands in one message. A line starting with '/' starts a new command; other lines
    belong to the command above (so a multi-line /notice stays one notice)."""
    out: list[list[str]] = []
    for line in (text or "").splitlines():
        if line.strip().startswith("/") or not out:
            head, _, rest = line.strip().partition(" ")
            out.append([head.lstrip("/").split("@")[0].lower(), rest.strip()])
        else:
            out[-1][1] = (out[-1][1] + "\n" + line).strip("\n")
    return [(n, a.strip()) for n, a in out if n]


TOP_ONLY = {"broadcast", "stats", "aistatus", "reindex", "jobs", "autohide"}  # whole-college tools: owner and dean
SEARCH_TOOLS = {"alias", "unalias", "forget"}  # change search for everyone: owner, dean, HOD


class Brain(PeopleMixin, RosterMixin, FeeMixin, TimetableMixin):
    """One college's bot. With a Hub (v4) there is one Brain per college, each seeing only its own data;
    without one (tests, a single-college install) it sees the whole database, as before v4."""

    def __init__(self, settings: Settings, store: Store, ai: AI | None = None, *, hub=None,
                 outbox: Outbox | None = None):
        self.s = settings
        self.store = store
        self.hub = hub
        self.cid = store.cid  # None = the whole database (no hub)
        self.ai = ai or AI(settings.ai)
        self.finder = Finder(settings, store, self.ai)
        self.asker = AskIndex(store, self.ai)
        self.outbox = outbox or Outbox(store)  # channels (Telegram, WhatsApp) register their senders here
        self.pending_invite: dict[int, dict] = {}  # the named invite wizard, per staff member
        self.pending_roster: dict[int, dict] = {}  # v4.1: a class teacher sending the class list
        self.pending_fee_proof: dict[int, tuple[float, str]] = {}  # v4.1: receipt / transaction ID after "I paid"
        self.pending_fee_list: dict[int, dict] = {}  # v4.1: the office's paid / unpaid list, waiting for which
        self.tt_data: dict[int, tuple[bytes, str]] = {}  # v4.1: a timetable photo, until we know its class
        self.pending_schedule: dict[int, tuple[float, dict]] = {}  # v4.1: a calendar waiting for ✅
        self.limiter = RateLimiter(settings.rate_per_min)
        self.last_query: OrderedDict[int, str] = OrderedDict()  # per user, for paging and learning
        self.pending_rename: dict[int, tuple[int, float]] = {}  # admin id -> (doc id, when) waiting for a title
        self.pending_bus: dict[int, float] = {}  # user id -> when we asked for their bus stop
        self.pending_ask: dict[int, tuple[float, int | None]] = {}  # bare /ask or 🤖 Ask this file: next message
        self.pending_upload: dict[str, tuple[int, FileInfo, str, str, bool, float]] = {}  # "save anyway?" uploads
        self._upload_seq = 0
        # last answer per user: (question, file id, answer, when) for 💬 Explain more and the 🌐 language buttons
        self.last_ask: dict[int, tuple[str, int | None, str, float]] = {}
        self.pending_sends: dict[int, tuple[float, int, str]] = {}  # doc id -> (when, uploader, "seats"/"tt")
        self.bus_lock = threading.Lock()  # album photos arrive in parallel
        self.student_view: set[int] = set()  # admins currently testing as a student
        self._lock = threading.Lock()
        self._admins: set[int] = set()
        self._roles: dict[int, Role] = {}
        self._admins_at = float("-inf")

    # the same helpers a Hub offers, so the Telegram/WhatsApp adapters work with one college or many
    def find_duplicate(self, user: User, file_unique_id: str) -> Doc | None:
        return self.store.find_duplicate(file_unique_id)

    def brains(self, include_paused: bool = False) -> list[Brain]:
        return [self]

    def brain_for(self, user_id: int) -> Brain:
        return self

    @property
    def primary(self) -> Brain:
        return self

    @property
    def ai_ready(self) -> bool:
        return self.asker.ready

    @property
    def college_name(self) -> str:
        if self.hub is not None and self.cid:
            return self.hub.college_name(self.cid)
        return self.s.college

    # ------------------------------------------------------------------ roles
    def real_role(self, user_id: int) -> Role | None:
        """owner (ADMIN_IDS) > trusted admin (every college) > roles table (college admin/HOD/teacher/CR) >
        old-style admins table (treated as the college admin)."""
        if user_id in self.s.owner_ids:
            return Role("owner")
        if self.hub is not None:
            trusted = self.hub.trusted()
            if user_id in trusted:
                return Role("trusted", person=trusted[user_id])
        if time.monotonic() - self._admins_at > 30:  # re-read roles at most every 30 s
            self._roles = {r["user_id"]: Role(r["role"], r["dept"], r["year"], r["section"], r.get("name") or "",
                                              r.get("title") or "") for r in self.store.all_roles()}
            self._admins, self._admins_at = self.store.extra_admins(), time.monotonic()
        if user_id in self._roles:
            return self._roles[user_id]
        return Role("dean") if user_id in self._admins else None

    def role(self, user_id: int) -> Role | None:
        return None if user_id in self.student_view else self.real_role(user_id)

    def _roles_changed(self) -> None:
        self._admins_at = float("-inf")

    def is_real_admin(self, user_id: int) -> bool:
        return self.real_role(user_id) is not None

    def is_admin(self, user_id: int) -> bool:
        return self.role(user_id) is not None

    def is_top(self, user_id: int) -> bool:
        r = self.role(user_id)
        return r is not None and r.name in ("owner", "trusted", "dean")

    def is_owner(self, user_id: int) -> bool:
        return user_id in self.s.owner_ids and user_id not in self.student_view

    def admin_ids(self) -> list[int]:
        """Who hears about missing files, wrong files and learning: the college admins and HODs (and, without a
        hub, the owners). A college with no admins yet falls back to the owner."""
        self.real_role(0)
        ids = self._admins | {uid for uid, r in self._roles.items() if r.name in ("dean", "hod")}
        if self.hub is None or not ids:
            ids |= set(self.s.owner_ids)
        return sorted(ids)

    def top_ids(self) -> list[int]:
        """Whole-college reminders (no bus sheet yet, holiday tomorrow?): the college admins, else the owner."""
        self.real_role(0)
        ids = self._admins | {uid for uid, r in self._roles.items() if r.name == "dean"}
        if self.hub is None or not ids:
            ids |= {u for u in self.s.owner_ids if u > 0}
        return sorted(ids)

    @staticmethod
    def may_manage(r: Role | None, d: Doc, user_id: int) -> bool:
        """Rename/delete/re-file a file? A file shared with every college: only the owner and trusted admins."""
        if r is None:
            return False
        if d.college_id == 0:
            return r.name in ("owner", "trusted")
        return can_manage(r, d.audience, d.uploaded_by, user_id)

    def ai_allowed(self) -> bool:
        """The college's daily AI limit (set by the owner or a trusted admin)."""
        return self.hub is None or not self.cid or self.hub.ai_take(self.cid)

    def lang(self, user: User) -> str:
        p = self.store.profile(user.id)
        return p.lang_pref or p.lang or "en"

    def _note_lang(self, user: User, text: str) -> str:
        """Reply in the language of this message (Tenglish/Tanglish/Hinglish in English letters, or a native script),
        else keep the last one. A language the student picked in 🌐 Language always wins."""
        p = self.store.profile(user.id)
        if p.lang_pref:
            return p.lang_pref
        found = detect(text)
        if found and found != "en" and found != p.lang:
            self.store.set_profile(user.id, lang=found)
            return found
        if found == "en" and p.lang != "en" and len(text.split()) >= 3:
            self.store.set_profile(user.id, lang="en")
            return "en"
        return p.lang or "en"

    # ------------------------------------------------------------------ menus & helpers
    def keyboard(self) -> list[list[str]]:
        labels = [c.label for c in self.s.categories if c.key != "bus"]
        rows = [labels[i:i + 2] for i in range(0, len(labels), 2)]
        rows.append([MYBUS, LATEST])
        rows.append([POPULAR, MYFILES])
        rows.append([ALERTS, PROFILE])
        rows.append([HELP])
        return rows

    def caption(self, d: Doc) -> str:
        cat = self.s.category(d.category)
        tags = " ".join(f"#{t}" for t in d.tags.split() if t)
        meta = " · ".join(x for x in (cat.name, d.date, human_size(d.size), tags) if x)
        return f"{cat.emoji} <b>{esc(d.title)}</b>\n<i>{esc(meta)}</i>"

    def share_link(self, d: Doc) -> str | None:
        return f"https://t.me/{self.s.bot_username}?start=d{d.id}" if self.s.bot_username else None

    def _doc_button(self, d: Doc, prefix: str = "d") -> list[Button]:
        return [Button(f"{self.s.category(d.category).emoji} {short(d.title)}", f"{prefix}:{d.id}")]

    def _file_buttons(self, user: User, d: Doc) -> list[list[Button]]:
        """🤖 Ask this file / 📝 Key points (files with readable text, when AI chat is on) and the admin row."""
        rows: list[list[Button]] = []
        lang = self.lang(user)
        if d.body and len(d.body) >= 200 and self.asker.ready:
            rows.append([Button(t("btn_askfile", lang), f"aq:{d.id}"), Button(t("btn_kp", lang), f"kp:{d.id}")])
        extra = [Button(t("btn_save", lang), f"sv:{d.id}")]
        if d.category == "pyq":
            extra.append(Button(t("btn_repeated", lang), f"rq:{d.id}"))
        rows.append(extra)
        r = self.role(user.id)
        if r and self.may_manage(r, d, user.id):
            rows.append([Button("✏️ Rename", f"a:ren:{d.id}"), Button("🗂 Category", f"a:pick:{d.id}"),
                         Button("🗑 Delete", f"a:del:{d.id}")])
        return rows

    LANG_BUTTONS = {"tel": "Tenglish", "tal": "Tanglish", "hil": "Hinglish", "en": "English"}

    def _lang_row(self, prefix: str, current: str) -> list[Button]:
        """🌐 the same answer / key points in another language (Telugu first: most of our users)."""
        return [Button(label, f"{prefix}:{code}") for code, label in self.LANG_BUTTONS.items() if code != current]

    def _nav(self, prefix: str, page: int, total: int) -> list[Button]:
        pages = max(1, -(-total // self.s.page_size))
        row = []
        if page > 0:
            row.append(Button("◀ Prev", f"{prefix}:{page - 1}"))
        if page < pages - 1:
            row.append(Button("Next ▶", f"{prefix}:{page + 1}"))
        return row

    def _page(self, docs: list[Doc], page: int) -> tuple[list[Doc], int, int]:
        size = self.s.page_size
        pages = max(1, -(-len(docs) // size))
        page = min(max(0, page), pages - 1)
        return docs[page * size:(page + 1) * size], page, pages

    def _remember(self, user_id: int, query: str) -> None:
        with self._lock:
            self.last_query[user_id] = query
            self.last_query.move_to_end(user_id)
            while len(self.last_query) > 5000:
                self.last_query.popitem(last=False)

    def _profile(self, user: User) -> Profile:
        return self.store.profile(user.id)

    # ------------------------------------------------------------------ entry points
    def start(self, user: User, arg: str = "") -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        arg = (arg or "").strip()
        if re.fullmatch(r"d\d+", arg):
            return self.send_doc(user, int(arg[1:]))
        if arg.startswith("inv_"):
            return self.join(user, arg[4:])
        lang = self.lang(user)
        replies: list[Reply] = [Text(t("welcome", lang, college=esc(self.college_name), n=self.store.count_in()),
                                     keyboard=self.keyboard())]
        r = self.role(user.id)
        if r:
            replies.append(Text(f"🛠 <b>You are {esc(r.title)}.</b> Send me any file (PDF, photo, Word, PPT) with a "
                                "caption like <code>CIA 1 timetable</code> and I'll save it for "
                                f"<b>{esc(audience_label(r.audience()))}</b>. /adminhelp for everything you can do."))
        elif not self.store.profile(user.id).student_id:
            replies.append(Text(t("ask_id", lang)))
        return replies

    def help(self, user: User) -> list[Reply]:
        return [Text(t("help", self.lang(user)), keyboard=self.keyboard())]

    # ------------------------------------------------------------------ student ID and class
    def set_student_id(self, user: User, raw: str) -> list[Reply]:
        lang = self.lang(user)
        self.store.touch_user(user.id, user.name, user.username)
        listed = self.roster_check_id(user, raw)  # v4.1: on a class list -> put in that class (or wait for the teacher)
        if listed is not None:
            p = self.store.profile(user.id)
            if p.section and not p.bus_stops:  # setup step 2 (once): the bus stop
                self.pending_bus[user.id] = time.monotonic()
                listed.append(Text(t("bus_ask", lang), [[Button("🚶 No college bus", "bsx")]]))
            return listed
        sid = parse_id(raw, self.store.get_setting("dept_codes", {}))
        fields: dict = {"student_id": sid.raw}
        if sid.parsed:
            fields.update(branch=sid.dept, year=sid.year)
        self.store.touch_user(user.id, user.name, user.username)
        p = self.store.set_profile(user.id, **fields)
        cls = ""
        if p.branch and p.year:
            cls = f" ({Klass(p.branch, p.year).label})"
        replies: list[Reply] = [Text(t("id_saved", lang, sid=esc(sid.raw), cls=esc(cls)))]
        if p.branch and p.year:
            sections = self.store.get_setting("sections", ["A", "B", "C", "D"])
            rows = [[Button(x, f"sec:{x}") for x in sections[i:i + 4]] for i in range(0, len(sections), 4)]
            rows.append([Button(t("skip", lang), "sec:-")])
            replies.append(Text(t("section_q", lang), rows))
        hits = seat_lookup(sid.raw, self.store.all_docs())
        if hits:
            replies.extend(self._seat(user, sid.raw, sid.raw) or [])
        return replies

    def myid(self, user: User, arg: str = "") -> list[Reply]:
        lang = self.lang(user)
        if arg.strip():
            if not looks_like_id(arg):
                return [Text(t("ask_id", lang))]
            return self.set_student_id(user, arg)
        p = self.store.profile(user.id)
        if not p.student_id:
            return [Text(t("ask_id", lang))]
        cls = Klass(p.branch, p.year, p.section).label if p.branch else "-"
        return [Text(f"🪪 <b>{esc(p.student_id)}</b> · {esc(cls)}\n\n"
                     "To change it: <code>/myid 24JUCS224</code>", [[Button("🌐 Language", "lm")]])]

    LANG_MENU = [("", "🔄 Auto"), ("en", "English"), ("tel", "Tenglish"), ("tal", "Tanglish"), ("hil", "Hinglish")]

    def language_menu(self, user: User, edit: bool = False) -> list[Reply]:
        p = self.store.profile(user.id)
        now = dict(self.LANG_MENU).get(p.lang_pref, "🔄 Auto") if p.lang_pref else "🔄 Auto"
        rows = [[Button(("✅ " if code == p.lang_pref else "") + label, f"lp:{code or 'auto'}")
                 for code, label in self.LANG_MENU[i:i + 3]] for i in range(0, len(self.LANG_MENU), 3)]
        return [Text(t("lang_head", self.lang(user), now=esc(now)), rows, edit=edit)]

    def set_language(self, user: User, code: str) -> list[Reply]:
        code = "" if code == "auto" else code
        if code not in dict(self.LANG_MENU):
            return [Toast(t("expired", self.lang(user)))]
        self.store.touch_user(user.id, user.name, user.username)
        self.store.set_profile(user.id, lang_pref=code, **({"lang": code} if code else {}))
        name = dict(self.LANG_MENU)[code]
        return [Toast("🌐"), Text(t("lang_saved", self.lang(user), name=esc(name)), edit=True)]

    def myseat(self, user: User) -> list[Reply]:
        p = self.store.profile(user.id)
        if not p.student_id:
            return [Text(t("ask_id", self.lang(user)))]
        return self._seat(user, p.student_id, p.student_id) or []

    # ------------------------------------------------------------------ college bus
    def mybus(self, user: User) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        p = self.store.profile(user.id)
        lang = self.lang(user)
        if not p.stops and p.bus_stops != "-":
            self.pending_bus[user.id] = time.monotonic()
            return [Text(t("bus_ask", lang), [[Button("🚶 No college bus", "bsx")]])]
        rows = [[Button("➕ Add a stop", "bsa"), Button("🗑 Change stops", "bsc")]]
        if p.bus_stops != "-":
            rows.append([Button("🚶 I don't take the bus", "bsx")])
        return [Text(bus.today_for(self, user.id, local_today()), rows)]

    def bus_stop_input(self, user: User, text: str) -> list[Reply]:
        lang = self.lang(user)
        self.last_query[user.id] = text  # for the "it's a search" button
        options = bus.suggest(self.store, text, local_today())
        if not options:
            found = self.finder.find(text, self._profile(user), use_ai=False)
            if found.kind in ("exact", "list"):  # they're looking for a file, not answering the bus question
                return self.search(user, text, 0)
            typed = bus.pretty(text)[:50]
            return [Text(f"📍 <b>{esc(typed)}</b>?", [[Button("✅ Save as my bus stop", f"bs:{typed}")],
                                                       [Button("🔎 No, search files", "sx")]])]
        if len(options) == 1 and bus.key(options[0]) == bus.key(text):
            return self.add_bus_stop(user, options[0])
        rows = [[Button(o[:40], f"bs:{o[:50]}")] for o in options[:8]]
        rows.append([Button(f"✍️ Use \"{bus.pretty(text)[:30]}\"", f"bs:{bus.pretty(text)[:50]}")])
        rows.append([Button("🔎 No, search files", "sx")])
        return [Text(t("bus_pick", lang), rows)]

    def add_bus_stop(self, user: User, stop: str) -> list[Reply]:
        stop = re.sub(r"[|]", " ", stop).strip()[:60]
        if not stop:
            return [Text(t("bus_ask", self.lang(user)))]
        p = self.store.profile(user.id)
        stops = [s for s in p.stops if bus.key(s) != bus.key(stop)] + [stop]
        stops = stops[-5:]
        self.store.set_profile(user.id, bus_stops="|".join(stops))
        self.pending_bus[user.id] = time.monotonic()  # they can type one more
        shown = ", ".join(bus.pretty(s) for s in stops)
        return [Toast("✓"), Text(t("bus_saved", self.lang(user), stops=esc(shown)),
                                 [[Button("✅ Done", "bsd"), Button("🗑 Change stops", "bsc")]])]

    def _nobus_picker(self, start: date) -> Text:
        rows = [[Button(f"{n} day{'s' if n > 1 else ''}", f"nobus:{n}:{start.isoformat()}") for n in (1, 2, 3)],
                [Button(f"{n} days", f"nobus:{n}:{start.isoformat()}") for n in (4, 5, 7)],
                [Button("🏫 No, there IS college", f"busday:college:{start.isoformat()}")]]
        return Text(f"🏖 No college bus from <b>{start.strftime('%a %d %b')}</b>. How many days in a row "
                    "(including weekends)?", rows)

    def nobus(self, user: User, arg: str) -> list[Reply]:
        today = local_today()
        a = (arg or "").strip().lower()
        start = today + timedelta(days=1) if a.startswith("tomorrow") else today
        d = bus.parse_date_arg(a, today)
        if d:
            start = d
        m = re.search(r"\b(\d{1,2})\s*(day|days)?\b", a) if not d else None
        if m and not d:
            n = int(m.group(1))
            days = bus.set_days(self.store, start, n, "holiday")
            back = bus.reopen_day(self.store, days[-1])
            return [Text(f"🏖 No bus from <b>{start.strftime('%a %d %b')}</b> for {n} day(s)"
                         + (f"; back on <b>{back.strftime('%a %d %b')}</b>." if back else "."))]
        return [self._nobus_picker(start)]

    def _bus_upload(self, user: User, f: FileInfo, caption: str, data: bytes | None, audience: str) -> list[Reply]:
        """An admin posted a page of the day's bus sheet: read it, save it, and send everyone their bus (~40 s later,
        when the rest of the album is in)."""
        today = local_today()
        if not data or not (f.kind == "photo" or f.mime.startswith("image/")):
            return [Text("🚌 Send the bus sheet as <b>photos</b> (not a file) with <code>#bus</code>.")]
        page = bus.read_page(self.ai, data, f.mime or "image/jpeg", today)
        if page is None:
            return [Text("⚠️ I couldn't read this bus sheet photo (the AI needs a Gemini key and a clear photo). "
                         "Check /aistatus, or send the photo again.")]
        bus.place_rows(data, page.rows)
        body = "\n".join(f"{r['sno']} {r['destination']}: {', '.join(r['stops'])} - BUS {r['bus']}" for r in page.rows)
        day = date.fromisoformat(page.date) if page.date else today
        with self.bus_lock:
            d = self.store.add_doc(file_id=f.file_id, file_unique_id=f.file_unique_id, kind=f.kind,
                                   file_name=f.file_name or "", mime=f.mime or "", size=f.size or 0,
                                   title=f"Bus routes {day.strftime('%d %b')} (S.No {page.rows[0]['sno']}–"
                                         f"{page.rows[-1]['sno']})", category="bus", tags="bus route",
                                   body=body, uploaded_by=user.id, ocr=True, audience=audience)
            self.store.add_bus_page(d.id, f.file_id, user.id, page.date, page.drop_time, page.rows)
            pages = self.store.bus_pages()
        total = sum(len(p["rows"]) for p in pages)
        cropped = sum(1 for r in page.rows if r.get("box"))
        lines = [f"🚌 Bus sheet read: <b>{len(page.rows)}</b> routes (S.No {page.rows[0]['sno']}–{page.rows[-1]['sno']})"
                 + (f" · dated {day.strftime('%a %d %b')}" if page.date else "")
                 + (f" · drop {esc(page.drop_time)}" if page.drop_time else ""),
                 f"Waiting to send: {total} routes from {len(pages)} photo(s).",
                 "Everyone gets their own bus in about a minute (once all your photos are in)."]
        if cropped < len(page.rows):
            lines.append(f"(For {len(page.rows) - cropped} row(s) I'll send the full photo instead of a cut-out.)")
        out: list[Reply] = [Text("\n".join(lines), [[Button("🚌 Send now", "bus:send"), Button("⏸ Hold", "bus:hold")]])]
        from . import schedule

        sat_known = schedule.covered(schedule.get(self.store), day + timedelta(days=1))  # the calendar knows
        if day.weekday() == 4 and not sat_known and not bus.day_status(self.store, day + timedelta(days=1)):
            sat = (day + timedelta(days=1)).isoformat()
            out.append(Text("📅 Is tomorrow, <b>Saturday</b>, a college day?",
                            [[Button("🏫 Yes, college", f"busday:college:{sat}"),
                              Button("🏖 No, holiday", f"busday:holiday:{sat}")]]))
        return out

    def schedule_upload(self, user: User, body: str, data: bytes | None) -> list[Reply]:
        """v4.1: the owner / dean sends the academic schedule (PDF, photo or the JSON file); they check it, then ✅."""
        import json

        from . import schedule

        if not self.is_top(user.id):
            return [Text("Only the dean or the owner can change the college calendar.")]
        parsed = None
        raw = body or ""
        if not raw.strip() and data:
            try:
                raw = data.decode("utf-8")
            except UnicodeDecodeError:
                raw = ""
        if raw.strip().startswith("{"):
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None
            if parsed is not None and schedule.validate(parsed):
                return [Text("❌ That calendar file has problems:\n" + "\n".join(
                    f"• {esc(e)}" for e in schedule.validate(parsed)[:6]))]
        if parsed is None:
            parsed = schedule.read_schedule(self.ai, raw)
        if not parsed:
            return [Text("❌ I couldn't read the calendar from that file. Send a clearer PDF or photo with "
                         "<code>#schedule</code>, or the calendar JSON file.")]
        self.pending_schedule[user.id] = (time.monotonic(), parsed)
        return [Text(schedule.summary(parsed) + "\n\nIs this right? It replaces the current calendar.",
                     [[Button("✅ Yes, use it", "sch:ok"), Button("✖️ Cancel", "sch:x")]])]

    def schedule_button(self, user: User, what: str) -> list[Reply]:
        from . import schedule

        got = self.pending_schedule.pop(user.id, None)
        if what != "ok" or not got:
            return [Toast("OK"), Text("OK, the calendar wasn't changed.", edit=True)]
        if not self.is_top(user.id) or time.monotonic() - got[0] > 1800:
            return [Toast("Expired"), Text("That has expired. Send the calendar again.", edit=True)]
        schedule.save(self.store, got[1])
        return [Toast("✅"), Text("✅ The college calendar is updated. Students can ask <code>holidays</code>, "
                                  "<code>is tomorrow holiday</code>, <code>cia eppudu</code> or /schedule.", edit=True)]

    def student_command(self, user: User, name: str, arg: str = "") -> list[Reply]:
        """v4.1 student commands: /today /tomorrow /timetable /schedule /holidays /fee /brief"""
        from . import schedule

        self.store.touch_user(user.id, user.name, user.username)
        p = self.store.profile(user.id)
        if name == "today":
            return self.day_classes(user, 0)
        if name == "tomorrow":
            return self.day_classes(user, 1)
        if name == "timetable":
            return self.class_timetable(user) or self.myexams(user)
        if name in ("schedule", "calendar", "holidays"):
            kind = "holidays" if name == "holidays" else "overview"
            return [Text(schedule.answer(schedule.get(self.store), kind, local_today(), schedule.group_of(p.year)))]
        if name in ("fee", "fees"):
            return self.fee_status(user)
        if name in ("brief", "morning"):
            return self.brief_toggle(user, arg)
        return [Text("Unknown command. /help")]

    def myexams(self, user: User) -> list[Reply]:
        from .jobs import my_exams_text

        self.store.touch_user(user.id, user.name, user.username)
        return [Text(my_exams_text(self, user.id, self.lang(user), local_today()))]

    def jobs_cmd(self, user: User, arg: str) -> list[Reply]:
        from . import jobs

        parts = arg.split()
        names = {j.name: j for j in jobs.JOBS}
        if len(parts) == 2 and parts[0] == "run" and parts[1] in names:
            today = local_today()
            if parts[1] == "reminder":
                items = jobs.reminder_items(self, today)
                if not items:
                    return [Text("⏰ Nobody has an exam or a seat tomorrow, so no reminders to send.")]
                return [Text(f"⏰ Sending tomorrow's reminder to {len(items)} student(s)…"), PersonalNotify(items)]
            if parts[1] == "report":
                items = jobs.report_items(self, today)
                return [Text(f"📊 Sending the weekly report to {len(items)} person(s)…"), PersonalNotify(items)]
            if parts[1] == "backup":
                return [Text("💾 Making a backup now…"), RunJob("backup", user.id)]
            return [Text(f"▶️ Running {esc(names[parts[1]].label)} now…"), RunJob(parts[1], user.id)]
        if len(parts) == 2 and parts[0] in names and re.fullmatch(r"\d{1,2}:\d{2}", parts[1]):
            h, m = map(int, parts[1].split(":"))
            if h > 23 or m > 59:
                return [Text("Use a 24-hour time like <code>19:30</code>.")]
            times = self.store.get_setting("job_times", {}) or {}
            times[parts[0]] = f"{h:02d}:{m:02d}"
            self.store.set_setting("job_times", times)
            return [Text(f"✅ {esc(names[parts[0]].label)} now at <b>{h:02d}:{m:02d}</b> (India time).")]
        runs = self.store.get_setting("job_runs", {}) or {}
        lines = ["🕒 <b>Automatic jobs</b> (India time)", ""]
        for j in jobs.JOBS:
            when = jobs.job_time(self.store, j).strftime("%H:%M")
            lines.append(f"{esc(j.label)}: <b>{when}</b> · last: {esc(runs.get(j.name, 'never'))}")
        n = len(self.store.exams_between(local_today().isoformat(), "9999-12-31"))
        lines += ["", f"📅 Coming exams in the calendar: {n}",
                  "", "Run one now: <code>/jobs run reminder</code> · <code>/jobs run report</code> · "
                  "<code>/jobs run backup</code>", "Change a time: <code>/jobs reminder 20:00</code>"]
        return [Text("\n".join(lines))]

    def mute(self, user: User, on: bool) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        self.store.set_profile(user.id, muted=on)
        return [Text(t("muted" if on else "unmuted", self.lang(user)))]

    def admin_help(self, user: User) -> list[Reply]:
        r = self.role(user.id)
        if not r:
            return [Text("This is for admins only.")]
        cats = ", ".join(f"#{c.key}" for c in self.s.categories)
        lines = [
            f"<b>Admin guide</b> · you are {esc(r.title)}",
            "",
            "📤 <b>Share a file:</b> send it to me with a caption, e.g. <code>CIA 1 timetable #tt</code>. "
            f"It's saved for <b>{esc(audience_label(r.audience()))}</b>; tap 📣 to send it to them.",
            f"Category tags: {cats}",
            "Widen who it's for: <code>#all</code> (dean/HOD) · <code>#dept</code> (HOD/teacher).",
            "Seating plans (#seating): tap 🪑 to tell every student their own seat.",
            "Same title again = new version (the old one is retired).",
            "",
            "📣 <b>Text notice:</b> <code>/notice CIA 1 postponed to Monday</code> "
            "(each student gets it translated into their language by AI)",
            "",
            "👥 <b>Combined classes:</b> <code>/combine cnlab = 3rd year CSE-A, 3rd year CYS-A</code>, then "
            "<code>#cnlab</code> in a caption or <code>/notice #cnlab …</code> · /groups · /uncombine cnlab",
            "📊 /classstats: how many of your students joined, by class and section",
            "🚌 <b>Bus:</b> post the day's route sheet photos with <code>#bus</code>: everyone gets their own bus "
            "(with their row cut out of the photo). <code>/nobus</code> for holidays (asks how many days).",
            "🗓 <b>Timetables (#tt):</b> the bot asks <b>exam or class timetable</b> and <b>which class</b> "
            "(<code>CIA 1 timetable CSE-B 1st year #tt</code> skips the questions). Exam timetable: dates go into "
            "that class's exam calendar (/myexams) with a reminder the evening before. Class timetable: students "
            "type <code>today</code> / <code>tomorrow</code> for their periods (you check what the AI read first).",
            "🎯 Any file you upload: <b>🎯 Change class</b> on its card picks the year / class / section.",
            "",
            "📋 <b>Class list</b> (class teachers): /roster asks the class strength, then send the list of IDs and "
            "names (Excel, PDF, photo or typed). Only students on it can join your class; you approve anyone else. "
            "/notjoined shows who hasn't joined. <code>/roster add 24JUCS201 Ravi</code> · "
            "<code>/roster remove 24JUCS201</code>",
            "💰 <b>Fees:</b> students are asked \"Have you paid?\" and reminded at 6 PM. On <b>Wednesday and Saturday "
            "at 8 PM</b> class teachers get the students who said they paid: tap ✅ or ❌. Send the office's list with "
            "<code>#fees</code> (paid or unpaid). After the deadline you choose who keeps getting reminders. Saturday "
            "8:30 PM: the dean and HODs get the report.",
            "",
            "👥 <b>People:</b> /invite asks who (name, title, branch, class) and makes the link. Students: /invite → "
            "🎒 Students gives a join link for your class (they only type their ID) · /joinposter prints it as a QR "
            "poster · /links shows your links (turn one off any time)",
            "/team · <code>/staffname 123456789 Rohit</code> · <code>/setrole 24JUCS224 cr 3rd year CSE-B</code> · "
            "<code>/removerole 24JUCS224</code> · <code>/remove 24JUCS224</code> (out of the college) · "
            "<code>/move 24JUCS224 2nd year CSE-B</code>",
            "",
            "🗂 <b>Files:</b> open any file and use ✏️ 🗂 🗑 under it · /recent · /trash (undo deletes, 30 days) · "
            "/rename 12 New title · /setcat 12 qb · /delete 12 · /restore 12",
            "♻️ Uploading a file that's already saved asks before making a copy.",
            "📣 Seating plans and exam timetables go to every student as <b>their own</b> seat / exam dates a minute "
            "after upload (⏸ Hold to stop; <code>#nosend</code> in the caption to skip).",
            "📩 /requests: files students asked for. Upload one and they get it automatically.",
            "🕳 /missing: what students searched for and didn't find",
        ]
        if r.name in ("owner", "trusted", "dean", "hod"):
            lines.append("🔤 <b>Search:</b> /alias cd computer design · /aliases · /forget cd qb")
        if r.name in ("owner", "trusted", "dean"):
            lines += ["⚙️ /settings: your college on one page · 🎓 /promote once a year (everyone up a year; "
                      "<code>/years 4</code>)",
                      "🕒 /jobs: evening exam reminders, Monday report, nightly backup (run now or change times)",
                      "📦 /autohide 60: timetables, circulars and seating plans leave search after 60 days (/autohide off)",
                      "⚙️ <b>College:</b> /deptcode AD ADS · /exams CIA 1, CIA 2, Semester · /sections A B C D",
                      "📅 <b>College calendar:</b> send the academic schedule (PDF, photo or JSON) with "
                      "<code>#schedule</code>, check it and tap ✅. It sets working days, holidays, CIA and semester "
                      "dates (I year and II-IV years), the fee date and events. Students: /schedule, /holidays.",
                      "/stats · /broadcast message · /aistatus · /reindex"]
        if r.name in ("owner", "trusted") and self.hub is not None:
            lines += ["", "🏫 <b>Every college</b> (you are " + esc(r.display) + "): /colleges (numbers, requests, "
                      "pause) · <code>/go 2</code> (work inside college 2) · <code>/addcollege Name</code> · "
                      "<code>/renamecollege 2 Name</code> · <code>/ailimit 2 500</code> · <code>/pausecollege 2</code> · "
                      "<code>/resumecollege 2</code> · /trusted",
                      "🌍 Add <code>#allcolleges</code> to a caption to share a file with every college."]
            if r.name == "owner":
                lines.append("🛡 Trusted admins (up to 3): /invite → 🛡 Trusted admin · <code>/untrust 123</code>")
        lines.append("🎒 /studentview: see the bot as a student does")
        return [Text("\n".join(lines))]

    def text(self, user: User, text: str) -> list[Reply]:
        """Any plain message in a private chat."""
        text = (text or "").strip()
        if not text:
            return []
        self.store.touch_user(user.id, user.name, user.username)
        wizard = self.invite_text(user, text)
        if wizard is not None:
            return wizard
        if user.id in self.pending_fee_proof:  # v4.1: a transaction ID right after "I paid"
            proof = self.fee_proof(user, text=text)
            if proof is not None:
                return proof
        if self.pending_roster.get(user.id) and self.is_admin(user.id):  # v4.1: class strength / typed class list
            got = self.roster_text(user, text)
            if got is not None:
                return got
        self._note_lang(user, text)
        if text in ("⭐", "🌟", "★", "⭐️"):  # a star on its own: the saved files
            return self.my_files(user)
        if user.id in self.pending_rename and self.is_admin(user.id):
            doc_id, when = self.pending_rename.pop(user.id)
            if text.lower() in ("cancel", "stop", "no"):
                return [Text("OK, the title was not changed.")]
            if time.monotonic() - when < 300:  # only within 5 minutes of pressing Rename
                return self._rename(doc_id, text)
        last = self.last_ask.get(user.id)
        if last and user.id not in self.pending_ask and time.monotonic() - last[3] < 600 and self.is_follow_up(text):
            return self.follow_up(user, text)
        if user.id in self.pending_ask:
            when, doc_id = self.pending_ask.pop(user.id)
            menu = {c.label for c in self.s.categories} | {MYBUS, LATEST, ALERTS, HELP, PROFILE, POPULAR}
            if text.strip().lower() in CANCEL_WORDS:
                return [Text(t("cancelled", self.lang(user)))]
            if time.monotonic() - when < 600 and text not in menu:  # the question they were asked to type
                return self.ask(user, text, doc_id)
        if text == POPULAR:
            return self.popular(user)
        if text == MYFILES:
            return self.my_files(user)
        if text == MYBUS or bus.norm(text) in bus.BUS_WORDS or text.strip().lower() in bus.BUS_WORDS:
            self.pending_bus.pop(user.id, None)
            return self.mybus(user)
        if user.id in self.pending_bus:
            if time.monotonic() - self.pending_bus[user.id] < 900 and not looks_like_id(text):
                return self.bus_stop_input(user, text)
            self.pending_bus.pop(user.id, None)
        m = re.fullmatch(r"(?i)join\s+([A-Za-z0-9]{4,12})", text)
        if m:
            return self.join(user, m.group(1))
        for c in self.s.categories:
            if text == c.label:
                return self.category(user, c.key, 0)
        if text == LATEST:
            return self.latest(user, 0)
        if text == ALERTS:
            return self.alerts(user)
        if text == HELP:
            return self.help(user)
        if text == PROFILE:
            return self.myid(user)
        if looks_like_id(text) and not self.store.profile(user.id).student_id and not self.is_admin(user.id):
            return self.set_student_id(user, text)  # first time: this is the student's own ID
        words = re.findall(r"[a-z]+", text.lower())
        if {"repeated", "repeat", "repeating"} & set(words):  # "cn repeated questions"
            subject = " ".join(w for w in words if w not in {"repeated", "repeat", "repeating", "questions", "question",
                                                             "qs", "imp", "important", "most", "asked"} | PERSONAL_FILLER)
            return self.repeated_questions(user, subject)
        personal = self._personal(user, text, words)
        if personal is not None:
            return personal
        if self.asker.ready and self.looks_like_question(text, words):
            return self.ask(user, text)  # "IR ante enti" is a question, not a file search
        return self.search(user, text, 0)

    @staticmethod
    def looks_like_question(text: str, words: list[str]) -> bool:
        if text.strip().endswith("?") and len(words) >= 2:
            return True
        return len(words) >= 3 and any(w in TYPED_QUESTION_WORDS for w in words)

    def _personal(self, user: User, text: str, words: list[str]) -> list[Reply] | None:
        """'my seat' / 'seat ekkada' -> your own seat; 'timetable' / 'exams eppudu' -> your own exams (like 'bus').
        Only short messages about the student themselves; a 📄 button still shows the files."""
        if not words or len(words) > 5:
            return None
        rest = [w for w in words if w not in PERSONAL_FILLER]
        p = self.store.profile(user.id)
        lang = self.lang(user)
        from . import schedule

        cal = schedule.intent(rest)
        if cal == "tomorrow":  # v4.1: "is tomorrow holiday", "repu selavu aa"
            return [Text(schedule.answer(schedule.get(self.store), cal, local_today(), schedule.group_of(p.year)))]
        if rest and set(rest) & TOMORROW_WORDS and set(rest) <= TOMORROW_WORDS | TODAY_WORDS:
            return self.day_classes(user, 1)  # "tomorrow", "tomorrow classes"
        if rest and set(rest) & (TODAY_WORDS - {"class", "classes"}) and set(rest) <= TODAY_WORDS:
            return self.day_classes(user, 0)  # "today", "today classes", "inniki classes"
        if rest and set(rest) <= TT_ONLY and set(rest) & {"timetable", "timetables", "tt", "table"}:
            mine = self.class_timetable(user)  # "timetable", "class timetable": the class's weekly timetable
            if mine is not None:
                self._remember(user.id, "timetable")
                return mine
        if cal and not (rest and all(w in EXAM_WORDS for w in rest)):  # "holidays", "cia eppudu", "schedule"
            if schedule.get(self.store):
                return [Text(schedule.answer(schedule.get(self.store), cal, local_today(), schedule.group_of(p.year)))]
        if rest and all(w in SEAT_WORDS for w in rest) and p.student_id:
            out = self.myseat(user)
            query = "seating"
        elif rest and all(w in EXAM_WORDS for w in rest) and (p.branch or p.student_id):
            from .jobs import my_exams_text

            out = [Text(my_exams_text(self, user.id, lang, local_today()))]
            query = "timetable"
        else:
            return None
        self._remember(user.id, query)
        self.store.log_search(user.id, f"mine: {text}", 1)
        files = [Button(t("btn_files", lang), "all:0")]
        if out and isinstance(out[-1], Text):
            out[-1] = Text(out[-1].text, [*out[-1].buttons, files])
        return out

    # ------------------------------------------------------------------ search
    def search(self, user: User, query: str, page: int = 0, edit: bool = False,
               force_list: bool = False) -> list[Reply]:
        query = re.sub(r"\s+", " ", query).strip()[:100]
        lang = self.lang(user)
        if len(query) < 2:
            return [Text(t("type_more", lang))]
        if not edit and not self.is_admin(user.id) and not self.limiter.allow(user.id):
            return [Text(t("too_many", lang))]
        if not edit:
            self.store.touch_user(user.id, user.name, user.username)

        roll = find_roll(query)
        if roll and not edit:
            seat = self._seat(user, roll, query)
            if seat:
                return seat

        profile = self._profile(user)
        found = self.finder.find(query, profile, use_ai=not edit)
        self._remember(user.id, query)
        if not edit:
            self.store.log_search(user.id, query, len(found.docs))

        if found.kind == "none":
            return self._not_found(query, lang)

        if found.kind == "exact" and not force_list and not edit:
            d = found.docs[0]
            self.store.count_download(d.id, user.id)
            more = len(found.docs) - 1
            buttons = [[Button(t("not_this", lang, n=more) if more else t("wrong_file", lang),
                               "all:0" if more else f"wf:{d.id}")]]
            link = self.share_link(d)
            if link:
                buttons.append([Button(t("share", lang), url=f"https://t.me/share/url?url={link}")])
            buttons += self._file_buttons(user, d)
            return [SendDoc(d, self.caption(d), buttons)]

        if found.kind == "maybe" and not force_list:
            head = t("did_you_mean", lang) + (f"\n<i>{esc(found.note)}</i>" if found.note else "")
            rows = [self._doc_button(d, "r") for d in found.docs[:3]]
            rows.append([Button(t("none_of_these", lang), "nf")])
            return [Text(head, rows, edit=edit)]

        docs = found.docs
        items, page, pages = self._page(docs, page)
        head = t("results", lang, n=len(docs), q=esc(query))
        if found.older:
            head += "\n" + t("older", lang, days=self.finder.hide_days)
        if found.note:
            head += f"\n<i>{esc(found.note)}</i>"
        if pages > 1:
            head += "  ·  " + t("page", lang, p=page + 1, t=pages)
        rows = [self._doc_button(d, "r") for d in items]
        nav = self._nav("s", page, len(docs))
        if nav:
            rows.append(nav)
        if len(docs) > 1:
            label = t("send_all", lang, n=len(docs)) if len(docs) <= SEND_ALL_MAX else t("send_first", lang, n=SEND_ALL_MAX)
            rows.append([Button(label, "sa")])
        return [Text(head + "\n" + t("tap_file", lang), rows, edit=edit)]

    def send_all(self, user: User) -> list[Reply]:
        """📥 Send all: every file of the last search (at most SEND_ALL_MAX), one after another."""
        q = self.last_query.get(user.id)
        if not q:
            return [Toast(t("expired", self.lang(user)))]
        found = self.finder.find(q, self._profile(user), use_ai=False)
        docs = found.docs[:SEND_ALL_MAX] if found.kind in ("list", "exact") else []
        if not docs:
            return [Toast(t("expired", self.lang(user)))]
        out: list[Reply] = [Toast(f"📥 {len(docs)}")]
        for d in docs:
            self.store.count_download(d.id, user.id)
            out.append(SendDoc(d, self.caption(d)))
        return out

    def _not_found(self, query: str, lang: str = "en") -> list[Reply]:
        replies: list[Reply] = [Text(t("not_found", lang, q=esc(query)), [[Button(t("btn_request", lang), "req")]])]
        misses = self.store.miss_count(query)
        if misses == MISS_ALERT_AT:
            replies.append(Notify(self.admin_ids(), f"🕳 {misses} students searched for <b>{esc(query)}</b> and "
                                                    "found nothing. Upload it if you have it! (/missing for more)"))
        return replies

    def _seat(self, user: User, roll: str, query: str) -> list[Reply] | None:
        lang = self.lang(user)
        hits = seat_lookup(roll, self.store.all_docs())
        self.store.log_search(user.id, query, len(hits))
        if not hits:
            if len(query.split()) > 1:
                return None  # the roll number came with other words: do a normal search instead
            past = last_past_seat(roll, self.store.all_docs())
            if past:  # the plan we have is for an exam that is already over: never send students to an old room
                return [Text(t("seat_past", lang, roll=esc(roll), day=esc(past.when)))]
            return [Text(t("seat_none", lang, roll=esc(roll)))]
        lines = [f"🪑 <b>{esc(roll)}</b>"]
        rows, seen = [], set()
        for h in hits:
            where = h.where or "✓"
            when = f"📅 <b>{esc(h.when)}</b>\n" if h.when else ""
            detail = "" if h.where else f"\n<code>{esc(short(h.line, 120))}</code>"
            lines.append(f"\n{when}<b>{esc(where)}</b>\n{esc(short(h.doc.title, 60))} ({esc(h.doc.date)}){detail}")
            if h.doc.id not in seen:
                seen.add(h.doc.id)
                rows.append(self._doc_button(h.doc))
        lines.append(f"\n<i>{t('seat_check', lang)}</i>")
        return [Text("\n".join(lines), rows)]

    # ------------------------------------------------------------------ browsing
    def category(self, user: User, key: str, page: int = 0, edit: bool = False) -> list[Reply]:
        cat = self.s.category(key)
        docs = self.store.latest(cat.key, limit=10_000)
        if not docs:
            return [Text(t("empty_cat", self.lang(user), cat=cat.label), edit=edit)]
        profile = self._profile(user)
        if not profile.empty:  # the student's own branch/year first, keep newest-first otherwise
            docs = sorted(docs, key=lambda d: -profile_fit(d, profile, self.finder.lexical.branches))
        items, page, pages = self._page(docs, page)
        head = f"{cat.label}  ·  {len(docs)} file{'s' if len(docs) != 1 else ''}"
        if pages > 1:
            head += f"  ·  page {page + 1}/{pages}"
        rows = [self._doc_button(d) for d in items]
        nav = self._nav(f"c:{cat.key}", page, len(docs))
        if nav:
            rows.append(nav)
        return [Text(head + " (newest first)", rows, edit=edit)]

    def latest(self, user: User, page: int = 0, edit: bool = False) -> list[Reply]:
        docs = self.store.latest(limit=50)
        if not docs:
            return [Text(t("no_files", self.lang(user)), edit=edit)]
        items, page, pages = self._page(docs, page)
        rows = [self._doc_button(d) for d in items]
        nav = self._nav("l", page, len(docs))
        if nav:
            rows.append(nav)
        head = t("newest", self.lang(user)) + (f"  ·  {page + 1}/{pages}" if pages > 1 else "")
        return [Text(head, rows, edit=edit)]

    def alerts(self, user: User, edit: bool = False) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        mine = self.store.subscriptions(user.id)
        muted = self.store.profile(user.id).muted
        rows = [[Button(("🔕 Class alerts: OFF" if muted else "🔔 Class alerts: ON"), "mute")]]
        rows += [[Button(("✅ " if c.key in mine else "▫️ ") + c.label, f"sub:{c.key}")] for c in self.s.categories]
        text = ("🔔 <b>Alerts</b>\nClass alerts bring files and notices for your class. You can also follow whole "
                "categories below (only files meant for your class/department reach you).")
        return [Text(text, rows, edit=edit)]

    # ------------------------------------------------------------------ profile
    def profile_menu(self, user: User, edit: bool = False) -> list[Reply]:
        self.store.touch_user(user.id, user.name, user.username)
        p = self.store.profile(user.id)
        now = " · ".join(x for x in (p.branch, f"Year {p.year}" if p.year else "", f"Sec {p.section}" if p.section else "") if x)
        rows = [[Button(b, f"pf:b:{b}") for b in self.s.branches[i:i + 4]] for i in range(0, len(self.s.branches), 4)]
        return [Text(f"🎓 <b>Your branch</b>{f' (now: {esc(now)})' if now else ''}\nTap your branch:", rows, edit=edit)]

    def _profile_button(self, user: User, parts: list[str]) -> list[Reply]:
        step = parts[1]
        if step == "start":
            return self.profile_menu(user, edit=True)
        if step == "b" and parts[2] in self.s.branches:
            self.store.set_profile(user.id, branch=parts[2])
            rows = [[Button(f"Year {y}", f"pf:y:{y}") for y in (1, 2, 3, 4)]]
            return [Text(f"🎓 {esc(parts[2])} ✓\nWhich year are you in?", rows, edit=True)]
        if step == "y" and parts[2] in ("1", "2", "3", "4"):
            self.store.set_profile(user.id, year=int(parts[2]))
            rows = [[Button(s, f"pf:s:{s}") for s in ("A", "B", "C", "D")], [Button("Skip", "pf:s:-")]]
            return [Text("🎓 Which section? (optional)", rows, edit=True)]
        if step == "s":
            sec = "" if parts[2] == "-" else parts[2][:2].upper()
            p = self.store.set_profile(user.id, section=sec)
            label = " · ".join(x for x in (p.branch, f"Year {p.year}" if p.year else "", f"Sec {p.section}" if p.section else "") if x)
            return [Toast("Saved"), Text(f"✅ Saved: <b>{esc(label)}</b>\nYour branch's files now come first, and "
                                         "alerts only bring files meant for you. Change it any time with /profile.",
                                         edit=True)]
        return [Toast("That button is out of date.")]

    # ------------------------------------------------------------------ sending files
    def send_doc(self, user: User, doc_id: int) -> list[Reply]:
        lang = self.lang(user)
        d = self.store.latest_version(doc_id)
        if not d:
            return [Text(t("file_gone", lang))]
        self.store.count_download(d.id, user.id)
        buttons = []
        link = self.share_link(d)
        row = [Button(t("wrong_file", lang), f"wf:{d.id}")]
        if link:
            row.insert(0, Button(t("share", lang), url=f"https://t.me/share/url?url={link}"))
        buttons.append(row)
        buttons += self._file_buttons(user, d)
        caption = self.caption(d)
        if d.id != doc_id:
            caption = t("newest_version", lang) + "\n" + caption
        return [SendDoc(d, caption, buttons)]

    # ------------------------------------------------------------------ buttons
    def button(self, user: User, data: str) -> list[Reply]:
        try:
            parts = data.split(":")
            kind = parts[0]
            if kind == "d":
                return self.send_doc(user, int(parts[1]))
            if kind == "r":  # picked from search results: learn from it
                doc_id = int(parts[1])
                q = self.last_query.get(user.id)
                learned = False
                if q:
                    learned = self.store.record_click(normalize(q), doc_id, user.id)
                out = self.send_doc(user, doc_id)
                if learned and q:
                    d = self.store.get(doc_id)
                    if d:
                        out.append(Notify(self.admin_ids(), f"🧠 Learned: <code>{esc(normalize(q))}</code> → "
                                                            f"<b>{esc(d.title)}</b> (3 students picked it). "
                                                            "/aliases to review."))
                return out
            if kind == "sa":
                return self.send_all(user)
            if kind == "sch":  # v4.1 the college calendar: use it / cancel
                return self.schedule_button(user, parts[1] if len(parts) > 1 else "")
            if kind == "tk":  # v4.1 timetable: exam or class?
                return [Toast("✓"), *self._tt_class_step(user, int(parts[1]), parts[2])]
            if kind == "cp":  # v4.1 the class picker (🎯 Class)
                return self.class_pick_button(user, parts)
            if kind == "tc":  # v4.1 the periods the AI read from a class timetable: right or not
                return self.tt_confirm_button(user, parts)
            if kind == "fe":  # v4.1 fees: I paid / pending (students), paid / not paid / remind (teachers)
                return self.fee_button(user, parts)
            if kind == "fl":  # v4.1 the office's paid / unpaid list
                return self.fee_list_button(user, parts)
            if kind == "ro":  # v4.1 class list: save / cancel / approve a student
                return self.roster_button(user, parts)
            if kind == "iv":  # the invite wizard
                return self.invite_button(user, parts)
            if kind == "lk":  # turn a student join link off / on
                return self.link_button(user, parts)
            if kind == "jp":  # the QR join poster of a link
                return [Toast("🖼"), *self.joinposter(user, parts[1])]
            if kind == "pm":
                if parts[1] == "yes":
                    return [Toast("🎓"), *self.promote(user, confirm=True)]
                return [Toast("OK"), Text("OK, nothing changed.", edit=True)]
            if kind == "sv":  # ⭐ Save / un-save
                on = self.store.toggle_save(user.id, int(parts[1]))
                return [Toast(t("saved_on" if on else "saved_off", self.lang(user)))]
            if kind == "rq":
                return self.repeated_for_doc(user, int(parts[1]))
            if kind == "req":
                return self.request_file(user)
            if kind == "aq":  # 🤖 Ask this file: the next message is a question about it
                d = self.store.get(int(parts[1]))
                lang = self.lang(user)
                if not d:
                    return [Text(t("file_gone", lang))]
                if not d.body:
                    return [Text(t("ask_no_text", lang))]
                self.pending_ask[user.id] = (time.monotonic(), d.id)
                return [Toast("🤖"), Text(t("ask_file", lang, title=esc(short(d.title, 60))))]
            if kind == "kp":  # kp:12 (my language) or kp:12:te (from the 🌐 buttons)
                if len(parts) > 2 and parts[2] in self.LANG_BUTTONS:
                    self.store.set_profile(user.id, lang=parts[2])  # remember the language they picked
                return self.key_points(user, int(parts[1]), parts[2] if len(parts) > 2 else None)
            if kind == "al":  # the last /ask answer again, in another language
                last = self.last_ask.get(user.id)
                if not last or parts[1] not in self.LANG_BUTTONS:
                    return [Toast(t("expired", self.lang(user)))]
                self.store.set_profile(user.id, lang=parts[1])  # remember it for the next replies too
                return [Toast("🌐"), *self.ask(user, last[0], last[1], parts[1])]
            if kind == "ax":  # 💬 Explain more
                if user.id not in self.last_ask:
                    return [Toast(t("expired", self.lang(user)))]
                return [Toast("💬"), *self.follow_up(user, "Explain this in more detail with a simple example.",
                                                    from_button=True)]
            if kind == "lm":
                return self.language_menu(user)
            if kind == "lp":
                return self.set_language(user, parts[1])
            if kind in ("up", "upx"):
                return self.pending_upload_button(user, kind, parts[1])
            if kind == "nf":
                q = self.last_query.get(user.id, "")
                if q:
                    self.store.log_search(user.id, q, 0)
                    return [Toast("Noted"), *self._not_found(q, self.lang(user))]
                return [Toast("Noted")]
            if kind == "wf":  # a student says the bot sent the wrong file
                d = self.store.get(int(parts[1]), include_deleted=True)
                q = self.last_query.get(user.id, "")
                if d:
                    self.store.log_search(user.id, f"wrong: {q or d.title}", 0)
                    note = (f"⚠️ A student says <b>{esc(d.title)}</b> (#{d.id}) was the wrong file"
                            + (f" for “{esc(q)}”" if q else "") + ". Fix it with /alias or a better title.")
                    return [Toast(t("wrong_thanks", self.lang(user))), Notify(self.admin_ids(), note)]
                return [Toast(t("wrong_thanks", self.lang(user)))]
            if kind == "sec":
                p = self.store.profile(user.id)
                sec = "" if parts[1] == "-" else parts[1][:3].upper()
                if sec and p.branch and p.year:  # v4.1: a class with a class list only takes students on it
                    gate = self.roster_section_gate(user, p.branch, p.year, sec)
                    if gate is not None:
                        return [Toast("⏳"), *gate]
                p = self.store.set_profile(user.id, section=sec)
                label = Klass(p.branch, p.year, p.section).label if p.branch else "-"
                out: list[Reply] = [Toast("✓"), Text(t("class_saved", self.lang(user), cls=esc(label)), edit=True)]
                if not p.bus_stops:  # setup step 2 (once): which stop do they get down at?
                    self.pending_bus[user.id] = time.monotonic()
                    out.append(Text(t("bus_ask", self.lang(user)), [[Button("🚶 No college bus", "bsx")]]))
                return out
            if kind == "bs":  # picked a stop from the suggestions
                return self.add_bus_stop(user, ":".join(parts[1:]))
            if kind == "sx":  # "it was a search, not my bus stop"
                q = self.last_query.get(user.id)
                return self.search(user, q, 0) if q else [Toast("Please type it again.")]
            if kind == "bsd":
                self.pending_bus.pop(user.id, None)
                p = self.store.profile(user.id)
                shown = ", ".join(bus.pretty(x) for x in p.stops)
                return [Toast("✅"), Text(t("bus_saved", self.lang(user), stops=esc(shown)).split("\n")[0] + " 🚌",
                                          edit=True)]
            if kind == "bsx":
                self.pending_bus.pop(user.id, None)
                self.store.set_profile(user.id, bus_stops="-")
                return [Toast("🚶"), Text(t("bus_not_rider", self.lang(user)), edit=True)]
            if kind == "bsc":
                self.store.set_profile(user.id, bus_stops="")
                self.pending_bus[user.id] = time.monotonic()
                return [Toast("🗑"), Text(t("bus_ask", self.lang(user)), [[Button("🚶 No college bus", "bsx")]],
                                          edit=True)]
            if kind == "bsa":
                self.pending_bus[user.id] = time.monotonic()
                return [Toast("➕"), Text(t("bus_ask", self.lang(user)))]
            if kind == "bus" and self.is_admin(user.id):  # the admin's bus sheet card
                if parts[1] == "send":
                    return [Toast("🚌 Sending…"), RunJob("bus", user.id)]
                if parts[1] == "hold":
                    self.store.set_bus_page_status([p["doc_id"] for p in self.store.bus_pages()], "held")
                    return [Toast("⏸ Held"), Text("⏸ Held. Nothing was sent. Post corrected photos, or tap "
                                                 "🚌 Send now on the card when it's right.")]
            if kind == "busday" and self.is_admin(user.id):
                status, day = parts[1], ":".join(parts[2:])
                bus.set_days(self.store, date.fromisoformat(day), 1, status)
                word = "a college day 🏫" if status == "college" else "a holiday 🏖 (no bus reminders)"
                return [Toast("✓"), Text(f"✅ {date.fromisoformat(day).strftime('%a %d %b')} is {word}.", edit=True)]
            if kind == "nobusask" and self.is_admin(user.id):
                return [Toast("📅"), self._nobus_picker(date.fromisoformat(parts[1]))]
            if kind == "nobus" and self.is_admin(user.id):
                n, start = int(parts[1]), date.fromisoformat(parts[2])
                days = bus.set_days(self.store, start, n, "holiday")
                back = bus.reopen_day(self.store, days[-1])
                return [Toast("🏖"), Text(f"🏖 No bus from <b>{start.strftime('%a %d %b')}</b> for {n} day(s). "
                                          "I won't remind anyone to post a sheet"
                                          + (f"; back on <b>{back.strftime('%a %d %b')}</b>." if back else "."),
                                          edit=True)]
            if kind == "mute":
                p = self.store.profile(user.id)
                self.store.set_profile(user.id, muted=not p.muted)
                return [Toast("🔕" if not p.muted else "🔔"), *self.alerts(user, edit=True)]
            if kind == "s":
                q = self.last_query.get(user.id)
                if not q:
                    return [Toast("That search expired. Please type it again.")]
                return self.search(user, q, int(parts[1]), edit=True, force_list=True)
            if kind == "all":
                q = self.last_query.get(user.id)
                if not q:
                    return [Toast("That search expired. Please type it again.")]
                return self.search(user, q, 0, edit=False, force_list=True)
            if kind == "c":
                return self.category(user, parts[1], int(parts[2]), edit=True)
            if kind == "l":
                return self.latest(user, int(parts[1]), edit=True)
            if kind == "sub":
                on = self.store.toggle_sub(user.id, parts[1])
                cat = self.s.category(parts[1])
                return [Toast(f"{'On' if on else 'Off'}: {cat.name}"), *self.alerts(user, edit=True)]
            if kind == "pf":
                return self._profile_button(user, parts)
            if kind == "a":
                return self._admin_button(user, parts[1], int(parts[2]), parts[3] if len(parts) > 3 else "")
        except (IndexError, ValueError):
            pass
        return [Toast(t("expired", self.lang(user)))]

    def _admin_button(self, user: User, action: str, doc_id: int, arg: str) -> list[Reply]:
        r = self.role(user.id)
        if not r:
            return [Toast("Admins only.")]
        d = self.store.get(doc_id, include_deleted=True)
        if not d:
            return [Toast("File not found.")]
        if not self.may_manage(r, d, user.id):
            return [Toast("You can only send or change files for your own class/department (or your own uploads).")]
        if action == "cat":
            d = self.store.update_doc(doc_id, category=self.s.category(arg).key)
            self.finder.index_new(d)
            return [Toast(f"Category: {self.s.category(arg).name}"), self._card(d, "✅ Saved", edit=True)]
        if action == "pick":
            rows = [[Button(c.label, f"a:cat:{doc_id}:{c.key}") for c in self.s.categories[i:i + 2]]
                    for i in range(0, len(self.s.categories), 2)]
            return [Text(f"Pick a category for <b>{esc(d.title)}</b>:", rows)]
        if action == "del":  # ask first: a wrong tap shouldn't remove a file students need
            if d.deleted:
                return [Toast("Already deleted.")]
            return [Text(f"🗑 Delete <b>{esc(d.title)}</b> (#{d.id})?\nStudents won't find it any more. "
                         "You can bring it back from /trash for 30 days.",
                         [[Button("🗑 Yes, delete", f"a:delok:{doc_id}"), Button("✖️ Keep it", f"a:delno:{doc_id}")]])]
        if action == "delno":
            return [Toast("Kept"), Text(f"👍 Kept <b>{esc(d.title)}</b>.", edit=True)]
        if action == "delok":
            self.store.delete_doc(doc_id)
            return [Toast("🗑 Deleted"), Text(f"🗑 Deleted <b>{esc(d.title)}</b> (#{d.id}). It stays in /trash for 30 days.",
                                             [[Button("↩️ Undo", f"a:undo:{doc_id}")]], edit=True)]
        if action == "undo":
            self.store.restore_doc(doc_id)
            fresh = self.store.get(doc_id)
            if fresh:
                self.finder.index_new(fresh)
            return [Toast("Restored"), self._card(fresh, "↩️ Restored", edit=True)]
        if action == "ren":
            self.pending_rename[user.id] = (doc_id, time.monotonic())
            return [Text(f"✏️ Send the new title for <b>{esc(d.title)}</b> (#{d.id}), or send <code>cancel</code>.")]
        if action in ("send", "notify"):
            return self._send_to_audience(user, d)
        if action == "seats":
            return self._seat_alerts(user, d)
        if action == "hold":
            if self.pending_sends.pop(doc_id, None):
                return [Toast("⏸ Held"), Text(f"⏸ Held. Nobody got <b>{esc(d.title)}</b>. Tap 📣 Send now when it's right.",
                                             [[Button("📣 Send now", f"a:sendnow:{doc_id}")]], edit=True)]
            return [Toast("It was already sent (or held).")]
        if action == "sendnow":
            item = self.pending_sends.pop(doc_id, None)
            kind = item[2] if item else ("seats" if d.category == "seating" else "tt")
            out = self._personal_items(d, kind)
            if not out:
                return [Toast("No student to send to yet.")]
            n = len(out[0].items)
            return [Toast("📣 Sending"), Text(f"📣 Sending <b>{esc(d.title)}</b> to {n} student(s), each their own.",
                                             edit=True), *out]
        return [Toast("Unknown action.")]

    def recipients(self, d: Doc, exclude: int = 0) -> list[tuple[int, Profile]]:
        """Students the file is meant for (class / department / everyone, not muted), plus anyone following its
        category whose class fits."""
        branches = self.finder.lexical.branches
        out: dict[int, Profile] = {}
        for uid, prof, _seen in self.store.audience_users():
            if uid == exclude or prof.muted:
                continue
            if in_audience(d.audience, prof.branch, prof.year, prof.section) and profile_fit(d, prof, branches) >= 0:
                out[uid] = prof
        for uid, prof in self.store.subscribers(d.category):
            if uid != exclude and uid not in out and profile_fit(d, prof, branches) >= 0:
                out[uid] = prof
        return list(out.items())

    def _send_to_audience(self, user: User, d: Doc) -> list[Reply]:
        people = self.recipients(d, exclude=user.id)
        who = audience_label(d.audience)
        if not people:
            return [Toast(f"No students from {who} have joined the bot yet.")]
        key = "updated_in" if self._replaced_title(d) else "new_in"
        items = [(uid, t(key, prof.lang, who=esc(who)), d) for uid, prof in people]
        return [Toast(f"Sending to {len(people)} student(s)…"), PersonalNotify(items)]

    def seat_matches(self, d: Doc) -> list[tuple[int, str, str]]:
        """(user id, student ID, 'Room 204 · Seat 12') for every joined student found in this seating plan."""
        if not d.body:
            return []
        out = []
        today = local_today()
        for sid, uid in self.store.users_with_ids().items():
            hits = seat_lookup(sid, [d], today)  # only today's and coming exams
            if hits:
                parts = [(f"📅 {h.when}\n" if h.when else "") + (h.where or h.line[:60]) for h in hits]
                out.append((uid, sid, "\n\n".join(parts)))
        return out

    def _seat_alerts(self, user: User, d: Doc) -> list[Reply]:
        matches = self.seat_matches(d)
        if not matches:
            return [Toast("No joined student's ID was found for a coming exam in this plan "
                          "(finished exam dates are skipped).")]
        items = []
        for uid, sid, where in matches:
            lang = self.store.profile(uid).lang
            items.append((uid, t("seat_alert", lang, title=esc(short(d.title, 50)), where=esc(where), roll=esc(sid)), None))
        return [Toast(f"Telling {len(items)} student(s) their seat…"), PersonalNotify(items)]

    def _replaced_title(self, d: Doc) -> bool:
        return self.store.has_older_version(d.id)

    # ------------------------------------------------------------------ uploads (admins)
    def upload(self, user: User, f: FileInfo, caption: str, body: str = "", ocr: bool = False,
               data: bytes | None = None, force: bool = False) -> list[Reply]:
        r = self.role(user.id)
        if not r:
            proof = self.fee_proof(user, photo_id=f.file_id) if f.kind in ("photo", "document") else None
            if proof is not None:  # v4.1: the fee receipt right after "I paid"
                return proof
            return [Text(t("only_admins", self.lang(user)))]
        if re.search(r"#(fees?|feelist|paid|unpaid)\b", caption or "", re.I):
            return self.fee_list_upload(user, body)  # v4.1: the office's paid / unpaid list
        if re.search(r"#(schedule|calendar|academic)\b", caption or "", re.I):
            return self.schedule_upload(user, body, data)  # v4.1: the college calendar
        dup = self.store.find_duplicate(f.file_unique_id)
        if dup:
            return [self._card(dup, "♻️ Already saved")]
        if re.search(r"#(roster|students|classlist)\b", caption or "", re.I) or (
                self.roster_waiting(user) and self.pending_roster[user.id].get("stage") == "list"
                and len(parse_roster(body)) >= 3):
            return self.roster_file(user, body)  # v4.1: the class list (Excel, PDF or photo)
        original_caption = caption
        audience, caption = self._audience_from_caption(r, caption)
        every = bool(self.hub is not None and r.name in ("owner", "trusted")
                     and re.search(r"#(allcolleges|everycollege)\b", caption, re.I))
        if every:  # 🌍 the owner / a trusted admin shares one file with every college
            caption = re.sub(r"#(allcolleges|everycollege)\b", " ", caption, flags=re.I)
            audience = ""
        if bus.looks_like_sheet(caption, body):
            return self._bus_upload(user, f, caption, data, audience)
        if not force:  # the same document uploaded again from another phone/forward: ask before saving a copy
            similar = self.store.find_similar(f.file_name, f.size, body, f.kind)
            if similar:
                old, why = similar
                self._upload_seq += 1
                token = f"{self._upload_seq:x}"
                now = time.monotonic()
                self.pending_upload = {k: v for k, v in self.pending_upload.items() if now - v[5] < 3600}
                self.pending_upload[token] = (user.id, f, original_caption, body, ocr, now)
                return [Text(f"♻️ This looks like a file that's already saved ({why}):\n<b>{esc(old.title)}</b> "
                             f"(#{old.id}, {esc(old.date)})\n\nSave this one too?",
                             [[Button("📄 Open the saved one", f"d:{old.id}")],
                              [Button("➕ Save anyway", f"up:{token}"), Button("✖️ Don't save", f"upx:{token}")]])]
        title, cat, tags = parse_caption(caption, f.file_name, self.s.categories)
        if f.kind == "photo" and not caption.strip():
            title = f"Photo {time.strftime('%d %b %Y %H:%M')}"
        ai_note = ""
        if cat is None or not caption.strip():  # no caption or no category: let the AI read the file and label it
            ai_title, ai_cat = self.ai_label(body, f.file_name or "", need_title=not caption.strip())
            if ai_title:
                title = ai_title
            if cat is None and ai_cat:
                cat = ai_cat
                ai_note = f"\n🤖 AI read the file and filed it under {self.s.category(ai_cat).label}. Wrong? Tap a category below."
        category = cat or "other"
        tags = list(dict.fromkeys(tags + audience_tags(audience)))
        older = [d for d in self.store.all_docs()
                 if normalize(d.title) == normalize(title) and d.category == category and f.kind == d.kind
                 and d.audience == audience]
        d = self.store.add_doc(file_id=f.file_id, file_unique_id=f.file_unique_id, kind=f.kind,
                               file_name=f.file_name or "", mime=f.mime or "", size=f.size or 0, title=title,
                               category=category, tags=" ".join(tags), body=body, uploaded_by=user.id, ocr=ocr,
                               audience=audience, every_college=every)
        notes = ["🌍 Shared with every college."] if every else []
        if category in ("circular", "other") and body:  # exam dates in a circular? fill the exam calendar
            from .jobs import pretty_day, read_exams

            events = read_exams(self.ai, body, local_today())
            self.store.set_exams(d.id, events)
            if events:
                first = events[0]
                notes.append(f"📅 Exam calendar: found {len(events)} exam(s), first <b>{esc(first[2])}</b> on "
                             f"{pretty_day(first[0])}{' ' + first[1] if first[1] else ''}. Students see them in "
                             "/myexams and get a reminder the evening before.")
        for old in older:  # same title + same category + same class = a new version of that file
            self.store.replace_doc(old.id, d.id)
            notes.append(f"🔁 Replaces #{old.id} (old version retired; its share link now opens this one)")
        out: list[Reply] = []
        asked = self._answer_requests(d)  # 📩 students who asked for this file get it now
        if asked:
            notes.append(f"📬 {len(asked.items)} student(s) who asked for this file were sent it.")
            out.append(asked)
        note = ("✅ Saved" + ai_note) if cat else "✅ Saved. I couldn't tell the category, please pick one:"
        if notes:
            note += "\n" + "\n".join(notes)
        out.insert(0, self._card(d, note, picker=cat is None or bool(ai_note)))
        if category == "tt" and not every:  # v4.1: exam or class timetable? which class? (then the pop-ups)
            mime = f.mime or ("image/jpeg" if f.kind == "photo" else "")
            return out + self.tt_upload(user, d, original_caption, data, mime)
        auto = self._schedule_personal(user, d, original_caption)
        if auto:
            out.append(auto)
        elif r.name == "hod" and not re.search(r"#(dept|all|everyone|college)\b", original_caption or "", re.I):
            out += self.class_picker(user, d.id)  # v4.1: an HOD picks the year / class with one tap
        return out

    # ------------------------------------------------------------------ personal pop-ups (seating plan, timetable)
    def _schedule_personal(self, user: User, d: Doc, caption: str) -> Text | None:
        """A seating plan or exam timetable goes to every student as THEIR OWN message (like the bus) a minute after
        upload, unless the uploader taps ⏸ Hold or wrote #nosend."""
        kind = "seats" if d.category == "seating" else "tt" if self.store.doc_exams(d.id) else ""
        if not kind or re.search(r"#no\s?send\b", caption or "", re.I):
            return None
        n = len(self._personal_items(d, kind)[0].items) if self._personal_items(d, kind) else 0
        if not n:
            return None
        self.pending_sends[d.id] = (time.monotonic() + AUTO_SEND_SECONDS, user.id, kind)
        what = "their own hall, row and seat" if kind == "seats" else "their own exam dates (and seat, once known)"
        return Text(f"📣 In about a minute, <b>{n}</b> student(s) each get {what}.",
                    [[Button("📣 Send now", f"a:sendnow:{d.id}"), Button("⏸ Hold", f"a:hold:{d.id}")]])

    def _personal_items(self, d: Doc, kind: str) -> list[Reply]:
        if kind == "seats":
            out = self._seat_alerts(User(0), d)
            return [r for r in out if isinstance(r, PersonalNotify)]
        exams = self.store.doc_exams(d.id)
        if not exams:
            return []
        from .jobs import pretty_day

        today = local_today()
        seating = [x for x in self.store.all_docs() if x.category == "seating" and x.body]
        items = []
        for uid, prof in self.recipients(d):
            seats = {}
            if prof.student_id and seating:
                for h in seat_lookup(prof.student_id, seating, today):
                    if h.day:
                        seats.setdefault(h.day.isoformat(), h.where)
            lines = []
            for day, session, subject in exams:
                if day < today.isoformat():
                    continue
                lines.append(f"📝 <b>{pretty_day(day)}</b>{f' ({session})' if session else ''}: {esc(subject)}"
                             + (f"\n    🪑 {esc(seats[day])}" if day in seats else ""))
            if lines:
                items.append((uid, t("tt_alert", prof.lang, title=esc(short(d.title, 60)), lines="\n".join(lines[:15])),
                              None))
        return [PersonalNotify(items)] if items else []

    def due_sends(self) -> list[Reply]:
        """Called by the scheduler every few seconds: personal pop-ups whose minute is up."""
        now = time.monotonic()
        out: list[Reply] = []
        for doc_id, (when, uploader, kind) in list(self.pending_sends.items()):
            if when > now:
                continue
            self.pending_sends.pop(doc_id, None)
            d = self.store.get(doc_id)
            if not d:
                continue
            items = self._personal_items(d, kind)
            if items:
                out += items
                out.append(Notify([uploader], f"📣 Sent <b>{esc(d.title)}</b> to {len(items[0].items)} student(s), "
                                              "each their own."))
        return out

    # ------------------------------------------------------------------ 📩 file requests
    def request_file(self, user: User) -> list[Reply]:
        lang = self.lang(user)
        q = self.last_query.get(user.id, "")
        if not q:
            return [Toast(t("expired", lang))]
        p = self.store.profile(user.id)
        if not self.store.add_request(user.id, q, p.branch, p.year, p.section):
            return [Toast("📩"), Text(t("req_again", lang))]
        staff = self._class_staff(p)
        who = "Your class rep / teacher" if staff else "The admins"
        cls = Klass(p.branch, p.year, p.section).label if p.branch and p.year else (p.branch or "a student")
        note = (f"📩 A student ({esc(cls)}) asked for <b>{esc(q)}</b>. Upload it with a caption like that and they'll "
                "get it automatically. /requests lists all open requests.")
        return [Toast("📩"), Text(t("req_done", lang, who=who)), Notify(staff or self.admin_ids(), note)]

    def _class_staff(self, p: Profile) -> list[int]:
        """The student's own CR and class teacher, and their HOD."""
        self.real_role(0)
        out = []
        for uid, r in self._roles.items():
            if r.name in ("cr", "teacher") and p.branch and r.dept == p.branch and r.year == p.year and \
                    (not r.section or not p.section or r.section == p.section):
                out.append(uid)
            elif r.name == "hod" and p.branch and r.dept == p.branch:
                out.append(uid)
        return sorted(set(out))

    def _answer_requests(self, d: Doc) -> PersonalNotify | None:
        """A new upload that matches what students asked for: send it to them (once)."""
        open_ = self.store.open_requests()
        if not open_:
            return None
        hits, items = [], []
        for r in open_:
            ranked = Searcher(self.s.categories, self.s.branches).rank([d], r["query"], self.finder.aliases)
            if ranked.full and in_audience(d.audience, r["branch"], r["year"], r["section"]):
                hits.append(r["id"])
                lang = self.store.profile(r["user_id"]).lang
                items.append((r["user_id"], t("req_found", lang, q=esc(r["query"])), d))
        self.store.close_requests(hits, d.id)
        return PersonalNotify(items) if items else None

    def requests_cmd(self, user: User) -> list[Reply]:
        r = self.role(user.id)
        top = r is not None and r.name in ("owner", "trusted", "dean")
        rows = [x for x in self.store.open_requests()
                if top or (r and in_audience(r.audience(), x["branch"], x["year"], x["section"]))]
        if not rows:
            return [Text("📩 No open file requests. 🎉")]
        from collections import Counter

        counts = Counter(x["query"] for x in rows)
        lines = ["📩 <b>Files students asked for</b> (upload one with a caption like this and they get it):", ""]
        lines += [f"{n}× <code>{esc(q)}</code>" for q, n in counts.most_common(20)]
        return [Text("\n".join(lines))]

    # ------------------------------------------------------------------ ⭐ my files, 🔁 repeated questions
    def my_files(self, user: User) -> list[Reply]:
        lang = self.lang(user)
        docs = self.store.saved_docs(user.id)
        if not docs:
            return [Text(t("myfiles_none", lang))]
        return [Text(t("myfiles_head", lang), [self._doc_button(d) for d in docs[:30]])]

    def repeated_questions(self, user: User, subject: str, papers: list[Doc] | None = None) -> list[Reply]:
        from .pyq import repeated

        lang = self.lang(user)
        if papers is None:
            pyqs = [d for d in self.store.all_docs() if d.category == "pyq"]
            if subject.strip():
                ranked = Searcher(self.s.categories, self.s.branches).rank(pyqs, subject, self.finder.aliases)
                papers = ranked.full or ranked.partial
            else:
                papers = pyqs
        label = subject.strip().upper() if len(subject.strip()) <= 6 else subject.strip().title()
        label = label or "all subjects"
        if len(papers) < 2:
            return [Text(t("rep_few", lang, subject=esc(label), n=len(papers)))]
        found, used = repeated(papers)
        if not found:
            return [Text(t("rep_none", lang, subject=esc(label), n=used))]
        lines = [t("rep_head", lang, subject=esc(label), n=used), ""]
        for i, q in enumerate(found, 1):
            lines.append(f"{i}. {esc(short(q.text, 160))}\n    <i>{q.times}× · {esc(', '.join(q.papers))}</i>")
        rows = [self._doc_button(d) for d in papers[:4]]
        return [Text("\n".join(lines), rows)]

    def repeated_for_doc(self, user: User, doc_id: int) -> list[Reply]:
        from rapidfuzz import fuzz

        from .pyq import subject_of

        d = self.store.get(doc_id)
        if not d:
            return [Text(t("file_gone", self.lang(user)))]
        subject = subject_of(d.title)
        pyqs = [x for x in self.store.all_docs() if x.category == "pyq"]
        same = [x for x in pyqs if x.id == d.id or (subject and fuzz.token_set_ratio(subject, subject_of(x.title)) >= 85)]
        return self.repeated_questions(user, subject or d.title, same)

    def pending_upload_button(self, user: User, kind: str, token: str) -> list[Reply]:
        item = self.pending_upload.pop(token, None)
        if not item or item[0] != user.id:
            return [Toast("That upload expired. Send the file again.")]
        _uid, f, caption, body, ocr, _when = item
        if kind == "upx":
            return [Toast("Not saved"), Text("👍 Not saved. The file that's already there stays as it is.", edit=True)]
        out = self.upload(user, f, caption, body, ocr, force=True)
        saved = self.store.find_duplicate(f.file_unique_id)
        if saved:  # the chat adapter only indexes uploads it saved itself, so index this one here
            threading.Thread(target=self.after_upload, args=(saved.id,), daemon=True).start()
        return [Toast("Saved"), *out]

    def _audience_from_caption(self, r: Role, caption: str) -> tuple[str, str]:
        """Default audience comes from the uploader's role. #all (dean/owner/HOD) and #dept (HOD/teacher) widen it;
        #<group> (a combined class made with /combine) sends it to every class in that group."""
        tags = {x.lower() for x in re.findall(r"#(\w+)", caption or "")}
        audience = r.audience()
        groups = self.groups()
        used = [g for g in tags if g in groups]
        if used and can_post_to(r, groups[used[0]]["audience"]):
            audience = groups[used[0]]["audience"]
        elif tags & {"all", "everyone", "college"} and r.name in ("owner", "trusted", "dean", "hod"):
            audience = ""
        elif "dept" in tags and r.name in ("hod", "teacher") and r.dept:
            audience = f"dept:{r.dept}"
        caption = re.sub(r"#(all|everyone|college|dept)\b", " ", caption or "", flags=re.I)
        for g in used:
            caption = re.sub(rf"#{re.escape(g)}\b", " ", caption, flags=re.I)
        return audience, caption

    # ------------------------------------------------------------------ combined classes
    def groups(self) -> dict[str, dict]:
        """name -> {"audience": "classes:CSE-3-A|CYS-3-A", "by": user id}"""
        return self.store.get_setting("groups", {}) or {}

    def combine(self, user: User, arg: str) -> list[Reply]:
        r = self.role(user.id)
        usage = ("Usage: <code>/combine cnlab = 3rd year CSE-A, 3rd year CSE-B</code>\n"
                 "Then upload with <code>#cnlab</code> in the caption, or <code>/notice #cnlab Lab moved to Room 204</code>.")
        if not r or r.name == "cr":
            return [Text("Only class teachers, HODs, the dean and the owner can combine classes.")]
        name, sep, rest = (arg or "").partition("=")
        name = name.strip().lstrip("#").lower()
        if not sep or not re.fullmatch(r"[a-z][a-z0-9_]{1,19}", name):
            return [Text(usage + "\nThe name: 2-20 letters/digits, starting with a letter.")]
        reserved = {c.key for c in self.s.categories} | {"all", "everyone", "college", "dept"}
        reserved |= {w for c in self.s.categories for w in c.words}
        if name in reserved:
            return [Text(f"<code>#{esc(name)}</code> is already a category tag. Pick another name.")]
        classes = []
        for part in re.split(r"[,;\n]|\s\+\s", rest):
            if not part.strip():
                continue
            k = parse_class(part)
            if not k or not k.year:
                return [Text(f"I couldn't read the class <b>{esc(part.strip())}</b>. Write it like "
                             "<code>3rd year CSE-B</code>.")]
            classes.append(k.key)
        if len(classes) < 2:
            return [Text(usage + "\nGive at least two classes.")]
        audience = combined(classes)
        if not can_post_to(r, audience):
            return [Text(f"As {esc(r.title)}, one of these classes must be yours.")]
        groups = self.groups()
        old = groups.get(name)
        if old and old["by"] != user.id and r.name not in ("owner", "trusted", "dean"):
            return [Text(f"<code>#{esc(name)}</code> was made by someone else. Pick another name.")]
        groups[name] = {"audience": audience, "by": user.id}
        self.store.set_setting("groups", groups)
        n = len(self.recipients(Doc(0, "", "", "notice", "", "", 0, "", "other", "", "", user.id, None,
                                    audience=audience)))
        return [Text(f"✅ <b>#{esc(name)}</b> = {esc(audience_label(audience))} ({n} student(s) so far)\n"
                     f"Upload with <code>#{esc(name)}</code> in the caption, or "
                     f"<code>/notice #{esc(name)} your message</code>. /groups lists all.")]

    def list_groups(self, user: User) -> list[Reply]:
        groups = self.groups()
        if not groups:
            return [Text("No combined classes yet. <code>/combine cnlab = 3rd year CSE-A, 3rd year CSE-B</code>")]
        lines = ["👥 <b>Combined classes</b>"]
        for name, g in sorted(groups.items()):
            lines.append(f"<code>#{esc(name)}</code>: {esc(audience_label(g['audience']))}")
        lines.append("\nRemove one: <code>/uncombine cnlab</code>")
        return [Text("\n".join(lines))]

    def uncombine(self, user: User, arg: str) -> list[Reply]:
        r = self.role(user.id)
        name = (arg or "").strip().lstrip("#").lower()
        groups = self.groups()
        if name not in groups:
            return [Text(f"No combined class <code>#{esc(name)}</code>. /groups lists them.")]
        if not r or (groups[name]["by"] != user.id and r.name not in ("owner", "trusted", "dean")):
            return [Text("Only the person who made it, the dean or the owner can remove it.")]
        del groups[name]
        self.store.set_setting("groups", groups)
        return [Text(f"🗑 Removed <code>#{esc(name)}</code>. Files already sent to it stay with those classes.")]

    # ------------------------------------------------------------------ class stats (every staff role)
    def class_stats(self, user: User) -> list[Reply]:
        r = self.role(user.id)
        if not r:
            return [Text("This is for staff only.")]
        aud = r.audience()
        people = [(uid, p) for uid, p, _seen in self.store.audience_users()
                  if p.student_id and in_audience(aud, p.branch, p.year, p.section)]
        from collections import Counter

        by_class = Counter(Klass(p.branch, p.year, p.section).label if p.year else p.branch or "?" for _, p in people)
        no_section = sum(1 for _, p in people if not p.section)
        muted = sum(1 for _, p in people if p.muted)
        wa = sum(1 for uid, _ in people if uid < 0)
        langs = Counter(p.lang for _, p in people)
        top = r.name in ("owner", "trusted", "dean")
        files = [d for d in self.store.all_docs() if top or (d.audience and can_post_to(r, d.audience))]
        downloads = sum(d.downloads for d in files)
        lines = [f"📊 <b>{esc(audience_label(aud))}</b>", "",
                 f"🪪 Students with their ID in the bot: <b>{len(people)}</b>"
                 + (f" (WhatsApp: {wa})" if wa else ""),
                 *(f"   {esc(k)}: {v}" for k, v in sorted(by_class.items())[:15]),
                 f"❓ No section picked yet: {no_section}" if no_section else "",
                 f"🔕 Alerts muted: {muted}" if muted else "",
                 "🌐 Languages: " + ", ".join(f"{k} {v}" for k, v in langs.most_common()) if langs else "",
                 "", f"📁 Files for {esc(audience_label(aud))}: {len(files)} · ⬇️ downloads: {downloads}"]
        missing = self.store.missing_searches(5)
        if missing:
            lines += ["", "🕳 <b>Searched but not found</b> (whole college):",
                      *(f"{n}× <code>{esc(q)}</code>" for q, n in missing)]
        return [Text("\n".join(x for x in lines if x is not None).replace("\n\n\n", "\n\n"))]

    def backfill(self, rounds: int = 40, pause: float = 15.0) -> None:
        """Start-up job: put every file into meaning search and Ask mode, pacing itself to stay inside the free
        AI limits (it waits and tries again when the background budget is used up)."""
        import logging

        log = logging.getLogger(__name__)
        if not self.ai.can_embed:
            return
        for _ in range(rounds):
            try:
                a = self.finder.semantic.backfill()
                b = self.asker.backfill()
            except Exception as e:  # noqa: BLE001 - background job: log and carry on
                log.warning("backfill stopped: %s", e)
                return
            left_vec = self.store.missing_vectors(self.finder.semantic.model)
            done = self.store.chunked_doc_ids(self.asker.model)
            left_ask = [d for d in self.store.all_docs() if d.body and d.id not in done]
            if not left_vec and not left_ask:
                return
            if a == 0 and b == 0:
                time.sleep(pause)

    def after_upload(self, doc_id: int) -> None:
        """Slow follow-up work (meaning-search vector). Run it in the background."""
        d = self.store.get(doc_id)
        if d:
            self.finder.index_new(d)
            try:
                self.asker.index_doc(d)
            except Exception:  # noqa: BLE001 - Ask mode indexing must never break an upload
                pass

    def _card(self, d: Doc | None, note: str, edit: bool = False, picker: bool = False) -> Text:
        if d is None:
            return Text("File not found.", edit=edit)
        cat = self.s.category(d.category)
        who = "every college" if d.college_id == 0 else audience_label(d.audience)
        lines = [f"{note}", "", f"<b>{esc(d.title)}</b>  (#{d.id})", f"{cat.label}  ·  👥 for {esc(who)}"]
        by = self.real_role(d.uploaded_by) if d.uploaded_by else None
        if by:
            lines.append(f"👤 Uploaded by {esc(by.display)}")
        if d.tags:
            lines.append(" ".join(f"#{t}" for t in d.tags.split()))
        if d.body:
            how = "read by AI from the image" if d.ocr else "found inside"
            lines.append(f"🔤 {len(d.body):,} characters of text {how}")
        else:
            lines.append("🔤 No text found inside (photo or scan). Students can still find it by its title."
                         + ("" if self.ai.can_ocr else " Add GEMINI_API_KEY to let AI read photos."))
        link = self.share_link(d)
        if link:
            lines += ["", f"🔗 Share link: {link}"]
        rows: list[list[Button]] = []
        if picker:
            rows += [[Button(c.label, f"a:cat:{d.id}:{c.key}") for c in self.s.categories[i:i + 2]]
                     for i in range(0, len(self.s.categories), 2)]
        else:
            rows.append([Button("✏️ Rename", f"a:ren:{d.id}"), Button("🗂 Category", f"a:pick:{d.id}"),
                         Button("🗑 Delete", f"a:del:{d.id}")])
            n = len(self.recipients(d))
            rows.append([Button(f"📣 Send to {short(audience_label(d.audience), 28)} ({n})", f"a:send:{d.id}")])
            if by and by.name in ("hod", "owner", "trusted", "dean") and d.college_id != 0:
                rows.append([Button("🎯 Change class", f"cp:{d.id}:-::0:")])
            if d.category == "seating":
                seats = len(self.seat_matches(d))
                if seats:
                    rows.append([Button(f"🪑 Tell each student their seat ({seats})", f"a:seats:{d.id}")])
        return Text("\n".join(lines), rows, edit=edit)

    def _rename(self, doc_id: int, title: str) -> list[Reply]:
        title = re.sub(r"\s+", " ", title).strip()[:300]
        if not title:
            return [Text("Title can't be empty.")]
        d = self.store.update_doc(doc_id, title=title)
        if d:
            self.finder.index_new(d)
        return [self._card(d, "✏️ Renamed")]

    # ------------------------------------------------------------------ Ask mode
    @staticmethod
    def is_follow_up(text: str) -> bool:
        words = re.findall(r"[a-z]+", text.lower())
        return 0 < len(words) <= 8 and any(w in FOLLOW_WORDS for w in words)

    def follow_up(self, user: User, text: str, from_button: bool = False) -> list[Reply]:
        """'explain more' / 'inka vivaramga cheppu' / 'example?' right after an answer: same topic, more detail.
        From the 💬 button the text is ours (English), so keep the student's language instead of detecting it."""
        question, doc_id, answer, _when = self.last_ask[user.id]
        return self.ask(user, text, doc_id, lang=self.lang(user) if from_button else None, history=(question, answer))

    def ask(self, user: User, question: str, doc_id: int | None = None, lang: str | None = None,
            history: tuple[str, str] | None = None) -> list[Reply]:
        question = re.sub(r"\s+", " ", question or "").strip()[:300]
        if lang is None:
            lang = self._note_lang(user, question) if question else self.lang(user)
        if not self.asker.ready:
            return [Text(t("ask_off", lang))]
        if len(question) < 3:  # a bare /ask: the next message is the question
            self.pending_ask[user.id] = (time.monotonic(), doc_id)
            return [Text(t("ask_now", lang))]
        if not self.is_admin(user.id) and not self.limiter.allow(user.id):
            return [Text(t("too_many", lang))]
        self.store.touch_user(user.id, user.name, user.username)
        if not self.ai_allowed():
            return [Text(t("ai_limit", lang))]
        a = self.asker.ask(question, lang, doc_id, history)
        self.store.log_search(user.id, "ask: " + question, len(a.docs) if a else 0)
        if a is None:
            return [Text(t("ask_busy", lang))]
        if not a.found:
            return self._ask_not_found(user, question, a.related, doc_id, lang)
        topic = f"{history[0]} — {question}" if history else question
        self.last_ask[user.id] = (topic, doc_id, a.text, time.monotonic())
        rows = [self._doc_button(d) for d in a.docs[:3]]
        rows.append([Button(t("btn_more", lang), "ax")])
        rows.append(self._lang_row("al", lang))
        return [Text(f"{t('ask_head', lang)}\n\n{esc(a.text)}\n\n{t('ask_note', lang)}", rows)]

    def voice(self, user: User, data: bytes, mime: str = "audio/ogg") -> list[Reply]:
        """🎤 A voice note: AI writes down what they said (in English letters), then it's handled like a typed
        message: a question goes to Ask mode, anything else is a file search (or a follow-up, an ID, 'bus'…)."""
        lang = self.lang(user)
        transcribe = getattr(self.ai, "transcribe", None)
        if not transcribe or not getattr(self.ai, "can_ocr", False):
            return [Text(t("voice_off", lang))]
        if not self.is_admin(user.id) and not self.limiter.allow(user.id):
            return [Text(t("too_many", lang))]
        if not self.ai_allowed():
            return [Text(t("ai_limit", lang))]
        heard = transcribe(data, mime)
        if not heard or len(heard.strip()) < 2:
            return [Text(t("voice_fail", lang))]
        heard = heard.strip().strip('"')
        lang = self._note_lang(user, heard)
        head = Text(t("heard", lang, text=esc(heard)))
        words = re.findall(r"[a-z]+", heard.lower())
        is_question = heard.endswith("?") or any(w in QUESTION_WORDS for w in words) or len(words) >= 7
        last = self.last_ask.get(user.id)
        if last and time.monotonic() - last[3] < 600 and self.is_follow_up(heard):
            return [head, *self.follow_up(user, heard)]
        if is_question and self.asker.ready and user.id not in self.pending_rename:
            self.store.log_search(user.id, "voice: " + heard, 1)
            return [head, *self.ask(user, heard)]
        return [head, *self.text(user, heard)]

    def _ask_not_found(self, user: User, question: str, related: list[Doc], doc_id: int | None,
                       lang: str) -> list[Reply]:
        """No answer: never a dead end. Offer the files that may have it (passages that came close, or files whose
        name matches the question), and tell admins why Ask mode may be missing things."""
        if doc_id is None and not related:
            r = self.finder.lexical.rank(self.store.all_docs(), question, self.finder.aliases, self._profile(user))
            related = (r.full or r.partial)[:3]
        text = t("ask_none", lang)
        rows = [self._doc_button(d) for d in related[:3] if d.id != doc_id]
        if rows:
            text += "\n\n" + t("ask_maybe", lang)
        if self.is_admin(user.id):
            with_text, meaning, only_kw = self.asker.status()
            total = self.store.count_in()
            text += (f"\n\n🛠 <i>Admin: {with_text} of {total} file(s) have readable text for Ask mode"
                     + (f" ({only_kw} still waiting for AI meaning search)" if only_kw and self.ai.can_embed else "")
                     + ". Scans with no text: /reindex reads them with AI.</i>")
        return [Text(text, rows)]

    KP_PROMPT = """You help college students revise. From the file text below, write:
- "points": 5 to 8 short key points (one line each) covering the main topics,
- "questions": 3 to 5 exam questions a teacher would likely ask from this text.
Use ONLY the given text: no outside facts, no invented numbers or names. Simple words.
Reply ONLY with JSON: {"points": ["..."], "questions": ["..."]}"""

    def key_points(self, user: User, doc_id: int, lang: str | None = None) -> list[Reply]:
        lang = lang if lang in self.LANG_BUTTONS else self.lang(user)
        d = self.store.get(doc_id)
        if not d:
            return [Text(t("file_gone", lang))]
        if not d.body or len(d.body) < 200:
            return [Text(t("ask_no_text", lang))]
        cached = self.store.get_summary(d.id, lang)
        if cached:
            return [Toast("📝"), Text(cached, [self._doc_button(d), self._lang_row(f"kp:{d.id}", lang)])]
        if not self.ai.can_chat:
            return [Text(t("ask_off", lang))]
        if not self.ai_allowed():
            return [Text(t("ai_limit", lang))]
        if not self.is_admin(user.id) and not self.limiter.allow(user.id):
            return [Text(t("too_many", lang))]
        language = ai_language(lang)
        body = d.body[:14_000]
        out = self.ai.chat_json(self.KP_PROMPT + f"\nWrite everything in {language}.",
                                f"File: {d.title}\n\nText:\n{body}")
        if not out:
            return [Text(t("ask_busy", lang))]

        def lines(key: str, n: int) -> list[str]:
            items = out.get(key) or []
            if not isinstance(items, list):
                return []
            return [short(str(x).strip(" -•*"), 200) for x in items if str(x).strip(" -•*")][:n]

        points, qs = lines("points", 8), lines("questions", 5)
        if not points:
            return [Text(t("ask_busy", lang))]
        parts = [t("kp_head", lang, title=esc(short(d.title, 60))), "", *(f"• {esc(x)}" for x in points)]
        if qs:
            parts += ["", t("kp_qs", lang), *(f"{i}. {esc(x)}" for i, x in enumerate(qs, 1))]
        parts += ["", t("kp_note", lang)]
        text = "\n".join(parts)
        self.store.set_summary(d.id, lang, text)
        return [Text(text, [self._doc_button(d), self._lang_row(f"kp:{d.id}", lang)])]

    # ------------------------------------------------------------------ 🔥 popular this week
    def popular(self, user: User) -> list[Reply]:
        lang = self.lang(user)
        items = self.store.popular(days=7, limit=10)
        if not items:
            return [Text(t("popular_none", lang))]
        rows = [[Button(f"🔥{n} · {self.s.category(d.category).emoji} {short(d.title, 40)}", f"d:{d.id}")]
                for d, n in items]
        return [Text(t("popular_head", lang), rows)]

    # ------------------------------------------------------------------ roles: invites and assignments
    def _parse_role_args(self, actor: Role, text: str) -> tuple[str, Klass | None, str]:
        """'hod CSE' / 'cr 3rd year CSE-B' / 'teacher CSE-3B' -> (role, scope, error)"""
        parts = (text or "").strip().split(None, 1)
        if not parts or parts[0].lower() not in ROLES:
            return "", None, "Roles: " + ", ".join(ROLES)
        role = parts[0].lower()
        scope_txt = parts[1] if len(parts) > 1 else ""
        need = needs_scope(role)
        k = parse_class(scope_txt) if scope_txt else None
        if not k and need and actor.dept and actor.name in ("hod", "teacher"):  # default to the actor's own scope
            k = Klass(actor.dept, actor.year if need == "class" else 0, actor.section if need == "class" else "")
        if need == "dept" and not k:
            return role, None, f"Which department? e.g. <code>{role} CSE</code>"
        if need == "class" and (not k or not k.year):
            return role, None, f"Which class? e.g. <code>{role} 3rd year CSE-B</code>"
        if need == "dept" and k:
            k = Klass(k.dept)
        return role, k if need else None, ""

    def _find_user(self, ref: str) -> int | None:
        ref = ref.strip()
        if ref.lstrip("-").isdigit() and not looks_like_id(ref):
            return int(ref)
        sid = parse_id(ref).raw
        for s_id, uid in self.store.users_with_ids().items():
            if s_id == sid:
                return uid
        return None

    def setrole(self, user: User, arg: str) -> list[Reply]:
        actor = self.role(user.id)
        parts = (arg or "").strip().split(None, 1)
        if not actor or len(parts) < 2:
            return [Text("Usage: <code>/setrole 24JUCS224 cr 3rd year CSE-B</code> (their ID number or Telegram "
                         "number, then the role)")]
        uid = self._find_user(parts[0])
        if uid is None:
            return [Text(f"I don't know {esc(parts[0])} yet. They must start the bot and send their ID first, "
                         "or use /invite instead.")]
        role, k, err = self._parse_role_args(actor, parts[1])
        if err:
            return [Text(err)]
        if not can_assign(actor, role, k):
            return [Text(f"As {esc(actor.title)} you can't make someone a {role} there.")]
        self.store.set_role(uid, role, k.dept if k else "", k.year if k else 0, k.section if k else "", user.id)
        self._roles_changed()
        r = Role(role, k.dept if k else "", k.year if k else 0, k.section if k else "")
        return [Text(f"✅ {esc(parts[0])} is now {esc(r.title)}."),
                Notify([uid], f"🎉 You are now <b>{esc(r.title)}</b>. /adminhelp shows what you can do.")]

    def removerole(self, user: User, arg: str) -> list[Reply]:
        actor = self.role(user.id)
        uid = self._find_user(arg or "") if arg else None
        if uid is None:
            return [Text("Usage: <code>/removerole 24JUCS224</code>")]
        target = self.real_role(uid)
        if not target or target.name == "owner":
            return [Text("They don't have a role.")]
        if not actor or not can_assign(actor, target.name, target.klass):
            return [Text("You can't remove that role.")]
        self.store.remove_role(uid)
        self.store.remove_admin(uid)
        self._roles_changed()
        return [Text(f"✅ Removed the role of {esc(arg.strip())}.")]

    def notice(self, user: User, arg: str) -> list[Reply]:
        r = self.role(user.id)
        if not r:
            return [Text(t("only_admins", self.lang(user)))]
        audience, text = self._audience_from_caption(r, arg or "")
        text = text.strip()
        if not text:
            return [Text("Usage: <code>/notice CIA 1 postponed to Monday 10 AM</code>\n"
                         "Add <code>#all</code> (dean/HOD) or <code>#dept</code> (HOD/teacher) to reach more people.")]
        fake = Doc(0, "", "", "notice", "", "", 0, text[:100], "circular", "", "", user.id, None, audience=audience)
        people = self.recipients(fake, exclude=user.id)
        who = audience_label(audience)
        sender = esc(r.title)
        versions = self.translate(text, {prof.lang for _, prof in people})
        items = []
        for uid, prof in people:
            body = esc(text)
            if versions.get(prof.lang):
                body = f"{esc(versions[prof.lang])}\n\n<i>{esc(text)}</i>"  # translation first, the original below
            items.append((uid, f"{t('notice', prof.lang, who=sender)}\n\n{body}", None))
        if not items:
            return [Text(f"No students from {esc(who)} have joined the bot yet. Share the bot link with them first.")]
        return [Text(f"📣 Sending your notice to {len(items)} student(s) in {esc(who)}…"), PersonalNotify(items)]

    def translate(self, text: str, langs: set[str]) -> dict[str, str]:
        """AI translation of a notice into each student's language (one call for all of them). {} if AI is off."""
        src = detect(text) or "en"
        want = sorted(x for x in langs if x in LANG_NAMES and x != src)
        if not want or not text.strip():
            return {}
        names = ", ".join(f'"{x}" ({ai_language(x)})' for x in want)
        system = ("You translate short college notices for students in India. Keep names, dates, times, room numbers, "
                  "subject codes and abbreviations like CIA, FN, AN exactly as written. Plain text, no extra words. "
                  f"Reply ONLY with JSON whose keys are {names} and whose values are the translations.")
        out = self.ai.chat_json(system, text[:1500]) or {}
        return {k: str(v).strip()[:3000] for k, v in out.items() if k in want and isinstance(v, str) and v.strip()}

    def ai_label(self, body: str, file_name: str, need_title: bool) -> tuple[str, str | None]:
        """AI reads the start of an uploaded file and suggests a title and a category. ('', None) if it can't."""
        if not body.strip():
            return "", None
        cats = ", ".join(f"{c.key} ({c.label.split(' ', 1)[-1]})" for c in self.s.categories)
        system = ("You label files uploaded to a college file library in India. From the file's text, reply ONLY with "
                  'JSON {"title": "<short title, max 8 words, like \'CIA 1 Timetable 3rd year CSE\'>", "category": '
                  f'"<one key>"}}. Category keys: {cats}.')
        out = self.ai.chat_json(system, f"File name: {file_name}\n\n{body[:2500]}") or {}
        cat = out.get("category") if isinstance(out.get("category"), str) else None
        cat = cat if cat and any(c.key == cat for c in self.s.categories) else None
        title = out.get("title") if need_title and isinstance(out.get("title"), str) else ""
        return re.sub(r"\s+", " ", title).strip()[:80], cat

    def refresh_departments(self) -> int:
        """After /deptcode: re-read every saved student ID so earlier students move to the right department."""
        codes = {"CS": "CSE", **self.store.get_setting("dept_codes", {})}
        moved = 0
        for uid, p, _seen in self.store.audience_users():
            if not p.student_id:
                continue
            sid = parse_id(p.student_id, codes)
            if sid.parsed and sid.dept != p.branch:
                self.store.set_profile(uid, branch=sid.dept)
                moved += 1
        return moved

    def settings_cmd(self, user: User, name: str, arg: str) -> list[Reply]:
        r = self.role(user.id)
        if not r or r.name not in ("owner", "trusted", "dean"):
            return [Text("Only the owner or the dean can change college settings.")]
        if name == "deptcode":
            # one pair, or many lines at once: "/deptcode CS CSE\n/deptcode AIDS ADS" or "CS CSE, AIDS ADS"
            parts = dept_code_words(arg)
            codes = self.store.get_setting("dept_codes", {})
            if not parts or len(parts) % 2:
                shown = ", ".join(f"{k}→{v}" for k, v in sorted({"CS": "CSE", **codes}.items()))
                got = f"\nI read: <code>{esc(' '.join(parts))}</code> ({len(parts)} words; they must come in pairs)" \
                    if parts else ""
                return [Text("Usage: <code>/deptcode AD ADS</code> (ID letters → department). Several at once:\n"
                             f"<code>/deptcode CS CSE, AIDS ADS, AIML AML</code>{got}\nNow: " + esc(shown))]
            pairs = [(parts[i].upper(), parts[i + 1].upper()) for i in range(0, len(parts), 2)]
            codes.update(dict(pairs))
            self.store.set_setting("dept_codes", codes)
            done = "\n".join(f"<b>{esc(k)}</b> → <b>{esc(v)}</b>" for k, v in pairs)
            moved = self.refresh_departments()
            extra = f"\n\n🔄 Updated the department of {moved} student(s) who joined earlier." if moved else ""
            return [Text(f"✅ Department codes saved:\n{done}{extra}")]
        if name == "exams":
            exams = [x.strip() for x in arg.split(",") if x.strip()]
            if not exams:
                now = self.store.get_setting("exams", ["CIA 1", "CIA 2", "Semester"])
                return [Text("Usage: <code>/exams CIA 1, CIA 2, Model, Semester</code>\nNow: " + esc(", ".join(now)))]
            self.store.set_setting("exams", exams)
            return [Text("✅ Exams: " + esc(", ".join(exams)))]
        if name == "years":
            if not arg.isdigit() or not 1 <= int(arg) <= 6:
                return [Text(f"Usage: <code>/years 4</code> (how many years a course has; now {self.last_year()})")]
            self.store.set_setting("years", int(arg))
            return [Text(f"✅ Courses here have {int(arg)} years (/promote graduates students after that).")]
        if name == "sections":
            secs = [x.strip().upper() for x in re.split(r"[,\s]+", arg) if x.strip()]
            if not secs:
                return [Text("Usage: <code>/sections A B C D</code>")]
            self.store.set_setting("sections", secs[:12])
            return [Text("✅ Sections: " + esc(" ".join(secs[:12])))]
        return [Text("Unknown setting.")]

    # ------------------------------------------------------------------ admin commands
    def studentview(self, user: User) -> list[Reply]:
        if not self.is_real_admin(user.id):
            return [Text("This command is for admins only.")]
        if user.id in self.student_view:
            self.student_view.discard(user.id)
            return [Text("🛠 Back to admin view.", keyboard=self.keyboard())]
        self.student_view.add(user.id)
        return [Text("🎒 <b>Student view is ON.</b> You now see exactly what students see (no admin buttons, "
                     "search limits on). Send /studentview again to switch back.", keyboard=self.keyboard())]

    def command(self, user: User, name: str, arg: str) -> list[Reply]:
        """Admin slash commands: name without '/', arg = the rest of the message."""
        if name == "studentview":
            return self.studentview(user)
        if name == "join":
            return self.join(user, arg) if arg.strip() else [Text("Usage: <code>/join ABC1234</code>")]
        if not self.is_admin(user.id):
            return [Text("This command is for admins only.")]
        arg = (arg or "").strip()
        r = self.role(user.id)
        if name in TOP_ONLY and r.name not in ("owner", "trusted", "dean"):
            return [Text(f"/{name} is for the owner and the dean.")]
        if name in SEARCH_TOOLS and r.name not in ("owner", "trusted", "dean", "hod"):
            return [Text(f"/{name} is for HODs, the dean and the owner. Ask them to add the short form.")]
        if name == "invite":
            return self.invite(user, arg)
        if name in ("roster", "classlist"):
            return self.roster_cmd(user, arg)
        if name == "notjoined":
            return self.missing_cmd(user, arg)
        if name == "setrole":
            return self.setrole(user, arg)
        if name == "removerole":
            return self.removerole(user, arg)
        if name == "team":
            return self.team(user)
        if name == "staffname":
            return self.staffname(user, arg)
        if name == "links":
            return self.links(user)
        if name in ("joinposter", "poster", "qr"):
            return self.joinposter(user)
        if name in ("remove", "kick"):
            return self.remove_person(user, arg)
        if name == "move":
            return self.move_student(user, arg)
        if name == "promote":
            return self.promote(user)
        if name in ("settings", "college"):
            return self.college_page(user)
        if name == "notice":
            return self.notice(user, arg)
        if name == "combine":
            return self.combine(user, arg)
        if name == "groups":
            return self.list_groups(user)
        if name == "uncombine":
            return self.uncombine(user, arg)
        if name in ("classstats", "mystats"):
            return self.class_stats(user)
        if name == "jobs":
            return self.jobs_cmd(user, arg)
        if name == "nobus":
            return self.nobus(user, arg)
        if name in ("deptcode", "exams", "sections", "years"):
            return self.settings_cmd(user, name, arg)
        if name == "stats":
            st = self.store.stats()
            by_cat = "\n".join(f"{self.s.category(k).label}: {v}" for k, v in
                               sorted(st["by_category"].items(), key=lambda x: -x[1])) or "none yet"
            top = "\n".join(f"#{i} {esc(short(t, 40))}: {n}⬇" for i, t, n in st["top"] if n) or "none yet"
            ai = "on" if self.ai.enabled else "off (layers 1-2 only)"
            return [Text(f"📊 <b>CampusBot stats</b>\n\n👥 Users: {st['users']} ({st['active_users']} active)\n"
                         f"📁 Files: {st['files']}\n🔎 Searches: {st['searches']}\n⬇️ Downloads: {st['downloads']}"
                         f"\n🧠 AI search: {ai}\n\n<b>Files by category</b>\n{by_cat}\n\n<b>Most downloaded</b>\n{top}")]
        if name == "missing":
            rows = self.store.missing_searches(15)
            if not rows:
                return [Text("🎉 No failed searches yet.")]
            body = "\n".join(f"{n}× <code>{esc(q)}</code>" for q, n in rows)
            return [Text(f"🕳 <b>Searches that found nothing</b> (upload these, or teach a short form with /alias)\n\n{body}")]
        if name == "requests":
            return self.requests_cmd(user)
        if name == "trash":
            r = self.role(user.id)
            items = [d for d in self.store.trash(30) if self.may_manage(r, d, user.id)]
            if not items:
                return [Text("🗑 The trash is empty (files deleted in the last 30 days show here).")]
            rows = [[Button(f"↩️ #{d.id} {short(d.title, 36)}", f"a:undo:{d.id}")] for d in items[:20]]
            return [Text(f"🗑 <b>Deleted in the last 30 days</b> ({len(items)}). Tap one to bring it back.", rows)]
        if name == "autohide":
            arg_l = arg.lower()
            if arg_l in ("off", "0", "never"):
                self.store.set_setting("autohide_days", 0)
                return [Text("✅ Auto-hide is off: old timetables, circulars and seating plans stay in search.")]
            if arg_l.isdigit() and 7 <= int(arg_l) <= 3650:
                self.store.set_setting("autohide_days", int(arg_l))
                return [Text(f"✅ Timetables, circulars and seating plans older than <b>{int(arg_l)} days</b> now "
                             "leave search. They stay in the menu, and a search that finds nothing newer still "
                             "shows them as older files.")]
            days = self.finder.hide_days
            now = f"after <b>{days} days</b>" if days else "<b>off</b>"
            return [Text(f"📦 Auto-hide is {now}.\nUsage: <code>/autohide 90</code> (days, 7 or more) · "
                         "<code>/autohide off</code>")]
        if name == "recent":
            docs = self.store.latest(limit=10)
            if not docs:
                return [Text("No files yet.")]
            rows = [[Button(f"#{d.id} {short(d.title, 34)}", f"d:{d.id}"), Button("🗑", f"a:del:{d.id}")]
                    for d in docs]
            return [Text("🗂 <b>Last 10 files</b> (tap a title to open it, 🗑 to delete)", rows)]
        if name in ("delete", "restore", "rename", "setcat"):
            m = re.match(r"#?(\d+)\s*(.*)$", arg, re.S)
            if not m:
                return [Text(f"Usage: /{name} 12" + (" New title" if name == "rename" else
                                                     " qb" if name == "setcat" else ""))]
            doc_id, rest = int(m.group(1)), m.group(2).strip()
            d = self.store.get(doc_id, include_deleted=True)
            if not d:
                return [Text(f"No file #{doc_id}.")]
            r = self.role(user.id)
            if not r or not self.may_manage(r, d, user.id):
                return [Text(f"You can't change #{doc_id}: it belongs to {esc(audience_label(d.audience))}. "
                             "Ask the person who uploaded it, or an HOD/the dean.")]
            if name == "delete":
                self.store.delete_doc(doc_id)
                return [Text(f"🗑 Deleted #{doc_id} {esc(d.title)}.", [[Button("↩️ Undo", f"a:undo:{doc_id}")]])]
            if name == "restore":
                self.store.restore_doc(doc_id)
                return [self._card(self.store.get(doc_id), "↩️ Restored")]
            if name == "rename":
                return self._rename(doc_id, rest) if rest else [Text("Usage: /rename 12 New title")]
            keys = [c.key for c in self.s.categories]
            if rest not in keys:
                return [Text("Usage: /setcat 12 qb\nCategories: " + ", ".join(keys))]
            return [self._card(self.store.update_doc(doc_id, category=rest), "🗂 Category changed")]
        if name == "alias":
            m = re.match(r"(\S+(?:\s+\S+)?)\s*(?:=|->|→)\s*(.+)$", arg) or re.match(r"(\S+)\s+(.+)$", arg)
            if not m:
                return [Text("Usage: <code>/alias cd computer design</code>\n"
                             "Two-word short forms: <code>/alias cd qb = computer design question bank</code>")]
            key, expansion = normalize(m.group(1)), m.group(2).strip()
            if not key or not normalize(expansion):
                return [Text("Usage: <code>/alias cd computer design</code>")]
            self.store.set_alias(key, expansion, user.id)
            hits = len(self.finder.lexical.search(self.store.all_docs(), key, aliases=self.finder.aliases))
            return [Text(f"✅ <code>{esc(key)}</code> now means <b>{esc(expansion)}</b>. "
                         f"A search for “{esc(key)}” finds {hits} file(s) now.")]
        if name == "unalias":
            key = normalize(arg)
            ok = self.store.remove_alias(key) if key else False
            return [Text(f"{'✅ Removed' if ok else 'No such short form:'} <code>{esc(key)}</code>")]
        if name == "aliases":
            al = self.store.aliases()
            learned = self.store.learned()
            lines = ["🔤 <b>Short forms set by admins</b>"]
            lines += [f"<code>{esc(k)}</code> → {esc(v)}" for k, v in sorted(al.items())] or ["none yet (/alias cd computer design)"]
            lines.append("\n🧠 <b>Learned from students</b> (3+ picked the same file)")
            if learned:
                for q, ids in sorted(learned.items()):
                    titles = [d.title for d in (self.store.get(i) for i in ids) if d]
                    if titles:
                        lines.append(f"<code>{esc(q)}</code> → {esc(short('; '.join(titles), 70))}")
                lines.append("Remove one with /forget the search")
            else:
                lines.append("nothing yet")
            return [Text("\n".join(lines))]
        if name == "forget":
            q = normalize(arg)
            ok = self.store.forget(q) if q else False
            return [Text(f"{'✅ Forgot what students taught for' if ok else 'Nothing learned for'} <code>{esc(q)}</code>")]
        if name == "aistatus":
            rows = self.ai.status()
            body = "\n".join(f"{'✅' if ok else '❌'} {esc(name_)}: {esc(detail)}" for name_, ok, detail in rows)
            vec = len(self.store.all_vectors(self.ai.cfg.embed_model))
            return [Text(f"🧠 <b>AI status</b>\n\n{body}\n\n📐 Files with meaning-search vectors: {vec}/{self.store.count_in()}")]
        if name == "broadcast":
            if not arg:
                return [Text("Usage: /broadcast Exams start on 15 Dec. All the best!")]
            ids = [u for u in self.store.all_user_ids() if u != user.id]
            return [Text(f"📣 Sending to {len(ids)} user(s)…"), Notify(ids, f"📣 <b>{esc(self.college_name)}</b>\n\n{esc(arg)}")]
        if name in ("addadmin", "removeadmin", "admins"):
            if not self.is_owner(user.id):
                return [Text("Only the owner (ADMIN_IDS) can manage admins.")]
            if name == "admins":
                extra = sorted(self.store.extra_admins())
                return [Text("👑 Owners: " + ", ".join(map(str, sorted(self.s.owner_ids))) +
                             "\n🛠 Admins: " + (", ".join(map(str, extra)) or "none"))]
            if not arg.lstrip("-").isdigit():
                return [Text(f"Usage: /{name} 123456789 (ask them to get their ID from @userinfobot)")]
            uid = int(arg)
            self._admins_at = float("-inf")  # refresh the cached admin list on the next check
            if name == "addadmin":
                ok = self.store.add_admin(uid, user.id)
                return [Text(f"{'✅ Added' if ok else 'Already an admin:'} {uid}")]
            ok = self.store.remove_admin(uid)
            return [Text(f"{'✅ Removed' if ok else 'Not an admin:'} {uid}")]
        return [Text("Unknown command. /adminhelp")]
