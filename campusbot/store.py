"""Database layer (SQLite on your laptop, Postgres on the cloud). Files themselves stay on Telegram's servers:
we only keep Telegram's file_id, the title, tags, the text found inside the file, and its embedding vector."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    desc,
    func,
    insert,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)
meta = MetaData()


def _now() -> datetime:
    return datetime.now(UTC)


LOCAL_TZ = timezone(timedelta(minutes=int(os.environ.get("TZ_OFFSET_MINUTES", "330") or 330)))  # India by default


def local_time(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(LOCAL_TZ)


docs = Table(
    "docs", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("file_id", String(255), nullable=False),
    Column("file_unique_id", String(128), nullable=False, index=True),
    Column("kind", String(16), nullable=False),  # document | photo | video | audio
    Column("file_name", String(255), nullable=False, default=""),
    Column("mime", String(128), nullable=False, default=""),
    Column("size", BigInteger, nullable=False, default=0),
    Column("title", String(300), nullable=False),
    Column("category", String(32), nullable=False, default="other"),
    Column("tags", String(500), nullable=False, default=""),
    Column("body", Text, nullable=False, default=""),  # text found inside the file (or read by OCR)
    Column("uploaded_by", BigInteger, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("downloads", Integer, nullable=False, default=0),
    Column("deleted", Boolean, nullable=False, default=False),
    Column("replaced_by", Integer, nullable=True),  # newer version of the same file
    Column("ocr", Boolean, nullable=False, default=False),  # body came from AI reading a photo/scan
    Column("audience", String(60), nullable=False, default=""),  # "" = everyone, "dept:CSE", "class:CSE-3-B"
    Column("wa_media_id", String(120), nullable=False, default=""),  # WhatsApp copy of the file (reused ~25 days)
    Column("wa_media_at", DateTime(timezone=True), nullable=True),
    Column("deleted_at", DateTime(timezone=True), nullable=True),  # when an admin deleted it (/trash keeps 30 days)
    Column("college_id", Integer, nullable=False, default=1, index=True),  # 0 = a file for every college
)

users = Table(
    "users", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("name", String(200), nullable=False, default=""),
    Column("username", String(100), nullable=False, default=""),
    Column("joined_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("last_seen", DateTime(timezone=True), nullable=False, default=_now),
    Column("blocked_bot", Boolean, nullable=False, default=False),
    Column("branch", String(16), nullable=False, default=""),
    Column("year", Integer, nullable=False, default=0),
    Column("section", String(4), nullable=False, default=""),
    Column("student_id", String(30), nullable=False, default=""),  # e.g. 24JUCS224
    Column("lang", String(4), nullable=False, default="en"),  # language of the last message (en/ta/te/hi)
    Column("muted", Boolean, nullable=False, default=False),  # class alerts off
    Column("bus_stops", String(600), nullable=False, default=""),  # "Porur|Adyar"; "-" = doesn't take the bus
    Column("lang_pref", String(4), nullable=False, default=""),  # chosen reply language ("" = follow how they type)
    Column("college_id", Integer, nullable=False, default=0, index=True),  # 0 = hasn't joined a college yet
    Column("graduated", Boolean, nullable=False, default=False),  # /promote moved them past the last year
)

roles = Table(  # who can upload: dean / hod / teacher / cr (the owner comes from ADMIN_IDS)
    "roles", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("role", String(16), nullable=False),
    Column("dept", String(16), nullable=False, default=""),
    Column("year", Integer, nullable=False, default=0),
    Column("section", String(4), nullable=False, default=""),
    Column("added_by", BigInteger, nullable=False, default=0),
    Column("added_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("college_id", Integer, nullable=False, default=1, index=True),
    Column("name", String(100), nullable=False, default=""),  # "Rohit"
    Column("title", String(40), nullable=False, default=""),  # a college admin's title: Dean, Principal…
)

invites = Table(
    "invites", meta,
    Column("code", String(24), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("dept", String(16), nullable=False, default=""),
    Column("year", Integer, nullable=False, default=0),
    Column("section", String(4), nullable=False, default=""),
    Column("created_by", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("used_by", BigInteger, nullable=True),
    Column("college_id", Integer, nullable=False, default=1, index=True),
    Column("name", String(100), nullable=False, default=""),  # who it is for (staff invites)
    Column("title", String(40), nullable=False, default=""),
    Column("multi", Boolean, nullable=False, default=False),  # a student link many people can use
    Column("off", Boolean, nullable=False, default=False),  # turned off with /links
    Column("uses", Integer, nullable=False, default=0),
)

settings_table = Table(  # college settings set by admins: departments, dept codes, exams (college 0 = the platform)
    "settings", meta,
    Column("college_id", Integer, primary_key=True, autoincrement=False, default=1),
    Column("key", String(40), primary_key=True),
    Column("value", Text, nullable=False),
)

subs = Table(
    "subs", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("category", String(32), primary_key=True),
)

admins = Table(
    "admins", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("added_by", BigInteger, nullable=False, default=0),
    Column("added_at", DateTime(timezone=True), nullable=False, default=_now),
)

searches = Table(
    "searches", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", BigInteger, nullable=False),
    Column("query", String(200), nullable=False),
    Column("results", Integer, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False, default=_now),
    Column("college_id", Integer, nullable=False, default=1, index=True),
)

aliases = Table(  # admin-made short forms: "cd" -> "computer design"
    "aliases", meta,
    Column("college_id", Integer, primary_key=True, autoincrement=False, default=1),
    Column("alias", String(60), primary_key=True),
    Column("expansion", String(200), nullable=False),
    Column("created_by", BigInteger, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
)

clicks = Table(  # which file a student picked for a search; 3 different students => learned
    "clicks", meta,
    Column("query", String(200), primary_key=True),
    Column("doc_id", Integer, primary_key=True),
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("at", DateTime(timezone=True), nullable=False, default=_now),
    Column("college_id", Integer, nullable=False, default=1, index=True),
)

vectors = Table(  # embedding of each file, for meaning search
    "vectors", meta,
    Column("doc_id", Integer, primary_key=True, autoincrement=False),
    Column("model", String(80), nullable=False),
    Column("dim", Integer, nullable=False),
    Column("vec", LargeBinary, nullable=False),  # float32 bytes
)

chunks = Table(  # passages of each file's text, for Ask mode
    "chunks", meta,
    Column("doc_id", Integer, primary_key=True, autoincrement=False),
    Column("idx", Integer, primary_key=True, autoincrement=False),
    Column("model", String(80), nullable=False),
    Column("text", Text, nullable=False),
    Column("vec", LargeBinary, nullable=False),
)

exams = Table(  # exam calendar read from uploaded timetables (one row per exam)
    "exams", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("doc_id", Integer, nullable=False, index=True),
    Column("day", String(10), nullable=False, index=True),  # YYYY-MM-DD
    Column("session", String(4), nullable=False, default=""),  # FN / AN / ""
    Column("subject", String(200), nullable=False, default=""),
)

downloads_log = Table(  # one row per file sent to someone (for 🔥 Popular this week)
    "downloads_log", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("doc_id", Integer, nullable=False, index=True),
    Column("user_id", BigInteger, nullable=False, default=0),
    Column("at", DateTime(timezone=True), nullable=False, default=_now, index=True),
)

summaries = Table(  # AI "key points" of a file, made once per language and reused
    "summaries", meta,
    Column("doc_id", Integer, primary_key=True, autoincrement=False),
    Column("lang", String(4), primary_key=True),
    Column("text", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False, default=_now),
)

saved = Table(  # ⭐ files a student saved for later (⭐ My files)
    "saved", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("doc_id", Integer, primary_key=True, autoincrement=False),
    Column("at", DateTime(timezone=True), nullable=False, default=_now),
)

requests = Table(  # 📩 a student asked for a file that isn't uploaded yet
    "requests", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", BigInteger, nullable=False, index=True),
    Column("query", String(200), nullable=False),
    Column("branch", String(16), nullable=False, default=""),
    Column("year", Integer, nullable=False, default=0),
    Column("section", String(4), nullable=False, default=""),
    Column("at", DateTime(timezone=True), nullable=False, default=_now),
    Column("doc_id", Integer, nullable=True),  # the file that answered it (None = still open)
    Column("college_id", Integer, nullable=False, default=1, index=True),
)

bus_pages = Table(  # each bus-sheet photo an admin posted, as read by AI (waits ~40 s for the rest of the album)
    "bus_pages", meta,
    Column("doc_id", Integer, primary_key=True, autoincrement=False),
    Column("file_id", String(255), nullable=False),
    Column("posted_by", BigInteger, nullable=False, default=0),
    Column("uploaded_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("date_read", String(10), nullable=False, default=""),  # YYYY-MM-DD printed on the sheet, if any
    Column("drop_time", String(20), nullable=False, default=""),
    Column("rows", Text, nullable=False, default="[]"),  # JSON: [{sno, destination, stops, bus, box}]
    Column("status", String(8), nullable=False, default="pending"),  # pending | held | sent
    Column("college_id", Integer, nullable=False, default=1, index=True),
)

bus_rows = Table(  # the day's routes (later photos for the same day replace rows with the same S.No)
    "bus_rows", meta,
    Column("college_id", Integer, primary_key=True, autoincrement=False, default=1),
    Column("day", String(10), primary_key=True),
    Column("sno", Integer, primary_key=True, autoincrement=False),
    Column("bus", String(12), nullable=False),
    Column("destination", String(120), nullable=False, default=""),
    Column("stops", Text, nullable=False, default=""),  # "|"-joined
    Column("file_id", String(255), nullable=False, default=""),  # the photo this row is on
    Column("box", String(80), nullable=False, default=""),  # JSON [y0, y1] as fractions of the photo height
    Column("drop_time", String(20), nullable=False, default=""),
)

bus_sent = Table(  # which buses each person was told, per day (for "changed since yesterday" and corrections)
    "bus_sent", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("day", String(10), primary_key=True),
    Column("buses", String(200), nullable=False, default=""),
    Column("college_id", Integer, nullable=False, default=1, index=True),
)

colleges = Table(  # v4: one bot, many colleges
    "colleges", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(120), nullable=False),
    Column("created_by", BigInteger, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("paused", Boolean, nullable=False, default=False),
    Column("ai_limit", Integer, nullable=False, default=300),  # AI questions a day for the whole college
)

platform = Table(  # 🛡 trusted admins: manage every college (only the owner adds them)
    "platform", meta,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("role", String(16), nullable=False, default="trusted"),
    Column("name", String(100), nullable=False, default=""),
    Column("added_by", BigInteger, nullable=False, default=0),
    Column("added_at", DateTime(timezone=True), nullable=False, default=_now),
)

ai_usage = Table(  # AI questions used per college per day (for the daily limit)
    "ai_usage", meta,
    Column("college_id", Integer, primary_key=True, autoincrement=False),
    Column("day", String(10), primary_key=True),
    Column("n", Integer, nullable=False, default=0),
)

college_requests = Table(  # "add my college": the owner or a trusted admin approves
    "college_requests", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", BigInteger, nullable=False),
    Column("college", String(120), nullable=False),
    Column("name", String(100), nullable=False, default=""),
    Column("title", String(40), nullable=False, default=""),
    Column("at", DateTime(timezone=True), nullable=False, default=_now),
    Column("status", String(8), nullable=False, default="open"),  # open | ok | no
    Column("handled_by", BigInteger, nullable=False, default=0),
)

roster = Table(  # v4.1: each class's student list (ID + name), uploaded by the class teacher
    "roster", meta,
    Column("college_id", Integer, primary_key=True, autoincrement=False, default=1),
    Column("student_id", String(30), primary_key=True),  # upper case
    Column("dept", String(16), nullable=False, default=""),
    Column("year", Integer, nullable=False, default=0),
    Column("section", String(4), nullable=False, default=""),
    Column("name", String(100), nullable=False, default=""),
    Column("user_id", BigInteger, nullable=True),  # the Telegram account that joined with this ID
    Column("added_by", BigInteger, nullable=False, default=0),
    Column("added_at", DateTime(timezone=True), nullable=False, default=_now),
)

fees = Table(  # v4.1: each student's answer for a fee (from the college calendar)
    "fees", meta,
    Column("college_id", Integer, primary_key=True, autoincrement=False, default=1),
    Column("fee", String(80), primary_key=True),  # "2027-01-18 Exam + ERP + Stationery fee payment"
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("status", String(10), nullable=False, default="asked"),  # asked | pending | claimed | paid | stopped
    Column("remind_after", Boolean, nullable=False, default=False),  # after the deadline: the teacher said remind
    Column("claimed_at", DateTime(timezone=True), nullable=True),
    Column("proof", String(300), nullable=False, default=""),  # a transaction ID, or "photo:<telegram file id>"
    Column("updated_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("updated_by", BigInteger, nullable=False, default=0),
)

SCOPED = (docs, users, roles, invites, searches, clicks, requests, bus_pages, bus_sent)  # got a college_id in v4
REBUILT = (settings_table, aliases, bus_rows)  # college_id is part of the key, so the table is rebuilt once

LEARN_AFTER = 3  # different students must pick the same file before the bot learns it


@dataclass
class Doc:
    id: int
    file_id: str
    file_unique_id: str
    kind: str
    file_name: str
    mime: str
    size: int
    title: str
    category: str
    tags: str
    body: str
    uploaded_by: int
    created_at: datetime
    downloads: int = 0
    deleted: bool = False
    replaced_by: int | None = None
    ocr: bool = False
    audience: str = ""
    wa_media_id: str = ""
    wa_media_at: datetime | None = None
    deleted_at: datetime | None = None
    college_id: int = 1  # 0 = a file for every college
    score: float = field(default=0.0, compare=False)  # filled by search

    @property
    def date(self) -> str:
        return local_time(self.created_at).strftime("%d %b %Y") if self.created_at else ""


@dataclass
class Profile:
    branch: str = ""
    year: int = 0
    section: str = ""
    student_id: str = ""
    lang: str = "en"
    muted: bool = False
    bus_stops: str = ""
    lang_pref: str = ""

    @property
    def stops(self) -> list[str]:
        return [x for x in self.bus_stops.split("|") if x and x != "-"]

    @property
    def empty(self) -> bool:
        return not (self.branch or self.year)


def _profile(row) -> Profile:
    branch, year, section, student_id, lang, muted, bus_stops, lang_pref = row
    return Profile(branch or "", int(year or 0), section or "", student_id or "", lang or "en", bool(muted),
                   bus_stops or "", lang_pref or "")


def _doc(row) -> Doc:
    d = dict(row._mapping)
    created = d.get("created_at")
    if created is not None and created.tzinfo is None:  # SQLite returns naive datetimes
        d["created_at"] = created.replace(tzinfo=UTC)
    d["ocr"] = bool(d.get("ocr") or False)
    d["audience"] = d.get("audience") or ""
    d["wa_media_id"] = d.get("wa_media_id") or ""
    for k in ("wa_media_at", "deleted_at"):
        if d.get(k) is not None and d[k].tzinfo is None:
            d[k] = d[k].replace(tzinfo=UTC)
    return Doc(**d)


class Store:
    """All database access. Thread-safe; keeps a small in-memory copy of the documents for fast search.

    v4: one database holds many colleges. `Store(url)` sees the whole database (backups, the platform, and the
    single-college setup the tests use); `store.scoped(id)` is the same database seen by ONE college: every read is
    filtered by college_id and every write is stamped with it, so one college can never see another's data."""

    def __init__(self, url: str = "", echo: bool = False, *, engine: Engine | None = None,
                 college_id: int | None = None, shared: dict | None = None):
        if engine is None:
            kwargs: dict = {"future": True, "echo": echo}
            if url.startswith("sqlite"):
                kwargs["connect_args"] = {"check_same_thread": False}
                if url in ("sqlite://", "sqlite:///:memory:"):
                    from sqlalchemy.pool import StaticPool

                    kwargs["poolclass"] = StaticPool  # one shared in-memory database for all threads
            else:
                kwargs.update(pool_pre_ping=True, pool_recycle=300, pool_size=3, max_overflow=2)
            engine = create_engine(url, **kwargs)
            meta.create_all(engine)
            self.engine: Engine = engine
            self._migrate()
        self.engine = engine
        self.cid = college_id  # None = the whole database
        self._shared = shared if shared is not None else {"v": 0}
        self._cache: list[Doc] | None = None
        self._cache_at = 0.0
        self._cache_v = -1
        self._lock = threading.Lock()

    def scoped(self, college_id: int) -> Store:
        """The same database, seen by one college."""
        return Store(engine=self.engine, college_id=int(college_id), shared=self._shared)

    @property
    def version(self) -> int:
        """Bumps on every change to files, so search indexes know when to rebuild."""
        return self._shared["v"]

    @property
    def _c(self) -> int:
        """The college a new row belongs to (the whole-database view writes to college 1, as before v4)."""
        return self.cid if self.cid is not None else 1

    def _w(self, table) -> list:
        """WHERE clause that keeps a query inside this college."""
        return [] if self.cid is None else [table.c.college_id == self.cid]

    def _wd(self) -> list:
        """Files: this college's own plus the files sent to every college (college_id 0)."""
        return [] if self.cid is None else [docs.c.college_id.in_((self.cid, 0))]

    def _migrate(self) -> None:
        """Add columns and tables that newer versions introduced (create_all never alters existing tables)."""
        insp = inspect(self.engine)
        pg = self.engine.dialect.name == "postgresql"
        for table in (docs, users, roles, invites, searches, clicks, requests, bus_pages, bus_sent):
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl_type = col.type.compile(dialect=self.engine.dialect)
                default = ""
                if isinstance(col.type, Boolean):
                    default = " DEFAULT FALSE" if pg else " DEFAULT 0"
                elif isinstance(col.type, Integer) and not col.nullable:
                    default = " DEFAULT 0"
                elif isinstance(col.type, String) and not col.nullable:
                    default = " DEFAULT ''"
                null = "" if col.nullable else " NOT NULL"
                with self.engine.begin() as c:
                    c.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl_type}{default}{null}'))
                    if col.name == "college_id":  # everything from before v4 belongs to the first college
                        c.execute(text(f"UPDATE {table.name} SET college_id = 1"))
                log.info("database: added column %s.%s", table.name, col.name)
        for table in REBUILT:  # the key changed: copy into a new table with college_id in the key
            have = [c["name"] for c in insp.get_columns(table.name)]
            if "college_id" in have:
                continue
            tmp = table.to_metadata(MetaData(), name=f"{table.name}_v4")
            cols = ", ".join(c for c in have if c in table.c)
            with self.engine.begin() as c:
                tmp.create(c)
                c.execute(text(f"INSERT INTO {tmp.name} ({cols}, college_id) SELECT {cols}, 1 FROM {table.name}"))
                c.execute(text(f"DROP TABLE {table.name}"))
                c.execute(text(f"ALTER TABLE {tmp.name} RENAME TO {table.name}"))
            log.info("database: %s now has a college_id", table.name)
        with self.engine.begin() as c:
            if not c.execute(select(colleges.c.id).limit(1)).first():  # the first college (named from COLLEGE_NAME)
                name = (os.environ.get("COLLEGE_NAME") or "").strip() or "My college"
                c.execute(insert(colleges).values(id=1, name=name[:120], created_at=_now()))
                if pg:
                    c.execute(text("SELECT setval(pg_get_serial_sequence('colleges', 'id'), 2, false)"))

    # ------------------------------------------------------------------ documents
    def add_doc(self, *, file_id: str, file_unique_id: str, kind: str, file_name: str, mime: str, size: int,
                title: str, category: str, tags: str, body: str, uploaded_by: int, ocr: bool = False,
                audience: str = "", every_college: bool = False) -> Doc:
        with self.engine.begin() as c:
            res = c.execute(insert(docs).values(
                file_id=file_id, file_unique_id=file_unique_id, kind=kind, file_name=file_name[:255],
                mime=mime[:128], size=size or 0, title=title[:300], category=category, tags=tags[:500],
                body=body, uploaded_by=uploaded_by, created_at=_now(), ocr=ocr, audience=audience[:60],
                college_id=0 if every_college else self._c))
            new_id = res.inserted_primary_key[0]
        self.invalidate()
        doc = self.get(new_id)
        assert doc is not None
        return doc

    def get(self, doc_id: int, include_deleted: bool = False) -> Doc | None:
        q = select(docs).where(docs.c.id == doc_id, *self._wd())
        if not include_deleted:
            q = q.where(docs.c.deleted.is_(False))
        with self.engine.connect() as c:
            row = c.execute(q).first()
        return _doc(row) if row else None

    def latest_version(self, doc_id: int) -> Doc | None:
        """Follow 'replaced by' links so old share links open the newest version."""
        seen = set()
        d = self.get(doc_id, include_deleted=True)
        while d and d.replaced_by and d.replaced_by not in seen:
            seen.add(d.id)
            nxt = self.get(d.replaced_by, include_deleted=True)
            if not nxt:
                break
            d = nxt
        return d if d and not d.deleted else None

    def find_duplicate(self, file_unique_id: str) -> Doc | None:
        with self.engine.connect() as c:
            row = c.execute(select(docs).where(docs.c.file_unique_id == file_unique_id, *self._wd(),
                                               docs.c.deleted.is_(False))).first()
        return _doc(row) if row else None

    def update_doc(self, doc_id: int, **fields) -> Doc | None:
        allowed = {k: v for k, v in fields.items()
                   if k in ("title", "category", "tags", "deleted", "body", "ocr", "replaced_by", "audience",
                            "wa_media_id", "wa_media_at")}
        if allowed:
            with self.engine.begin() as c:
                c.execute(update(docs).where(docs.c.id == doc_id, *self._wd()).values(**allowed))
            self.invalidate()
        return self.get(doc_id, include_deleted=True)

    def delete_doc(self, doc_id: int) -> bool:
        with self.engine.begin() as c:
            n = c.execute(update(docs).where(docs.c.id == doc_id, docs.c.deleted.is_(False), *self._wd())
                          .values(deleted=True, deleted_at=_now())).rowcount
        self.invalidate()
        return n > 0

    def restore_doc(self, doc_id: int) -> bool:
        with self.engine.begin() as c:
            n = c.execute(update(docs).where(docs.c.id == doc_id, *self._wd())
                          .values(deleted=False, replaced_by=None, deleted_at=None)).rowcount
        self.invalidate()
        return n > 0

    def trash(self, days: int = 30, limit: int = 50) -> list[Doc]:
        """Files an admin deleted in the last `days` days, newest first (not old versions replaced by a new one)."""
        since = _now() - timedelta(days=days)
        with self.engine.connect() as c:
            rows = c.execute(select(docs).where(docs.c.deleted.is_(True), docs.c.replaced_by.is_(None), *self._wd(),
                                                docs.c.deleted_at.is_not(None), docs.c.deleted_at >= since)
                             .order_by(desc(docs.c.deleted_at)).limit(limit)).all()
        return [_doc(r) for r in rows]

    def find_similar(self, file_name: str, size: int, body: str, kind: str) -> tuple[Doc, str] | None:
        """A live file that is very likely the same document uploaded again under a different Telegram id:
        same file name and size (real files only, 10 KB+), or exactly the same text inside (300+ characters)."""
        if kind == "photo":
            return None
        name = (file_name or "").strip().lower()
        text_ = re.sub(r"\s+", " ", body or "").strip()
        for d in self.all_docs():
            if name and size >= 10_000 and d.size == size and (d.file_name or "").strip().lower() == name:
                return d, "same name and size"
            if len(text_) >= 300 and re.sub(r"\s+", " ", d.body or "").strip() == text_:
                return d, "same text inside"
        return None

    def replace_doc(self, old_id: int, new_id: int) -> None:
        with self.engine.begin() as c:
            c.execute(update(docs).where(docs.c.id == old_id, *self._wd()).values(deleted=True, replaced_by=new_id))
        self.invalidate()

    def has_older_version(self, doc_id: int) -> bool:
        with self.engine.connect() as c:
            return c.execute(select(docs.c.id).where(docs.c.replaced_by == doc_id)).first() is not None

    def count_download(self, doc_id: int, user_id: int = 0) -> None:
        with self.engine.begin() as c:
            c.execute(update(docs).where(docs.c.id == doc_id).values(downloads=docs.c.downloads + 1))
            c.execute(insert(downloads_log).values(doc_id=doc_id, user_id=user_id, at=_now()))

    def popular(self, days: int = 7, limit: int = 10) -> list[tuple[Doc, int]]:
        """Most wanted files lately: counted by different people (one student tapping 10 times counts once)."""
        since = _now() - timedelta(days=days)
        with self.engine.connect() as c:
            rows = c.execute(select(downloads_log.c.doc_id, downloads_log.c.user_id)
                             .where(downloads_log.c.at >= since)).all()  # (filtered to this college's files below)
        people: dict[int, set[int]] = {}
        for doc_id, uid in rows:
            people.setdefault(doc_id, set()).add(uid)
        live = {d.id: d for d in self.all_docs()}
        ranked = sorted(((live[i], len(u)) for i, u in people.items() if i in live), key=lambda x: (-x[1], -x[0].id))
        return ranked[:limit]

    def all_docs(self, max_age: float = 300.0) -> list[Doc]:
        """Live documents, newest first. Cached in memory; refreshed after any change or every few minutes."""
        with self._lock:
            if self._cache is not None and self._cache_v == self.version and time.monotonic() - self._cache_at < max_age:
                return self._cache
        v = self.version
        with self.engine.connect() as c:
            rows = c.execute(select(docs).where(docs.c.deleted.is_(False), *self._wd()).order_by(desc(docs.c.id))).all()
        fresh = [_doc(r) for r in rows]
        with self._lock:
            self._cache, self._cache_at, self._cache_v = fresh, time.monotonic(), v
        return fresh

    def invalidate(self) -> None:
        """Every college's view sees the change (a file for every college changes them all)."""
        with self._lock:
            self._cache = None
            self._shared["v"] += 1

    def latest(self, category: str | None = None, limit: int = 10, offset: int = 0) -> list[Doc]:
        items = [d for d in self.all_docs() if category is None or d.category == category]
        return items[offset:offset + limit]

    def count_in(self, category: str | None = None) -> int:
        return sum(1 for d in self.all_docs() if category is None or d.category == category)

    # ------------------------------------------------------------------ users & profiles
    def touch_user(self, user_id: int, name: str, username: str) -> bool:
        """Create or update a user. Returns True when the user is new."""
        name, username = (name or ""), (username or "")
        with self.engine.begin() as c:
            exists = c.execute(select(users.c.user_id).where(users.c.user_id == user_id)).first()
            if exists:
                c.execute(update(users).where(users.c.user_id == user_id)
                          .values(name=name[:200], username=username[:100], last_seen=_now(), blocked_bot=False))
                return False
            c.execute(insert(users).values(user_id=user_id, name=name[:200], username=username[:100],
                                           college_id=self.cid or 0))
            return True

    _PCOLS = ("branch", "year", "section", "student_id", "lang", "muted", "bus_stops", "lang_pref")

    def profile(self, user_id: int) -> Profile:
        with self.engine.connect() as c:
            row = c.execute(select(*[users.c[k] for k in self._PCOLS]).where(users.c.user_id == user_id)).first()
        return _profile(row) if row else Profile()

    def set_profile(self, user_id: int, **fields) -> Profile:
        allowed = {k: v for k, v in fields.items() if k in self._PCOLS}
        with self.engine.begin() as c:
            if not c.execute(select(users.c.user_id).where(users.c.user_id == user_id)).first():
                c.execute(insert(users).values(user_id=user_id, college_id=self.cid or 0))
            if allowed:
                c.execute(update(users).where(users.c.user_id == user_id).values(**allowed))
        return self.profile(user_id)

    def mark_blocked(self, user_id: int) -> None:
        with self.engine.begin() as c:
            c.execute(update(users).where(users.c.user_id == user_id).values(blocked_bot=True))

    def all_user_ids(self) -> list[int]:
        with self.engine.connect() as c:
            return [r[0] for r in c.execute(select(users.c.user_id).where(users.c.blocked_bot.is_(False),
                                                                          *self._w(users)))]

    # ------------------------------------------------------------------ subscriptions
    def subscriptions(self, user_id: int) -> set[str]:
        with self.engine.connect() as c:
            return {r[0] for r in c.execute(select(subs.c.category).where(subs.c.user_id == user_id))}

    def toggle_sub(self, user_id: int, category: str) -> bool:
        """Returns True if now subscribed."""
        with self.engine.begin() as c:
            hit = c.execute(select(subs).where(subs.c.user_id == user_id, subs.c.category == category)).first()
            if hit:
                c.execute(delete(subs).where(subs.c.user_id == user_id, subs.c.category == category))
                return False
            c.execute(insert(subs).values(user_id=user_id, category=category))
            return True

    def subscribers(self, category: str) -> list[tuple[int, Profile]]:
        with self.engine.connect() as c:
            q = (select(subs.c.user_id, *[users.c[k] for k in self._PCOLS])
                 .join(users, users.c.user_id == subs.c.user_id)
                 .where(subs.c.category == category, users.c.blocked_bot.is_(False), users.c.graduated.is_(False),
                        *self._w(users)))
            return [(r[0], _profile(r[1:])) for r in c.execute(q)]

    def audience_users(self) -> list[tuple[int, Profile, datetime]]:
        """Every reachable user with their profile and last activity (for class / department alerts)."""
        with self.engine.connect() as c:
            q = select(users.c.user_id, *[users.c[k] for k in self._PCOLS], users.c.last_seen).where(
                users.c.blocked_bot.is_(False), users.c.graduated.is_(False), *self._w(users))
            out = []
            for r in c.execute(q):
                seen = r[-1]
                if seen is not None and seen.tzinfo is None:
                    seen = seen.replace(tzinfo=UTC)
                out.append((r[0], _profile(r[1:-1]), seen))
            return out

    def users_with_ids(self) -> dict[str, int]:
        """student ID (upper case) -> user id, for personal seat alerts."""
        with self.engine.connect() as c:
            q = select(users.c.student_id, users.c.user_id).where(users.c.student_id != "", users.c.blocked_bot.is_(False),
                                                                  *self._w(users))
            return {r[0].upper(): r[1] for r in c.execute(q)}

    def last_seen(self, user_id: int) -> datetime | None:
        with self.engine.connect() as c:
            v = c.execute(select(users.c.last_seen).where(users.c.user_id == user_id)).scalar()
        if v is not None and v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        return v

    # ------------------------------------------------------------------ roles & invites
    def role_of(self, user_id: int) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(roles).where(roles.c.user_id == user_id, *self._w(roles))).first()
        return dict(r._mapping) if r else None

    def set_role(self, user_id: int, role: str, dept: str = "", year: int = 0, section: str = "", by: int = 0,
                 name: str = "", title: str = "") -> None:
        """A staff role in this college (a person has one role, in one college). Moves them into this college."""
        with self.engine.begin() as c:
            c.execute(delete(roles).where(roles.c.user_id == user_id))
            c.execute(insert(roles).values(user_id=user_id, role=role, dept=dept, year=year, section=section,
                                           added_by=by, college_id=self._c, name=name[:100], title=title[:40]))
            if not c.execute(select(users.c.user_id).where(users.c.user_id == user_id)).first():
                c.execute(insert(users).values(user_id=user_id, college_id=self._c))
            elif self.cid is not None:
                c.execute(update(users).where(users.c.user_id == user_id).values(college_id=self.cid))

    def rename_role(self, user_id: int, name: str) -> bool:
        with self.engine.begin() as c:
            return c.execute(update(roles).where(roles.c.user_id == user_id, *self._w(roles))
                             .values(name=name[:100])).rowcount > 0

    def remove_role(self, user_id: int) -> bool:
        with self.engine.begin() as c:
            return c.execute(delete(roles).where(roles.c.user_id == user_id, *self._w(roles))).rowcount > 0

    def all_roles(self) -> list[dict]:
        with self.engine.connect() as c:
            q = (select(roles, users.c.name.label("tg_name"), users.c.username)
                 .join(users, users.c.user_id == roles.c.user_id, isouter=True).where(*self._w(roles))
                 .order_by(roles.c.role, roles.c.dept, roles.c.year, roles.c.section))
            return [dict(r._mapping) for r in c.execute(q)]

    def create_invite(self, code: str, role: str, dept: str, year: int, section: str, by: int, *, name: str = "",
                      title: str = "", multi: bool = False) -> None:
        with self.engine.begin() as c:
            c.execute(insert(invites).values(code=code, role=role, dept=dept, year=year, section=section,
                                             created_by=by, created_at=_now(), college_id=self._c, name=name[:100],
                                             title=title[:40], multi=multi))

    def find_invite(self, code: str) -> dict | None:
        """An invite by its code (any college: the code says which college it belongs to). Case doesn't matter."""
        code = (code or "").strip()
        with self.engine.connect() as c:
            r = c.execute(select(invites).where(invites.c.code == code)).first() or \
                c.execute(select(invites).where(invites.c.code == code.upper())).first()
        return dict(r._mapping) if r else None

    def take_invite(self, code: str, user_id: int, max_age_days: int = 7) -> dict | None:
        """Use an invite. Staff invites work once, for 7 days; student links (multi) work until turned off.
        Returns it, or None if unknown, used, expired or turned off."""
        inv = self.find_invite(code)
        if not inv or inv["off"]:
            return None
        with self.engine.begin() as c:
            if inv["multi"]:
                c.execute(update(invites).where(invites.c.code == inv["code"]).values(uses=invites.c.uses + 1))
                return inv
            created = inv["created_at"]
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            if inv["used_by"] is not None or (_now() - created).days >= max_age_days:
                return None
            n = c.execute(update(invites).where(invites.c.code == inv["code"], invites.c.used_by.is_(None))
                          .values(used_by=user_id, uses=1)).rowcount
            return inv if n == 1 else None

    def student_links(self, created_by: int | None = None) -> list[dict]:
        """This college's student join links (newest first); only one person's if created_by is given."""
        q = select(invites).where(invites.c.multi.is_(True), *self._w(invites)).order_by(desc(invites.c.created_at))
        if created_by is not None:
            q = q.where(invites.c.created_by == created_by)
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(q)]

    def student_link(self, dept: str, year: int, section: str) -> dict | None:
        """The live student link for exactly this class (or department, or whole college), if one exists."""
        with self.engine.connect() as c:
            r = c.execute(select(invites).where(invites.c.multi.is_(True), invites.c.off.is_(False), *self._w(invites),
                                                invites.c.dept == dept, invites.c.year == year,
                                                invites.c.section == section).order_by(desc(invites.c.created_at))).first()
        return dict(r._mapping) if r else None

    def set_invite_off(self, code: str, off: bool = True) -> bool:
        with self.engine.begin() as c:
            return c.execute(update(invites).where(invites.c.code == code, *self._w(invites))
                             .values(off=off)).rowcount > 0

    # ------------------------------------------------------------------ college settings
    def get_setting(self, key: str, default=None):
        import json
        with self.engine.connect() as c:
            v = c.execute(select(settings_table.c.value).where(settings_table.c.key == key,
                                                               settings_table.c.college_id == self._c)).scalar()
        if v is None:
            return default
        try:
            return json.loads(v)
        except ValueError:
            return default

    def set_setting(self, key: str, value) -> None:
        import json
        with self.engine.begin() as c:
            c.execute(delete(settings_table).where(settings_table.c.key == key, settings_table.c.college_id == self._c))
            c.execute(insert(settings_table).values(key=key, value=json.dumps(value), college_id=self._c))
        self.invalidate()

    # ------------------------------------------------------------------ admins
    def extra_admins(self) -> set[int]:
        """Pre-v4 /addadmin admins (they act as the college admin of the first college)."""
        if self.cid not in (None, 1):
            return set()
        with self.engine.connect() as c:
            return {r[0] for r in c.execute(select(admins.c.user_id))}

    def add_admin(self, user_id: int, added_by: int) -> bool:
        with self.engine.begin() as c:
            if c.execute(select(admins).where(admins.c.user_id == user_id)).first():
                return False
            c.execute(insert(admins).values(user_id=user_id, added_by=added_by))
            return True

    def remove_admin(self, user_id: int) -> bool:
        with self.engine.begin() as c:
            return c.execute(delete(admins).where(admins.c.user_id == user_id)).rowcount > 0

    # ------------------------------------------------------------------ aliases (layer 1)
    def aliases(self) -> dict[str, str]:
        with self.engine.connect() as c:
            return {r[0]: r[1] for r in c.execute(select(aliases.c.alias, aliases.c.expansion)
                                                  .where(aliases.c.college_id == self._c))}

    def set_alias(self, alias: str, expansion: str, by: int) -> None:
        with self.engine.begin() as c:
            c.execute(delete(aliases).where(aliases.c.alias == alias, aliases.c.college_id == self._c))
            c.execute(insert(aliases).values(alias=alias[:60], expansion=expansion[:200], created_by=by,
                                             college_id=self._c))
        self.invalidate()

    def remove_alias(self, alias: str) -> bool:
        with self.engine.begin() as c:
            n = c.execute(delete(aliases).where(aliases.c.alias == alias, aliases.c.college_id == self._c)).rowcount
        self.invalidate()
        return n > 0

    # ------------------------------------------------------------------ learning from taps
    def record_click(self, query: str, doc_id: int, user_id: int) -> bool:
        """Remember that a student picked this file for this search. Returns True when it just became 'learned'."""
        query = query[:200]
        with self.engine.begin() as c:
            seen = c.execute(select(clicks).where(clicks.c.query == query, clicks.c.doc_id == doc_id,
                                                  clicks.c.user_id == user_id)).first()
            if seen:
                return False
            c.execute(insert(clicks).values(query=query, doc_id=doc_id, user_id=user_id, college_id=self._c))
            n = c.execute(select(func.count()).select_from(clicks)
                          .where(clicks.c.query == query, clicks.c.doc_id == doc_id)).scalar_one()
        if n == LEARN_AFTER:
            self.invalidate()
            return True
        return False

    def learned(self) -> dict[str, list[int]]:
        """query -> doc ids that at least LEARN_AFTER different students picked (most picked first)."""
        with self.engine.connect() as c:
            q = (select(clicks.c.query, clicks.c.doc_id, func.count().label("n")).where(*self._w(clicks))
                 .group_by(clicks.c.query, clicks.c.doc_id)
                 .having(func.count() >= LEARN_AFTER).order_by(desc("n")))
            out: dict[str, list[int]] = {}
            for query, doc_id, _n in c.execute(q):
                out.setdefault(query, []).append(doc_id)
            return out

    def forget(self, query: str) -> bool:
        with self.engine.begin() as c:
            n = c.execute(delete(clicks).where(clicks.c.query == query, *self._w(clicks))).rowcount
        self.invalidate()
        return n > 0

    # ------------------------------------------------------------------ vectors (layer 3)
    def save_vector(self, doc_id: int, model: str, vec: bytes, dim: int) -> None:
        with self.engine.begin() as c:
            c.execute(delete(vectors).where(vectors.c.doc_id == doc_id))
            c.execute(insert(vectors).values(doc_id=doc_id, model=model, dim=dim, vec=vec))

    def _mine(self) -> set[int] | None:
        """Ids of the files this college can see (None = no filter)."""
        return None if self.cid is None else {d.id for d in self.all_docs()}

    def all_vectors(self, model: str) -> dict[int, bytes]:
        mine = self._mine()
        with self.engine.connect() as c:
            return {r[0]: bytes(r[1]) for r in c.execute(select(vectors.c.doc_id, vectors.c.vec)
                                                       .where(vectors.c.model == model))
                    if mine is None or r[0] in mine}

    def missing_vectors(self, model: str) -> list[Doc]:
        have = set(self.all_vectors(model))
        return [d for d in self.all_docs() if d.id not in have]

    # ------------------------------------------------------------------ passages (Ask mode)
    def save_chunks(self, doc_id: int, model: str, items: list[tuple[str, bytes]]) -> None:
        with self.engine.begin() as c:
            c.execute(delete(chunks).where(chunks.c.doc_id == doc_id))
            if items:
                c.execute(insert(chunks), [{"doc_id": doc_id, "idx": i, "model": model, "text": t, "vec": v}
                                           for i, (t, v) in enumerate(items)])

    def all_chunks(self, model: str) -> list[tuple[int, str, bytes]]:
        mine = self._mine()
        with self.engine.connect() as c:
            return [(r[0], r[1], bytes(r[2])) for r in c.execute(
                select(chunks.c.doc_id, chunks.c.text, chunks.c.vec).where(chunks.c.model == model))
                if mine is None or r[0] in mine]

    def chunked_doc_ids(self, model: str) -> set[int]:
        with self.engine.connect() as c:
            ids = {r[0] for r in c.execute(select(chunks.c.doc_id).where(chunks.c.model == model).distinct())}
        mine = self._mine()
        return ids if mine is None else ids & mine

    # ------------------------------------------------------------------ key points (AI summary of a file)
    def get_summary(self, doc_id: int, lang: str) -> str | None:
        with self.engine.connect() as c:
            return c.execute(select(summaries.c.text).where(summaries.c.doc_id == doc_id,
                                                            summaries.c.lang == lang)).scalar()

    def set_summary(self, doc_id: int, lang: str, text_: str) -> None:
        with self.engine.begin() as c:
            c.execute(delete(summaries).where(summaries.c.doc_id == doc_id, summaries.c.lang == lang))
            c.execute(insert(summaries).values(doc_id=doc_id, lang=lang, text=text_, at=_now()))

    # ------------------------------------------------------------------ ⭐ saved files
    def toggle_save(self, user_id: int, doc_id: int) -> bool:
        """True = now saved, False = removed."""
        with self.engine.begin() as c:
            hit = c.execute(delete(saved).where(saved.c.user_id == user_id, saved.c.doc_id == doc_id)).rowcount
            if hit:
                return False
            c.execute(insert(saved).values(user_id=user_id, doc_id=doc_id, at=_now()))
            return True

    def is_saved(self, user_id: int, doc_id: int) -> bool:
        with self.engine.connect() as c:
            return c.execute(select(saved.c.doc_id).where(saved.c.user_id == user_id,
                                                          saved.c.doc_id == doc_id)).first() is not None

    def saved_docs(self, user_id: int) -> list[Doc]:
        """Newest version of each saved file (old versions follow their 'replaced by' link), newest saves first."""
        with self.engine.connect() as c:
            ids = [r[0] for r in c.execute(select(saved.c.doc_id).where(saved.c.user_id == user_id)
                                           .order_by(desc(saved.c.at)))]
        out, seen = [], set()
        for i in ids:
            d = self.latest_version(i)
            if d and d.id not in seen:
                seen.add(d.id)
                out.append(d)
        return out

    # ------------------------------------------------------------------ 📩 file requests
    def add_request(self, user_id: int, query: str, branch: str, year: int, section: str) -> bool:
        """False if this student already asked for the same thing in the last 7 days (and it's still open)."""
        q = query[:200].lower()
        since = _now() - timedelta(days=7)
        with self.engine.begin() as c:
            if c.execute(select(requests.c.id).where(requests.c.user_id == user_id, requests.c.query == q, *self._w(requests),
                                                     requests.c.doc_id.is_(None), requests.c.at >= since)).first():
                return False
            c.execute(insert(requests).values(user_id=user_id, query=q, branch=branch or "", year=year or 0,
                                              section=section or "", at=_now(), college_id=self._c))
            return True

    def open_requests(self, days: int = 60) -> list[dict]:
        since = _now() - timedelta(days=days)
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(requests).where(requests.c.doc_id.is_(None), *self._w(requests),
                                                                      requests.c.at >= since)
                                               .order_by(requests.c.at)).mappings()]

    def close_requests(self, ids: list[int], doc_id: int) -> None:
        if ids:
            with self.engine.begin() as c:
                c.execute(update(requests).where(requests.c.id.in_(ids)).values(doc_id=doc_id))

    def doc_exams(self, doc_id: int) -> list[tuple[str, str, str]]:
        """(day, session, subject) read from one timetable, soonest first."""
        with self.engine.connect() as c:
            return [(r[0], r[1], r[2]) for r in c.execute(select(exams.c.day, exams.c.session, exams.c.subject)
                                                          .where(exams.c.doc_id == doc_id).order_by(exams.c.day))]

    # ------------------------------------------------------------------ search log & stats
    def log_search(self, user_id: int, query: str, results: int) -> None:
        with self.engine.begin() as c:
            c.execute(insert(searches).values(user_id=user_id, query=query[:200].lower(), results=results,
                                              college_id=self._c))

    def miss_count(self, query: str) -> int:
        with self.engine.connect() as c:
            return c.execute(select(func.count()).select_from(searches)
                             .where(searches.c.query == query[:200].lower(), searches.c.results == 0,
                                    *self._w(searches))).scalar_one()

    # ------------------------------------------------------------------ exam calendar
    def set_exams(self, doc_id: int, events: list[tuple[str, str, str]]) -> None:
        """Replace the exams read from one file: [(YYYY-MM-DD, FN/AN/'', subject)]."""
        with self.engine.begin() as c:
            c.execute(delete(exams).where(exams.c.doc_id == doc_id))
            if events:
                c.execute(insert(exams), [{"doc_id": doc_id, "day": d, "session": s[:4], "subject": sub[:200]}
                                          for d, s, sub in events])

    def exams_between(self, start: str, end: str) -> list[tuple[Doc, str, str, str]]:
        """(file, day, session, subject) for live files' exams with start <= day <= end, soonest first."""
        live = {d.id: d for d in self.all_docs()}
        with self.engine.connect() as c:
            q = (select(exams.c.doc_id, exams.c.day, exams.c.session, exams.c.subject)
                 .where(exams.c.day >= start, exams.c.day <= end).order_by(exams.c.day, exams.c.session, exams.c.id))
            rows = c.execute(q).all()
        return [(live[r[0]], r[1], r[2], r[3]) for r in rows if r[0] in live]

    # ------------------------------------------------------------------ college bus
    def add_bus_page(self, doc_id: int, file_id: str, posted_by: int, date_read: str, drop_time: str,
                     rows: list[dict]) -> None:
        import json

        with self.engine.begin() as c:
            c.execute(delete(bus_pages).where(bus_pages.c.doc_id == doc_id))
            c.execute(insert(bus_pages).values(doc_id=doc_id, file_id=file_id, posted_by=posted_by, uploaded_at=_now(),
                                               date_read=date_read, drop_time=drop_time, rows=json.dumps(rows),
                                               status="pending", college_id=self._c))

    def bus_pages(self, statuses: tuple[str, ...] = ("pending",)) -> list[dict]:
        import json

        with self.engine.connect() as c:
            q = select(bus_pages).where(bus_pages.c.status.in_(statuses), *self._w(bus_pages)).order_by(bus_pages.c.doc_id)
            out = []
            for r in c.execute(q).mappings():
                d = dict(r)
                d["rows"] = json.loads(d["rows"] or "[]")
                out.append(d)
        return out

    def set_bus_page_status(self, doc_ids: list[int], status: str) -> None:
        with self.engine.begin() as c:
            c.execute(update(bus_pages).where(bus_pages.c.doc_id.in_(doc_ids)).values(status=status))

    def bus_posters(self, since: datetime) -> set[int]:
        with self.engine.connect() as c:
            return {r[0] for r in c.execute(select(bus_pages.c.posted_by).where(bus_pages.c.uploaded_at >= since,
                                                                                *self._w(bus_pages)))}

    def save_bus_rows(self, day: str, rows: list[dict]) -> None:
        import json

        with self.engine.begin() as c:
            for r in rows:
                c.execute(delete(bus_rows).where(bus_rows.c.day == day, bus_rows.c.sno == r["sno"],
                                                 bus_rows.c.college_id == self._c))
                c.execute(insert(bus_rows).values(day=day, sno=r["sno"], bus=r["bus"], destination=r["destination"],
                                                  college_id=self._c,
                                                  stops="|".join(r["stops"]), file_id=r.get("file_id", ""),
                                                  box=json.dumps(r.get("box") or []), drop_time=r.get("drop_time", "")))

    def bus_rows(self, day: str) -> list[dict]:
        return self.bus_rows_between(day, day)

    def bus_rows_between(self, start: str, end: str) -> list[dict]:
        import json

        with self.engine.connect() as c:
            q = select(bus_rows).where(bus_rows.c.day >= start, bus_rows.c.day <= end,
                                       bus_rows.c.college_id == self._c).order_by(bus_rows.c.day,
                                                                                               bus_rows.c.sno)
            out = []
            for r in c.execute(q).mappings():
                d = dict(r)
                d["stops"] = [x for x in d["stops"].split("|") if x]
                d["box"] = json.loads(d["box"] or "[]")
                d.pop("college_id", None)
                out.append(d)
        return out

    def bus_sent_get(self, user_id: int, day: str) -> str | None:
        with self.engine.connect() as c:
            return c.execute(select(bus_sent.c.buses).where(bus_sent.c.user_id == user_id,
                                                           bus_sent.c.day == day)).scalar()

    def bus_sent_before(self, day: str) -> dict[int, str]:
        """Each person's buses on the last day before `day` they were told (for 'changed since yesterday')."""
        with self.engine.connect() as c:
            rows = c.execute(select(bus_sent.c.user_id, bus_sent.c.day, bus_sent.c.buses)
                             .where(bus_sent.c.day < day, *self._w(bus_sent)).order_by(bus_sent.c.day)).all()
        return {r[0]: r[2] for r in rows}

    def bus_sent_on(self, day: str) -> dict[int, str]:
        with self.engine.connect() as c:
            return {r[0]: r[1] for r in c.execute(select(bus_sent.c.user_id, bus_sent.c.buses)
                                                  .where(bus_sent.c.day == day, *self._w(bus_sent)))}

    def bus_sent_set(self, items: list[tuple[int, str, str]]) -> None:
        with self.engine.begin() as c:
            for uid, day, buses in items:
                c.execute(delete(bus_sent).where(bus_sent.c.user_id == uid, bus_sent.c.day == day))
                c.execute(insert(bus_sent).values(user_id=uid, day=day, buses=buses, college_id=self._c))

    # ------------------------------------------------------------------ v4: colleges and the platform
    def colleges(self) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(colleges).order_by(colleges.c.id)).mappings()]

    def college(self, college_id: int) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(colleges).where(colleges.c.id == college_id)).mappings().first()
        return dict(r) if r else None

    def add_college(self, name: str, by: int, ai_limit: int = 300) -> int:
        with self.engine.begin() as c:
            res = c.execute(insert(colleges).values(name=name.strip()[:120], created_by=by, created_at=_now(),
                                                    ai_limit=ai_limit))
            return int(res.inserted_primary_key[0])

    def update_college(self, college_id: int, **fields) -> bool:
        allowed = {k: v for k, v in fields.items() if k in ("name", "paused", "ai_limit")}
        with self.engine.begin() as c:
            return bool(allowed) and c.execute(update(colleges).where(colleges.c.id == college_id)
                                               .values(**allowed)).rowcount > 0

    def college_of(self, user_id: int) -> int:
        """The college a person belongs to (0 = not joined yet)."""
        with self.engine.connect() as c:
            v = c.execute(select(users.c.college_id).where(users.c.user_id == user_id)).scalar()
        return int(v or 0)

    def set_college_of(self, user_id: int, college_id: int) -> None:
        with self.engine.begin() as c:
            if not c.execute(select(users.c.user_id).where(users.c.user_id == user_id)).first():
                c.execute(insert(users).values(user_id=user_id, college_id=college_id))
            else:
                c.execute(update(users).where(users.c.user_id == user_id).values(college_id=college_id))

    def leave_college(self, user_id: int) -> None:
        """/remove: out of their college (role, class and alerts cleared; their ID too, so it can't be misused)."""
        with self.engine.begin() as c:
            c.execute(delete(roles).where(roles.c.user_id == user_id))
            c.execute(delete(subs).where(subs.c.user_id == user_id))
            c.execute(update(users).where(users.c.user_id == user_id)
                      .values(college_id=0, branch="", year=0, section="", student_id="", graduated=False))

    def promote(self, last_year: int) -> tuple[int, int]:
        """/promote: every student of this college goes up a year; past `last_year` they graduate.
        Returns (moved up, graduated)."""
        moved = done = 0
        with self.engine.begin() as c:
            rows = c.execute(select(users.c.user_id, users.c.year).where(
                users.c.year > 0, users.c.graduated.is_(False), *self._w(users))).all()
            staff = {r[0] for r in c.execute(select(roles.c.user_id).where(*self._w(roles)))}
            for uid, year in rows:
                if uid in staff:
                    continue
                if year >= last_year:
                    c.execute(update(users).where(users.c.user_id == uid).values(graduated=True, muted=True))
                    done += 1
                else:
                    c.execute(update(users).where(users.c.user_id == uid).values(year=year + 1))
                    moved += 1
        return moved, done

    def platform_admins(self) -> dict[int, dict]:
        with self.engine.connect() as c:
            return {r["user_id"]: dict(r) for r in c.execute(select(platform)).mappings()}

    def add_platform_admin(self, user_id: int, name: str, by: int) -> None:
        with self.engine.begin() as c:
            c.execute(delete(platform).where(platform.c.user_id == user_id))
            c.execute(insert(platform).values(user_id=user_id, role="trusted", name=name[:100], added_by=by))

    def remove_platform_admin(self, user_id: int) -> bool:
        with self.engine.begin() as c:
            return c.execute(delete(platform).where(platform.c.user_id == user_id)).rowcount > 0

    def ai_used(self, college_id: int, day: str) -> int:
        with self.engine.connect() as c:
            return int(c.execute(select(ai_usage.c.n).where(ai_usage.c.college_id == college_id,
                                                            ai_usage.c.day == day)).scalar() or 0)

    def ai_take(self, college_id: int, day: str, limit: int) -> bool:
        """Count one AI question for the college today; False (and nothing counted) when the limit is reached."""
        with self.engine.begin() as c:
            n = c.execute(select(ai_usage.c.n).where(ai_usage.c.college_id == college_id,
                                                     ai_usage.c.day == day)).scalar()
            if n is None:
                if limit <= 0:
                    return False
                c.execute(insert(ai_usage).values(college_id=college_id, day=day, n=1))
                return True
            if n >= limit:
                return False
            c.execute(update(ai_usage).where(ai_usage.c.college_id == college_id, ai_usage.c.day == day)
                      .values(n=ai_usage.c.n + 1))
            return True

    def add_college_request(self, user_id: int, college: str, name: str, title: str) -> int:
        with self.engine.begin() as c:
            res = c.execute(insert(college_requests).values(user_id=user_id, college=college[:120], name=name[:100],
                                                            title=title[:40], at=_now()))
            return int(res.inserted_primary_key[0])

    def college_request(self, rid: int) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(college_requests).where(college_requests.c.id == rid)).mappings().first()
        return dict(r) if r else None

    def open_college_requests(self) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(college_requests).where(college_requests.c.status == "open")
                                               .order_by(college_requests.c.id)).mappings()]

    def close_college_request(self, rid: int, status: str, by: int) -> bool:
        with self.engine.begin() as c:
            return c.execute(update(college_requests).where(college_requests.c.id == rid,
                                                            college_requests.c.status == "open")
                             .values(status=status, handled_by=by)).rowcount > 0

    def college_numbers(self, college_id: int, since: datetime) -> dict:
        """For the /colleges dashboard."""
        with self.engine.connect() as c:
            people = c.execute(select(func.count()).select_from(users).where(users.c.college_id == college_id)
                               ).scalar_one()
            staff = c.execute(select(func.count()).select_from(roles).where(roles.c.college_id == college_id)
                              ).scalar_one()
            files = c.execute(select(func.count()).select_from(docs).where(docs.c.college_id == college_id,
                                                                           docs.c.deleted.is_(False))).scalar_one()
            found = c.execute(select(func.count()).select_from(searches).where(searches.c.college_id == college_id,
                                                                               searches.c.at >= since)).scalar_one()
        return {"people": int(people), "staff": int(staff), "files": int(files), "searches_7d": int(found)}

    # ------------------------------------------------------------------ weekly numbers + backup
    def missing_since(self, since: datetime, user_ids: set[int] | None = None, limit: int = 5) -> list[tuple[str, int]]:
        with self.engine.connect() as c:
            q = select(searches.c.query, searches.c.user_id).where(searches.c.results == 0, searches.c.at >= since,
                                                                   *self._w(searches))
            rows = c.execute(q).all()
        from collections import Counter

        n = Counter(r[0] for r in rows if user_ids is None or r[1] in user_ids)
        return n.most_common(limit)

    def joined_since(self) -> dict[int, datetime]:
        """user id -> when they joined (for 'new this week')."""
        with self.engine.connect() as c:
            return {r[0]: r[1] for r in c.execute(select(users.c.user_id, users.c.joined_at).where(*self._w(users)))}

    def backup(self) -> bytes:
        """Every table as gzipped JSON (for the nightly backup). Small: files stay on Telegram."""
        import base64
        import gzip
        import json

        out: dict = {"format": "campusbot-backup", "version": 1, "made_at": _now().isoformat(), "tables": {}}
        with self.engine.connect() as c:
            for table in meta.sorted_tables:
                rows = []
                for r in c.execute(select(table)).mappings():
                    row = {}
                    for k, v in r.items():
                        if isinstance(v, datetime):
                            v = {"$dt": v.isoformat()}
                        elif isinstance(v, (bytes, memoryview)):
                            v = {"$b64": base64.b64encode(bytes(v)).decode()}
                        row[k] = v
                    rows.append(row)
                out["tables"][table.name] = rows
        return gzip.compress(json.dumps(out, ensure_ascii=False).encode())

    def restore(self, data: bytes, force: bool = False) -> dict[str, int]:
        """Load a backup into this database. Refuses a database that already has files unless force=True."""
        import base64
        import gzip
        import json

        dump = json.loads(gzip.decompress(data))
        if dump.get("format") != "campusbot-backup":
            raise ValueError("not a CampusBot backup file")
        with self.engine.connect() as c:
            has = c.execute(select(func.count()).select_from(docs)).scalar_one()
        if has and not force:
            raise ValueError(f"this database already has {has} file(s); use --force to replace everything")
        counts = {}
        with self.engine.begin() as c:
            for table in reversed(meta.sorted_tables):
                c.execute(delete(table))
            for table in meta.sorted_tables:
                rows = []
                for r in dump["tables"].get(table.name, []):
                    row = {"college_id": 1} if "college_id" in table.c and "college_id" not in r else {}  # pre-v4
                    for k, v in r.items():
                        if k not in table.c:
                            continue
                        if isinstance(v, dict) and "$dt" in v:
                            v = datetime.fromisoformat(v["$dt"])
                        elif isinstance(v, dict) and "$b64" in v:
                            v = base64.b64decode(v["$b64"])
                        row[k] = v
                    rows.append(row)
                if rows:
                    c.execute(insert(table), rows)
                counts[table.name] = len(rows)
            if self.engine.dialect.name == "postgresql":  # keep auto-numbering after the restored ids
                for table in meta.sorted_tables:
                    pk = [col for col in table.primary_key.columns]
                    if len(pk) == 1 and isinstance(pk[0].type, Integer) and pk[0].autoincrement is True:
                        c.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', '{pk[0].name}'), "
                                       f"COALESCE((SELECT MAX({pk[0].name}) FROM {table.name}), 0) + 1, false)"))
        self._migrate()  # a backup from before v4 has no colleges yet: the first college comes back
        self.invalidate()
        return counts

    def missing_searches(self, limit: int = 10) -> list[tuple[str, int]]:
        """Most common searches that found nothing: what students want but can't find."""
        with self.engine.connect() as c:
            q = (select(searches.c.query, func.count().label("n")).where(searches.c.results == 0, *self._w(searches))
                 .group_by(searches.c.query).order_by(desc("n")).limit(limit))
            return [(r[0], r[1]) for r in c.execute(q)]

    def stats(self) -> dict:
        with self.engine.connect() as c:
            n_users = c.execute(select(func.count()).select_from(users).where(*self._w(users))).scalar_one()
            n_active = c.execute(select(func.count()).select_from(users)
                                 .where(users.c.blocked_bot.is_(False), *self._w(users))).scalar_one()
            n_searches = c.execute(select(func.count()).select_from(searches).where(*self._w(searches))).scalar_one()
            n_downloads = c.execute(select(func.coalesce(func.sum(docs.c.downloads), 0))
                                    .where(*self._w(docs))).scalar_one()
            top = c.execute(select(docs.c.id, docs.c.title, docs.c.downloads).where(docs.c.deleted.is_(False), *self._wd())
                            .order_by(desc(docs.c.downloads)).limit(5)).all()
        live = self.all_docs()
        by_cat: dict[str, int] = {}
        for d in live:
            by_cat[d.category] = by_cat.get(d.category, 0) + 1
        return {"users": n_users, "active_users": n_active, "files": len(live), "searches": n_searches,
                "downloads": int(n_downloads), "by_category": by_cat,
                "top": [(r[0], r[1], r[2]) for r in top]}

    # ------------------------------------------------------------------ v4.1 class roster
    def roster_add(self, rows: list[tuple[str, str]], dept: str, year: int, section: str, by: int,
                   replace: bool = False) -> int:
        """Save (student ID, name) rows for one class; replace=True drops the class's old list first (joined
        students keep their link). An ID already in another class moves to this one. Returns how many saved."""
        n = 0
        with self.engine.begin() as c:
            linked = {}
            if replace:
                q = select(roster.c.student_id, roster.c.user_id).where(
                    roster.c.college_id == self._c, roster.c.dept == dept, roster.c.year == year,
                    roster.c.section == section)
                linked = {r[0]: r[1] for r in c.execute(q)}
                c.execute(delete(roster).where(roster.c.college_id == self._c, roster.c.dept == dept,
                                               roster.c.year == year, roster.c.section == section))
            for sid, name in rows:
                sid = sid.strip().upper()
                if not sid:
                    continue
                old = c.execute(select(roster.c.user_id).where(roster.c.college_id == self._c,
                                                                roster.c.student_id == sid)).first()
                uid = linked.get(sid) or (old[0] if old else None)
                c.execute(delete(roster).where(roster.c.college_id == self._c, roster.c.student_id == sid))
                c.execute(insert(roster).values(college_id=self._c, student_id=sid, dept=dept, year=year,
                                                section=section, name=(name or "").strip()[:100], user_id=uid,
                                                added_by=by))
                n += 1
        return n

    def roster_remove(self, sid: str) -> bool:
        with self.engine.begin() as c:
            return c.execute(delete(roster).where(roster.c.college_id == self._c,
                                                  roster.c.student_id == sid.strip().upper())).rowcount > 0

    def roster_entry(self, sid: str) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(roster).where(roster.c.college_id == self._c,
                                               roster.c.student_id == sid.strip().upper())).first()
        return dict(r._mapping) if r else None

    def roster_of(self, dept: str, year: int, section: str) -> list[dict]:
        with self.engine.connect() as c:
            q = select(roster).where(roster.c.college_id == self._c, roster.c.dept == dept, roster.c.year == year,
                                     roster.c.section == section).order_by(roster.c.student_id)
            return [dict(r._mapping) for r in c.execute(q)]

    def roster_classes(self) -> set[tuple[str, int, str]]:
        """Classes that have a list (only those are locked to their list)."""
        with self.engine.connect() as c:
            q = select(roster.c.dept, roster.c.year, roster.c.section).where(roster.c.college_id == self._c).distinct()
            return {(r[0], r[1], r[2]) for r in c.execute(q)}

    def roster_link(self, sid: str, user_id: int | None) -> None:
        """Tie an ID on the list to the Telegram account that joined with it (None = untie)."""
        with self.engine.begin() as c:
            if user_id is not None:  # one account, one ID
                c.execute(update(roster).where(roster.c.college_id == self._c, roster.c.user_id == user_id)
                          .values(user_id=None))
            c.execute(update(roster).where(roster.c.college_id == self._c, roster.c.student_id == sid.strip().upper())
                      .values(user_id=user_id))

    # ------------------------------------------------------------------ v4.1 fees
    def fee_get(self, fee: str, user_id: int) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(fees).where(fees.c.college_id == self._c, fees.c.fee == fee,
                                             fees.c.user_id == user_id)).first()
        return dict(r._mapping) if r else None

    def fee_set(self, fee: str, user_id: int, by: int = 0, **fields) -> None:
        fields = {k: v for k, v in fields.items() if k in ("status", "remind_after", "claimed_at", "proof")}
        with self.engine.begin() as c:
            where = (fees.c.college_id == self._c, fees.c.fee == fee, fees.c.user_id == user_id)
            if c.execute(select(fees.c.user_id).where(*where)).first():
                c.execute(update(fees).where(*where).values(updated_at=_now(), updated_by=by, **fields))
            else:
                c.execute(insert(fees).values(college_id=self._c, fee=fee, user_id=user_id, updated_at=_now(),
                                              updated_by=by, **fields))

    def fee_rows(self, fee: str) -> dict[int, dict]:
        with self.engine.connect() as c:
            q = select(fees).where(fees.c.college_id == self._c, fees.c.fee == fee)
            return {r.user_id: dict(r._mapping) for r in c.execute(q)}

