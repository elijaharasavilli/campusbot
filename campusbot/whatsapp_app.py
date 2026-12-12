"""WhatsApp front door (Meta WhatsApp Cloud API). Same brain, same files, same roles as Telegram.

How it fits together
- Meta sends every WhatsApp message to POST /whatsapp on our server (Render). We check the
  X-Hub-Signature-256 header with the app secret, answer 200 at once and handle the message in the background.
- A WhatsApp user is stored with a NEGATIVE id: phone 919876543210 -> user -919876543210. The outbox uses the
  sign to pick the channel, so alerts reach Telegram and WhatsApp students from one list.
- Files live in Telegram (free, unlimited). To send one on WhatsApp we download it from Telegram (bots can
  download up to 20 MB), upload it to WhatsApp once and remember the WhatsApp media id for 25 days.
- Files that admins send on WhatsApp are copied into a private Telegram chat (STORAGE_CHAT_ID) so they get a
  Telegram file id like every other file.
- WhatsApp only lets a business message someone for free within 24 h of their last message. Replies are always
  inside that window; alerts to people who were quiet for longer are skipped (never paid for).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import logging
import re
from collections import OrderedDict
from datetime import UTC, datetime, timedelta

import httpx

from .core import (
    Brain,
    Button,
    FileInfo,
    Notify,
    PersonalNotify,
    Reply,
    RunJob,
    SendDoc,
    SendPhoto,
    Text,
    Toast,
    User,
    split_commands,
)
from .extract import extract

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)  # free reply window
MEDIA_TTL = timedelta(days=25)  # WhatsApp keeps uploaded media for 30 days
MAX_TG_DOWNLOAD = 20 * 1024 * 1024
GREETINGS = {"hi", "hii", "hiii", "hello", "hey", "helo", "start", "menu", "/start", "/menu", "vanakkam", "namaste",
             "namaskaram", "hai"}
COMMANDS = {"start", "help", "adminhelp", "latest", "alerts", "subscribe", "find", "myid", "myseat", "myexams", "mybus", "bus", "ask",
            "profile", "popular", "lang", "language", "myfiles", "saved", "repeated",
            "mute", "unmute"}
NO_WA = {"reindex"}  # Telegram-only admin tools


def wa_user_id(phone: str) -> int:
    return -int(re.sub(r"\D", "", phone) or 0)


def wa_phone(uid: int) -> str:
    return str(-uid)


def html_to_wa(text: str) -> str:
    """Telegram HTML -> WhatsApp formatting (*bold*, _italic_, `code`, links as plain urls)."""
    s = text or ""
    s = re.sub(r'<a\s+href="([^"]+)"\s*>(.*?)</a>', lambda m: m.group(2) if m.group(1) in m.group(2)
               else f"{m.group(2)} ({m.group(1)})", s, flags=re.S)
    s = re.sub(r"</?(b|strong)>", "*", s)
    s = re.sub(r"</?(i|em)>", "_", s)
    s = re.sub(r"</?code>", "`", s)
    s = re.sub(r"</?pre>", "```", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("**", "").replace("__", "")  # empty bold/italic left by nested tags
    return s.strip()


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    if not secret or not header or not header.startswith("sha256="):
        return False
    good = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, header[7:])


class WhatsAppBot:
    def __init__(self, brain: Brain, tg_bot=None, http: httpx.AsyncClient | None = None):
        self.brain = brain
        self.cfg = brain.s.whatsapp
        self.tg = tg_bot  # a telegram.Bot, for moving files between the two apps
        self.http = http or httpx.AsyncClient(timeout=60)
        self.seen: OrderedDict[str, None] = OrderedDict()  # Meta sometimes delivers a message twice
        self.tasks: set[asyncio.Task] = set()

    # ---------------------------------------------------------------- Graph API
    @property
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.cfg.token}"}

    async def _post(self, payload: dict) -> dict:
        url = f"{self.cfg.api_base}/{self.cfg.phone_number_id}/messages"
        r = await self.http.post(url, json={"messaging_product": "whatsapp", **payload}, headers=self._auth)
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            err = (data.get("error") or {}) if isinstance(data, dict) else {}
            raise WhatsAppError(err.get("code", r.status_code), err.get("message", r.text[:200]))
        return data

    async def send_text(self, uid: int, text: str, buttons: list[list[Button]] | None = None) -> None:
        body = html_to_wa(text)
        links = [b for row in buttons or [] for b in row if b.url]
        if links:
            body += "\n\n" + "\n".join(f"{html_to_wa(b.label)}: {b.url}" for b in links)
        choices = [b for row in buttons or [] for b in row if b.data]
        to = wa_phone(uid)
        if not choices:
            for part in _chunks(body, 4000):
                await self._post({"to": to, "type": "text", "text": {"body": part, "preview_url": False}})
            return
        parts = _chunks(body, 1000)
        for part in parts[:-1]:
            await self._post({"to": to, "type": "text", "text": {"body": part, "preview_url": False}})
        await self._post({"to": to, "type": "interactive", "interactive": self.interactive(parts[-1] or "…", choices)})

    @staticmethod
    def interactive(body: str, choices: list[Button]) -> dict:
        """Up to 3 short choices -> reply buttons; otherwise a list (max 10 rows)."""
        labels = [html_to_wa(b.label) for b in choices]
        if len(choices) <= 3 and all(len(x) <= 20 for x in labels):
            return {"type": "button", "body": {"text": body},
                    "action": {"buttons": [{"type": "reply", "reply": {"id": b.data[:256], "title": x}}
                                           for b, x in zip(choices, labels, strict=True)]}}
        rows = []
        for b, x in list(zip(choices, labels, strict=True))[:10]:
            row = {"id": b.data[:200], "title": _cut(x, 24)}
            if len(x) > 24:
                row["description"] = _cut(x, 72)
            rows.append(row)
        return {"type": "list", "body": {"text": body},
                "action": {"button": "Choose", "sections": [{"title": "Options", "rows": rows}]}}

    async def send_menu(self, uid: int, text: str, keyboard: list[list[str]]) -> None:
        """WhatsApp has no fixed keyboard: show the menu as a list (Latest, Popular, Alerts, My ID, Help + categories)."""
        from .core import ALERTS, HELP, LATEST, MYBUS, MYFILES, POPULAR, PROFILE

        labels = [x for row in keyboard for x in row]
        fixed = [x for x in (LATEST, POPULAR, MYFILES, ALERTS, PROFILE, HELP) if x in labels]
        cats = [x for x in labels if x not in fixed and x != MYBUS]  # "bus" is typed on WhatsApp
        choices = [Button(x, "kb:" + x) for x in (fixed + cats)[:10]]
        body = _chunks(html_to_wa(text), 1000)
        for part in body[:-1]:
            await self._post({"to": wa_phone(uid), "type": "text", "text": {"body": part, "preview_url": False}})
        rows = [{"id": c.data[:200], "title": _cut(c.label, 24)} for c in choices]
        await self._post({"to": wa_phone(uid), "type": "interactive", "interactive": {
            "type": "list", "body": {"text": body[-1] or "…"},
            "action": {"button": "Menu", "sections": [{"title": "CampusBot", "rows": rows}]}}})

    async def media_id(self, doc) -> str:
        """A WhatsApp media id for this file (cached ~25 days); uploads it from Telegram when needed."""
        if doc.wa_media_id and doc.wa_media_at:
            at = doc.wa_media_at if doc.wa_media_at.tzinfo else doc.wa_media_at.replace(tzinfo=UTC)
            if datetime.now(UTC) - at < MEDIA_TTL:
                return doc.wa_media_id
        if self.tg is None:
            raise WhatsAppError(0, "no Telegram bot to fetch the file from")
        if doc.size and doc.size > MAX_TG_DOWNLOAD:
            raise WhatsAppError(0, "file is bigger than 20 MB")
        f = await self.tg.get_file(doc.file_id)
        data = bytes(await f.download_as_bytearray())
        mime = doc.mime or {"photo": "image/jpeg", "video": "video/mp4", "audio": "audio/mpeg"}.get(
            doc.kind, "application/pdf" if doc.file_name.lower().endswith(".pdf") else "application/octet-stream")
        name = doc.file_name or f"file{doc.id}" + (".jpg" if doc.kind == "photo" else "")
        r = await self.http.post(f"{self.cfg.api_base}/{self.cfg.phone_number_id}/media", headers=self._auth,
                                 data={"messaging_product": "whatsapp", "type": mime},
                                 files={"file": (name, data, mime)})
        if r.status_code >= 400:
            raise WhatsAppError(r.status_code, r.text[:200])
        mid = r.json()["id"]
        await asyncio.to_thread(self.brain.store.update_doc, doc.id, wa_media_id=mid, wa_media_at=datetime.now(UTC))
        return mid

    async def send_image(self, uid: int, data: bytes, caption: str, name: str = "image.png") -> None:
        """A picture the bot made (the QR join poster)."""
        r = await self.http.post(f"{self.cfg.api_base}/{self.cfg.phone_number_id}/media", headers=self._auth,
                                 data={"messaging_product": "whatsapp", "type": "image/png"},
                                 files={"file": (name, data, "image/png")})
        if r.status_code >= 400:
            raise WhatsAppError(r.status_code, r.text[:200])
        await self._post({"to": wa_phone(uid), "type": "image",
                          "image": {"id": r.json()["id"], "caption": _cut(html_to_wa(caption), 1000)}})

    async def send_doc(self, uid: int, doc, caption: str) -> None:
        mid = await self.media_id(doc)
        cap = _cut(html_to_wa(caption), 1000)
        kind = {"photo": "image", "video": "video", "audio": "audio"}.get(doc.kind, "document")
        obj: dict = {"id": mid}
        if kind != "audio":
            obj["caption"] = cap
        if kind == "document":
            obj["filename"] = doc.file_name or f"{_safe(doc.title)}.pdf"
        await self._post({"to": wa_phone(uid), "type": kind, kind: obj})
        if kind == "audio" and cap:
            await self._post({"to": wa_phone(uid), "type": "text", "text": {"body": cap}})

    async def download(self, media_id: str) -> tuple[bytes, str]:
        r = await self.http.get(f"{self.cfg.api_base}/{media_id}", headers=self._auth)
        r.raise_for_status()
        info = r.json()
        f = await self.http.get(info["url"], headers=self._auth)
        f.raise_for_status()
        return f.content, info.get("mime_type", "")

    # ---------------------------------------------------------------- outbox
    def sender(self):
        async def send(uid: int, text: str, doc) -> str:
            seen = await asyncio.to_thread(self.brain.store.last_seen, uid)
            if seen is None or datetime.now(UTC) - seen > WINDOW:
                return "skip"  # outside the free 24 h window: WhatsApp would charge (or refuse)
            try:
                if doc is not None and not hasattr(doc, "file_unique_id"):  # e.g. a bus-row picture: send the text
                    doc = None
                if doc is not None:
                    try:
                        await self.send_doc(uid, doc, f"{text}\n\n{self.brain.caption(doc)}")
                        return "ok"
                    except WhatsAppError as e:
                        if e.code in RE_ENGAGE:
                            return "skip"
                        log.info("whatsapp file to %s failed (%s); sending text instead", uid, e)
                await self.send_text(uid, text)
                return "ok"
            except WhatsAppError as e:
                return "skip" if e.code in RE_ENGAGE else "fail"
            except httpx.HTTPError as e:
                log.info("whatsapp send to %s failed: %s", uid, e)
                return "fail"

        return send

    # ---------------------------------------------------------------- incoming
    def accept(self, payload: dict) -> int:
        """Called by the web route: start handling every message in the background. Returns how many."""
        n = 0
        for msg, name in self.messages(payload):
            mid = msg.get("id", "")
            if mid in self.seen:
                continue
            self.seen[mid] = None
            while len(self.seen) > 2000:
                self.seen.popitem(last=False)
            task = asyncio.get_running_loop().create_task(self.handle(msg, name))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
            n += 1
        return n

    @staticmethod
    def messages(payload: dict):
        for entry in payload.get("entry") or []:
            for ch in entry.get("changes") or []:
                value = ch.get("value") or {}
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts") or []}
                for m in value.get("messages") or []:
                    yield m, names.get(m.get("from"), "")

    async def handle(self, msg: dict, name: str = "") -> None:
        uid = wa_user_id(msg.get("from", ""))
        if not uid:
            return
        user = User(uid, name or msg.get("from", ""), "")
        try:
            replies = await self.route(user, msg)
            await self.render(user, replies)
        except Exception:  # noqa: BLE001 - one bad message must never stop the bot
            log.exception("whatsapp message from %s failed", uid)
            try:
                await self.send_text(uid, "😓 Something went wrong. Please try again in a moment.")
            except Exception:  # noqa: BLE001
                pass

    async def route(self, user: User, msg: dict) -> list[Reply]:
        b = self.brain
        kind = msg.get("type")
        new = await asyncio.to_thread(b.store.last_seen, user.id) is None
        if kind == "interactive":
            it = msg.get("interactive") or {}
            data = (it.get("button_reply") or it.get("list_reply") or {}).get("id", "")
            if data.startswith("kb:"):
                return await asyncio.to_thread(b.text, user, data[3:])
            return await asyncio.to_thread(b.button, user, data) if data else []
        if kind == "button":  # a quick-reply button of a template message
            return await asyncio.to_thread(b.text, user, (msg.get("button") or {}).get("text", ""))
        if kind == "audio" and ((msg.get("audio") or {}).get("voice") or not await asyncio.to_thread(b.is_admin, user.id)):
            return await self.on_voice(user, msg)  # 🎤 a voice note is a question or a search, not an upload
        if kind in ("document", "image", "video", "audio"):
            return await self.on_file(user, msg, kind)
        if kind != "text":
            return [Text("🙂 Send me text (like <code>cn qb</code>) and I'll find the file.")]
        text = ((msg.get("text") or {}).get("body") or "").strip()
        if not text:
            return []
        low = text.lower()
        if low in GREETINGS:
            return await asyncio.to_thread(b.start, user, "")
        if text.startswith("/"):
            out: list[Reply] = []
            for name, rest in split_commands(text)[:10]:  # several commands pasted in one message: run each
                out += await self.command(user, name, rest)
            return out
        out = await asyncio.to_thread(b.text, user, text)
        if new:  # first message ever: welcome first, then the answer (unless the answer is that same welcome)
            hello = (await asyncio.to_thread(b.start, user, ""))[:1]
            if not (out and hello and getattr(out[0], "text", None) == getattr(hello[0], "text", "")):
                out = hello + out
        return out

    async def command(self, user: User, name: str, arg: str) -> list[Reply]:
        b = self.brain
        if name == "start":
            return await asyncio.to_thread(b.start, user, arg)
        if name == "help":
            return await asyncio.to_thread(b.help, user)
        if name == "adminhelp":
            return await asyncio.to_thread(b.admin_help, user)
        if name == "latest":
            return await asyncio.to_thread(b.latest, user, 0)
        if name in ("alerts", "subscribe"):
            return await asyncio.to_thread(b.alerts, user)
        if name == "find":
            return await asyncio.to_thread(b.search, user, arg, 0) if arg else [Text("Usage: <code>/find cn qb</code>")]
        if name == "myid":
            return await asyncio.to_thread(b.myid, user, arg)
        if name == "myseat":
            return await asyncio.to_thread(b.myseat, user)
        if name == "myexams":
            return await asyncio.to_thread(b.myexams, user)
        if name in ("mybus", "bus"):
            return await asyncio.to_thread(b.mybus, user)
        if name == "ask":
            return await asyncio.to_thread(b.ask, user, arg)
        if name == "profile":
            return await asyncio.to_thread(b.profile_menu, user)
        if name == "popular":
            return await asyncio.to_thread(b.popular, user)
        if name in ("lang", "language"):
            return await asyncio.to_thread(b.language_menu, user)
        if name in ("myfiles", "saved"):
            return await asyncio.to_thread(b.my_files, user)
        if name == "repeated":
            return await asyncio.to_thread(b.repeated_questions, user, arg)
        if name in ("mute", "unmute"):
            return await asyncio.to_thread(b.mute, user, name == "mute")
        if name in NO_WA:
            return [Text("This tool works in the Telegram bot only.")]
        return await asyncio.to_thread(b.command, user, name, arg)

    async def on_voice(self, user: User, msg: dict) -> list[Reply]:
        media = msg.get("audio") or {}
        if not media.get("id"):
            return []
        try:
            data, mime = await self.download(media["id"])
        except (WhatsAppError, httpx.HTTPError):
            return [Text("🎤 I couldn't download that voice note. Please try again, or type it.")]
        return await asyncio.to_thread(self.brain.voice, user, data, media.get("mime_type") or mime or "audio/ogg")

    async def on_file(self, user: User, msg: dict, kind: str) -> list[Reply]:
        b = self.brain
        media = msg.get(kind) or {}
        caption = media.get("caption", "") or ""
        if not await asyncio.to_thread(b.is_admin, user.id):
            return await asyncio.to_thread(b.upload, user, FileInfo("", "", "document", "", "", 0), caption, "")
        if not (self.tg and self.cfg.storage_chat_id):
            return [Text("⚠️ To save files sent on WhatsApp, the owner must set <code>STORAGE_CHAT_ID</code> "
                         "(a private Telegram channel where the bot is admin). Until then, upload on Telegram.")]
        data, mime = await self.download(media["id"])
        mime = media.get("mime_type") or mime
        fname = media.get("filename") or {"image": "photo.jpg", "video": "video.mp4", "audio": "audio.mp3"}.get(kind, "file")
        info = await self.to_telegram(data, fname, mime, kind, caption)
        dup = await asyncio.to_thread(b.store.find_duplicate, info.file_unique_id)
        body, ocr = ("", False) if dup else await self.read_text(data, info)
        replies = await asyncio.to_thread(b.upload, user, info, caption, body, ocr, data)
        saved = await asyncio.to_thread(b.store.find_duplicate, info.file_unique_id)
        if saved and not dup:  # meaning-search vector in the background
            task = asyncio.get_running_loop().create_task(asyncio.to_thread(b.after_upload, saved.id))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        return replies

    async def to_telegram(self, data: bytes, fname: str, mime: str, kind: str, caption: str) -> FileInfo:
        chat = self.cfg.storage_chat_id
        cap = _cut(f"From WhatsApp: {caption}", 1000)
        if kind == "image":
            m = await self.tg.send_photo(chat, photo=data, caption=cap)
            p = m.photo[-1]
            return FileInfo(p.file_id, p.file_unique_id, "photo", "", "image/jpeg", p.file_size or len(data))
        m = await self.tg.send_document(chat, document=data, filename=fname, caption=cap)
        d = m.document
        return FileInfo(d.file_id, d.file_unique_id, "document", d.file_name or fname, d.mime_type or mime,
                        d.file_size or len(data))

    async def read_text(self, data: bytes, info: FileInfo) -> tuple[str, bool]:
        is_image = info.kind == "photo" or info.mime.startswith("image/")
        is_pdf = info.file_name.lower().endswith(".pdf") or info.mime == "application/pdf"
        body = "" if is_image else await asyncio.to_thread(extract, data, info.file_name, info.mime)
        if (is_image or is_pdf) and len(body.strip()) < 80 and self.brain.ai.can_ocr:
            text = await asyncio.to_thread(self.brain.ai.ocr, data, "application/pdf" if is_pdf else "image/jpeg")
            if text:
                return text[:100_000], True
        return body, False

    # ---------------------------------------------------------------- replies
    async def render(self, user: User, replies: list[Reply]) -> None:
        has_text = any(isinstance(r, (Text, SendDoc)) for r in replies)
        for r in replies:
            try:
                if isinstance(r, Toast):
                    if not has_text:
                        await self.send_text(user.id, r.text)
                elif isinstance(r, Text):
                    if r.keyboard and not r.buttons:
                        await self.send_menu(user.id, r.text, r.keyboard)
                    else:
                        await self.send_text(user.id, r.text, r.buttons)
                elif isinstance(r, SendDoc):
                    try:
                        await self.send_doc(user.id, r.doc, r.caption)
                        if any(b.data for row in r.buttons or [] for b in row):
                            await self.send_text(user.id, "👆", [[b for b in row if b.data] for row in r.buttons])
                    except WhatsAppError as e:
                        log.warning("could not send file #%s on WhatsApp: %s", r.doc.id, e)
                        link = self.brain.share_link(r.doc)
                        await self.send_text(user.id, f"⚠️ I couldn't send <b>{r.doc.title}</b> here "
                                             f"(files over 20 MB only work on Telegram)." + (f"\n{link}" if link else ""))
                elif isinstance(r, SendPhoto):
                    await self.send_image(user.id, r.data, r.caption, r.file_name)
                elif isinstance(r, RunJob):
                    await self.send_text(user.id, "💾 Backups are sent from the Telegram bot: use "
                                                  "<code>/jobs run backup</code> there.")
                elif isinstance(r, (Notify, PersonalNotify)):
                    items = list(r.items) if isinstance(r, PersonalNotify) else [(u, r.text, r.doc) for u in r.user_ids]
                    task = asyncio.get_running_loop().create_task(self.brain.outbox.deliver(items, user.id))
                    self.tasks.add(task)
                    task.add_done_callback(self.tasks.discard)
            except WhatsAppError as e:
                log.warning("whatsapp reply to %s failed: %s", user.id, e)


RE_ENGAGE = {131047, 131026, 470}  # outside the 24 h window / not reachable


class WhatsAppError(Exception):
    def __init__(self, code, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def _chunks(text: str, n: int) -> list[str]:
    if len(text) <= n:
        return [text]
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > n:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:n])
            line = line[n:]
        if len(cur) + len(line) + 1 > n:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def _safe(title: str) -> str:
    return re.sub(r"[^\w\- ]+", "", title).strip()[:60] or "file"


def routes(brain: Brain, tg_bot=None):
    """Starlette routes for /whatsapp (verification GET + messages POST)."""
    from starlette.requests import Request
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    wa = WhatsAppBot(brain, tg_bot)
    brain.outbox.register("wa", wa.sender())

    async def verify(request: Request) -> PlainTextResponse:
        q = request.query_params
        if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == wa.cfg.verify_token and wa.cfg.verify_token:
            return PlainTextResponse(q.get("hub.challenge", ""))
        return PlainTextResponse("forbidden", status_code=403)

    async def incoming(request: Request) -> PlainTextResponse:
        body = await request.body()
        if not verify_signature(wa.cfg.app_secret, body, request.headers.get("X-Hub-Signature-256")):
            return PlainTextResponse("forbidden", status_code=403)
        try:
            import json

            payload = json.loads(body)
        except ValueError:
            return PlainTextResponse("bad request", status_code=400)
        wa.accept(payload)
        return PlainTextResponse("ok")  # answer fast; Meta retries slow webhooks

    return wa, [Route("/whatsapp", verify, methods=["GET"]), Route("/whatsapp", incoming, methods=["POST"])]
