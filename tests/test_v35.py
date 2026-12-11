"""v3.5: search shows every file with the words in its name (📥 Send all), hybrid Ask mode (keywords + meaning),
bare /ask, Ask this file, Key points, delete confirmation + /trash, auto-hide of old dated files, duplicate
uploads, 🔥 Popular this week."""

from datetime import UTC, datetime, timedelta

from conftest import ADMIN, STUDENT, make_file
from fakes import FakeAI
from sqlalchemy import update

from campusbot.ask import KeywordIndex, terms
from campusbot.core import POPULAR, Brain, SendDoc, Text, Toast, User
from campusbot.store import docs as docs_table

IR_NOTES = """Module 1: Introduction.
Information retrieval is the process of finding documents of an unstructured nature (usually text) that satisfy
an information need from within large collections. Examples: web search engines, library catalogues.
Basic IR models: Boolean model, vector space model, probabilistic model. Term frequency and inverse document
frequency (TF-IDF) weight how important a word is. Precision and recall measure how good the results are.
""" + "More detail about indexing, tokenisation, stemming and stop words. " * 8

CN_NOTES = """Computer Networks unit 3. The network layer moves packets from source to destination. IPv4
addressing, subnetting, routing algorithms: distance vector and link state routing. """ * 3


def up(b, caption, body="", user=ADMIN, name="f.pdf", size=1000, kind="document"):
    return b.upload(user, make_file(name, kind, size=size), caption, body)


def labels(reply):
    return [btn.label for row in reply.buttons for btn in row]


def datas(reply):
    return [btn.data for row in reply.buttons for btn in row if btn.data]


# ---------------------------------------------------------------- search: every match, Send all


def test_a_word_in_several_names_lists_them_all_with_send_all(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "IR M1 Course Material #notes")
    up(b, "IR M2 Course Material #notes")
    up(b, "IR M3 Course Material #notes")
    up(b, "DBMS notes #notes")
    r = b.text(STUDENT, "ir")[0]
    assert isinstance(r, Text) and r.text.startswith("🔎 <b>3</b> file(s)")
    assert "sa" in datas(r) and "📥 Send all (3)" in labels(r)
    sent = b.button(STUDENT, "sa")
    assert isinstance(sent[0], Toast) and sorted(x.doc.id for x in sent[1:]) == [1, 2, 3]
    assert all(isinstance(x, SendDoc) for x in sent[1:]) and sum(store.get(i).downloads for i in (1, 2, 3)) == 3


def test_name_match_is_sent_straight_away_and_inside_matches_are_one_tap_away(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "IR M1 Course Material #notes", IR_NOTES)
    up(b, "Search engines seminar #other", "notes from the ir m1 lecture and more")
    r = b.text(STUDENT, "ir m1")[0]
    assert isinstance(r, SendDoc) and r.doc.id == 1
    assert r.buttons[0][0].data == "all:0" and "1 more" in r.buttons[0][0].label  # the file that only mentions it


def test_send_all_is_capped(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    for i in range(12):
        up(b, f"Maths unit {i} notes #notes")
    r = b.text(STUDENT, "maths")[0]
    assert "📥 Send first 10" in labels(r)
    assert len([x for x in b.button(STUDENT, "sa") if isinstance(x, SendDoc)]) == 10


# ---------------------------------------------------------------- Ask mode: hybrid retrieval


def test_keyword_index_finds_the_exact_phrase():
    from campusbot.store import Doc

    now = datetime.now(UTC)
    d1 = Doc(1, "F1", "U1", "document", "ir.pdf", "", 0, "IR M1 - Course Material", "notes", "", IR_NOTES, 1, now)
    d2 = Doc(2, "F2", "U2", "document", "cn.pdf", "", 0, "CN unit 3", "notes", "", CN_NOTES, 1, now)
    k = KeywordIndex()
    k.build([d1, d2])
    hits = k.search("what is information retrieval")
    assert hits and hits[0][0] == 1 and "Information retrieval is the process" in hits[0][1]
    assert k.search("what is information retrieval", doc_id=2) == []
    assert terms("What is the meaning of TF-IDF?") == ["tf", "idf"]


def test_ask_answers_from_keywords_even_without_embeddings(settings, store):
    """The screenshot bug: '/ask what is information retrieval' found nothing. Keywords alone must find it."""
    def chat(system, user):
        assert "Information retrieval is the process" in user
        return {"answer": "Finding documents that satisfy an information need from large collections.",
                "sources": [1]}

    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    up(b, "CN unit 3 notes #notes", CN_NOTES)
    r = b.ask(STUDENT, "what is information retrieval")[0]
    assert "From your college files" in r.text and "information need" in r.text
    assert datas(r) == ["d:1", "ax", "al:tel", "al:tal", "al:hil"]  # file, 💬 Explain more, other languages


def test_ask_merges_keyword_and_meaning_results(settings, store):
    def chat(system, user):
        assert "network layer" in user.lower()
        return {"answer": "It moves packets between networks.", "sources": [1]}

    b = Brain(settings, store, FakeAI(embed=True, chat=chat))
    up(b, "CN unit 3 notes #notes", CN_NOTES)
    b.after_upload(1)
    hits = b.asker.passages("what does the network layer do")
    assert hits and hits[0][0] == 1
    assert "From your college files" in b.ask(STUDENT, "what does the network layer do")[0].text


def test_bare_ask_then_question_and_cancel(settings, store):
    b = Brain(settings, store, FakeAI(embed=False, chat={"answer": "TF-IDF weighs words.", "sources": [1]}))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    assert "Type your question now" in b.ask(STUDENT, "")[0].text
    r = b.text(STUDENT, "what is tf idf")[0]  # not a file search any more
    assert "From your college files" in r.text
    b.ask(STUDENT, "")
    assert b.text(STUDENT, "cancel")[0].text == "OK, cancelled."
    assert isinstance(b.text(STUDENT, "ir")[0], SendDoc)  # back to normal search


def test_no_answer_suggests_files_and_tells_admins_why(settings, store):
    b = Brain(settings, store, FakeAI(embed=False, chat={"answer": "", "sources": []}))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    up(b, "Scanned circular #circular", "")
    r = b.ask(STUDENT, "what is information retrieval")[0]
    assert "couldn't find the answer" in r.text and "may have it" in r.text and datas(r) == ["d:1"]
    assert "🛠" not in r.text
    admin = b.ask(ADMIN, "what is information retrieval")[0]
    assert "1 of 2 file(s) have readable text" in admin.text and "/reindex" in admin.text


def test_ask_this_file_only_uses_that_file(settings, store):
    def chat(system, user):
        assert "IR M1" in user and "CN unit 3" not in user
        return {"answer": "Precision and recall.", "sources": [1]}

    b = Brain(settings, store, FakeAI(embed=False, chat=chat))
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    up(b, "CN unit 3 notes #notes", CN_NOTES + " precision and recall of routing")
    opened = b.button(STUDENT, "d:1")[0]
    assert "aq:1" in datas(opened) and "kp:1" in datas(opened)
    out = b.button(STUDENT, "aq:1")
    assert "Ask anything about <b>IR M1" in out[1].text
    r = b.text(STUDENT, "how are results measured? precision recall")[0]
    assert "Precision and recall" in r.text
    up(b, "Photo of notice #circular", "")
    assert "can't read any text" in b.button(STUDENT, "aq:3")[0].text


def test_key_points_are_made_once_and_cached(settings, store):
    ai = FakeAI(embed=False, chat={"points": ["IR finds documents for an information need", "TF-IDF weighs words"],
                                   "questions": ["Define information retrieval.", "Explain TF-IDF."]})
    b = Brain(settings, store, ai)
    up(b, "IR M1 - Course Material #notes", IR_NOTES)
    r = b.button(STUDENT, "kp:1")[0]
    assert "Key points: IR M1" in r.text and "• TF-IDF weighs words" in r.text and "2. Explain TF-IDF." in r.text
    calls = len(ai.chat_calls)
    again = b.button(User(9), "kp:1")
    assert again[1].text == r.text and len(ai.chat_calls) == calls  # cached, no new AI call
    off = Brain(settings, store, FakeAI(embed=False))
    assert "kp:1" not in datas(off.button(STUDENT, "d:1")[0])  # no chat AI: no buttons


# ---------------------------------------------------------------- admin: delete, trash, auto-hide, duplicates


def test_delete_needs_confirmation_and_trash_restores(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "CN qb #qb")
    opened = b.text(ADMIN, "cn qb")[0]
    assert isinstance(opened, SendDoc) and "a:del:1" in datas(opened)  # the admin row now comes with search too
    assert "a:del:1" not in datas(b.text(STUDENT, "cn qb")[0])
    confirm = b.button(ADMIN, "a:del:1")[0]
    assert datas(confirm) == ["a:delok:1", "a:delno:1"] and store.get(1)
    assert "Kept" in b.button(ADMIN, "a:delno:1")[1].text and store.get(1)
    b.button(ADMIN, "a:delok:1")
    assert store.get(1) is None
    t = b.command(ADMIN, "trash", "")[0]
    assert "Deleted in the last 30 days" in t.text and datas(t) == ["a:undo:1"]
    b.button(ADMIN, "a:undo:1")
    assert store.get(1) is not None and "trash is empty" in b.command(ADMIN, "trash", "")[0].text


def _age(store, doc_id, days):
    with store.engine.begin() as c:
        c.execute(update(docs_table).where(docs_table.c.id == doc_id)
                  .values(created_at=datetime.now(UTC) - timedelta(days=days)))
    store.invalidate()


def test_old_timetables_leave_search_but_still_show_when_nothing_newer(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "CIA 1 timetable #tt")
    up(b, "CIA 2 timetable #tt")
    _age(store, 1, 90)
    r = b.text(STUDENT, "timetable")[0]
    assert isinstance(r, SendDoc) and r.doc.id == 2  # the old one no longer competes
    older = b.text(STUDENT, "cia 1 timetable")[0]
    assert "Older file(s)" in older.text and "r:1" in datas(older)
    assert "60 days" in b.command(ADMIN, "autohide", "")[0].text
    b.command(ADMIN, "autohide", "off")
    assert "2</b> file(s)" in b.text(STUDENT, "timetable")[0].text
    assert "admins only" in b.command(User(50), "autohide", "off")[0].text
    _age(store, 2, 400)
    up(b, "Notes unit 1 #notes")
    _age(store, 3, 400)
    b.command(ADMIN, "autohide", "30")
    assert isinstance(b.text(STUDENT, "notes unit 1")[0], SendDoc)  # notes never auto-hide


def test_same_file_uploaded_again_asks_before_saving(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "IR M1 #notes", name="IR M1 - Course Material.pdf", size=6_100_000)
    r = up(b, "IR module 1 #notes", name="IR M1 - Course Material.pdf", size=6_100_000)[0]
    assert "already saved (same name and size)" in r.text and "d:1" in datas(r)
    token = [d for d in datas(r) if d.startswith("up:")][0].split(":")[1]
    no = b.button(ADMIN, f"upx:{token}")
    assert "Not saved" in no[1].text and store.count_in() == 1
    assert "expired" in b.button(ADMIN, f"up:{token}")[0].text
    r = up(b, "IR module 1 #notes", name="IR M1 - Course Material.pdf", size=6_100_000)[0]
    token = [d for d in datas(r) if d.startswith("up:")][0].split(":")[1]
    saved = b.button(ADMIN, f"up:{token}")
    assert "Saved" in saved[1].text and store.count_in() == 2
    same_text = up(b, "Copy #notes", IR_NOTES, name="other.pdf")
    first = up(b, "Copy 2 #notes", IR_NOTES, name="other2.pdf")[0]
    assert "Saved" in same_text[0].text and "same text inside" in first.text


# ---------------------------------------------------------------- 🔥 popular


def test_popular_counts_people_not_taps(settings, store):
    b = Brain(settings, store, FakeAI(embed=False))
    up(b, "CN qb #qb")
    up(b, "DBMS qb #qb")
    for _ in range(5):
        b.button(STUDENT, "d:1")  # one student, many taps = 1
    for uid in (10, 11, 12):
        b.button(User(uid), "d:2")
    r = b.text(STUDENT, POPULAR)[0]
    assert "Popular this week" in r.text and datas(r) == ["d:2", "d:1"]
    assert labels(r)[0].startswith("🔥3") and labels(r)[1].startswith("🔥1")
    assert [POPULAR, "⭐ My files"] in b.keyboard()
    assert "Nothing popular" in Brain(settings, store.__class__("sqlite://"), FakeAI(embed=False)).popular(STUDENT)[0].text


