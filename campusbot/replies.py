"""What the brain answers with: simple reply objects that each channel (Telegram, WhatsApp) draws its own way."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from .store import Doc

# --------------------------------------------------------------------------- reply types


@dataclass
class Button:
    label: str
    data: str | None = None  # callback data (max 64 bytes)
    url: str | None = None


@dataclass
class Text:
    text: str
    buttons: list[list[Button]] = field(default_factory=list)
    edit: bool = False  # replace the message the pressed button belongs to
    keyboard: list[list[str]] | None = None  # persistent menu under the text box (private chats)


@dataclass
class SendDoc:
    doc: Doc
    caption: str
    buttons: list[list[Button]] = field(default_factory=list)


@dataclass
class Notify:
    """Send to many users (subscribers or everyone). The adapter paces it and skips people who blocked the bot."""

    user_ids: list[int]
    text: str
    doc: Doc | None = None


@dataclass
class WithButtons:
    """v4.1: put this where a notification's file goes to send a message with buttons (approve / paid / not paid).
    WhatsApp sends the text only."""

    buttons: list[list[Button]]


@dataclass
class ReceiptPhoto:
    """v4.1: a photo already on Telegram (a fee receipt a student sent), shown to their class teacher."""

    receipt_file_id: str


@dataclass
class PersonalNotify:
    """A different message per person (their language, their own seat…): [(user id, text, file or None)]."""

    items: list[tuple[int, str, Doc | None]]


@dataclass
class Toast:
    text: str  # small pop-up after a button press


@dataclass
class RunJob:
    """Ask the app to run a scheduled job now (the nightly backup needs the app to send a file)."""

    name: str
    report_to: int = 0


@dataclass
class SendPhoto:
    """A picture made by the bot (the QR join poster)."""

    data: bytes
    caption: str = ""
    file_name: str = "image.png"


Reply = Text | SendDoc | Notify | PersonalNotify | Toast | RunJob | SendPhoto


@dataclass
class User:
    id: int
    name: str = ""
    username: str = ""


@dataclass
class FileInfo:
    file_id: str
    file_unique_id: str
    kind: str  # document | photo | video | audio
    file_name: str = ""
    mime: str = ""
    size: int = 0


def esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def short(text: str, n: int = 48) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


