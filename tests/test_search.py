from datetime import UTC

from campusbot.config import DEFAULT_CATEGORIES
from campusbot.search import Searcher, normalize, parse_caption
from campusbot.store import Doc


def doc(i, title, category="other", tags="", body="", file_name="", downloads=0):
    from datetime import datetime
    return Doc(id=i, file_id=f"f{i}", file_unique_id=f"u{i}", kind="document", file_name=file_name, mime="", size=0,
               title=title, category=category, tags=tags, body=body, uploaded_by=1,
               created_at=datetime.now(UTC), downloads=downloads)


DOCS = [
    doc(5, "Computer Networks Question Bank Unit 1-5", "qb", "sem5 cse"),
    doc(4, "DBMS Unit-3 Notes (Normalization)", "notes", "sem4", body="first normal form second normal form"),
    doc(3, "Mid-2 Exam Seating Plan Block A", "seating", ""),
    doc(2, "Operating Systems previous question paper 2024", "pyq", "sem4"),
    doc(1, "Holiday circular Sankranti", "circular", "", file_name="circular_jan.pdf"),
]
S = Searcher(DEFAULT_CATEGORIES)


def ids(q, docs=DOCS):
    return [d.id for d in S.search(docs, q)]


def test_normalize():
    assert normalize("DBMS Unit-3") == "dbms unit3"
    assert normalize("unit 3") == normalize("U3") == normalize("unit III") == "unit3"
    assert normalize("5th sem") == normalize("Sem 5") == normalize("semester V") == "sem5"
    assert normalize("C&DS_notes") == "c and ds notes"
    assert normalize("2nd year") == "year2"


def test_short_forms_and_subjects():
    assert ids("cn qb") == [5]
    assert ids("question bank networks") == [5]
    assert ids("dbms unit 3") == [4]
    assert ids("os pyq") == [2]
    assert ids("seating") == [3]
    assert ids("sitting arrangement")[0] == 3  # partial fallback, still finds it
    assert ids("sem4") == [4, 2]


def test_body_text_and_filename_and_typos():
    assert ids("normal form") == [4]
    assert ids("circular_jan") == [1]
    assert ids("sankranthi holiday") == [1]  # typo tolerated
    assert ids("netwroks") == [5]  # typo in title


def test_category_words_match_without_title():
    docs = [doc(9, "Mid-1 schedule", "tt")]
    assert ids("timetable", docs) == [9]


def test_stopwords_and_empty():
    assert ids("bro send cn qb pdf please") == [5]
    assert ids("   ") == []
    assert ids("zzzz unknown") == []


def test_popular_and_newer_win_ties():
    docs = [doc(1, "Maths notes", downloads=0), doc(2, "Maths notes", downloads=40)]
    assert ids("maths notes", docs)[0] == 2


def test_parse_caption():
    t, c, tags = parse_caption("CN question bank unit 1-5 #qb #sem5 #CSE", "x.pdf", DEFAULT_CATEGORIES)
    assert (t, c, tags) == ("CN question bank unit 1-5", "qb", ["sem5", "cse"])
    t, c, tags = parse_caption("", "Mid_2_Seating_Plan.pdf", DEFAULT_CATEGORIES)
    assert t == "Mid 2 Seating Plan" and c == "seating" and tags == []
    assert parse_caption("Holiday notice", "", DEFAULT_CATEGORIES)[1] == "circular"
    assert parse_caption("Random thing", "", DEFAULT_CATEGORIES)[1] is None
    assert parse_caption("#timetable", "tt.pdf", DEFAULT_CATEGORIES)[:2] == ("tt", "tt")
    assert parse_caption("", "", DEFAULT_CATEGORIES)[0] == "Untitled file"


def test_search_benchmark_without_ai():
    """evals/search_eval.py: 30 messy student searches over a sample library, layers 1-2 only."""
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).parent.parent / "evals" / "search_eval.py"
    spec = importlib.util.spec_from_file_location("search_eval", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.run(False) >= 0.9
