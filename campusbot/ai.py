"""Free AI helpers: Gemini for embeddings, photo/scan reading (OCR) and chat; Groq as a chat backup.

Rules this module follows so the bot never breaks because of AI:
  * every public method returns None (or an empty value) on any failure; nothing raises
  * short timeouts; a route that fails is skipped for a cooling-off period (circuit breaker)
  * a small per-minute budget keeps us inside the free tiers
Without any key the bot still works: search falls back to layers 1-2 (aliases + fuzzy).
"""

from __future__ import annotations

import base64
import json
import logging
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import httpx

log = logging.getLogger(__name__)

GEMINI_BASE = "https://generativelanguage.googleapis.com"
GROQ_BASE = "https://api.groq.com/openai/v1"

# a small PNG that says "ROOM 204", used by /aistatus to test photo reading live
TEST_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAKAAAAAwCAAAAACzwi6yAAADhElEQVR42u2Yb2hVZRzHP889d7tuMHeXV7eF2YZjYmTki0RRIiOZmgUJESEGuoK0TaIXjl4IwV5IWkq3jCDZG8l6EbVoieXMon+jhcs30ybUhtIi6zbU3L13O/v24pzde3d2trzrjcTze3E4z/f8zvN8nnPO8/09HCNu7YhgAS2gBbSAFtACWkAL+D8BjBpjjHHi97b257RPm5fHSxetbrvITFLUGGPavfNnjDGmoaB3/Xhwc315ae3mdyZ3dZ89vjiWuP+NsXxO6g5jjBmfkVC5cPKoxz1laE1uHnuyM0gOwO1ZSUqVASzN96jvcl0+eF2S3Kf95j3DuZxHARjTDBEAPK/hvUBFSpKGqsG0DaZ7HwK2uOGSN633JOkAIYDbz13tqgGaJWkf8OaNnlq4b9xPeY0iAeUuAd6XpLXAS5KUWQUcDJc8wLWS3LrpgLF3JekToGREulwCGyW9BXR4GX0xFlYUB6gmICnpFLBgVJLUDSRGQyUHyuZDn9QJNQHAs12SJDcGfCvtBw5J+hlYJ0m61ggfVM8GGLKKJ4AE0AlsnAfA+jj88U2oBJTugNchCc8Gulr5sPe5VgKCr4AGoC4K32cBdg/w1GNF2szEBXDWAL3ACj/rLq8dIgG0GI7/2f855TvDB/n1CjiNcMGfuqmC7C/AsWMsTs5uM9Gg8Nsrl2BPHXAFuM1XFwC/h0oADZtOpI8Owvaq8EEOCx5JwAgQA5gH/AUXd2M6KosCXA5Q0/Y83jvJmxFgQiUAWk9wJAUt4WOcOQxVhwpuYwIw6Inr7Nowh0qSGRHAIiA16abAwlAJgKZGLv3N+rtDh+ja4lLWWQ/EgQz+IY7bx9ID/1pKAqs4/eUS4AVJeg7Y5l1y40B3qORApZQE+FDXAqtYko46UN4tSdoEfCTJdaA0o7EpIB/frM30RsB87dtMIi1JOl1gMwHJA7xaAXeOhwG2A4ke73w/8KqkAc9m5giobcADk67cLknZ1YVGPVXyANUCL2s6oLsLqP/Jb10ugSZ5z7sjn1RdpFGfjwBf+HUt8uJQ+ocNU0rdVMkH9CIIOLoVWJmvu/uAIzd6qgtK3RwA9eTkIxzM7wxa/c3CNGlWwFMFr/BtSW6z31gxrP8A2B8BzkiSTu5YNj+aWLV3IJ8WkIoClE5urS2pWpfM6GYBjf39ZgEtoAW0gBbQAlpAC2gBb+X4B5r3UzTnEd01AAAAAElFTkSuQmCC")

OCR_PROMPT = (
    "Transcribe ALL the text in this document exactly as written. Keep each table row on one line with cells "
    "separated by ' | '. Keep headings (like room numbers, hall names, block names, dates) on their own lines. "
    "Do not summarise, translate or add anything. If there is no text, reply with nothing."
)

TRANSCRIBE_PROMPT = (
    "This is a college student's voice note: a question or a file they are looking for. Students in India mix "
    "Telugu, Tamil or Hindi with English. Write down exactly what they said, using ONLY English (Latin) letters, "
    "for example 'IR ante enti', 'CN question bank venum', 'DBMS notes bhejo'. Never use Telugu, Tamil or "
    "Devanagari script, and don't translate or answer. Reply with only the words they said; nothing if it's silent."
)


@dataclass
class AIConfig:
    gemini_key: str = ""
    groq_key: str = ""
    chat_models: list[str] = field(default_factory=lambda: ["gemini-3.8-flash", "gemini-3.6-flash"])
    groq_models: list[str] = field(default_factory=lambda: ["openai/gpt-oss-20b", "openai/gpt-oss-120b"])
    embed_model: str = "gemini-embedding-001"
    embed_dim: int = 768
    ocr_model: str = "gemini-3.8-flash"
    gemini_base: str = GEMINI_BASE
    groq_base: str = GROQ_BASE
    timeout: float = 20.0  # embeddings and Groq (fast)
    slow_timeout: float = 60.0  # Gemini chat and photo reading (Gemini 3 models think before answering)
    per_minute: int = 30  # total AI calls per minute (all kinds)


class _Budget:
    def __init__(self, per_minute: int):
        self.per_minute, self.hits, self.lock = per_minute, deque(), threading.Lock()

    def take(self) -> bool:
        now = time.monotonic()
        with self.lock:
            while self.hits and now - self.hits[0] > 60:
                self.hits.popleft()
            if len(self.hits) >= self.per_minute:
                return False
            self.hits.append(now)
            return True


def normalize(vec: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / n for x in vec]


def parse_json(text: str) -> dict | None:
    """Models sometimes wrap JSON in ``` fences or add words around it."""
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        out = json.loads(text)
        return out if isinstance(out, dict) else None
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                out = json.loads(m.group(0))
                return out if isinstance(out, dict) else None
            except ValueError:
                return None
    return None


class AI:
    def __init__(self, cfg: AIConfig, client: httpx.Client | None = None):
        self.cfg = cfg
        self.http = client or httpx.Client(timeout=cfg.timeout)
        self.budget = _Budget(cfg.per_minute)  # students waiting for an answer
        self.bg_budget = _Budget(max(5, cfg.per_minute // 2))  # background indexing, paced separately
        self._cool: dict[str, float] = {}  # route -> time until which it is skipped
        self._lock = threading.Lock()
        self.last_error = ""
        self.last_ocr_model = ""

    # ------------------------------------------------------------------ capability flags
    @property
    def can_embed(self) -> bool:
        return bool(self.cfg.gemini_key)

    @property
    def can_ocr(self) -> bool:
        return bool(self.cfg.gemini_key)

    @property
    def can_chat(self) -> bool:
        return bool(self.cfg.gemini_key or self.cfg.groq_key)

    @property
    def enabled(self) -> bool:
        return self.can_chat

    # ------------------------------------------------------------------ circuit breaker
    def _open(self, route: str) -> bool:
        with self._lock:
            return self._cool.get(route, 0) <= time.monotonic()

    def _fail(self, route: str, err: str, seconds: float = 60.0) -> None:
        self.last_error = f"{route}: {err}"[:300]
        log.warning("AI route %s failed: %s", route, err)
        with self._lock:
            self._cool[route] = time.monotonic() + seconds

    def _post(self, route: str, url: str, headers: dict, payload: dict, background: bool = False,
              timeout: float | None = None, retry_without: str | None = None) -> dict | None:
        if not self._open(route) or not (self.bg_budget if background else self.budget).take():
            return None
        try:
            r = self.http.post(url, headers=headers, json=payload, timeout=timeout or self.cfg.timeout)
            if r.status_code == 400 and retry_without and retry_without in payload.get("generationConfig", {}):
                # an optional setting this model doesn't accept: try once more without it
                payload = {**payload, "generationConfig": {k: v for k, v in payload["generationConfig"].items()
                                                           if k != retry_without}}
                r = self.http.post(url, headers=headers, json=payload, timeout=timeout or self.cfg.timeout)
        except httpx.HTTPError as e:
            self._fail(route, type(e).__name__)
            return None
        if r.status_code == 429:
            retry = r.headers.get("retry-after")
            try:
                wait = min(300.0, float(retry)) if retry else 60.0
            except ValueError:
                wait = 60.0
            self._fail(route, "rate limited (429)", wait)
            return None
        if r.status_code == 404:
            self._fail(route, "model not found (404)", 3600)
            return None
        if r.status_code >= 400:
            self._fail(route, f"HTTP {r.status_code}: {r.text[:120]}", 120 if r.status_code >= 500 else 600)
            return None
        try:
            data = r.json()
        except ValueError:
            self._fail(route, "reply was not JSON")
            return None
        return data if isinstance(data, dict) else None

    # ------------------------------------------------------------------ embeddings (layer 3)
    def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT", dim: int | None = None,
              background: bool = False) -> list[list[float]] | None:
        if not self.can_embed or not texts:
            return None
        dim = dim or self.cfg.embed_dim
        model = self.cfg.embed_model
        url = f"{self.cfg.gemini_base}/v1beta/models/{model}:batchEmbedContents"
        out: list[list[float]] = []
        for i in range(0, len(texts), 50):
            chunk = texts[i:i + 50]
            payload = {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t[:6000] or " "}]},
                                     "taskType": task, "outputDimensionality": dim} for t in chunk]}
            data = self._post("gemini-embed", url, {"x-goog-api-key": self.cfg.gemini_key}, payload, background)
            if not data:
                return None
            embs = data.get("embeddings") or []
            if len(embs) != len(chunk):
                self._fail("gemini-embed", "wrong number of embeddings")
                return None
            for e in embs:
                vals = e.get("values") or []
                if not vals:
                    self._fail("gemini-embed", "empty embedding")
                    return None
                out.append(normalize([float(x) for x in vals[:dim]]))
        return out

    # ------------------------------------------------------------------ OCR (photos and scanned PDFs)
    def ocr(self, data: bytes, mime: str) -> str | None:
        return self._vision(data, mime, OCR_PROMPT, json_mode=False)

    def transcribe(self, data: bytes, mime: str) -> str | None:
        """A student's voice note -> text in ENGLISH letters (Tenglish/Tanglish/Hinglish stay mixed). None if it can't."""
        text = self._vision(data, mime or "audio/ogg", TRANSCRIBE_PROMPT, json_mode=False)
        return " ".join(text.split())[:500] if text else None

    def vision_json(self, data: bytes, mime: str, prompt: str) -> dict | None:
        """Read a picture and answer with a JSON object (used for the daily bus sheet). None if it can't."""
        text = self._vision(data, mime, prompt, json_mode=True)
        return parse_json(text or "")

    def _vision(self, data: bytes, mime: str, prompt: str, json_mode: bool) -> str | None:
        if not self.can_ocr or not data or len(data) > 19 * 1024 * 1024:
            return None
        config: dict = {"temperature": 0, "thinkingConfig": {"thinkingLevel": "low"}}  # copying, not thinking
        if json_mode:
            config["responseMimeType"] = "application/json"
        payload = {
            "contents": [{"parts": [{"inline_data": {"mime_type": mime or "image/jpeg",
                                                     "data": base64.b64encode(data).decode()}},
                                    {"text": prompt}]}],
            "generationConfig": config,
        }
        # Google sometimes answers 503 "high demand" for one model: try the next Gemini model instead
        models = list(dict.fromkeys([self.cfg.ocr_model, *self.cfg.chat_models]))
        for model in models:
            route = f"gemini-ocr:{model}"
            url = f"{self.cfg.gemini_base}/v1beta/models/{model}:generateContent"
            out = self._post(route, url, {"x-goog-api-key": self.cfg.gemini_key}, json.loads(json.dumps(payload)),
                             timeout=self.cfg.slow_timeout, retry_without="thinkingConfig")
            if not out:
                continue
            try:
                parts = out["candidates"][0]["content"]["parts"]
            except (KeyError, IndexError, TypeError):
                self._fail(route, "no text in reply", 30)
                continue
            text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
            if text.strip():
                self.last_ocr_model = model
                return text.strip()
        return None

    # ------------------------------------------------------------------ chat (layer 4)
    def _routes(self) -> list[tuple[str, str, str, str]]:
        """(route name, base url, key, model) in order: Groq first (answers in about a second), then Gemini."""
        r = []
        if self.cfg.groq_key:
            r += [(f"groq:{m}", self.cfg.groq_base, self.cfg.groq_key, m) for m in self.cfg.groq_models]
        if self.cfg.gemini_key:
            r += [(f"gemini:{m}", f"{self.cfg.gemini_base}/v1beta/openai", self.cfg.gemini_key, m)
                  for m in self.cfg.chat_models]
        return r

    def _timeout(self, route: str) -> float:
        return self.cfg.slow_timeout if route.startswith("gemini:") else self.cfg.timeout

    def chat_json(self, system: str, user: str) -> dict | None:
        """Ask for a JSON object. Tries each model/provider once; returns None if all fail."""
        for route, base, key, model in self._routes():
            payload = {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            data = self._post(route, f"{base}/chat/completions", {"Authorization": f"Bearer {key}"}, payload,
                              timeout=self._timeout(route))
            if not data:
                continue
            try:
                choices = data.get("choices") or []
                content = (choices[0].get("message") or {}).get("content") if choices else None
            except (AttributeError, TypeError):
                content = None
            parsed = parse_json(content or "")
            if parsed is None:
                self._fail(route, "reply was not a JSON object", 30)
                continue
            return parsed
        return None

    # ------------------------------------------------------------------ health check for admins
    def status(self) -> list[tuple[str, bool, str]]:
        """Live test of each capability (used by /aistatus). Resets cool-downs first."""
        with self._lock:
            self._cool.clear()
        rows: list[tuple[str, bool, str]] = []
        if not self.cfg.gemini_key and not self.cfg.groq_key:
            return [("AI", False, "no GEMINI_API_KEY or GROQ_API_KEY set: search uses layers 1-2 only")]
        if self.cfg.gemini_key:
            v = self.embed(["computer networks question bank"], "RETRIEVAL_QUERY")
            rows.append(("Embeddings (Gemini)", bool(v), f"{len(v[0])} numbers per text" if v else self.last_error))
        else:
            rows.append(("Embeddings (Gemini)", False, "needs GEMINI_API_KEY"))
        for route, base, key, model in self._routes():
            t = time.monotonic()
            data = self._post(route, f"{base}/chat/completions", {"Authorization": f"Bearer {key}"},
                              {"model": model, "temperature": 0,
                               "messages": [{"role": "user", "content": "Reply with the word ok."}]},
                              timeout=self._timeout(route))
            ok = bool(data and data.get("choices"))
            rows.append((f"Chat {route}", ok, f"working ({time.monotonic() - t:.1f}s)" if ok else self.last_error))
        if self.can_ocr:
            t = time.monotonic()
            text = self.ocr(TEST_PNG, "image/png")
            ok = text is not None
            rows.append(("Photo reading (Gemini)", ok,
                         f"working with {self.last_ocr_model} ({time.monotonic() - t:.1f}s)" if ok else self.last_error))
        else:
            rows.append(("Photo reading (Gemini)", False, "needs GEMINI_API_KEY"))
        return rows
