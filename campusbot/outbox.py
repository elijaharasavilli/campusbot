"""Sends alerts to many people across channels (Telegram and WhatsApp), paced and fault-tolerant.

Telegram users have positive ids; WhatsApp users are stored as negative phone numbers (-919876543210),
so one number says which channel to use.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .store import Doc, Store

log = logging.getLogger(__name__)

# a sender returns "ok", "blocked" (never try this person again), "skip" (not allowed right now) or "fail"
Sender = Callable[[int, str, Doc | None], Awaitable[str]]


def channel_of(user_id: int) -> str:
    return "wa" if user_id < 0 else "tg"


class Outbox:
    def __init__(self, store: Store, pause: float = 0.05):
        self.store = store
        self.senders: dict[str, Sender] = {}
        self.pause = pause  # Telegram allows ~30 messages/second; we stay well under it

    def register(self, channel: str, sender: Sender) -> None:
        self.senders[channel] = sender

    async def send_one(self, uid: int, text: str, doc: Doc | None = None) -> str:
        fn = self.senders.get(channel_of(uid))
        if fn is None:
            return "skip"
        try:
            return await fn(uid, text, doc)
        except Exception as e:  # noqa: BLE001 - one bad recipient must not stop the rest
            log.info("send to %s failed: %s", uid, e)
            return "fail"

    async def deliver(self, items: list[tuple[int, str, Doc | None]], report_to: int | None = None) -> dict[str, int]:
        counts = {"ok": 0, "blocked": 0, "skip": 0, "fail": 0}
        for uid, text, doc in items:
            res = await self.send_one(uid, text, doc)
            counts[res] = counts.get(res, 0) + 1
            if res == "blocked":
                await asyncio.to_thread(self.store.mark_blocked, uid)
            await asyncio.sleep(self.pause)
        if report_to is not None:
            msg = f"📬 Delivered to {counts['ok']} user(s)"
            unreachable = counts["blocked"] + counts["fail"]
            if unreachable:
                msg += f", {unreachable} unreachable"
            if counts["skip"]:
                msg += f", {counts['skip']} on WhatsApp skipped (they haven't messaged the bot in the last 24 h)"
            await self.send_one(report_to, msg + ".", None)
        return counts
