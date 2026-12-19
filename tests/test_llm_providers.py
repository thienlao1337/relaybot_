"""The three provider adapters in llm.py, talking HTTP to a local stand-in server."""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

import llm


@pytest.fixture
async def provider(monkeypatch):
    """A local server for all three APIs; `replies[path]` sets what it answers."""
    seen: list[web.Request] = []
    bodies: list[dict] = []
    replies: dict[str, web.Response] = {}

    async def handle(request: web.Request) -> web.Response:
        seen.append(request)
        bodies.append(await request.json())
        return replies[request.path]

    app = web.Application()
    app.router.add_post("/{tail:.*}", handle)
    server = TestServer(app)
    await server.start_server()
    base = str(server.make_url(""))
    monkeypatch.setattr(llm, "GEMINI_URL", base + "/gemini/{model}")
    monkeypatch.setattr(llm, "ANTHROPIC_URL", base + "/anthropic")
    monkeypatch.setattr(llm, "OPENAI_URL", base + "/openai")
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "g-secret")
    monkeypatch.setattr(llm, "ANTHROPIC_API_KEY", "a-secret")
    monkeypatch.setattr(llm, "OPENAI_API_KEY", "o-secret")
    yield seen, bodies, replies
    await server.close()


async def test_gemini_key_goes_in_a_header_not_the_url(provider):
    seen, bodies, replies = provider
    replies["/gemini/" + llm.GEMINI_MODEL] = web.json_response(
        {"candidates": [{"content": {"parts": [{"text": " Hallo "}, {"text": "!"}]}}]}
    )
    assert await llm._ask_gemini("Hi", "be brief") == "Hallo !"
    assert seen[0].headers["x-goog-api-key"] == "g-secret"
    assert "g-secret" not in str(seen[0].url)
    assert bodies[0]["systemInstruction"]["parts"][0]["text"] == "be brief"


async def test_anthropic_sends_system_prompt_and_joins_text_blocks(provider):
    seen, bodies, replies = provider
    replies["/anthropic"] = web.json_response(
        {"content": [{"type": "text", "text": "Hi"}, {"type": "tool_use", "id": "x"}, {"type": "text", "text": "!"}]}
    )
    assert await llm._ask_anthropic("Hi", "be brief") == "Hi!"
    assert seen[0].headers["x-api-key"] == "a-secret"
    assert bodies[0]["system"] == "be brief"


async def test_openai_puts_the_system_prompt_first(provider):
    seen, bodies, replies = provider
    replies["/openai"] = web.json_response({"choices": [{"message": {"content": " Sure. "}}]})
    assert await llm._ask_openai("Hi", "be brief") == "Sure."
    assert seen[0].headers["Authorization"] == "Bearer o-secret"
    assert [m["role"] for m in bodies[0]["messages"]] == ["system", "user"]


async def test_provider_error_message_is_passed_on(provider):
    _seen, _bodies, replies = provider
    replies["/openai"] = web.json_response({"error": {"message": "quota exceeded"}}, status=429)
    with pytest.raises(llm.LLMError, match="quota exceeded"):
        await llm._ask_openai("Hi", "x")


async def test_html_error_page_is_an_llm_error_without_the_url(provider):
    """A load balancer's HTML page used to raise aiohttp's ContentTypeError, URL and all."""
    _seen, _bodies, replies = provider
    replies["/gemini/" + llm.GEMINI_MODEL] = web.Response(
        text="<html>502 Bad Gateway</html>", status=502, content_type="text/html"
    )
    with pytest.raises(llm.LLMError) as error:
        await llm._ask_gemini("Hi", "x")
    assert str(error.value) == "HTTP 502"


@pytest.mark.parametrize(
    ("path", "body"),
    [("/gemini/{model}", {"candidates": []}), ("/openai", {"choices": []}), ("/openai", ["not", "an", "object"])],
)
async def test_empty_or_malformed_success_is_an_llm_error(provider, path, body):
    _seen, _bodies, replies = provider
    replies[path.format(model=llm.GEMINI_MODEL)] = web.json_response(body)
    call = llm._ask_gemini if path.startswith("/gemini") else llm._ask_openai
    with pytest.raises(llm.LLMError):
        await call("Hi", "x")
