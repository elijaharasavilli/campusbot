"""WhatsApp adapter against a fake Meta Graph API (httpx.MockTransport) and a fake Telegram bot."""

import asyncio
import hashlib
import hmac
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from campusbot.config import WhatsAppConfig
from campusbot.core import Brain, Button, FileInfo
from campusbot.whatsapp_app import WhatsAppBot, html_to_wa, verify_signature, wa_user_id

PHONE = "919876543210"
UID = -919876543210
OWNER_PHONE = "919000000001"
SECRET = "app-secret"


class FakeGraph:
    def __init__(self):
        self.sent: list[dict] = []
        self.uploads = 0
        self.fail_for: dict[str, int] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer tok"
        path = request.url.path
        if path.endswith("/messages"):
            body = json.loads(request.content)
            code = self.fail_for.get(body["to"])
            if code:
                return httpx.Response(400, json={"error": {"code": code, "message": "Re-engagement message"}})
            self.sent.append(body)
            return httpx.Response(200, json={"messages": [{"id": "wamid.X"}]})
        if path.endswith("/media"):
            self.uploads += 1
            return httpx.Response(200, json={"id": f"MEDIA{self.uploads}"})
        if path.endswith("/INCOMING1"):
            return httpx.Response(200, json={"url": "https://lookaside.example/INCOMING1", "mime_type": "application/pdf"})
        if request.url.host == "lookaside.example":
            return httpx.Response(200, content=b"%PDF-1.4 fake")
        return httpx.Response(404, json={"error": {"code": 100, "message": "unknown"}})

    def texts(self) -> str:
        out = []
        for m in self.sent:
            if m["type"] == "text":
                out.append(m["text"]["body"])
            elif m["type"] == "interactive":
                it = m["interactive"]
                out.append(it["body"]["text"])
                out += [b["reply"]["title"] for b in it["action"].get("buttons", [])]
                out += [r["id"] for s in it["action"].get("sections", []) for r in s["rows"]]
            else:
                out.append(json.dumps(m))
        return "\n".join(out)


class FakeTG:
    def __init__(self):
        self.stored = []

    async def get_file(self, file_id):
        async def dl():
            return bytearray(b"%PDF from telegram " + file_id.encode())
        return SimpleNamespace(download_as_bytearray=dl)

    async def send_document(self, chat, document, filename, caption):
        self.stored.append((chat, filename, caption))
        n = len(self.stored)
        return SimpleNamespace(document=SimpleNamespace(file_id=f"TGDOC{n}", file_unique_id=f"TGU{n}",
                                                        file_name=filename, mime_type="application/pdf",
                                                        file_size=len(document)))

    async def send_photo(self, chat, photo, caption):
        self.stored.append((chat, "photo", caption))
        n = len(self.stored)
        return SimpleNamespace(photo=[SimpleNamespace(file_id=f"TGPH{n}", file_unique_id=f"TGPU{n}", file_size=9)])


@pytest.fixture
def wa(settings, store):
    s = replace(settings, owner_ids=frozenset({1, wa_user_id(OWNER_PHONE)}),
                whatsapp=WhatsAppConfig("tok", "PNID", "verify-me", SECRET, storage_chat_id=-100123,
                                        api_base="https://graph.test/v23.0"))
    brain = Brain(s, store)
    graph = FakeGraph()
    bot = WhatsAppBot(brain, FakeTG(), httpx.AsyncClient(transport=httpx.MockTransport(graph)))
    brain.outbox.register("wa", bot.sender())
    brain.outbox.pause = 0
    return bot, graph, brain


def text_msg(body, phone=PHONE, mid=None):
    return {"from": phone, "id": mid or f"m{hash(body)}", "type": "text", "text": {"body": body}}


def run(coro):
    return asyncio.run(coro)


async def settle(bot):
    for _ in range(50):
        if not bot.tasks:
            return
        await asyncio.gather(*list(bot.tasks), return_exceptions=True)


# ------------------------------------------------------------------ pure helpers
def test_html_to_whatsapp_formatting():
    assert html_to_wa("<b>CN</b> <i>notes</i> <code>cn qb</code> &amp; &lt;x&gt;") == "*CN* _notes_ `cn qb` & <x>"
    assert html_to_wa('<a href="https://t.me/x">open</a>') == "open (https://t.me/x)"


def test_buttons_become_reply_buttons_or_a_list():
    few = WhatsAppBot.interactive("pick", [Button("📚 QB", "a"), Button("📒 Notes", "b")])
    assert few["type"] == "button" and len(few["action"]["buttons"]) == 2
    many = WhatsAppBot.interactive("pick", [Button(f"File number {i} with a long name", f"d:{i}") for i in range(14)])
    rows = many["action"]["sections"][0]["rows"]
    assert many["type"] == "list" and len(rows) == 10 and all(len(r["title"]) <= 24 for r in rows)


def test_signature_check():
    body = b'{"x":1}'
    good = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert verify_signature(SECRET, body, good)
    assert not verify_signature(SECRET, body, "sha256=00") and not verify_signature(SECRET, body, None)
    assert not verify_signature("", body, good)


# ------------------------------------------------------------------ conversations
def test_new_student_hi_then_id_then_section(wa):
    bot, graph, brain = wa

    async def go():
        await bot.handle(text_msg("hi"), "Asha")
        assert "Welcome" in graph.texts() and "kb:🆕 Latest" in graph.texts()  # menu as a list
        graph.sent.clear()
        await bot.handle(text_msg("24 jucs 101"), "Asha")
        assert "24JUCS101" in graph.texts() and "sec:B" in graph.texts()
        await bot.handle({"from": PHONE, "id": "b1", "type": "interactive",
                          "interactive": {"type": "list_reply", "list_reply": {"id": "sec:B", "title": "B"}}})
    run(go())
    p = brain.store.profile(UID)
    assert (p.student_id, p.branch, p.section) == ("24JUCS101", "CSE", "B")


def test_first_message_search_gets_welcome_and_file_and_media_is_cached(wa):
    bot, graph, brain = wa
    brain.upload(brain_owner(), FileInfo("TGFILE", "U1", "document", "cn.pdf", "application/pdf", 1000),
                 "CN question bank #qb", "sliding window")

    async def go():
        await bot.handle(text_msg("cn qb", mid="s1"))
        docs = [m for m in graph.sent if m["type"] == "document"]
        assert docs and docs[0]["document"]["id"] == "MEDIA1" and docs[0]["document"]["filename"] == "cn.pdf"
        assert "Welcome" in graph.texts()
        await bot.handle(text_msg("cn qb", mid="s2"))
    run(go())
    assert graph.uploads == 1  # second time the cached WhatsApp media id is reused
    assert brain.store.all_docs()[0].wa_media_id == "MEDIA1"


def brain_owner():
    from campusbot.core import User
    return User(1, "Owner", "owner")


def test_tamil_message_gets_tamil_reply(wa):
    bot, graph, brain = wa
    run(bot.handle(text_msg("வணக்கம் கோப்பு ஜஜஜ")))
    assert any("஀" <= ch <= "௿" for ch in graph.texts().split("Welcome")[-1])


def test_admin_uploads_on_whatsapp_goes_to_telegram_storage(wa):
    bot, graph, brain = wa
    msg = {"from": OWNER_PHONE, "id": "f1", "type": "document",
           "document": {"id": "INCOMING1", "filename": "cia1.pdf", "mime_type": "application/pdf",
                        "caption": "CIA 1 timetable #tt"}}
    run(bot.handle(msg, "Elijah"))
    d = brain.store.all_docs()[0]
    assert d.file_id == "TGDOC1" and d.title == "CIA 1 timetable" and d.category == "tt"
    assert bot.tg.stored[0][0] == -100123 and "Saved" in graph.texts()


def test_student_file_on_whatsapp_is_refused_politely(wa):
    bot, graph, brain = wa
    run(bot.handle({"from": PHONE, "id": "f2", "type": "document", "document": {"id": "INCOMING1"}}))
    assert "Only class reps" in graph.texts() and brain.store.all_docs() == []


def test_commands_and_unknown_types(wa):
    bot, graph, brain = wa

    async def go():
        await bot.handle(text_msg("/myid 24JUCS222", mid="c1"))
        await bot.handle(text_msg("/reindex", mid="c2"))
        await bot.handle({"from": PHONE, "id": "st", "type": "sticker", "sticker": {}})
    run(go())
    assert brain.store.profile(UID).student_id == "24JUCS222"
    assert "Telegram bot only" in graph.texts() and "Send me text" in graph.texts()


def test_duplicate_deliveries_are_ignored(wa):
    bot, graph, brain = wa
    payload = {"entry": [{"changes": [{"value": {"contacts": [{"wa_id": PHONE, "profile": {"name": "Asha"}}],
                                                 "messages": [text_msg("hi", mid="dup")]}}]}]}

    async def go():
        assert bot.accept(payload) == 1 and bot.accept(payload) == 0
        await settle(bot)
    run(go())
    assert brain.store.profile(UID) is not None and "Welcome" in graph.texts()


# ------------------------------------------------------------------ alerts across both apps
def test_outbox_respects_the_24h_window(wa, store):
    bot, graph, brain = wa
    store.touch_user(UID, "Asha", "")
    quiet = -919111111111
    store.touch_user(quiet, "Quiet", "")
    from sqlalchemy import update

    from campusbot.store import users
    with store.engine.begin() as c:
        c.execute(update(users).where(users.c.user_id == quiet).values(last_seen=datetime.now(UTC) - timedelta(days=2)))
    sent_tg = []

    async def tg(uid, text, doc):
        sent_tg.append(uid)
        return "ok"
    brain.outbox.register("tg", tg)
    counts = run(brain.outbox.deliver([(UID, "📢 CIA 1 postponed", None), (quiet, "x", None), (5, "y", None)]))
    assert counts["ok"] == 2 and counts["skip"] == 1 and sent_tg == [5]
    assert "CIA 1 postponed" in graph.texts()


def test_outbox_maps_meta_reengagement_error_to_skip(wa, store):
    bot, graph, brain = wa
    store.touch_user(UID, "Asha", "")
    graph.fail_for[PHONE] = 131047
    assert run(brain.outbox.deliver([(UID, "hello", None)]))["skip"] == 1


def test_notice_from_whatsapp_teacher_reaches_telegram_and_whatsapp_students(wa, store):
    bot, graph, brain = wa
    brain.store.set_role(-919222222222, "teacher", "CSE", 3, "B", 1)
    brain._roles_changed()
    for uid, sid in ((UID, "24JUCS101"), (7, "24JUCS102")):
        store.touch_user(uid, "s", "")
        store.set_profile(uid, student_id=sid, branch="CSE", year=3, section="B")
    got_tg = []

    async def tg(uid, text, doc):
        got_tg.append((uid, text))
        return "ok"
    brain.outbox.register("tg", tg)

    async def go():
        await bot.handle(text_msg("/notice Lab moved to Room 204", phone="919222222222", mid="n1"))
        await settle(bot)
    run(go())
    assert got_tg and "Room 204" in got_tg[0][1]
    wa_to = [m["to"] for m in graph.sent]
    assert PHONE in wa_to and "Delivered to 2" in graph.texts()


# ------------------------------------------------------------------ web routes
def test_webhook_routes(wa):
    from starlette.applications import Starlette
    from starlette.testclient import TestClient

    from campusbot.whatsapp_app import routes

    bot, graph, brain = wa
    _wa, rs = routes(brain, FakeTG())
    client = TestClient(Starlette(routes=rs))
    ok = client.get("/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert client.get("/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope"}).status_code == 403
    body = json.dumps({"entry": []}).encode()
    assert client.post("/whatsapp", content=body, headers={"X-Hub-Signature-256": "sha256=bad"}).status_code == 403
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert client.post("/whatsapp", content=body, headers={"X-Hub-Signature-256": sig}).status_code == 200


def test_bus_message_on_whatsapp_is_text(wa, store):
    from campusbot.bus import BusPhoto

    bot, graph, brain = wa
    store.touch_user(UID, "Asha", "")
    assert run(brain.outbox.deliver([(UID, "🚌 Bus 1A", BusPhoto("TGFILE", (0.1, 0.2)))]))["ok"] == 1
    assert "Bus 1A" in graph.texts()


def test_voice_note_is_transcribed_then_searched(wa):
    bot, graph, brain = wa
    voice = {"from": PHONE, "id": "v1", "type": "audio", "audio": {"id": "INCOMING1", "voice": True,
                                                                    "mime_type": "audio/ogg"}}
    run(bot.handle(voice, "Asha"))
    assert "Voice questions aren't switched on yet" in graph.texts()  # no AI key in this test
    graph.sent.clear()
    heard = []

    class Ears:
        can_ocr = True
        can_chat = can_embed = enabled = False

        def transcribe(self, data, mime):
            heard.append((data[:4], mime))
            return "quantum physics notes kavali"

    brain.ai = Ears()
    run(bot.handle({**voice, "id": "v2"}, "Asha"))
    assert heard and heard[0][1] == "audio/ogg"
    assert "Vinnadi" in graph.texts() and "quantum physics" in graph.texts()


def test_whatsapp_through_the_hub_strangers_join_by_code_and_get_a_poster(settings, store):
    """v4: a WhatsApp user without a college types the join code; a CR gets the QR poster as a picture."""
    from campusbot.hub import Hub

    s = replace(settings, owner_ids=frozenset({1}),
                whatsapp=WhatsAppConfig("tok", "PNID", "verify-me", SECRET, api_base="https://graph.test/v23.0"))
    hub = Hub(s, store)
    graph = FakeGraph()
    bot = WhatsAppBot(hub, FakeTG(), httpx.AsyncClient(transport=httpx.MockTransport(graph)))
    hub.outbox.register("wa", bot.sender())
    from campusbot.core import User

    out = hub.command(User(1, "Owner"), "invite", "student")
    out = hub.button(User(1, "Owner"), "iv:b:_all")
    import re

    code = re.search(r"join ([A-Z0-9]{8})", out[0].text).group(1)
    from campusbot.core import SendPhoto

    async def go():
        await bot.handle(text_msg("hi"), "Asha")
        assert "join your college" in graph.texts().lower()
        graph.sent.clear()
        await bot.handle(text_msg(f"join {code}", mid="j1"), "Asha")
        assert "Welcome" in graph.texts()
        graph.sent.clear()
        await bot.render(User(UID, "Asha"), [SendPhoto(b"\x89PNG fake", "Join poster")])
        assert '"type": "image"' in graph.texts() and "Join poster" in graph.texts()
    run(go())
    assert hub.college_of(UID) == 1
