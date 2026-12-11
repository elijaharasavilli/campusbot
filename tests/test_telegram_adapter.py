"""The Telegram layer, tested with small fakes (no network)."""

import asyncio
from types import SimpleNamespace

from conftest import ADMIN
from conftest import STUDENT as STUDENT_USER
from telegram.error import BadRequest, Forbidden

from campusbot.core import Button, Notify, SendDoc, Text, Toast, User
from campusbot.telegram_app import TelegramBot, file_info, markup, webhook_secret


class FakeBot:
    def __init__(self, fail_for=()):
        self.sent = []
        self.fail_for = set(fail_for)

    async def _rec(self, kind, chat_id, **kw):
        if chat_id in self.fail_for:
            raise Forbidden("bot was blocked by the user")
        self.sent.append((kind, chat_id, kw))

    async def send_message(self, chat_id, text, **kw):
        await self._rec("message", chat_id, text=text, **kw)

    async def send_document(self, chat_id, document, **kw):
        if document == "BROKEN":
            raise BadRequest("Wrong file identifier")
        await self._rec("document", chat_id, document=document, **kw)

    async def send_photo(self, chat_id, photo, **kw):
        await self._rec("photo", chat_id, photo=photo, **kw)


class FakeQuery:
    def __init__(self):
        self.answers, self.edits, self.message = [], [], object()

    async def answer(self, text=None):
        self.answers.append(text)

    async def edit_message_text(self, text, **kw):
        self.edits.append(text)


def make_update(chat_type="private", query=None, user_id=2):
    return SimpleNamespace(effective_chat=SimpleNamespace(id=100, type=chat_type), callback_query=query,
                           effective_user=SimpleNamespace(id=user_id, full_name="Ravi", username="ravi"))


def make_context(bot):
    tasks = []
    app = SimpleNamespace(create_task=lambda coro: tasks.append(coro))
    return SimpleNamespace(bot=bot, application=app, tasks=tasks)


def run(coro):
    return asyncio.run(coro)


def test_markup_and_keyboard_only_in_private(brain):
    m = markup([[Button("a", "d:1"), Button("link", url="https://x.y")]])
    assert m.inline_keyboard[0][0].callback_data == "d:1" and m.inline_keyboard[0][1].url == "https://x.y"
    assert markup([]) is None
    tb, bot = TelegramBot(brain), FakeBot()
    run(tb.render(make_update(), make_context(bot), [Text("hi", keyboard=[["A"]])]))
    assert bot.sent[0][2]["reply_markup"].keyboard  # private chat: persistent menu
    bot2 = FakeBot()
    run(tb.render(make_update("group"), make_context(bot2), [Text("hi", keyboard=[["A"]])]))
    assert bot2.sent[0][2]["reply_markup"] is None  # never push a keyboard into a class group


def test_button_press_edits_and_always_answers(brain):
    tb, bot, q = TelegramBot(brain), FakeBot(), FakeQuery()
    run(tb.render(make_update(query=q), make_context(bot), [Text("page 2", edit=True)]))
    assert q.edits == ["page 2"] and q.answers == [None]
    q2 = FakeQuery()
    run(tb.render(make_update(query=q2), make_context(bot), [Toast("On"), Text("x", edit=True)]))
    assert q2.answers == ["On"]


def test_send_doc_and_broken_file_id(brain, upload):
    upload("CN qb #qb")
    doc = brain.store.get(1)
    tb, bot = TelegramBot(brain), FakeBot()
    run(tb.render(make_update(), make_context(bot), [SendDoc(doc, "cap")]))
    assert bot.sent[0][0] == "document" and bot.sent[0][2]["document"] == doc.file_id
    doc.file_id = "BROKEN"
    run(tb.render(make_update(), make_context(bot), [SendDoc(doc, "cap")]))
    assert "couldn't send this file" in bot.sent[-1][2]["text"]


def test_notify_paces_and_marks_blocked_users(brain, upload):
    brain.start(User(7))
    brain.start(User(8))
    upload("Seating #seating")
    doc = brain.store.get(1)
    tb, bot = TelegramBot(brain), FakeBot(fail_for={8})
    ctx = make_context(bot)
    run(tb.notify(ctx, Notify([7, 8], "🔔 New", doc), report_to=ADMIN.id))
    kinds = [(k, c) for k, c, _ in bot.sent]
    assert ("document", 7) in kinds and ("message", ADMIN.id) in kinds
    assert "Delivered to 1 user(s), 1 unreachable." in bot.sent[-1][2]["text"]
    assert 8 not in brain.store.all_user_ids()  # blocked users are skipped next time


def test_render_schedules_notify_in_background(brain):
    tb, bot = TelegramBot(brain), FakeBot()
    ctx = make_context(bot)
    run(tb.render(make_update(), ctx, [Notify([1], "hi")]))
    assert len(ctx.tasks) == 1
    run(ctx.tasks[0])
    assert bot.sent[0][1] == 1


def test_file_info_and_album_captions(brain):
    doc = SimpleNamespace(file_id="F", file_unique_id="U", file_name="a.pdf", mime_type="application/pdf", file_size=9)
    msg = SimpleNamespace(document=doc, photo=None, video=None, audio=None, caption="CN #qb", media_group_id="G1")
    assert file_info(msg).kind == "document"
    photo = SimpleNamespace(document=None, photo=[SimpleNamespace(file_id="s", file_unique_id="s", file_size=1),
                                                  SimpleNamespace(file_id="big", file_unique_id="b", file_size=5)],
                            video=None, audio=None)
    assert file_info(photo).file_id == "big"
    tb = TelegramBot(brain)
    assert tb._caption(msg) == "CN #qb"
    second = SimpleNamespace(caption=None, media_group_id="G1")
    assert tb._caption(second) == "CN #qb"  # the album's caption is reused
    assert tb._caption(SimpleNamespace(caption=None, media_group_id=None)) == ""


def test_webhook_secret_is_stable_and_safe(settings):
    from dataclasses import replace
    a = webhook_secret(settings)
    assert a == webhook_secret(settings) and len(a) == 40 and a.isalnum()
    assert webhook_secret(replace(settings, webhook_secret="my secret!!")) == "mysecret"


class FileBot(FakeBot):
    def __init__(self, data):
        super().__init__()
        self.data = data

    async def get_file(self, file_id):
        data = self.data

        class F:
            async def download_as_bytearray(self):
                return bytearray(data)
        return F()


def msg_update(user_id, text=None, document=None, caption=None, chat_type="private"):
    msg = SimpleNamespace(text=text, document=document, photo=None, video=None, audio=None, caption=caption,
                          media_group_id=None)
    up = make_update(chat_type=chat_type, user_id=user_id)
    up.effective_message = msg
    return up


def test_handlers_end_to_end(brain):
    from test_extract import make_pdf
    pdf = make_pdf(["Computer Networks", "Sliding window protocol"])
    doc = SimpleNamespace(file_id="F1", file_unique_id="U1", file_name="cn.pdf", mime_type="application/pdf",
                          file_size=len(pdf))
    tb, bot = TelegramBot(brain), FileBot(pdf)
    ctx = make_context(bot)
    run(tb.on_file(msg_update(ADMIN.id, document=doc, caption="CN unit 2 #notes"), ctx))
    assert "✅ Saved" in bot.sent[-1][2]["text"] and "characters of text" in bot.sent[-1][2]["text"]
    run(tb.on_text(msg_update(2, text="sliding window"), ctx))
    assert bot.sent[-1][0] == "document"  # the only file with these words (found by text inside the PDF)
    ctx.args = []
    run(tb.on_admin_command(msg_update(ADMIN.id, text="/stats@test_campus_bot"), ctx))
    assert "Files: 1" in bot.sent[-1][2]["text"]
    ctx.args = ["cn"]
    run(tb.on_find(msg_update(2, text="/find cn", chat_type="group"), ctx))
    assert bot.sent[-1][0] == "document"  # one clear match: the file itself is sent
    for t in ctx.tasks:  # background jobs (meaning-search vectors)
        run(t)
    # a student sharing a file in a group: the bot stays quiet
    n = len(bot.sent)
    run(tb.on_file(msg_update(2, document=doc, chat_type="group"), ctx))
    assert len(bot.sent) == n


def test_admin_photo_is_read_by_ai_then_indexed(settings, store):
    from fakes import FakeAI

    from campusbot.core import Brain

    brain = Brain(settings, store, FakeAI(embed=True, ocr_text="ROOM 204\n21A91A0501 21A91A0502"))
    photo = SimpleNamespace(document=None, video=None, audio=None, caption="Mid-2 seating #seating",
                            media_group_id=None, text=None,
                            photo=[SimpleNamespace(file_id="P1", file_unique_id="PU1", file_size=2000)])
    up = make_update(user_id=ADMIN.id)
    up.effective_message = photo
    tb, bot = TelegramBot(brain), FileBot(b"\xff\xd8jpeg")
    ctx = make_context(bot)
    run(tb.on_file(up, ctx))
    texts = [kw.get("text", "") for _, _, kw in bot.sent]
    assert any("Reading its text" in t for t in texts)
    assert any("read by AI from the image" in t for t in texts)
    d = store.get(1)
    assert d.ocr and "21A91A0501" in d.body
    for t in ctx.tasks:
        run(t)
    assert set(store.all_vectors("fake-embed")) == {1}
    from conftest import alltext
    assert "Room 204" in alltext(brain.text(STUDENT_USER, "21A91A0502"))


def test_reindex_reads_old_photos(settings, store):
    from fakes import FakeAI

    from campusbot.core import Brain, FileInfo

    brain = Brain(settings, store, FakeAI(embed=True, ocr_text="HALL B2 21A91A0700"))
    brain.upload(ADMIN, FileInfo("P9", "PU9", "photo", "", "image/jpeg", 100), "old notice #circular", "")
    assert store.get(1).body == ""
    tb, bot = TelegramBot(brain), FileBot(b"\xff\xd8jpeg")
    run(tb.on_reindex(msg_update(ADMIN.id, text="/reindex"), make_context(bot)))
    assert "HALL B2" in store.get(1).body
    assert "Read text from 1 file" in bot.sent[-1][2]["text"]
    run(tb.on_reindex(msg_update(2, text="/reindex"), make_context(bot)))
    assert "owner and the dean" in bot.sent[-1][2]["text"]


def test_long_messages_are_split_on_lines_and_stay_valid():
    from fake_telegram import _valid_html

    from campusbot.telegram_app import fit_html, split_html
    text = "\n".join(f"<code>alias{i}</code> → <b>expansion {i}</b>" for i in range(400))
    parts = split_html(text, 4096)
    assert len(parts) > 1 and all(len(p) <= 4096 and _valid_html(p) for p in parts)
    assert "\n".join(parts) == text
    giant = "x" * 9000
    assert all(len(p) <= 4096 for p in split_html(giant, 4096))
    cut = fit_html(text, 1024)
    assert len(cut) <= 1024 and cut.endswith("…") and _valid_html(cut)
    assert fit_html("short", 1024) == "short"


def test_edit_falls_back_to_new_message_when_old_one_is_gone(brain):
    class OldQuery(FakeQuery):
        async def edit_message_text(self, text, **kw):
            raise BadRequest("Message to edit not found")

        async def answer(self, text=None):
            raise BadRequest("Query is too old and response timeout expired")

    tb, bot, q = TelegramBot(brain), FakeBot(), OldQuery()
    run(tb.render(make_update(query=q), make_context(bot), [Toast("hi"), Text("page 2", edit=True)]))
    assert bot.sent[-1][2]["text"] == "page 2"  # sent as a new message, and no crash on the old button


def test_admin_files_in_groups_need_a_hashtag(brain):
    doc = SimpleNamespace(file_id="G1", file_unique_id="GU1", file_name="a.pdf", mime_type="application/pdf",
                          file_size=10)
    tb, bot = TelegramBot(brain), FileBot(b"%PDF-1.4 x")
    ctx = make_context(bot)
    run(tb.on_file(msg_update(ADMIN.id, document=doc, caption="forwarded notes", chat_type="group"), ctx))
    assert brain.store.count_in() == 0  # chatting in a group: not saved
    run(tb.on_file(msg_update(ADMIN.id, document=doc, caption="CN notes #notes", chat_type="group"), ctx))
    assert brain.store.count_in() == 1
    for t in ctx.tasks:
        run(t)


def test_pasted_commands_each_run(brain):
    tb, bot = TelegramBot(brain), FakeBot()
    ctx = make_context(bot)
    ctx.args = []
    run(tb.on_admin_command(msg_update(ADMIN.id, text="/deptcode AIDS ADS, EC ECE\n/sections A B C"), ctx))
    assert brain.store.get_setting("dept_codes") == {"AIDS": "ADS", "EC": "ECE"}
    assert brain.store.get_setting("sections") == ["A", "B", "C"]
    assert len([x for x in bot.sent if x[0] == "message"]) == 2  # one reply per command
