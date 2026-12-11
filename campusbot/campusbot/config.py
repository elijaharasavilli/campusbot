"""Settings come from environment variables (or a .env file next to the project)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .ai import AIConfig


@dataclass(frozen=True)
class Category:
    key: str
    name: str
    emoji: str
    words: tuple[str, ...] = ()  # words in a title/caption that suggest this category

    @property
    def label(self) -> str:
        return f"{self.emoji} {self.name}"


DEFAULT_CATEGORIES = [
    Category("qb", "Question Banks", "📚", ("question bank", "qb", "important questions", "imp questions")),
    Category("pyq", "Previous Papers", "📝", ("previous", "pyq", "model paper", "old paper", "question paper")),
    Category("seating", "Exam Seating", "🪑", ("seating", "sitting", "seat allotment", "hall ticket", "room allotment")),
    Category("tt", "Timetable", "🗓", ("timetable", "time table", "schedule", "exam dates")),
    Category("syllabus", "Syllabus", "📘", ("syllabus", "curriculum", "course structure")),
    Category("notes", "Notes", "📒", ("notes", "material", "ppt", "slides", "lecture")),
    Category("lab", "Lab Manuals", "🧪", ("lab", "manual", "record", "experiment")),
    Category("circular", "Circulars", "📢", ("circular", "notice", "announcement", "holiday")),
    Category("results", "Results", "🏆", ("result", "marks", "grades", "memo")),
    Category("bus", "Bus Routes", "🚌", ("bus route", "bus routes", "bus list", "bus number")),
    Category("other", "Other", "📁", ()),
]


DEFAULT_BRANCHES = ["CSE", "IT", "AIDS", "AIML", "CSD", "CSM", "ECE", "EEE", "MECH", "CIVIL"]


def _list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name, "")
    items = [x.strip() for x in raw.split(",") if x.strip()]
    return items or default


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader (KEY=VALUE lines). Real environment variables always win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def parse_ids(text: str) -> frozenset[int]:
    out = set()
    for part in (text or "").replace(";", ",").replace(" ", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return frozenset(out)


def db_url(raw: str) -> str:
    """Accept the URL Neon/Supabase/Render give you and make it SQLAlchemy + psycopg 3 ready."""
    raw = (raw or "").strip()
    if not raw:
        return "sqlite:///campusbot.db"
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


@dataclass(frozen=True)
class WhatsAppConfig:
    """Meta WhatsApp Cloud API (optional). All four values come from developers.facebook.com."""

    token: str = ""  # permanent System User token
    phone_number_id: str = ""  # NOT the phone number itself: the ID shown under "API Setup"
    verify_token: str = ""  # any secret word you invent; type the same word in Meta's webhook settings
    app_secret: str = ""  # App settings -> Basic -> App secret (used to check every message is really from Meta)
    storage_chat_id: int = 0  # a private Telegram channel/group where files sent on WhatsApp are kept
    api_base: str = "https://graph.facebook.com/v23.0"

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.phone_number_id and self.verify_token and self.app_secret)


@dataclass(frozen=True)
class Settings:
    token: str
    owner_ids: frozenset[int]
    database_url: str
    college: str = "Our College"
    bot_username: str = ""
    webhook_url: str = ""  # e.g. https://campusbot.onrender.com  (empty = polling mode)
    webhook_secret: str = ""
    telegram_api: str = ""  # only for tests / a self-hosted Bot API server, e.g. http://127.0.0.1:8081
    port: int = 8080
    rate_per_min: int = 30
    page_size: int = 8
    categories: list[Category] = field(default_factory=lambda: list(DEFAULT_CATEGORIES))
    branches: list[str] = field(default_factory=lambda: list(DEFAULT_BRANCHES))
    ai: AIConfig = field(default_factory=AIConfig)
    whatsapp: WhatsAppConfig = field(default_factory=lambda: WhatsAppConfig())
    jobs_enabled: bool = True  # evening exam reminders, Monday report, nightly backup (JOBS=off to stop them)

    def category(self, key: str | None) -> Category:
        for c in self.categories:
            if c.key == key:
                return c
        return self.categories[-1]


def load(env_file: str | None = ".env") -> Settings:
    if env_file:
        _load_dotenv(Path(env_file))
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    return Settings(
        token=token,
        owner_ids=parse_ids(os.environ.get("ADMIN_IDS", "")),
        database_url=db_url(os.environ.get("DATABASE_URL", "")),
        college=os.environ.get("COLLEGE_NAME", "Our College").strip() or "Our College",
        bot_username=os.environ.get("BOT_USERNAME", "").strip().lstrip("@"),
        webhook_url=(os.environ.get("WEBHOOK_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/"),
        webhook_secret=os.environ.get("WEBHOOK_SECRET", "").strip(),
        telegram_api=os.environ.get("TELEGRAM_API_BASE", "").strip().rstrip("/"),
        port=int(os.environ.get("PORT", "8080") or 8080),
        rate_per_min=int(os.environ.get("RATE_PER_MIN", "30") or 30),
        branches=[b.upper() for b in _list("BRANCHES", DEFAULT_BRANCHES)],
        jobs_enabled=os.environ.get("JOBS", "on").strip().lower() not in ("off", "0", "false", "no"),
        whatsapp=WhatsAppConfig(
            token=os.environ.get("WHATSAPP_TOKEN", "").strip(),
            phone_number_id=os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip(),
            verify_token=os.environ.get("WHATSAPP_VERIFY_TOKEN", "").strip(),
            app_secret=os.environ.get("WHATSAPP_APP_SECRET", "").strip(),
            storage_chat_id=int(os.environ.get("STORAGE_CHAT_ID", "0").strip() or 0),
            api_base=(os.environ.get("WHATSAPP_API_BASE", "").strip().rstrip("/")
                      or WhatsAppConfig().api_base),
        ),
        ai=AIConfig(
            gemini_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            groq_key=os.environ.get("GROQ_API_KEY", "").strip(),
            chat_models=_list("GEMINI_MODELS", AIConfig().chat_models),
            groq_models=_list("GROQ_MODELS", AIConfig().groq_models),
            embed_model=os.environ.get("EMBED_MODEL", "").strip() or AIConfig().embed_model,
            ocr_model=os.environ.get("OCR_MODEL", "").strip() or AIConfig().ocr_model,
            per_minute=int(os.environ.get("AI_PER_MIN", "30") or 30),
        ),
    )
