"""A small fake of the Telegram Bot API, so the REAL bot (python-telegram-bot, polling) can be tested end to end.

It keeps a queue of incoming updates (what students/admins do) and records everything the bot sends.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

BOT_ID = 999
BOT_USERNAME = "test_campus_bot"


@dataclass
class Sent:
    method: str
    params: dict[str, Any]

    @property
    def chat_id(self) -> int:
        return int(self.params.get("chat_id", 0))

    @property
    def text(self) -> str:
        return str(self.params.get("text") or self.params.get("caption") or "")

    @property
    def buttons(self) -> list[dict]:
        rm = self.params.get("reply_markup") or {}
        return [b for row in rm.get("inline_keyboard", []) for b in row]

    @property
    def keyboard(self) -> list[list]:
        return (self.params.get("reply_markup") or {}).get("keyboard", [])


@dataclass
class FakeTelegram:
    port: int = 0
    updates: list[dict] = field(default_factory=list)
    sent: list[Sent] = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)
    commands: list = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    _uid: int = 1
    _mid: int = 100
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # ------------------------------------------------------------------ server
    def start(self) -> FakeTelegram:
        app = Starlette(routes=[Route("/bot{token}/{method}", self._api, methods=["POST", "GET"]),
                                Route("/file/bot{token}/{path:path}", self._file)])
        cfg = uvicorn.Config(app, host="127.0.0.1", port=self.port or 0, log_level="error")
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        for _ in range(100):
            if self._server.started:
                break
            time.sleep(0.05)
        self.port = self._server.servers[0].sockets[0].getsockname()[1]
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(5)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def _params(self, request: Request) -> dict[str, Any]:
        out: dict[str, Any] = {}
        ctype = request.headers.get("content-type", "")
        if "json" in ctype:
            out = await request.json()
        elif ctype:
            form = await request.form()
            for k, v in form.items():
                if hasattr(v, "read"):  # an uploaded file
                    out[k] = await v.read()
                    continue
                try:
                    out[k] = json.loads(v)
                except (TypeError, ValueError):
                    out[k] = v
        return out

    def _msg(self, chat_id: int, **extra) -> dict:
        with self._lock:
            self._mid += 1
            mid = self._mid
        chat_type = "private" if int(chat_id) > 0 else "group"
        return {"message_id": mid, "date": int(time.time()), "chat": {"id": int(chat_id), "type": chat_type}, **extra}

    async def _api(self, request: Request) -> Response:
        method = request.path_params["method"]
        p = await self._params(request)
        ok = lambda result: JSONResponse({"ok": True, "result": result})  # noqa: E731
        if method == "getMe":
            return ok({"id": BOT_ID, "is_bot": True, "first_name": "Campus", "username": BOT_USERNAME,
                       "can_join_groups": True, "can_read_all_group_messages": False, "supports_inline_queries": False})
        if method in ("deleteWebhook", "setWebhook", "setMyCommands", "close", "logOut", "sendChatAction"):
            if method == "setMyCommands":
                self.commands.append(p.get("commands"))
            return ok(True)
        if method == "getUpdates":
            offset = int(p.get("offset") or 0)
            deadline = time.monotonic() + min(float(p.get("timeout") or 0), 0.5)
            while True:
                with self._lock:
                    self.updates = [u for u in self.updates if u["update_id"] >= offset]
                    pending = list(self.updates)
                if pending or time.monotonic() >= deadline:
                    return ok(pending)
                import asyncio
                await asyncio.sleep(0.05)
        if method == "getFile":
            fid = p["file_id"]
            if fid not in self.files:
                return JSONResponse({"ok": False, "error_code": 400, "description": "Bad Request: invalid file_id"}, 400)
            return ok({"file_id": fid, "file_unique_id": "u" + fid, "file_size": len(self.files[fid]),
                       "file_path": f"documents/{fid}"})
        if method == "answerCallbackQuery":
            self.sent.append(Sent(method, p))
            return ok(True)
        if method in ("sendMessage", "editMessageText", "sendDocument", "sendPhoto", "sendVideo", "sendAudio"):
            text = str(p.get("text") or p.get("caption") or "")
            if len(text) > (4096 if method in ("sendMessage", "editMessageText") else 1024):
                self.errors.append(f"{method}: text too long ({len(text)})")
                return JSONResponse({"ok": False, "error_code": 400, "description": "Bad Request: message is too long"}, 400)
            if p.get("parse_mode") == "HTML" and not _valid_html(text):
                self.errors.append(f"{method}: bad HTML: {text[:200]}")
                return JSONResponse({"ok": False, "error_code": 400,
                                     "description": "Bad Request: can't parse entities"}, 400)
            for b in Sent(method, p).buttons:
                if "callback_data" in b and len(str(b["callback_data"]).encode()) > 64:
                    self.errors.append(f"callback_data too long: {b['callback_data']}")
                    return JSONResponse({"ok": False, "error_code": 400, "description": "Bad Request: BUTTON_DATA_INVALID"}, 400)
            self.sent.append(Sent(method, p))
            chat = p.get("chat_id") or 1
            extra = {"text": text} if method in ("sendMessage", "editMessageText") else {"caption": text}
            if method == "sendDocument":
                extra["document"] = {"file_id": str(p.get("document")), "file_unique_id": "x"}
            return ok(self._msg(int(chat), **extra))
        self.errors.append(f"unexpected method {method}")
        return JSONResponse({"ok": False, "error_code": 404, "description": f"Not Found: {method}"}, 404)

    async def _file(self, request: Request) -> Response:
        fid = request.path_params["path"].split("/")[-1]
        return Response(self.files.get(fid, b""), media_type="application/octet-stream")

    # ------------------------------------------------------------------ what users do
    def _push(self, update: dict) -> None:
        with self._lock:
            update["update_id"] = self._uid
            self._uid += 1
            self.updates.append(update)

    @staticmethod
    def _user(uid: int) -> dict:
        return {"id": uid, "is_bot": False, "first_name": f"User{uid}", "username": f"user{uid}"}

    def _message(self, uid: int, chat_id: int | None, **extra) -> dict:
        chat_id = chat_id if chat_id is not None else uid
        chat = {"id": chat_id, "type": "private" if chat_id > 0 else "group"}
        if chat_id < 0:
            chat["title"] = "CSE 3rd year"
        with self._lock:
            self._mid += 1
            mid = self._mid
        return {"message_id": mid, "date": int(time.time()), "chat": chat, "from": self._user(uid), **extra}

    def text(self, uid: int, text: str, chat_id: int | None = None) -> None:
        extra: dict[str, Any] = {"text": text}
        if text.startswith("/"):
            cmd = text.split()[0]
            extra["entities"] = [{"type": "bot_command", "offset": 0, "length": len(cmd)}]
        self._push({"message": self._message(uid, chat_id, **extra)})

    def document(self, uid: int, data: bytes, name: str, caption: str = "", mime: str = "application/pdf",
                 chat_id: int | None = None, group: str | None = None) -> str:
        fid = f"DOC{len(self.files) + 1}"
        self.files[fid] = data
        extra: dict[str, Any] = {"document": {"file_id": fid, "file_unique_id": f"U{fid}", "file_name": name,
                                              "mime_type": mime, "file_size": len(data)}}
        if caption:
            extra["caption"] = caption
        if group:
            extra["media_group_id"] = group
        self._push({"message": self._message(uid, chat_id, **extra)})
        return fid

    def photo(self, uid: int, data: bytes, caption: str = "") -> str:
        fid = f"PH{len(self.files) + 1}"
        self.files[fid] = data
        extra: dict[str, Any] = {"photo": [{"file_id": fid + "s", "file_unique_id": f"U{fid}s", "width": 90, "height": 90},
                                           {"file_id": fid, "file_unique_id": f"U{fid}", "width": 900, "height": 900,
                                            "file_size": len(data)}]}
        self.files[fid + "s"] = data
        if caption:
            extra["caption"] = caption
        self._push({"message": self._message(uid, None, **extra)})
        return fid

    def press(self, uid: int, data: str, message_id: int = 1, chat_id: int | None = None) -> None:
        chat_id = chat_id if chat_id is not None else uid
        msg = {"message_id": message_id, "date": int(time.time()),
               "chat": {"id": chat_id, "type": "private" if chat_id > 0 else "group"},
               "from": {"id": BOT_ID, "is_bot": True, "first_name": "Campus"}, "text": "menu"}
        self._push({"callback_query": {"id": f"cb{time.monotonic_ns()}", "from": self._user(uid),
                                       "chat_instance": "ci", "data": data, "message": msg}})

    # ------------------------------------------------------------------ checking what the bot did
    def wait(self, pred, timeout: float = 8.0) -> Sent:
        end = time.monotonic() + timeout
        start = 0
        while time.monotonic() < end:
            with self._lock:
                items = list(self.sent)
            for s in items[start:]:
                if pred(s):
                    return s
            time.sleep(0.03)
        raise AssertionError(f"bot did not send the expected message; last sent: "
                             f"{[(s.method, s.chat_id, s.text[:80]) for s in self.sent[-6:]]}")

    def mark(self) -> int:
        return len(self.sent)

    def since(self, mark: int) -> list[Sent]:
        return self.sent[mark:]


def _valid_html(text: str) -> bool:
    """Very small check of Telegram HTML: only allowed tags, all closed, no stray '<'."""
    import re

    allowed = {"b", "i", "u", "s", "code", "pre", "a", "tg-spoiler", "blockquote"}
    stack = []
    for m in re.finditer(r"<(/?)([a-zA-Z-]+)([^>]*)>|<", text):
        if m.group(0) == "<":
            return False
        closing, tag = m.group(1), m.group(2).lower()
        if tag not in allowed:
            return False
        if closing:
            if not stack or stack.pop() != tag:
                return False
        else:
            stack.append(tag)
    return not stack
