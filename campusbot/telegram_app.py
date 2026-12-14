"""Telegram adapter: turns Telegram updates into Brain calls and Brain replies into Telegram messages."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import threading
import time
from datetime import date
from typing import Any

from telegram import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ChatType, ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from . import bus
from .bus import BusPhoto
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
    WithButtons,
    split_commands,
)
from .extract import extract

log = logging.getLogger("campusbot")

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)
MAX_DOWNLOAD = 20 * 1024 * 1024  # bots can download files up to 20 MB (bigger files are still saved)
TEXT_TYPES = (".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".csv", ".md", ".json")
ADMIN_COMMANDS = ["stats", "missing", "recent", "delete", "restore", "rename", "setcat", "broadcast",
                  "addadmin", "removeadmin", "admins", "alias", "unalias", "aliases", "forget", "aistatus",
                  "studentview", "invite", "setrole", "removerole", "team", "notice", "deptcode", "exams", "sections",
                  "combine", "groups", "uncombine", "classstats", "mystats", "jobs", "nobus", "trash", "autohide", "requests",
                  # v4: people, links, the college page, and the platform (many colleges)
                  "staffname", "links", "joinposter", "poster", "qr", "remove", "kick", "move", "promote", "settings",
                  "college", "years", "colleges", "go", "switch", "addcollege", "renamecollege", "ailimit",
                  "pausecollege", "resumecollege", "trusted", "untrust", "newcollege", "join",
                  # v4.1: class lists
                  "roster", "classlist", "notjoined"]


STUDENT_COMMANDS = ["today", "tomorrow", "timetable", "schedule", "calendar", "holidays", "fee", "fees", "brief",
                    "morning"]  # v4.1


# --------------------------------------------------------------------------- helpers


def user_of(update: Update) -> User:
    u = update.effective_user
    if u is None:
        return User(0)
    return User(u.id, u.full_name or "", u.username or "")


def is_private(update: Update) -> bool:
    return bool(update.effective_chat and update.effective_chat.type == ChatType.PRIVATE)


def markup(rows: list[list[Button]]) -> InlineKeyboardMarkup | None:
    if not rows:
        return None
    out = []
    for row in rows:
        out.append([InlineKeyboardButton(b.label, url=b.url) if b.url else
                    InlineKeyboardButton(b.label, callback_data=(b.data or "x")[:64]) for b in row])
    return InlineKeyboardMarkup(out)


def file_info(msg: Message) -> FileInfo | None:
    if msg.document:
        d = msg.document
        return FileInfo(d.file_id, d.file_unique_id, "document", d.file_name or "", d.mime_type or "", d.file_size or 0)
    if msg.photo:
        p = msg.photo[-1]  # biggest size
        return FileInfo(p.file_id, p.file_unique_id, "photo", "", "image/jpeg", p.file_size or 0)
    if msg.video:
        v = msg.video
        return FileInfo(v.file_id, v.file_unique_id, "video", v.file_name or "", v.mime_type or "", v.file_size or 0)
    if msg.audio:
        a = msg.audio
        return FileInfo(a.file_id, a.file_unique_id, "audio", a.file_name or "", a.mime_type or "", a.file_size or 0)
    return None


def split_html(text: str, limit: int) -> list[str]:
    """Split a long message on line breaks. Every line we build has its own closed tags, so parts stay valid."""
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:  # a single giant line: cut it (plain text only reaches here)
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts


def fit_html(text: str, limit: int) -> str:
    """Keep whole lines that fit (so HTML tags stay closed) and add … when something was cut."""
    if len(text) <= limit:
        return text
    out = split_html(text, limit - 2)[0]
    return out + "\n…"


def _secs(retry_after: Any) -> float:
    return retry_after.total_seconds() if hasattr(retry_after, "total_seconds") else float(retry_after)


async def send_file(bot, chat_id: int, doc, caption: str, reply_markup=None) -> None:
    kw = {"chat_id": chat_id, "caption": caption[:1024], "parse_mode": ParseMode.HTML, "reply_markup": reply_markup}
    if doc.kind == "photo":
        await bot.send_photo(photo=doc.file_id, **kw)
    elif doc.kind == "video":
        await bot.send_video(video=doc.file_id, **kw)
    elif doc.kind == "audio":
        await bot.send_audio(audio=doc.file_id, **kw)
    else:
        await bot.send_document(document=doc.file_id, **kw)


# --------------------------------------------------------------------------- the adapter


class TelegramBot:
    def __init__(self, brain: Brain):
        self.brain = brain
        self.groups: dict[str, tuple[str, float]] = {}  # media_group_id -> (caption, time) for albums
        self.first_tick = 20.0  # seconds after start-up before the first scheduled-job check
        self.tick = 15.0  # how often the scheduler looks for due jobs and finished bus sheets
        self.crops: dict[tuple, str] = {}  # (sheet photo, row) -> Telegram file id of the cropped picture
        self.photos: dict[str, bytes] = {}  # sheet photos downloaded for cropping (cleared often)
        self.last_data: dict[str, bytes] = {}  # file bytes from read_text, picked up right after by on_file

    # ---------------------------------------------------------------- rendering
    async def render(self, update: Update, context: ContextTypes.DEFAULT_TYPE, replies: list[Reply]) -> None:
        query = update.callback_query
        chat_id = update.effective_chat.id if update.effective_chat else None
        answered = False
        private = is_private(update)
        for r in replies:
            try:
                if isinstance(r, Toast):
                    if query and not answered:
                        answered = True
                        try:
                            await query.answer(r.text[:200])
                        except BadRequest:  # the button press is too old to answer: harmless
                            pass
                elif isinstance(r, Text):
                    await self._send_text(context, query, chat_id, r, private)
                elif isinstance(r, SendDoc) and chat_id is not None:
                    try:
                        await send_file(context.bot, chat_id, r.doc, fit_html(r.caption, 1024), markup(r.buttons))
                    except BadRequest as e:
                        log.warning("could not send file #%s: %s", r.doc.id, e)
                        await context.bot.send_message(
                            chat_id, "⚠️ Telegram couldn't send this file (it may have been uploaded to a different "
                            "bot). An admin needs to upload it again.")
                elif isinstance(r, (Notify, PersonalNotify)):
                    context.application.create_task(self.notify(context, r, chat_id))
                elif isinstance(r, RunJob):
                    who = self.brain.brain_for(r.report_to) if r.report_to else None
                    context.application.create_task(self.run_job(context.bot, r, who))
                elif isinstance(r, SendPhoto) and chat_id is not None:
                    await context.bot.send_photo(chat_id, photo=r.data, caption=fit_html(r.caption, 1024),
                                                 parse_mode=ParseMode.HTML)
            except Forbidden:
                if update.effective_user:
                    await asyncio.to_thread(self.brain.store.mark_blocked, update.effective_user.id)
        if query and not answered:
            try:
                await query.answer()
            except TelegramError:
                pass

    async def _send_text(self, context, query, chat_id: int | None, r: Text, private: bool) -> None:
        if r.edit and query and query.message:
            try:
                await query.edit_message_text(fit_html(r.text, 4096), parse_mode=ParseMode.HTML,
                                              reply_markup=markup(r.buttons), link_preview_options=NO_PREVIEW)
                return
            except BadRequest as e:
                if "not modified" in str(e).lower():
                    return
                log.info("edit failed (%s); sending a new message instead", e)  # e.g. the old message was deleted
        if chat_id is None:
            return
        rm: Any = markup(r.buttons)
        if rm is None and r.keyboard and private:
            # folds away after a tap (the ⊞ icon next to the message box brings it back), so the chat stays readable
            rm = ReplyKeyboardMarkup(r.keyboard, resize_keyboard=True, one_time_keyboard=True)
        chunks = split_html(r.text, 4096)
        for i, chunk in enumerate(chunks):  # long lists are split; buttons go on the last part
            await context.bot.send_message(chat_id, chunk, parse_mode=ParseMode.HTML,
                                           reply_markup=rm if i == len(chunks) - 1 else None,
                                           link_preview_options=NO_PREVIEW)

    def sender(self, bot):
        """How the outbox sends one Telegram message (used for alerts to many people)."""

        async def send(uid: int, text: str, doc) -> str:
            for _attempt in range(2):
                try:
                    if isinstance(doc, BusPhoto):  # today's bus: the person's row cut out of the sheet as proof
                        await self.send_bus_photo(bot, uid, text, doc)
                    elif hasattr(doc, "receipt_file_id"):  # v4.1: a fee receipt, for the class teacher
                        await bot.send_photo(uid, photo=doc.receipt_file_id, caption=fit_html(text, 1024),
                                             parse_mode=ParseMode.HTML)
                    elif isinstance(doc, WithButtons):  # v4.1: approve / paid buttons for one person
                        await bot.send_message(uid, fit_html(text, 4096), parse_mode=ParseMode.HTML,
                                               reply_markup=markup(doc.buttons), link_preview_options=NO_PREVIEW)
                    elif doc is not None:
                        await send_file(bot, uid, doc, fit_html(f"{text}\n\n{self.brain.caption(doc)}", 1024))
                    else:
                        for chunk in split_html(text, 4096):
                            await bot.send_message(uid, chunk, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW)
                    return "ok"
                except RetryAfter as e:
                    await asyncio.sleep(_secs(e.retry_after) + 0.5)
                except Forbidden:
                    return "blocked"
                except TelegramError as e:
                    log.info("telegram send to %s failed: %s", uid, e)
                    return "fail"
            return "fail"

        return send

    async def send_bus_photo(self, bot, uid: int, text: str, photo: BusPhoto) -> None:
        """Send the cropped row (uploaded once, then re-used by Telegram file id); the full photo if cropping fails."""
        cache_key = (photo.file_id, photo.box)
        sent_id = self.crops.get(cache_key)
        caption = fit_html(text, 1024)
        if sent_id:
            await bot.send_photo(uid, photo=sent_id, caption=caption, parse_mode=ParseMode.HTML)
            return
        data = None
        if photo.box:
            try:
                original = self.photos.get(photo.file_id)
                if original is None:
                    f = await bot.get_file(photo.file_id)
                    original = bytes(await f.download_as_bytearray())
                    self.photos[photo.file_id] = original
                data = await asyncio.to_thread(bus.crop, original, list(photo.box))
            except TelegramError as e:
                log.info("could not download the bus sheet photo: %s", e)
        msg = await bot.send_photo(uid, photo=data or photo.file_id, caption=caption, parse_mode=ParseMode.HTML)
        try:
            self.crops[cache_key] = msg.photo[-1].file_id
        except (AttributeError, IndexError, TypeError):
            pass
        if len(self.photos) > 20:
            self.photos.clear()
        if len(self.crops) > 2000:
            self.crops.clear()

    async def send_bus(self, bot, force: bool = False, report_to: int = 0, brain=None) -> None:
        """Send each person their bus from the sheet pages waiting to go out (one college)."""
        from . import jobs

        brain = brain or self.brain.primary
        today = jobs.now_local().date()
        items, posters, summary = await asyncio.to_thread(bus.prepare, brain, today, force)
        if not summary:
            if report_to:
                await bot.send_message(report_to, "🚌 There's no new bus sheet waiting to be sent.")
            return
        for uid in dict.fromkeys([*posters, *([report_to] if report_to else [])]):
            try:
                await bot.send_message(uid, summary, parse_mode=ParseMode.HTML)
            except TelegramError:
                pass
        if items:
            if "tg" not in self.brain.outbox.senders:
                self.brain.outbox.register("tg", self.sender(bot))
            counts = await self.brain.outbox.deliver(items, None)
            log.info("bus alerts: %s", counts)

    async def ask_holiday(self, bot, brain=None) -> None:
        """17:00 the day before a public holiday: ask the admins whether college is closed."""
        from . import jobs

        q = await asyncio.to_thread(bus.holiday_question, brain or self.brain.primary, jobs.now_local().date())
        if not q:
            return
        who, day, name = q
        d = date.fromisoformat(day)
        buttons = [[Button("🏖 Holiday (no bus)", f"busday:holiday:{day}"), Button("🏫 College day", f"busday:college:{day}")],
                   [Button("🏖 Holiday for more days…", f"nobusask:{day}")]]
        text = f"📅 Tomorrow, <b>{d.strftime('%a %d %b')}</b>, is <b>{name}</b>. Is college closed?"
        for uid in who:
            try:
                await bot.send_message(uid, text, parse_mode=ParseMode.HTML, reply_markup=markup(buttons))
            except TelegramError:
                pass

    async def notify_bot(self, bot, n) -> None:
        if "tg" not in self.brain.outbox.senders:
            self.brain.outbox.register("tg", self.sender(bot))
        items = list(n.items) if isinstance(n, PersonalNotify) else [(uid, n.text, n.doc) for uid in n.user_ids]
        await self.brain.outbox.deliver(items, None)

    async def notify(self, context: ContextTypes.DEFAULT_TYPE, n, report_to: int | None) -> None:
        if "tg" not in self.brain.outbox.senders:
            self.brain.outbox.register("tg", self.sender(context.bot))
        if isinstance(n, PersonalNotify):
            items = list(n.items)
        else:
            items = [(uid, n.text, n.doc) for uid in n.user_ids]
        await self.brain.outbox.deliver(items, report_to)

    # ---------------------------------------------------------------- handlers
    async def on_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        arg = context.args[0] if context.args else ""
        await self.render(update, context, await asyncio.to_thread(self.brain.start, user_of(update), arg))

    async def on_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.help, user_of(update)))

    async def on_admin_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.admin_help, user_of(update)))

    async def on_latest(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.latest, user_of(update), 0))

    async def on_alerts(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.alerts, user_of(update)))

    async def on_find(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = " ".join(context.args or [])
        if not q:
            await self.render(update, context, [Text("Usage: <code>/find cn qb</code>")])
            return
        await self.render(update, context, await asyncio.to_thread(self.brain.search, user_of(update), q, 0))

    async def on_admin_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if not msg or not msg.text:
            return
        for name, rest in split_commands(msg.text)[:10]:  # several commands pasted in one message: run each
            if name == "aistatus" and update.effective_chat and \
                    await asyncio.to_thread(self.brain.is_admin, user_of(update).id):
                try:  # the live check calls each AI model once; tell the admin it takes a little while
                    await context.bot.send_message(update.effective_chat.id,
                                                   "⏳ Testing each AI model live. This takes 10–60 seconds…")
                except TelegramError:
                    pass
            await self.render(update, context, await asyncio.to_thread(self.brain.command, user_of(update), name, rest))

    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if not msg or not msg.text:
            return
        await self.render(update, context, await asyncio.to_thread(self.brain.text, user_of(update), msg.text))

    async def on_button(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if not q or not q.data:
            return
        await self.render(update, context, await asyncio.to_thread(self.brain.button, user_of(update), q.data))

    async def read_text(self, context: ContextTypes.DEFAULT_TYPE, info: FileInfo, chat_id: int | None,
                        skip_ocr: bool = False) -> tuple[str, bool]:
        """Text inside the file; photos and scanned PDFs are read by AI (if a Gemini key is set).
        The downloaded bytes are kept in self.last_data[file_unique_id] for a moment (the bus sheet needs them)."""
        name = info.file_name.lower()
        is_image = info.kind == "photo" or info.mime.startswith("image/")
        is_pdf = name.endswith(".pdf") or info.mime == "application/pdf"
        if info.size > MAX_DOWNLOAD or not (name.endswith(TEXT_TYPES) or is_pdf or is_image):
            return "", False
        try:
            tg_file = await context.bot.get_file(info.file_id)
            data = bytes(await tg_file.download_as_bytearray())
        except TelegramError as e:
            log.warning("download failed for %s: %s", info.file_name or info.kind, e)
            return "", False
        self.last_data[info.file_unique_id] = data
        if skip_ocr:
            return "", False
        body = "" if is_image else await asyncio.to_thread(extract, data, info.file_name, info.mime)
        if (is_image or is_pdf) and len(body.strip()) < 80 and self.brain.ai.can_ocr:
            if chat_id is not None:
                try:
                    await context.bot.send_message(chat_id, "⏳ This looks like a photo or a scan. Reading its text "
                                                            "with AI (a few seconds)…")
                except TelegramError:
                    pass
            mime = "application/pdf" if is_pdf else (info.mime if info.mime.startswith("image/") else "image/jpeg")
            text = await asyncio.to_thread(self.brain.ai.ocr, data, mime)
            if text:
                return text[:100_000], True
        return body, False

    async def on_file(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if not msg:
            return
        info = file_info(msg)
        if not info:
            return
        user = user_of(update)
        if not await asyncio.to_thread(self.brain.is_admin, user.id):
            if is_private(update):  # stay quiet in groups when students share files
                await self.render(update, context, await asyncio.to_thread(self.brain.upload, user, info, "", ""))
            return
        if msg.media_group_id and not msg.caption:
            for _ in range(30):  # albums arrive as separate messages, handled in parallel: wait for the captioned one
                if msg.media_group_id in self.groups:
                    break
                await asyncio.sleep(0.05)
        caption = self._caption(msg)
        if not is_private(update) and "#" not in caption:
            return  # in class groups, admins save a file on purpose by adding a #hashtag to the caption
        chat_id = update.effective_chat.id if update.effective_chat else None
        dup = await asyncio.to_thread(self.brain.find_duplicate, user, info.file_unique_id)
        sheet = bus.looks_like_sheet(caption, "")  # a #bus photo is read as a table, not as plain text
        body, ocr = ("", False) if dup else await self.read_text(context, info, chat_id, skip_ocr=sheet)
        data = self.last_data.pop(info.file_unique_id, None)
        replies = await asyncio.to_thread(self.brain.upload, user, info, caption, body, ocr, data)
        await self.render(update, context, replies)
        saved = await asyncio.to_thread(self.brain.find_duplicate, user, info.file_unique_id)
        if saved and not dup:  # meaning-search vector in the background
            context.application.create_task(asyncio.to_thread(self.brain.after_upload, saved.id))

    async def on_reindex(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Admins: read old photos/scans with AI and rebuild meaning search."""
        user = user_of(update)
        chat_id = update.effective_chat.id if update.effective_chat else None
        b = await asyncio.to_thread(self.brain.brain_for, user.id)
        if b is None or not await asyncio.to_thread(b.is_top, user.id) or chat_id is None:
            await self.render(update, context, [Text("/reindex is for the owner and the dean.")])
            return
        if not self.brain.ai.enabled:
            await self.render(update, context, [Text("Add GEMINI_API_KEY first (see /aistatus).")])
            return
        docs = await asyncio.to_thread(b.store.all_docs, 0)
        todo = [d for d in docs if not d.body and (d.kind == "photo" or d.mime.startswith("image/")
                                                    or d.file_name.lower().endswith(".pdf"))][:50]
        # seating PDFs saved before v3.1 were read without the page layout: read them again for hall/row/seat
        todo += [d for d in docs if d.category == "seating" and d.body and not d.ocr
                 and d.file_name.lower().endswith(".pdf") and "[Row" not in d.body and d not in todo][:20]
        await context.bot.send_message(chat_id, f"🔄 Reading {len(todo)} photo/scan file(s) and rebuilding meaning "
                                                "search. I'll tell you when it's done.")
        read = 0
        for d in todo:
            info = FileInfo(d.file_id, d.file_unique_id, d.kind, d.file_name, d.mime, d.size)
            body, ocr = await self.read_text(context, info, None)
            self.last_data.pop(info.file_unique_id, None)
            if body:
                await asyncio.to_thread(b.store.update_doc, d.id, body=body, ocr=ocr)
                read += 1
        if read:  # texts changed: embed those files again
            for d in todo:
                fresh = await asyncio.to_thread(b.store.get, d.id)
                if fresh and fresh.body:
                    await asyncio.to_thread(b.finder.semantic.ensure, [fresh])
                    await asyncio.to_thread(b.asker.index_doc, fresh)
        n = await asyncio.to_thread(b.finder.semantic.backfill)
        await asyncio.to_thread(b.asker.backfill)
        await context.bot.send_message(chat_id, f"✅ Done. Read text from {read} file(s); added {n} file(s) to "
                                                "meaning search. /aistatus shows the totals.")

    async def on_ask(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = " ".join(context.args or [])
        chat_id = update.effective_chat.id if update.effective_chat else None
        if q and chat_id is not None and self.brain.ai_ready:
            try:
                await context.bot.send_chat_action(chat_id, "typing")
            except TelegramError:
                pass
        await self.render(update, context, await asyncio.to_thread(self.brain.ask, user_of(update), q))

    async def on_myfiles(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.my_files, user_of(update)))

    async def on_repeated(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        subject = " ".join(context.args or [])
        await self.render(update, context,
                          await asyncio.to_thread(self.brain.repeated_questions, user_of(update), subject))

    async def on_lang(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.language_menu, user_of(update)))

    async def on_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """🎤 Voice note in a private chat: AI writes it down (English letters), then search or Ask mode."""
        msg = update.effective_message
        if not msg or not msg.voice:
            return
        chat_id = update.effective_chat.id if update.effective_chat else None
        if msg.voice.file_size and msg.voice.file_size > MAX_DOWNLOAD:
            await self.render(update, context, [Text("🎤 That voice note is too long. Please keep it under a minute.")])
            return
        try:
            if chat_id is not None:
                await context.bot.send_chat_action(chat_id, "typing")
            f = await context.bot.get_file(msg.voice.file_id)
            data = bytes(await f.download_as_bytearray())
        except TelegramError as e:
            log.warning("voice download failed: %s", e)
            await self.render(update, context, [Text("🎤 I couldn't get that voice note. Please try again, or type it.")])
            return
        mime = msg.voice.mime_type or "audio/ogg"
        await self.render(update, context, await asyncio.to_thread(self.brain.voice, user_of(update), data, mime))

    async def on_popular(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.popular, user_of(update)))

    async def on_myid(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        arg = " ".join(context.args or [])
        await self.render(update, context, await asyncio.to_thread(self.brain.myid, user_of(update), arg))

    async def on_mybus(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.mybus, user_of(update)))

    async def on_student_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if not msg or not msg.text:
            return
        name, _, arg = msg.text.lstrip("/").partition(" ")
        name = name.split("@")[0].lower()
        await self.render(update, context, await asyncio.to_thread(self.brain.student_command, user_of(update), name, arg))

    async def on_myexams(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.myexams, user_of(update)))

    # ---------------------------------------------------------------- scheduled jobs
    async def send_backup(self, bot, report_to: int = 0) -> bool:
        from . import jobs

        target = jobs.backup_target(self.brain)
        if not target:
            return False
        try:
            data = await asyncio.to_thread(self.brain.store.backup)
            await bot.send_document(target, document=data, filename=jobs.backup_name(),
                                    caption=f"💾 CampusBot backup ({len(data) // 1024 + 1} KB). Keep it; restore with "
                                            "python -m campusbot.backup restore FILE")
            if report_to and report_to != target:
                await bot.send_message(report_to, "💾 Backup sent to the storage channel.")
            return True
        except (TelegramError, OSError) as e:
            log.warning("backup failed: %s", e)
            if report_to:
                try:
                    await bot.send_message(report_to, f"⚠️ Backup failed: {e}")
                except TelegramError:
                    pass
            return False

    async def run_job(self, bot, job, brain=None) -> None:
        """One scheduled job for one college (the backup is the whole database)."""
        from . import jobs

        brain = brain or self.brain.primary
        if job.name == "backup":
            await self.send_backup(bot, report_to=getattr(job, "report_to", 0))
            return
        if job.name == "holidayask":
            await self.ask_holiday(bot, brain)
            return
        if job.name == "bus":
            await self.send_bus(bot, force=True, report_to=getattr(job, "report_to", 0), brain=brain)
            return
        today = jobs.now_local().date()
        build = jobs.BUILDERS[job.name]
        items = await asyncio.to_thread(build, brain, today)
        if not items:
            return
        owners = sorted(u for u in self.brain.s.owner_ids if u > 0) if brain is self.brain.primary else []
        if "tg" not in self.brain.outbox.senders:
            self.brain.outbox.register("tg", self.sender(bot))
        counts = await self.brain.outbox.deliver(items, None)
        log.info("job %s: %s", job.name, counts)
        if owners and job.name == "reminder":
            try:
                await bot.send_message(owners[0], f"⏰ Tonight's exam reminders: {counts.get('ok', 0)} sent, "
                                                  f"{counts.get('skip', 0) + counts.get('fail', 0)} not delivered.")
            except TelegramError:
                pass

    async def scheduler(self, app: Application) -> None:
        """Every minute: run any job that is due (exam reminders, weekly report, backup). Never crashes the bot."""
        from . import jobs

        await asyncio.sleep(self.first_tick)
        while True:
            primary = self.brain.primary
            for b in await asyncio.to_thread(self.brain.brains):  # every college that isn't paused, one by one
                try:
                    await self.send_bus(app.bot, brain=b)  # a bus sheet album that finished arriving goes out now
                    for n in await asyncio.to_thread(b.due_sends):  # seating plans / timetables, each their own
                        await self.notify_bot(app.bot, n)
                    for job in await asyncio.to_thread(jobs.due, b.store):
                        await asyncio.to_thread(jobs.mark_done, b.store, job)  # first, so it never repeats
                        if job.name == "backup" and b is not primary:
                            continue  # one backup of the whole database is enough
                        log.info("running scheduled job %s for college %s", job.name, b.cid)
                        await self.run_job(app.bot, job, b)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - a scheduled job must never take the bot down
                    log.exception("scheduled job failed (college %s)", b.cid)
            await asyncio.sleep(self.tick)

    async def post_shutdown(self, app: Application) -> None:
        task = getattr(self, "_scheduler_task", None)
        if task:
            task.cancel()

    async def on_myseat(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.myseat, user_of(update)))

    async def on_profile(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.render(update, context, await asyncio.to_thread(self.brain.profile_menu, user_of(update)))

    def _caption(self, msg: Message) -> str:
        """Albums: Telegram puts the caption only on the first file, so reuse it for the rest."""
        now = time.monotonic()
        for k in [k for k, (_, t) in self.groups.items() if now - t > 120]:
            self.groups.pop(k, None)
        caption = msg.caption or ""
        if msg.media_group_id:
            if caption:
                self.groups[msg.media_group_id] = (caption, now)
            else:
                caption = self.groups.get(msg.media_group_id, ("", now))[0]
        return caption

    async def on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.exception("error while handling an update", exc_info=context.error)
        if isinstance(update, Update) and update.effective_chat:
            try:
                await context.bot.send_message(update.effective_chat.id,
                                               "😓 Something went wrong. Please try again in a moment.")
            except TelegramError:
                pass

    async def post_init(self, app: Application) -> None:
        cmds = [BotCommand("start", "Menu"), BotCommand("latest", "Newest files"),
                BotCommand("myseat", "My exam seat"), BotCommand("myexams", "My coming exams"),
                BotCommand("mybus", "My bus today"), BotCommand("ask", "Ask a question about the notes"),
                BotCommand("popular", "Popular files this week"),
                BotCommand("lang", "Reply language: Tenglish, Tanglish, Hinglish, English"),
                BotCommand("myfiles", "My saved files"), BotCommand("repeated", "Repeated questions: /repeated cn"),
                BotCommand("alerts", "Class alerts on/off"), BotCommand("myid", "My ID number"),
                BotCommand("today", "My classes today"), BotCommand("tomorrow", "My classes tomorrow"),
                BotCommand("timetable", "My class timetable"), BotCommand("schedule", "College calendar"),
                BotCommand("holidays", "Coming holidays"), BotCommand("fee", "My fee status"),
                BotCommand("brief", "Morning brief on/off"),
                BotCommand("find", "Search: /find cn qb"), BotCommand("help", "How to use")]
        try:
            await app.bot.set_my_commands(cmds, scope=BotCommandScopeAllPrivateChats())
            await app.bot.set_my_commands([BotCommand("find", "Search files: /find cn qb")])
            me = await app.bot.get_me()
            if not self.brain.s.bot_username and me.username:
                object.__setattr__(self.brain.s, "bot_username", me.username)  # for share links
            log.info("logged in as @%s", me.username)
            if self.brain.ai.can_embed:  # embed files that have no meaning-search vector yet (background thread)
                threading.Thread(target=self.brain.backfill, name="backfill", daemon=True).start()
        except TelegramError as e:
            log.warning("could not set bot commands: %s", e)
        if self.brain.s.jobs_enabled:
            self._scheduler_task = asyncio.get_running_loop().create_task(self.scheduler(app))

    # ---------------------------------------------------------------- wiring
    def build(self) -> Application:
        builder = (Application.builder().token(self.brain.s.token).post_init(self.post_init)
                   .post_shutdown(self.post_shutdown).concurrent_updates(8))
        if self.brain.s.telegram_api:  # tests, or a self-hosted Bot API server
            builder = builder.base_url(f"{self.brain.s.telegram_api}/bot").base_file_url(
                f"{self.brain.s.telegram_api}/file/bot")
        app = builder.build()
        self.brain.outbox.register("tg", self.sender(app.bot))
        app.add_handler(CommandHandler("start", self.on_start))
        app.add_handler(CommandHandler("help", self.on_help))
        app.add_handler(CommandHandler("adminhelp", self.on_admin_help))
        app.add_handler(CommandHandler("latest", self.on_latest))
        app.add_handler(CommandHandler("alerts", self.on_alerts))
        app.add_handler(CommandHandler("subscribe", self.on_alerts))
        app.add_handler(CommandHandler("find", self.on_find))
        app.add_handler(CommandHandler("profile", self.on_profile))
        app.add_handler(CommandHandler("myid", self.on_myid))
        app.add_handler(CommandHandler("myseat", self.on_myseat))
        app.add_handler(CommandHandler("myexams", self.on_myexams))
        app.add_handler(CommandHandler(["mybus", "bus"], self.on_mybus))
        app.add_handler(CommandHandler("ask", self.on_ask))
        app.add_handler(CommandHandler("popular", self.on_popular))
        app.add_handler(CommandHandler(["lang", "language"], self.on_lang))
        app.add_handler(CommandHandler(["myfiles", "saved"], self.on_myfiles))
        app.add_handler(CommandHandler("repeated", self.on_repeated))
        app.add_handler(MessageHandler(filters.VOICE & filters.ChatType.PRIVATE, self.on_voice))
        app.add_handler(CommandHandler("reindex", self.on_reindex))
        app.add_handler(CommandHandler(STUDENT_COMMANDS, self.on_student_command))  # v4.1
        app.add_handler(CommandHandler(ADMIN_COMMANDS, self.on_admin_command))
        app.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO | filters.VIDEO | filters.AUDIO,
                                       self.on_file))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, self.on_text))
        app.add_handler(CallbackQueryHandler(self.on_button))
        app.add_error_handler(self.on_error)
        return app


def webhook_secret(settings) -> str:
    if settings.webhook_secret:
        return "".join(ch for ch in settings.webhook_secret if ch.isalnum() or ch in "_-")[:200] or "campusbot"
    return hashlib.sha256(("campusbot:" + settings.token).encode()).hexdigest()[:40]


def run_polling(brain: Brain) -> None:
    app = TelegramBot(brain).build()
    log.info("starting in polling mode (good for your laptop)")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


def run_webhook(brain: Brain) -> None:
    """Cloud mode: a small web server receives updates from Telegram and also answers health checks."""
    import uvicorn
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse, PlainTextResponse
    from starlette.routing import Route

    s = brain.s
    secret = webhook_secret(s)
    tbot = TelegramBot(brain)
    app = tbot.build()
    path = f"/telegram/{secret[:16]}"

    async def health(request: Request) -> JSONResponse:
        try:
            files = await asyncio.to_thread(brain.store.count_in)
            return JSONResponse({"ok": True, "bot": "campusbot", "files": files, "ai": brain.ai.enabled})
        except Exception as e:  # noqa: BLE001 - keep answering health checks even if the database is waking up
            log.warning("health check: database not ready: %s", e)
            return JSONResponse({"ok": True, "bot": "campusbot", "database": "waking up"})

    async def telegram(request: Request) -> PlainTextResponse:
        if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
            return PlainTextResponse("forbidden", status_code=403)
        try:
            data = await request.json()
        except ValueError:
            return PlainTextResponse("bad request", status_code=400)
        await app.update_queue.put(Update.de_json(data, app.bot))
        return PlainTextResponse("ok")

    @contextlib.asynccontextmanager
    async def lifespan(_web):
        await app.initialize()
        await app.start()
        await tbot.post_init(app)  # PTB only calls post_init itself in its own run_polling/run_webhook helpers
        await app.bot.set_webhook(f"{s.webhook_url}{path}", secret_token=secret,
                                  allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)
        log.info("webhook set to %s/telegram/…", s.webhook_url)
        try:
            yield
        finally:
            await tbot.post_shutdown(app)
            await app.stop()
            await app.shutdown()

    extra = []
    if s.whatsapp.enabled:  # the same server also receives WhatsApp messages at /whatsapp
        from .whatsapp_app import routes as wa_routes

        _wa, extra = wa_routes(brain, app.bot)
        log.info("WhatsApp is on: webhook %s/whatsapp", s.webhook_url)
    web = Starlette(routes=[Route("/", health, methods=["GET", "HEAD"]), Route("/health", health, methods=["GET", "HEAD"]),
                            Route(path, telegram, methods=["POST"]), *extra],
                    lifespan=lifespan)
    uvicorn.run(web, host="0.0.0.0", port=s.port, log_level="warning")
