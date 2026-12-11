from conftest import ADMIN, STUDENT, make_file
from fakes import FakeAI

from campusbot.ask import AskIndex, split_text
from campusbot.core import Brain, User

NOTES = """Computer Networks Unit 3: Network layer.
Topics: IPv4 addressing, subnetting, routing algorithms, distance vector and link state routing.
The network layer moves packets from source to destination across networks.
"""


def brain(settings, store, chat):
    return Brain(settings, store, FakeAI(embed=True, chat=chat))


def test_split_text_overlaps_and_limits():
    parts = split_text("line one.\n" * 400)
    assert 1 < len(parts) <= 60 and all(len(p) <= 700 for p in parts)
    assert split_text("") == []
    assert split_text("short") == ["short"]


def test_ask_answers_only_from_files_with_sources(settings, store):
    def chat(system, user):
        assert "ONLY" in system and "Passages:" in user and "network" in user.lower()
        return {"answer": "- IPv4 addressing\n- subnetting\n- routing algorithms", "sources": [1]}

    b = brain(settings, store, chat)
    b.upload(ADMIN, make_file("cn3.pdf"), "CN unit 3 notes #notes", NOTES)
    b.after_upload(1)
    assert store.chunked_doc_ids(b.asker.model) == {1}
    r = b.ask(STUDENT, "what are the topics in network unit 3?")[0]
    assert "IPv4 addressing" in r.text and "From your college files" in r.text
    assert r.buttons[0][0].data == "d:1"


def test_ask_refuses_without_passages_or_citations(settings, store):
    b = brain(settings, store, {"answer": "Paris is the capital of France", "sources": []})
    b.upload(ADMIN, make_file("cn3.pdf"), "CN unit 3 notes #notes", NOTES)
    b.after_upload(1)
    r = b.ask(STUDENT, "what is the network layer?")[0]
    assert "couldn't find the answer" in r.text  # an answer citing no passage is thrown away
    empty = brain(settings, store, {"answer": "x", "sources": [1]})
    empty.store.delete_doc(1)
    assert "couldn't find" in empty.ask(STUDENT, "what is the network layer?")[0].text


def test_ask_when_ai_is_off_or_busy(settings, store):
    off = Brain(settings, store, FakeAI(embed=False))
    assert "isn't switched on" in off.ask(STUDENT, "what is dbms?")[0].text
    busy = brain(settings, store, None)
    busy._chat = None
    assert "isn't switched on" in busy.ask(STUDENT, "what is dbms?")[0].text
    down = Brain(settings, store, FakeAI(embed=True, chat=lambda s, u: None))
    down.upload(ADMIN, make_file("cn3.pdf"), "CN unit 3 notes #notes", NOTES)
    down.after_upload(1)
    assert "AI is busy" in down.ask(STUDENT, "what is the network layer?")[0].text
    assert "Type your question now" in down.ask(STUDENT, "")[0].text  # bare /ask: the next message is the question


def test_backfill_indexes_old_files(settings, store):
    b = brain(settings, store, {"answer": "ok", "sources": [1]})
    b.upload(ADMIN, make_file("a.pdf"), "OS notes #notes", "deadlock process scheduling")
    b.upload(ADMIN, make_file("b.pdf"), "Photo with no text #circular", "")
    assert AskIndex(store, b.ai).backfill() == 1  # files without text are skipped
    b.backfill()
    assert store.chunked_doc_ids(b.asker.model) == {1}
    assert User(5)


def test_backfill_waits_and_retries_when_ai_is_limited(settings, store):
    import time as _t

    ai = FakeAI(embed=True, chat={"answer": "ok", "sources": [1]})
    real = ai.embed
    calls = {"n": 0}

    def flaky(texts, task="RETRIEVAL_DOCUMENT", dim=None, background=False):
        calls["n"] += 1
        return None if calls["n"] <= 2 else real(texts, task, dim, background)  # budget used up at first

    ai.embed = flaky
    b = Brain(settings, store, ai)
    b.upload(ADMIN, make_file("a.pdf"), "OS notes #notes", "deadlock")
    t = _t.monotonic()
    b.backfill(rounds=5, pause=0.05)
    assert _t.monotonic() - t < 3
    assert store.missing_vectors("fake-embed") == [] and store.chunked_doc_ids(b.asker.model) == {1}
    Brain(settings, store, FakeAI(embed=False)).backfill()  # no AI: returns at once
