"""Inline mode (@bot <query> in any chat), driven through the real Dispatcher."""

from aiogram.methods import AnswerInlineQuery
from aiogram.types import InlineQuery, Update

import inline_handlers
from tests.test_handlers import Chatter


async def ask(chatter: Chatter, query: str) -> AnswerInlineQuery:
    inline = InlineQuery(id=str(chatter._id()), from_user=chatter.user, query=query, offset="")
    await chatter.dp.feed_update(chatter.bot, Update(update_id=chatter._id(), inline_query=inline))
    answers = [call for call in chatter.session.calls if isinstance(call, AnswerInlineQuery)]
    return answers[-1]


async def test_empty_query_explains_what_to_type():
    answer = await ask(Chatter(), "  ")
    assert [r.id for r in answer.results] == ["help"]


async def test_currency_trigger_returns_both_rates(monkeypatch):
    async def rate(session, base):
        return {"USD": 41.5, "EUR": 45.25}[base]

    monkeypatch.setattr(inline_handlers, "_uah_rate", rate)
    answer = await ask(Chatter(), "USD")
    assert answer.results[0].input_message_content.message_text == "💱 1 USD ≈ 41.50 UAH\n💱 1 EUR ≈ 45.25 UAH"
    assert answer.cache_time == 60


async def test_missing_rate_is_an_empty_uncached_answer(monkeypatch):
    async def missing(session, base):
        return None

    monkeypatch.setattr(inline_handlers, "_uah_rate", missing)
    answer = await ask(Chatter(), "курс")
    assert answer.results == []
    assert answer.cache_time == 0


async def test_city_query_returns_the_weather(monkeypatch):
    async def geocode(session, city, preferred="en"):
        return {"name": "Lemgo", "country_code": "DE", "latitude": 52.0, "longitude": 8.9}

    async def weather(session, lat, lon):
        return {"temperature": 7.5, "windspeed": 12.0, "weathercode": 3}

    monkeypatch.setattr(inline_handlers, "_geocode_city", geocode)
    monkeypatch.setattr(inline_handlers, "_fetch_weather", weather)
    answer = await ask(Chatter(), "Lemgo")
    assert answer.results[0].title == "Weather in Lemgo, DE"
    assert "7.5°C" in answer.results[0].input_message_content.message_text


async def test_unknown_city_or_outage_returns_nothing(monkeypatch):
    async def nowhere(session, city, preferred="en"):
        return None

    async def broken(session, city, preferred="en"):
        raise OSError("network down")

    monkeypatch.setattr(inline_handlers, "_geocode_city", nowhere)
    assert (await ask(Chatter(), "Atlantis")).results == []

    monkeypatch.setattr(inline_handlers, "_geocode_city", broken)
    answer = await ask(Chatter(), "Lemgo")
    assert answer.results == []
    assert answer.cache_time == 0
