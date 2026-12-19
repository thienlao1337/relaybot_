"""Environment parsing (config.py) and provider selection / prompting (llm.py)."""

import importlib

import pytest

import config
import llm
from knowledge_base import DOCUMENTS


def reload_config(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return importlib.reload(config)


@pytest.fixture(autouse=True)
def restore_config():
    yield
    importlib.reload(config)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@host/db", "postgresql+asyncpg://u:p@host/db"),
        ("postgresql://u:p@host/db", "postgresql+asyncpg://u:p@host/db"),
        ("postgresql+asyncpg://u:p@host/db", "postgresql+asyncpg://u:p@host/db"),
    ],
)
def test_database_url_is_normalised_for_asyncpg(monkeypatch, given, expected):
    assert reload_config(monkeypatch, DATABASE_URL=given).DATABASE_URL == expected


def test_no_database_url_means_sqlite(monkeypatch):
    cfg = reload_config(monkeypatch, DATABASE_URL="", DB_PATH="x.db")
    assert cfg.DATABASE_URL == "sqlite+aiosqlite:///x.db"


@pytest.mark.parametrize("pasted", ["my-app.onrender.com/", ' "https://my-app.onrender.com" ', "https://my-app.onrender.com"])
def test_webhook_host_survives_common_paste_mistakes(monkeypatch, pasted):
    cfg = reload_config(monkeypatch, WEBHOOK_HOST=pasted)
    assert cfg.WEBHOOK_HOST == "https://my-app.onrender.com"
    assert cfg.WEBAPP_URL == "https://my-app.onrender.com/app"


def test_non_numeric_admin_id_disables_admin_instead_of_crashing(monkeypatch):
    assert reload_config(monkeypatch, ADMIN_ID="@ivan").ADMIN_ID == 0
    assert reload_config(monkeypatch, ADMIN_ID=" 12345 ").ADMIN_ID == 12345


def test_price_watch_can_be_switched_off(monkeypatch):
    assert reload_config(monkeypatch, PRICE_WATCH_ENABLED="false").PRICE_WATCH_ENABLED is False
    assert reload_config(monkeypatch, PRICE_WATCH_ENABLED="TRUE").PRICE_WATCH_ENABLED is True


def test_empty_variables_fall_back_to_defaults(monkeypatch):
    cfg = reload_config(
        monkeypatch, PORT="", GEMINI_MODEL=" ", AI_COOLDOWN_SECONDS="", STARS_PRICE="", RUN_MODE=""
    )
    assert cfg.PORT == 8080
    assert cfg.GEMINI_MODEL
    assert cfg.AI_COOLDOWN_SECONDS == 20
    assert cfg.STARS_PRICE == 1
    assert cfg.RUN_MODE == "polling"


def test_missing_bot_token_fails_fast_with_a_clear_message(monkeypatch):
    with pytest.raises(RuntimeError, match="BotFather"):
        reload_config(monkeypatch, BOT_TOKEN="")


def test_grounded_prompt_contains_only_the_retrieved_documents():
    prompt = llm._build_system_prompt([DOCUMENTS[0]])
    assert "ONLY the context" in prompt
    assert DOCUMENTS[0].text in prompt
    assert DOCUMENTS[1].text not in prompt
    assert llm._build_system_prompt([]) == llm.BASE_SYSTEM_PROMPT


async def test_provider_order_is_gemini_then_anthropic_then_openai(monkeypatch):
    calls = []

    async def fake(name):
        async def ask(question, system_prompt):
            calls.append(name)
            return name
        return ask

    monkeypatch.setattr(llm, "_ask_gemini", await fake("gemini"))
    monkeypatch.setattr(llm, "_ask_anthropic", await fake("anthropic"))
    monkeypatch.setattr(llm, "_ask_openai", await fake("openai"))

    monkeypatch.setattr(llm, "GEMINI_API_KEY", "")
    monkeypatch.setattr(llm, "ANTHROPIC_API_KEY", "a")
    monkeypatch.setattr(llm, "OPENAI_API_KEY", "o")
    assert await llm.ask("hi") == "anthropic"

    monkeypatch.setattr(llm, "GEMINI_API_KEY", "g")
    assert await llm.ask("hi") == "gemini"

    monkeypatch.setattr(llm, "GEMINI_API_KEY", "")
    monkeypatch.setattr(llm, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(llm, "OPENAI_API_KEY", "")
    with pytest.raises(llm.LLMError):
        await llm.ask("hi")
