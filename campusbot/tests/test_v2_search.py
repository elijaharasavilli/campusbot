from dataclasses import replace

from conftest import ADMIN, STUDENT, make_file
from fakes import FakeAI

from campusbot.core import Brain, Notify, SendDoc, Text, User


def brain_with(settings, store, ai):
    return Brain(settings, store, ai)


def up(b, caption, body="", user=ADMIN, name="f.pdf", kind="document"):
    return b.upload(user, make_file(name, kind), caption, body)


def ids(replies):
    r = replies[0]
    if isinstance(r, SendDoc):
        return [r.doc.id]
    return [int(btn.data.split(":")[1]) for row in r.buttons for btn in row if btn.data and btn.data[:2] in ("r:", "d:")]


# ---------------------------------------------------------------- layer 1: aliases


def test_admin_alias_overrides_builtin_short_form(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "Computer Design Question Bank #qb")
    up(b, "Compiler Design notes #notes")
    # built-in: cd = compiler design
    assert ids(b.text(STUDENT, "cd notes")) == [2]
    out = b.command(ADMIN, "alias", "cd computer design")[0].text
    assert "now means <b>computer design</b>" in out and "finds 1 file" in out
    r = b.text(STUDENT, "cd qb")
    assert isinstance(r[0], SendDoc) and r[0].doc.id == 1  # one clear winner: sent straight away
    assert "cd" in b.command(ADMIN, "aliases", "")[0].text
    assert "Removed" in b.command(ADMIN, "unalias", "cd")[0].text


def test_two_word_alias(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "Mid-2 Exam Seating Plan #seating")
    b.command(ADMIN, "alias", "m2 sp = mid 2 exam seating plan")
    assert ids(b.text(STUDENT, "m2 sp")) == [1]
    assert "Usage" in b.command(ADMIN, "alias", "")[0].text


# ---------------------------------------------------------------- exact vs list vs maybe


def test_exact_sends_file_with_see_all_button(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "DBMS question bank unit 1-5 #qb")
    up(b, "OS notes unit 2 #notes")
    r = b.text(STUDENT, "dbms qb")
    assert isinstance(r[0], SendDoc) and r[0].doc.id == 1
    assert r[0].buttons[0][0].data == "wf:1"  # the only match: a "wrong file?" button instead of "see more"
    lst = b.button(STUDENT, "all:0")[0]
    assert isinstance(lst, Text) and "for “dbms qb”" in lst.text
    assert store.get(1).downloads == 1


def test_similar_files_give_a_list(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "DBMS unit 1 notes #notes")
    up(b, "DBMS unit 2 notes #notes")
    r = b.text(STUDENT, "dbms notes")[0]
    assert isinstance(r, Text) and "2</b> file(s)" in r.text
    assert all(btn.data.startswith("r:") for row in r.buttons[:-1] for btn in row)
    assert [b.data for b in r.buttons[-1]] == ["sa"] and "Send all (2)" in r.buttons[-1][0].label


def test_partial_match_becomes_did_you_mean_without_ai(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "Mid-2 Exam Seating Plan #seating")
    r = b.text(STUDENT, "seating arrangement block z")[0]
    assert "Did you mean" in r.text and ids([r]) == [1]
    assert r.buttons[-1][0].data == "nf"


# ---------------------------------------------------------------- layer 3: meaning


def test_meaning_search_finds_without_shared_words(settings, store):
    ai = FakeAI(embed=True)
    b = brain_with(settings, store, ai)
    up(b, "Mid-2 hall allotment #seating")
    up(b, "OS deadlock notes #notes")
    assert b.finder.semantic.backfill() == 2
    r = b.text(STUDENT, "where do i sit for exams")[0]
    assert "Did you mean" in r.text and ids([r])[0] == 1


def test_new_uploads_get_vectors(settings, store):
    ai = FakeAI(embed=True)
    b = brain_with(settings, store, ai)
    up(b, "CN notes #notes")
    b.after_upload(1)
    assert set(store.all_vectors("fake-embed")) == {1}
    assert store.missing_vectors("fake-embed") == []


# ---------------------------------------------------------------- layer 4: LLM


def test_llm_picks_among_unsure_candidates(settings, store):
    def chat(system, user):
        assert "Search: computer design qs" in user and "1." in user
        return {"pick": 2, "also": [1], "rewrite": ""}

    ai = FakeAI(embed=True, chat=chat)
    b = brain_with(settings, store, ai)
    up(b, "Computer Networks question bank #qb")
    up(b, "Computer Design question bank #qb")
    b.finder.semantic.backfill()
    r = b.text(STUDENT, "computer design qs zz")  # 'zz' blocks a full word match
    assert "Did you mean" in r[0].text
    assert ai.chat_calls  # layer 4 was used


def test_llm_rewrite_rescues_messy_queries(settings, store):
    ai = FakeAI(embed=False, chat={"rewrite": "computer networks question bank"})
    b = brain_with(settings, store, ai)
    up(b, "Computer Networks question bank #qb")
    r = b.text(STUDENT, "nenu emi chadavali bro")[0]
    # Tenglish in English letters gets a Tenglish reply ("Meeru adigindi idena…"), still in English letters
    assert "Meeru adigindi idena" in r.text and "Showing results for" in r.text and ids([r]) == [1]


def test_ai_failures_never_break_search(settings, store):
    ai = FakeAI(embed=True, chat=None)
    ai._embed = True
    ai.embed = lambda texts, task="": None  # embeddings down
    b = brain_with(settings, store, ai)
    up(b, "OS notes #notes")
    r = b.text(STUDENT, "qwerty asdf")[0]
    assert "isn't uploaded yet" in r.text


# ---------------------------------------------------------------- learning from taps


def test_learns_after_three_different_students(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "Computer Design question bank #qb")
    up(b, "Compiler Design question bank #qb")
    students = [User(10 + i) for i in range(4)]
    for s in students[:2]:
        b.text(s, "design qb")
        out = b.button(s, "r:1")
        assert isinstance(out[0], SendDoc) and not any(isinstance(x, Notify) for x in out)
    b.text(students[0], "design qb")
    b.button(students[0], "r:1")  # same student again: doesn't count
    assert store.learned() == {}
    b.text(students[2], "design qb")
    out = b.button(students[2], "r:1")
    assert any(isinstance(x, Notify) and "Learned" in x.text for x in out)
    r = b.text(students[3], "design qb")
    assert isinstance(r[0], SendDoc) and r[0].doc.id == 1  # layer 0: what students taught
    assert "design qb" in b.command(ADMIN, "aliases", "")[0].text
    assert "Forgot" in b.command(ADMIN, "forget", "design qb")[0].text
    assert store.learned() == {}


# ---------------------------------------------------------------- not found


def test_not_found_tells_admins_on_third_miss(settings, store):
    b = brain_with(settings, store, FakeAI(embed=False))
    up(b, "OS notes #notes")
    for i in range(2):
        out = b.text(User(20 + i), "quantum physics")
        assert not any(isinstance(x, Notify) for x in out)
    out = b.text(User(30), "quantum physics")
    note = [x for x in out if isinstance(x, Notify)][0]
    assert note.user_ids == [ADMIN.id] and "3 students" in note.text
    assert b.button(User(31), "nf")[0].text == "Noted"


def test_paging_reuses_list(settings, store):
    s2 = replace(settings, page_size=2)
    b = brain_with(s2, store, FakeAI(embed=False))
    for i in range(5):
        up(b, f"DBMS unit {i + 1} notes #notes")
    r = b.text(STUDENT, "dbms notes")[0]
    assert "page 1/3" in r.text
    p2 = b.button(STUDENT, "s:1")[0]
    assert p2.edit and "page 2/3" in p2.text
