"""Search that understands how students type: 'cn qb', 'dbms unit 3', 'seating', 'os pyq 2024', typos too."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .config import Category
from .store import Doc

STOPWORDS = {
    "a", "an", "the", "of", "for", "please", "pls", "plz", "send", "pdf", "file", "files", "me", "bro", "sir",
    "madam", "give", "want", "need", "i", "is", "what", "where", "to", "in", "on", "can", "you", "u", "any",
    "anyone", "has", "have", "with", "my", "our", "doc", "document", "share", "kavali", "kavalai", "ivvandi",
    # Tanglish / Tenglish / Hinglish filler words
    "anupu", "anuppu", "anupunga", "venum", "venam", "vendum", "iruka", "irukka", "irukaa", "da", "di", "machi",
    "macha", "pa", "enaku", "kudunga", "kudu", "konjam", "yaaravathu", "pampu", "pampandi", "kaavali", "anna",
    "akka", "chahiye", "bhejo", "bhej", "bhai", "yaar", "kya", "hai", "mujhe", "koi", "dedo", "dijiye",
    "ante", "enti", "emiti", "emi", "cheppu", "cheppandi", "ivvu", "kaavaali", "undi", "unda", "kosam", "gurinchi",
    "nenu", "naaku", "naku", "meeru", "andi", "garu", "enna", "edhu", "idhu", "sollu", "sollunga", "pathi",
    "batao", "bataiye", "matlab", "samjhao", "kaise", "aur", "hain", "wala", "wali", "abhi", "chaiye",
    # the same in native scripts
    "வேண்டும்", "அனுப்பு", "அனுப்புங்கள்", "இருக்கா", "கொடுங்க", "కావాలి", "పంపండి", "పంపు", "ఇవ్వండి",
    "चाहिए", "भेजो", "भेजिए", "दो", "दीजिए", "मुझे", "है",
}

# Native-script words -> English, so a search in Tamil / Telugu / Hindi works even without AI.
NATIVE = {
    "வினா வங்கி": "question bank", "கேள்வி வங்கி": "question bank", "கேள்விகள்": "questions",
    "அட்டவணை": "timetable", "கால அட்டவணை": "timetable", "இருக்கை": "seating", "இருக்கை ஒதுக்கீடு": "seating",
    "குறிப்புகள்": "notes", "பாடத்திட்டம்": "syllabus", "முடிவுகள்": "results", "தேர்வு": "exam",
    "சுற்றறிக்கை": "circular", "விடுமுறை": "holiday", "கட்டணம்": "fee", "முந்தைய வினாத்தாள்": "previous question paper",
    "ప్రశ్న బ్యాంక్": "question bank", "ప్రశ్నలు": "questions", "టైమ్ టేబుల్": "timetable", "టైంటేబుల్": "timetable",
    "సీటింగ్": "seating", "సీటు": "seating", "నోట్స్": "notes", "సిలబస్": "syllabus", "ఫలితాలు": "results",
    "రిజల్ట్స్": "results", "పరీక్ష": "exam", "సెలవులు": "holiday", "ఫీజు": "fee", "పాత ప్రశ్నాపత్రాలు": "previous question paper",
    "प्रश्न बैंक": "question bank", "प्रश्न": "questions", "समय सारणी": "timetable", "टाइम टेबल": "timetable",
    "बैठक व्यवस्था": "seating", "सीटिंग": "seating", "सीट": "seating", "नोट्स": "notes", "पाठ्यक्रम": "syllabus",
    "सिलेबस": "syllabus", "परिणाम": "results", "रिज़ल्ट": "results", "परीक्षा": "exam", "छुट्टी": "holiday",
    "फीस": "fee", "पुराने प्रश्न पत्र": "previous question paper",
}

# Short forms students type -> what appears in titles. Each value is a list of alternative phrases.
SYNONYMS: dict[str, list[str]] = {
    "qb": ["question bank", "important questions"],
    "imp": ["important"],
    "pyq": ["previous", "question paper", "model paper", "old paper"],
    "pyqs": ["previous", "question paper", "model paper"],
    "tt": ["timetable", "time table", "schedule"],
    "timetable": ["time table", "schedule"],
    "sitting": ["seating"],
    "seating": ["sitting", "seat allotment", "hall allotment"],
    "notice": ["circular"],
    "circular": ["notice"],
    "result": ["results", "marks", "grades"],
    "results": ["result", "marks"],
    "lab": ["laboratory", "manual"],
    "ppt": ["slides", "presentation"],
    "notes": ["material", "lecture"],
    "syllabus": ["curriculum", "course structure"],
    # common B.Tech subject short forms
    "dbms": ["database management", "database"],
    "os": ["operating system", "operating systems"],
    "cn": ["computer networks", "computer network"],
    "ds": ["data structures", "data structure"],
    "dsa": ["data structures", "algorithms"],
    "daa": ["design and analysis of algorithms", "algorithms"],
    "se": ["software engineering"],
    "oop": ["object oriented"],
    "oops": ["object oriented"],
    "ml": ["machine learning"],
    "ai": ["artificial intelligence"],
    "dl": ["deep learning"],
    "nlp": ["natural language processing"],
    "cd": ["compiler design"],
    "toc": ["theory of computation", "automata"],
    "flat": ["formal languages", "automata"],
    "coa": ["computer organization", "computer architecture"],
    "co": ["computer organization"],
    "dld": ["digital logic"],
    "de": ["digital electronics"],
    "mfcs": ["mathematical foundations"],
    "ps": ["probability and statistics", "probability"],
    "dm": ["discrete mathematics", "data mining"],
    "cns": ["cryptography", "network security"],
    "cc": ["cloud computing"],
    "iot": ["internet of things"],
    "bda": ["big data"],
    "wt": ["web technologies", "web technology"],
    "fsd": ["full stack"],
    "beee": ["basic electrical"],
    "eg": ["engineering graphics"],
    "em": ["engineering mechanics"],
    "m1": ["mathematics 1", "maths 1", "mathematics i"],
    "m2": ["mathematics 2", "maths 2", "mathematics ii"],
    "maths": ["mathematics"],
    "math": ["mathematics"],
}

_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8"}


def normalize(text: str) -> str:
    """lowercase, unify 'unit 3' / 'unit-3' / 'u3' -> 'unit3', 'sem 5' / '5th sem' -> 'sem5', drop punctuation."""
    t = (text or "").lower().replace("&", " and ").replace("_", " ")
    t = re.sub(r"\b(unit|unt|uint|unti|untt|module|chapter|ch|u)\s*[-:.#]?\s*(\d{1,2}|i{1,3}|iv|v|vi{0,3})\b",
               lambda m: "unit" + _ROMAN.get(m.group(2), m.group(2)), t)
    t = re.sub(r"\b(\d)(?:st|nd|rd|th)?\s*sem(?:ester)?\b", r"sem\1", t)
    t = re.sub(r"\bsem(?:ester)?\s*[-:.#]?\s*(\d|i{1,3}|iv|v|vi{0,3})\b",
               lambda m: "sem" + _ROMAN.get(m.group(1), m.group(1)), t)
    t = re.sub(r"\b(\d)(?:st|nd|rd|th)?\s*(?:yr|year)\b", r"year\1", t)
    t = re.sub(r"\b(cia|cat|iat|ia|internal|model)\s*[-:.#]?\s*(\d|i{1,3})\b",
               lambda m: ("cia" if m.group(1) in ("cia", "ia", "internal") else m.group(1)) + _ROMAN.get(m.group(2), m.group(2)), t)
    t = re.sub(r"[^\w\s\u0900-\u0D7F]", " ", t)  # keep Indian-script vowel signs (they are not \w)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str) -> list[str]:
    return normalize(text).split()


@dataclass
class _Entry:
    doc: Doc
    title: str
    title_tokens: set[str]
    tags: str
    tag_tokens: set[str]
    fname: str
    body: str
    body_tokens: set[str]


def _entry(doc: Doc, cat: Category) -> _Entry:
    title = normalize(doc.title)
    tag_text = normalize(" ".join([doc.tags, cat.key, cat.name, " ".join(cat.words)]))
    fname = normalize(re.sub(r"\.\w{2,4}$", "", doc.file_name or ""))
    body = normalize((doc.body or "")[:12_000])
    return _Entry(doc, title, set(title.split()), tag_text, set(tag_text.split()), fname, body, set(body.split()))


@dataclass
class Ranked:
    """Lexical result (layers 1-2): full = every word matched; partial = some words matched."""

    full: list[Doc]
    partial: list[Doc]
    max_score: float  # score a perfect title match would get
    named: set[int] = field(default_factory=set)  # full matches where every word is in the name/tags, not just inside

    @property
    def top(self) -> Doc | None:
        return (self.full or self.partial or [None])[0]

    def strength(self, d: Doc) -> float:
        return d.score / self.max_score if self.max_score else 0.0


def _year_of_sem(n: int) -> int:
    return (n + 1) // 2


def doc_audience(doc: Doc, branches: set[str]) -> tuple[set[str], set[int], set[str]]:
    """Branches, years and sections a file is tagged for (empty set = everyone)."""
    tags = set(normalize(doc.tags).split())
    b = {t for t in tags if t in branches}
    years = set()
    for t in tags:
        m = re.fullmatch(r"(?:year|y)(\d)", t)
        if m:
            years.add(int(m.group(1)))
        m = re.fullmatch(r"sem(\d)", t)
        if m:
            years.add(_year_of_sem(int(m.group(1))))
    secs = {t[3:] for t in tags if re.fullmatch(r"sec[a-z]", t)}
    return b, years, secs


def profile_fit(doc: Doc, profile, branches: set[str]) -> int:
    """+1 = tagged for this student, 0 = for everyone / unknown, -1 = tagged for someone else."""
    if profile is None or profile.empty:
        return 0
    b, years, secs = doc_audience(doc, branches)
    if (b and profile.branch and profile.branch.lower() not in b) or \
       (years and profile.year and profile.year not in years) or \
       (secs and profile.section and profile.section.lower() not in secs):
        return -1
    return 1 if (b or years or secs) else 0


class Searcher:
    def __init__(self, categories: list[Category], branches: list[str] | None = None):
        self.categories = {c.key: c for c in categories}
        self.branches = {b.lower() for b in (branches or [])}
        self._fallback = categories[-1]
        self._source: list[Doc] | None = None
        self._entries: list[_Entry] = []

    def _index(self, docs: list[Doc]) -> list[_Entry]:
        if docs is not self._source:
            self._entries = [_entry(d, self.categories.get(d.category, self._fallback)) for d in docs]
            self._source = docs
        return self._entries

    @staticmethod
    def query_groups(query: str, aliases: dict[str, str] | None = None) -> list[list[str]]:
        """Each group is one thing the student asked for, with alternative spellings.
        Admin aliases come first and REPLACE the built-in short forms for that word."""
        aliases = aliases or {}
        q = normalize(query)
        for native, english in NATIVE.items():  # Tamil / Telugu / Hindi words -> English
            if native in q:
                q = q.replace(native, f" {english} ")
        q = re.sub(r"\s+", " ", q).strip()
        for key, expansion in aliases.items():  # multi-word aliases: "cd qb" -> "computer design question bank"
            if " " in key and re.search(rf"\b{re.escape(key)}\b", q):
                q = re.sub(rf"\b{re.escape(key)}\b", normalize(expansion), q)
        toks = q.split()
        groups = []
        for tok in toks:
            if tok in STOPWORDS and len(toks) > 1:
                continue
            if tok in aliases:
                alts = [tok, normalize(aliases[tok])]
            else:
                alts = [tok] + [normalize(x) for x in SYNONYMS.get(tok, [])]
            groups.append(list(dict.fromkeys(a for a in alts if a)))
        return groups

    @staticmethod
    def _score_alt(e: _Entry, alt: str) -> float:
        multi = " " in alt
        if (f" {alt} " in f" {e.title} ") if multi else (alt in e.title_tokens):
            return 6.0
        if (f" {alt} " in f" {e.tags} ") if multi else (alt in e.tag_tokens):
            return 5.0
        if (multi and f" {alt} " in f" {e.fname} ") or (not multi and alt in e.fname.split()):
            return 3.5
        if not multi and len(alt) >= 3 and any(t.startswith(alt) for t in e.title_tokens):
            return 4.0
        if (f" {alt} " in f" {e.body} ") if multi else (alt in e.body_tokens):
            return 1.5
        if not multi and len(alt) >= 4:
            best = max((fuzz.ratio(alt, t) for t in e.title_tokens | e.tag_tokens), default=0)
            if best >= 84:
                return 3.0
        return 0.0

    def rank(self, docs: list[Doc], query: str, aliases: dict[str, str] | None = None, profile=None,
             limit: int = 50) -> Ranked:
        groups = self.query_groups(query, aliases)
        if not groups:
            return Ranked([], [], 0.0)
        full: list[tuple[float, Doc]] = []
        partial: list[tuple[float, Doc]] = []
        named: set[int] = set()
        for rank, e in enumerate(self._index(docs)):
            total, missing, in_name = 0.0, 0, True
            for alts in groups:
                best = max(self._score_alt(e, a) * (1.0 if i == 0 else 0.9) for i, a in enumerate(alts))
                if best == 0:
                    missing += 1
                if best < 2.5:  # 1.5 = found only in the text inside the file
                    in_name = False
                total += best
            if total == 0:
                continue
            total += max(0.0, 0.5 - rank * 0.001)  # newer files win ties
            total += min(e.doc.downloads, 50) * 0.01  # popular files win ties
            fit = profile_fit(e.doc, profile, self.branches)
            total += 0.8 if fit > 0 else -1.5 if fit < 0 else 0.0  # the student's own branch/year first
            (full if missing == 0 else partial).append((total, e.doc))
            if missing == 0 and in_name:
                named.add(e.doc.id)
        out = []
        for pool in (full, partial):
            pool.sort(key=lambda x: -x[0])
            docs_out = []
            for score, d in pool[:limit]:
                d.score = round(score, 2)
                docs_out.append(d)
            out.append(docs_out)
        return Ranked(out[0], [d for d in out[1] if d.score >= 4.0], 6.0 * len(groups), named)

    def search(self, docs: list[Doc], query: str, limit: int = 50, aliases: dict[str, str] | None = None,
               profile=None) -> list[Doc]:
        r = self.rank(docs, query, aliases, profile, limit)
        return r.full or r.partial


def parse_caption(caption: str, file_name: str, categories: list[Category]) -> tuple[str, str | None, list[str]]:
    """'CN question bank unit 1-5 #qb #sem5'  ->  (title, category key or None, tags)."""
    caption = (caption or "").strip()
    keys = {c.key: c.key for c in categories}
    alias = {"questionbank": "qb", "questions": "qb", "previous": "pyq", "previouspapers": "pyq", "papers": "pyq",
             "modelpaper": "pyq", "sitting": "seating", "seatingplan": "seating", "timetable": "tt",
             "schedule": "tt", "notice": "circular", "circulars": "circular", "result": "results",
             "marks": "results", "material": "notes", "ppt": "notes", "labmanual": "lab", "manual": "lab"}
    category = None
    tags: list[str] = []
    for h in re.findall(r"#(\w+)", caption):
        h_low = h.lower()
        k = keys.get(h_low) or alias.get(h_low)
        if k and category is None:
            category = k
        elif not k:
            tags.append(h_low)
    title = re.sub(r"#\w+", " ", caption)
    title = re.sub(r"\s+", " ", title).strip(" -|:,")
    if not title:
        base = re.sub(r"\.\w{2,4}$", "", file_name or "").replace("_", " ").replace("-", " ")
        title = re.sub(r"\s+", " ", base).strip() or "Untitled file"
    if category is None:
        hay = f" {normalize(title)} {normalize(file_name)} "
        for c in categories:
            if any(f" {normalize(w)} " in hay or (len(w) > 4 and normalize(w) in hay) for w in c.words):
                category = c.key
                break
    return title[:300], category, list(dict.fromkeys(tags))
