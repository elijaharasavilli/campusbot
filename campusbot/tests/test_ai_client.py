"""The real AI client, tested against fake HTTP servers (no keys, no network).
Chaos tests use ChaosLLM (pip install chaosllm): the AI layer must fail quietly, never crash the bot."""

import json
import time

import httpx
import pytest

from campusbot.ai import AI, AIConfig, parse_json


def mock_ai(handler, **cfg):
    c = AIConfig(gemini_key=cfg.pop("gemini_key", "G-KEY"), groq_key=cfg.pop("groq_key", ""), **cfg)
    return AI(c, httpx.Client(transport=httpx.MockTransport(handler)))


def test_embed_request_shape_and_normalising():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["key"] = str(req.url), req.headers.get("x-goog-api-key")
        body = json.loads(req.content)
        seen["body"] = body
        return httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0, 99.0]} for _ in body["requests"]]})

    ai = mock_ai(handler, embed_dim=2)
    out = ai.embed(["a", "b"], "RETRIEVAL_QUERY")
    assert out == [[0.6, 0.8], [0.6, 0.8]]  # truncated to 2 numbers, then length 1
    assert seen["url"].endswith("/v1beta/models/gemini-embedding-001:batchEmbedContents")
    assert seen["key"] == "G-KEY"
    r = seen["body"]["requests"][0]
    assert r["taskType"] == "RETRIEVAL_QUERY" and r["outputDimensionality"] == 2
    assert r["model"] == "models/gemini-embedding-001"


def test_rate_limit_cools_the_route_down():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "30"}, json={"error": {"message": "busy"}})

    ai = mock_ai(handler)
    assert ai.embed(["x"]) is None
    assert ai.embed(["x"]) is None
    assert len(calls) == 1  # second call skipped: the route is cooling down
    assert "429" in ai.last_error


def test_chat_tries_fast_groq_first_then_gemini_and_parses_fenced_json():
    routes = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        routes.append(body["model"])
        if "groq" in str(req.url):
            return httpx.Response(503, json={"error": {"message": "overloaded"}})
        assert req.headers["authorization"] == "Bearer G-KEY"
        return httpx.Response(200, json={"choices": [{"message": {"content": "```json\n{\"pick\": 2}\n```"}}]})

    ai = mock_ai(handler, groq_key="Q-KEY")
    assert ai.chat_json("sys", "user") == {"pick": 2}
    assert routes == ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "gemini-3.8-flash"]


def test_photo_reading_retries_without_thinking_setting():
    seen = []

    def handler(req: httpx.Request):
        gen = json.loads(req.content)["generationConfig"]
        seen.append("thinkingConfig" in gen)
        if "thinkingConfig" in gen:
            return httpx.Response(400, json={"error": {"message": "Unknown field thinkingLevel"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ROOM 204"}]}}]})

    assert mock_ai(handler).ocr(b"png", "image/png") == "ROOM 204"
    assert seen == [True, False]


def test_status_checks_everything_live():
    def handler(req: httpx.Request):
        url = str(req.url)
        if "batchEmbedContents" in url:
            return httpx.Response(200, json={"embeddings": [{"values": [1.0, 0.0]}]})
        if "generateContent" in url:
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ROOM 204"}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    rows = mock_ai(handler, groq_key="Q", embed_dim=2).status()
    assert all(ok for _, ok, _ in rows) and len(rows) == 6
    assert rows[-1][0] == "Photo reading (Gemini)" and "working" in rows[-1][2]


def test_ocr_reads_text_and_skips_thoughts():
    def handler(req: httpx.Request):
        body = json.loads(req.content)
        part = body["contents"][0]["parts"][0]["inline_data"]
        assert part["mime_type"] == "image/jpeg" and part["data"]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "thinking...", "thought": True}, {"text": "ROOM 204\n21A91A0501"}]}}]})

    assert mock_ai(handler).ocr(b"\xff\xd8fakejpeg", "image/jpeg") == "ROOM 204\n21A91A0501"


def test_no_keys_means_no_calls():
    def handler(req):
        raise AssertionError("must not call the network")

    ai = mock_ai(handler, gemini_key="")
    assert not ai.enabled and ai.embed(["x"]) is None and ai.chat_json("s", "u") is None and ai.ocr(b"x", "image/png") is None
    assert "no GEMINI_API_KEY" in ai.status()[0][2]


def test_bad_replies_are_handled():
    replies = iter([httpx.Response(200, text="not json"), httpx.Response(200, json={"embeddings": []}),
                    httpx.Response(404, json={}), httpx.Response(200, json={"candidates": []})])

    ai = mock_ai(lambda req: next(replies, httpx.Response(200, json={"candidates": []})))
    assert ai.embed(["x"]) is None
    ai._cool.clear()
    assert ai.embed(["x"]) is None  # wrong number of embeddings
    ai._cool.clear()
    assert ai.embed(["x"]) is None  # 404
    assert ai.ocr(b"x", "image/png") is None


def test_parse_json():
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json('Sure! {"pick": null} hope that helps') == {"pick": None}
    assert parse_json("[1, 2]") is None and parse_json("") is None and parse_json("{oops") is None


def test_budget_limits_calls_per_minute():
    ai = mock_ai(lambda req: httpx.Response(200, json={"embeddings": [{"values": [1.0]}]}), per_minute=2)
    assert ai.embed(["a"]) and ai.embed(["b"])
    assert ai.embed(["c"]) is None  # third call in the same minute is skipped


# ---------------------------------------------------------------- chaos tests (ChaosLLM)

chaosllm = pytest.importorskip("chaosllm")


def groq_via(proxy, timeout=3.0):
    return AI(AIConfig(groq_key="x", groq_base=proxy.url, groq_models=["m1", "m2"], timeout=timeout))


@pytest.mark.parametrize("scenario", ["full_outage", "quota_exhausted", "connection_drop", "no_choices",
                                      "empty_reply", "context_overflow", "model_retired"])
def test_chat_survives_chaos(scenario):
    with chaosllm.proxy(scenario, mock_answer='{"pick": 1}') as p:
        out = groq_via(p).chat_json("s", "u")
        # either a clean answer from the second model, or None; never an exception
        assert out in (None, {"pick": 1})


def test_chat_survives_a_hang_quickly():
    with chaosllm.proxy("hang", mock_answer='{"pick": 1}', options=chaosllm.Options(hang_seconds=30)) as p:
        t = time.monotonic()
        out = groq_via(p, timeout=1.0).chat_json("s", "u")
        assert time.monotonic() - t < 5
        assert out == {"pick": 1}  # first model timed out, second answered


def test_chat_recovers_after_flaky_server():
    with chaosllm.proxy("server_flaky", mock_answer='{"pick": 3}') as p:
        assert groq_via(p).chat_json("s", "u") == {"pick": 3}  # m1 got 503, m2 answered
        assert p.stats().requests == 2


def test_background_indexing_cannot_use_up_the_students_budget():
    ai = mock_ai(lambda req: httpx.Response(200, json={"embeddings": [{"values": [1.0]}]}), per_minute=10)
    n = sum(1 for _ in range(20) if ai.embed(["doc"], background=True))
    assert n == 5  # background has its own, smaller budget
    assert ai.embed(["student query"], "RETRIEVAL_QUERY")  # students still get answers


def test_ocr_moves_to_next_model_when_google_is_busy():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.path)
        if "gemini-3.8-flash" in req.url.path:
            return httpx.Response(503, json={"error": {"code": 503, "message": "This model is currently experiencing high demand."}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "LECTURE HALL 8"}]}}]})

    ai = mock_ai(handler)
    assert ai.ocr(b"\xff\xd8fakejpeg", "image/jpeg") == "LECTURE HALL 8"
    assert ai.last_ocr_model == "gemini-3.6-flash" and any("3.6" in p for p in seen)
