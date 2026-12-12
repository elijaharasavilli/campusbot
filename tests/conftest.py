import os

import pytest

from campusbot.config import Settings
from campusbot.core import Brain, FileInfo, User
from campusbot.store import Store

ADMIN = User(1, "Elijah", "elijah")
STUDENT = User(2, "Ravi", "ravi")


@pytest.fixture
def settings():
    return Settings(token="1:abc", owner_ids=frozenset({1}), database_url="sqlite://", college="Test College", jobs_enabled=False,
                    bot_username="test_campus_bot", rate_per_min=1000, page_size=3)


@pytest.fixture
def store(tmp_path):
    """SQLite by default. Set CAMPUSBOT_TEST_DB=postgresql://... to run the same tests on Postgres."""
    url = os.environ.get("CAMPUSBOT_TEST_DB")
    if not url:
        return Store(f"sqlite:///{tmp_path / 'test.db'}")
    from campusbot.config import db_url
    from campusbot.store import meta
    s = Store(db_url(url))
    meta.drop_all(s.engine)
    meta.create_all(s.engine)
    s._migrate()  # v4: the first college
    return s


@pytest.fixture
def brain(settings, store):
    return Brain(settings, store)


def alltext(replies) -> str:
    """Every text and caption in a list of replies, joined (handy for asserts)."""
    out = []
    for r in replies:
        out.append(getattr(r, "text", "") or getattr(r, "caption", "") or "")
        for item in getattr(r, "items", []) or []:
            out.append(item[1])
    return "\n".join(out)


def given_id(brain, user, sid="24JUCS999"):
    """Give a test user a student ID so typing other IDs does a seat lookup."""
    brain.store.touch_user(user.id, user.name, user.username)
    brain.store.set_profile(user.id, student_id=sid)


_n = [0]


def make_file(name="file.pdf", kind="document", uid=None, size=1000):
    _n[0] += 1
    return FileInfo(file_id=f"FILE{_n[0]}", file_unique_id=uid or f"U{_n[0]}", kind=kind, file_name=name,
                    mime="application/pdf" if name.endswith(".pdf") else "", size=size)


@pytest.fixture
def upload(brain):
    def _up(caption="", name="file.pdf", body="", kind="document", uid=None, user=ADMIN):
        return brain.upload(user, make_file(name, kind, uid), caption, body)
    return _up
