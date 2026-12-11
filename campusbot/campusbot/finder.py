"""The 4-layer search, cheapest first, plus seat lookup by roll number.

  layer 0  learned picks: 3+ different students chose the same file for this exact search
  layer 1  aliases and short forms (admin /alias first, then built-in ones like qb, pyq, dbms)
  layer 2  fuzzy word matching (typos, unit/sem spellings, text inside files)
  layer 3  meaning search with embeddings (only when 1-2 are not confident)
  layer 4  an LLM looks at the top candidates (only when 1-3 are not confident)

Outcomes:
  exact      one clear winner: the only file with every word in its NAME is sent straight away
             (files that only have the words inside them come with a 'see N more' button)
  list       two or more files have every word in their name: all of them, with a 'Send all' button
  maybe      not sure: "Did you mean...?" with 2-3 choices
  none       nothing: "not uploaded yet", logged for admins
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from .ai import AI
from .config import Settings
from .search import Searcher, normalize, profile_fit
from .semantic import SemanticIndex
from .store import Doc, Profile, Store

log = logging.getLogger(__name__)

# thresholds (tuned so that the bot asks rather than sends the wrong file)
EXACT_STRENGTH = 0.75  # top lexical score / perfect score
EXACT_MARGIN = 3.0  # top must beat the second by this much to be sent straight away
SEM_SURE = 0.72  # cosine similarity that counts as a clear meaning match
SEM_MIN = 0.45  # below this a file is not a candidate at all
SEM_GAP = 0.05
AUTO_HIDE = ("tt", "circular", "seating")  # dated files: after N days they leave search (still in the menu)
AUTO_HIDE_DAYS = 60


@dataclass
class Found:
    kind: str  # exact | list | maybe | none
    docs: list[Doc] = field(default_factory=list)
    layer: int = 0
    note: str = ""  # e.g. "Showing results for 'computer design question bank'"
    older: bool = False  # nothing current matched; these are old timetables/circulars/seating plans


# --------------------------------------------------------------------------- seating lookup

ROLL_RE = re.compile(r"\b(\d{2}[A-Z0-9]{6,10})\b", re.I)
ROOM_RE = re.compile(r"\b(room|hall|class\s*room|classroom|lab|block|venue|r\.?\s?no)\b\.?\s*(no\.?)?\s*[:#\-]?\s*([A-Z]?[-\w/]{1,10})", re.I)
SEAT_RE = re.compile(r"\b(seat|bench)\s*(no\.?)?\s*[:#\-]?\s*([\w-]{1,6})", re.I)


def find_roll(text: str) -> str | None:
    """A roll number like 21A91A0501 or 22B81A05C3 (2 digits, letters and digits, 8-12 characters)."""
    for m in ROLL_RE.finditer(text or ""):
        tok = m.group(1).upper()
        if 8 <= len(tok) <= 12 and sum(ch.isdigit() for ch in tok) >= 4 and not tok.isdigit():
            return tok
    return None


@dataclass
class SeatHit:
    doc: Doc
    room: str
    seat: str
    line: str
    row: str = ""
    day: date | None = None  # the exam date read from the plan ("DATE: 30.11.2026 FN")
    session: str = ""  # FN / AN

    @property
    def where(self) -> str:
        return " · ".join(x for x in (self.room, self.row, f"Seat {self.seat}" if self.seat else "") if x)

    @property
    def when(self) -> str:
        if not self.day:
            return ""
        return self.day.strftime("%a %d %b %Y").replace(" 0", " ") + (f" · {self.session}" if self.session else "")


# "HALL NO - LECTURE HALL 6", "Room No: 204", "Venue : Seminar Hall"
NAMED_ROOM_RE = re.compile(r"\b(?:hall|room|venue|class\s*room)\s*(?:no\.?|number)?\s*[:\-–]\s*"
                           r"([A-Z][\w\-/]*(?:[ ][\w\-/]+){0,4}?)(?=\s{2,}|\s*$|\s+(?:date|total|time|session)\b)", re.I)
LABEL_RE = re.compile(r"\[([^\]]{1,60})\]")


def _in_range(roll: str, lo: str, hi: str) -> bool:
    hi = hi.upper()
    lo = lo.upper()
    if len(hi) < len(lo):  # "21A91A0501 - 0560" -> hi = "21A91A0560"
        hi = lo[: len(lo) - len(hi)] + hi
    if len(lo) != len(roll) or len(hi) != len(roll):
        return False
    common = 0
    while common < len(lo) and lo[common] == hi[common]:
        common += 1
    return roll[:common] == lo[:common] and lo <= roll <= hi  # digits sort before letters, like JNTU numbering


RANGE_RE = re.compile(r"\b(\d{2}[A-Z0-9]{6,10})\s*(?:-|–|—|to|TO|To)\s*(\w{2,12})\b")


def _room_name(line: str) -> str:
    """'HALL NO - LECTURE HALL 6' -> 'Lecture Hall 6'; 'ROOM 204' -> 'Room 204'; '' when the line names no room."""
    m = NAMED_ROOM_RE.search(line)
    if m:
        name = re.sub(r"\s+", " ", m.group(1)).strip()
        if any(ch.isdigit() for ch in name) or len(name) > 3:
            return name.title() if name.isupper() else name
    m = ROOM_RE.search(line)
    if m and m.group(3).lower() not in ("no", "number", "lecture", "seminar"):
        return f"{m.group(1).title()} {m.group(3)}".replace("R.No", "Room").replace("Rno", "Room")
    return ""


def _room_near(lines: list[str], i: int) -> str:
    for j in range(i, max(-1, i - 80), -1):  # this line, then the nearest heading above
        name = _room_name(lines[j])
        if name:
            return name
    return ""


MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
NUM_DATE_RE = re.compile(r"(?<![\d.])(\d{1,2})\s*[./-]\s*(\d{1,2})(?:\s*[./-]\s*(\d{4}|\d{2}))?(?![\d])")
NAME_DATE_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s.-]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
                          r"(?:[\s,.-]*(\d{4}))?", re.I)
SESSION_RE = re.compile(r"\b(FN|AN|forenoon|afternoon|morning|evening)\b", re.I)


def _make_date(d: int, m: int, y: int | None, today: date) -> date | None:
    if y is not None and y < 100:
        y += 2000
    try:
        if y is None:  # "30.11": this year, unless that is more than 6 months ahead (then it was last year)
            out = date(today.year, m, d)
            return date(today.year - 1, m, d) if (out - today).days > 183 else out
        return date(y, m, d)
    except ValueError:
        return None


def parse_date(text: str, today: date | None = None) -> date | None:
    """'DATE: 30.11.2026 FN' / '3/12/2026' / '30 Nov 2026' / '1st December' -> a date (day first, Indian style)."""
    today = today or local_today()
    m = NAME_DATE_RE.search(text or "")
    if m:
        return _make_date(int(m.group(1)), MONTHS[m.group(2).lower()[:3]], int(m.group(3)) if m.group(3) else None,
                          today)
    for m in NUM_DATE_RE.finditer(text or ""):
        got = _make_date(int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None, today)
        if got:
            return got
    return None


def local_today() -> date:
    from .store import LOCAL_TZ

    return datetime.now(LOCAL_TZ).date()


def _session(line: str) -> str:
    m = SESSION_RE.search(line or "")
    if not m:
        return ""
    w = m.group(1).lower()
    return "FN" if w in ("fn", "forenoon", "morning") else "AN"


def _date_near(lines: list[str], i: int, title: str, today: date) -> tuple[date | None, str]:
    """The exam date for line i: a 'DATE: …' line at or above it (nearest), else a date in the file title."""
    for j in range(i, max(-1, i - 80), -1):
        m = re.search(r"\bdate\b|\bexam(?:ination)?s?\s+on\b", lines[j], re.I)
        if m:
            day = parse_date(lines[j][m.end():], today)  # read only what follows "DATE", not table numbers
            if day:
                return day, _session(lines[j][m.end():])
    return parse_date(title, today), _session(title)


def seat_lookup_all(roll: str, docs: list[Doc], today: date | None = None) -> list[SeatHit]:
    """Every place the roll number appears in seating plans: one hit per file per exam day."""
    today = today or local_today()
    roll = roll.upper()
    seating = [d for d in docs if d.category == "seating" and d.body]
    pool = seating or [d for d in docs if d.body]
    exact = re.compile(rf"(?<![A-Z0-9]){re.escape(roll)}(?![A-Z0-9])")
    hits: list[SeatHit] = []
    for d in pool:
        lines = d.body.splitlines()
        seen_days: set = set()
        for i, line in enumerate(lines):
            up = line.upper()
            hit = exact.search(up)
            label = LABEL_RE.match(line[hit.end():].lstrip()) if hit else None
            matched = bool(hit) or any(_in_range(roll, m.group(1), m.group(2)) for m in RANGE_RE.finditer(up))
            if not matched:
                continue
            day, session = _date_near(lines, i, d.title, today)
            if (day, session) in seen_days:
                continue
            seen_days.add((day, session))
            if label:  # a labelled seating table: "[Row 5, Seat 34]"
                parts = [x.strip() for x in label.group(1).split(",")]
                seat = next((x[5:] for x in parts if x.lower().startswith("seat ")), "")
                row = next((x for x in parts if not x.lower().startswith("seat ")), "")
                hits.append(SeatHit(d, _room_near(lines, i), seat, f"{roll} [{label.group(1)}]", row, day, session))
            else:
                seat_m = SEAT_RE.search(line)
                hits.append(SeatHit(d, _room_near(lines, i), seat_m.group(3) if seat_m else "", line.strip()[:200],
                                    "", day, session))
    return hits


def seat_lookup(roll: str, docs: list[Doc], today: date | None = None) -> list[SeatHit]:
    """The seats that still matter: today's and upcoming exams (soonest first). Finished exams are never shown.
    Plans with no date we can read come after (newest upload first), but only when no dated plan is coming up."""
    today = today or local_today()
    hits = seat_lookup_all(roll, docs, today)
    upcoming = sorted((h for h in hits if h.day and h.day >= today), key=lambda h: (h.day, h.session != "FN"))
    if upcoming:
        return upcoming[:4]
    return [h for h in hits if not h.day][:3]


def last_past_seat(roll: str, docs: list[Doc], today: date | None = None) -> SeatHit | None:
    """The most recent finished exam the roll number was seated for (to say 'that one is over')."""
    today = today or local_today()
    past = [h for h in seat_lookup_all(roll, docs, today) if h.day and h.day < today]
    return max(past, key=lambda h: h.day) if past else None


# --------------------------------------------------------------------------- the finder


def _unique(docs: list[Doc]) -> list[Doc]:
    seen, out = set(), []
    for d in docs:
        if d.id not in seen:
            seen.add(d.id)
            out.append(d)
    return out


RERANK_PROMPT = """You help college students find files in their college library bot.
The student typed a short, maybe messy search (it may mix English and Telugu, use short forms, or have typos).
You get the search and a numbered list of candidate files. Decide which file the student most likely wants.
Reply ONLY with JSON: {"pick": <number or null>, "also": [<other plausible numbers>], "rewrite": "<the search rewritten in clear English with short forms expanded, or empty>"}
Use null for pick if none of the files fits. Never invent files."""

REWRITE_PROMPT = """You help college students search their college library bot. Rewrite the student's search into
clear English keywords: expand short forms (qb = question bank, pyq = previous question papers, tt = timetable),
drop filler words, translate Telugu/Hindi words. Reply ONLY with JSON: {"rewrite": "<keywords>"}"""


class Finder:
    def __init__(self, settings: Settings, store: Store, ai: AI):
        self.s, self.store, self.ai = settings, store, ai
        self.lexical = Searcher(settings.categories, settings.branches)
        self.semantic = SemanticIndex(store, ai, settings.categories)
        self._aliases: dict[str, str] = {}
        self._learned: dict[str, list[int]] = {}
        self._hide_days = AUTO_HIDE_DAYS
        self._cache_version = -1

    # cached admin aliases + learned picks (refresh when the database changes)
    def _refresh(self) -> None:
        if self._cache_version != self.store.version:
            self._aliases = {normalize(k): v for k, v in self.store.aliases().items()}
            self._learned = self.store.learned()
            try:
                self._hide_days = int(self.store.get_setting("autohide_days", AUTO_HIDE_DAYS) or 0)
            except (TypeError, ValueError):
                self._hide_days = AUTO_HIDE_DAYS
            self._cache_version = self.store.version

    @property
    def hide_days(self) -> int:
        self._refresh()
        return self._hide_days

    def is_old(self, d: Doc, now: datetime | None = None) -> bool:
        """Timetables, circulars and seating plans older than the auto-hide limit leave search (0 = never)."""
        if not self._hide_days or d.category not in AUTO_HIDE or d.created_at is None:
            return False
        now = now or datetime.now(d.created_at.tzinfo)
        return (now - d.created_at).days > self._hide_days

    def _split(self) -> tuple[list[Doc], list[Doc]]:
        """(current files, auto-hidden old files). Cached, so the search index isn't rebuilt on every search."""
        everything = self.store.all_docs()
        key = (id(everything), self._hide_days, date.today())
        if getattr(self, "_split_key", None) != key:
            now = datetime.now(everything[0].created_at.tzinfo) if everything and everything[0].created_at else None
            self._split_cache = ([d for d in everything if not self.is_old(d, now)],
                                 [d for d in everything if self.is_old(d, now)])
            self._old_searcher = Searcher(self.s.categories, self.s.branches)
            self._split_key = key
        return self._split_cache

    @staticmethod
    def decide(r) -> tuple[str, list[Doc]]:
        """exact = send one file now; list = show all. A file is sent straight away only when it is the one file
        whose NAME (title, file name or tags) has every word; two or more such files always give the full list."""
        named = [d for d in r.full if d.id in r.named]
        rest = [d for d in r.full if d.id not in r.named]
        if len(named) == 1:
            return "exact", named + rest
        if len(named) >= 2:
            return "list", named + rest
        if len(r.full) == 1:
            return "exact", r.full  # the only file that has the words (inside it)
        top = r.full[0]
        second = r.full[1].score if len(r.full) > 1 else 0.0
        if r.strength(top) >= EXACT_STRENGTH and top.score - second >= EXACT_MARGIN:
            return "exact", r.full
        return "list", r.full

    @property
    def aliases(self) -> dict[str, str]:
        self._refresh()
        return self._aliases

    def find(self, query: str, profile: Profile | None = None, use_ai: bool = True) -> Found:
        self._refresh()
        docs, old = self._split()
        if not docs and not old:
            return Found("none")
        qn = normalize(query)

        # layer 0: what students taught the bot
        pinned = [d for i in self._learned.get(qn, []) for d in docs if d.id == i]
        if pinned:
            return Found("exact" if len(pinned) == 1 else "list", pinned, 0)

        # layers 1-2: aliases + fuzzy words
        r = self.lexical.rank(docs, query, self._aliases, profile) if docs else None
        if r and r.full:
            kind, found = self.decide(r)
            return Found(kind, found, 2)
        if old:  # nothing current: an old timetable / circular / seating plan may be what they mean
            ro = self._old_searcher.rank(old, query, self._aliases, profile)
            if ro.full:
                return Found("list", ro.full, 2, older=True)
        if r is None:
            return Found("none")

        if not use_ai or not self.ai.enabled:
            if r.partial:
                return Found("maybe", r.partial[:3], 2)
            return Found("none")

        # layer 3: meaning search
        sem = [(i, s) for i, s in self.semantic.search(query, k=8) if s >= SEM_MIN]
        by_id = {d.id: d for d in docs}
        candidates: list[Doc] = []
        for i, s in sem:
            if i in by_id:
                d = by_id[i]
                fit = profile_fit(d, profile, self.lexical.branches)
                d.score = round(s + (0.03 if fit > 0 else -0.08 if fit < 0 else 0.0), 3)
                candidates.append(d)
        candidates.sort(key=lambda d: -d.score)
        if candidates:
            best = candidates[0].score
            nxt = candidates[1].score if len(candidates) > 1 else 0.0
            if best >= SEM_SURE and best - nxt >= SEM_GAP:
                return Found("maybe", candidates[:3], 3)

        # layer 4: ask an LLM to pick among the candidates (or to rewrite the search)
        pool = _unique(candidates[:4] + r.partial[:3])[:5]
        if pool:
            choice = self._llm_pick(query, pool)
            if choice:
                return choice
        else:
            rewritten = self._llm_rewrite(query)
            if rewritten and normalize(rewritten) != qn:
                r2 = self.lexical.rank(docs, rewritten, self._aliases, profile)
                if r2.full or r2.partial:
                    return Found("maybe", (r2.full or r2.partial)[:3], 4,
                                 f"Showing results for “{rewritten}”")
        if candidates or r.partial:
            return Found("maybe", _unique(candidates[:3] + r.partial[:3])[:3], 3)
        return Found("none")

    def _describe(self, i: int, d: Doc) -> str:
        cat = self.s.category(d.category)
        return f"{i}. {d.title} | {cat.name} | tags: {d.tags or '-'} | {d.date}"

    def _llm_pick(self, query: str, pool: list[Doc]) -> Found | None:
        listing = "\n".join(self._describe(i + 1, d) for i, d in enumerate(pool))
        out = self.ai.chat_json(RERANK_PROMPT, f"Search: {query}\n\nFiles:\n{listing}")
        if not out:
            return None

        def idx(v) -> int | None:
            try:
                n = int(v)
            except (TypeError, ValueError):
                return None
            return n - 1 if 1 <= n <= len(pool) else None

        pick = idx(out.get("pick"))
        also = [i for i in (idx(v) for v in (out.get("also") or []) if not isinstance(v, bool)) if i is not None]
        if pick is None:
            rewrite = str(out.get("rewrite") or "").strip()
            if rewrite and normalize(rewrite) != normalize(query):
                r2 = self.lexical.rank(self.store.all_docs(), rewrite, self._aliases)
                if r2.full:
                    return Found("maybe", r2.full[:3], 4, f"Showing results for “{rewrite}”")
            return None
        order = [pick] + [i for i in also if i != pick]
        return Found("maybe", [pool[i] for i in order][:3], 4)

    def _llm_rewrite(self, query: str) -> str:
        out = self.ai.chat_json(REWRITE_PROMPT, f"Search: {query}")
        return str((out or {}).get("rewrite") or "").strip()[:100]

    # ------------------------------------------------------------------ helpers used by the bot
    def index_new(self, doc: Doc) -> None:
        try:
            self.semantic.ensure([doc])
        except Exception as e:  # noqa: BLE001 - indexing must never break an upload
            log.warning("could not embed #%s: %s", doc.id, e)


def debug_json(found: Found) -> str:  # handy in tests and logs
    return json.dumps({"kind": found.kind, "layer": found.layer, "ids": [d.id for d in found.docs]})
