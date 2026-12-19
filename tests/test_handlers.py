"""The bot's conversations, driven through the real Dispatcher.

Updates go in exactly as Telegram would deliver them; a recording session stands in
for the Bot API, so the tests see every message the bot would send. Open-Meteo and
the exchange-rate API are replaced with fakes.
"""

import itertools
from datetime import UTC, datetime

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendInvoice, SendMessage, TelegramMethod
from aiogram.types import CallbackQuery, Chat, InaccessibleMessage, Message, Update, User

import db
import handlers
from main import build_dispatcher

# Routers can be attached to one Dispatcher only, so the tests share it; every test talks
# as a different user, which keeps their conversation states apart.
DISPATCHER = build_dispatcher()
_user_ids = itertools.count(1001)


class RecordingSession(BaseSession):
    """Answers every Bot API call locally and remembers it."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod] = []

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None):
        self.calls.append(method)
        if isinstance(method, (SendMessage, EditMessageText, SendInvoice)):
            return Message(
                message_id=len(self.calls),
                date=datetime.now(UTC),
                chat=Chat(id=getattr(method, "chat_id", 0) or 0, type="private"),
                text=getattr(method, "text", None),
            ).as_(bot)
        return True

    async def stream_content(self, *args, **kwargs):  # pragma: no cover - not used by the bot
        raise NotImplementedError

    async def close(self) -> None:
        return None

    def texts(self) -> list[str]:
        return [call.text for call in self.calls if isinstance(call, (SendMessage, EditMessageText))]

    def last_text(self) -> str:
        return self.texts()[-1]

    def last_buttons(self) -> list[str]:
        for call in reversed(self.calls):
            markup = getattr(call, "reply_markup", None)
            if markup is not None:
                return [button.callback_data or "" for row in markup.inline_keyboard for button in row]
        return []


class Chatter:
    """A user talking to the bot."""

    def __init__(self, language_code: str = "en") -> None:
        self.session = RecordingSession()
        self.bot = Bot("123456:TEST-TOKEN-not-a-real-one", session=self.session)
        self.dp = DISPATCHER
        self.uid = next(_user_ids)
        self.user = User(id=self.uid, is_bot=False, first_name="Ivan", language_code=language_code)
        self._next_id = 0

    def _id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _message(self, text: str) -> Message:
        return Message(
            message_id=self._id(),
            date=datetime.now(UTC),
            chat=Chat(id=self.user.id, type="private"),
            from_user=self.user,
            text=text,
        )

    async def say(self, text: str) -> None:
        await self.dp.feed_update(self.bot, Update(update_id=self._id(), message=self._message(text)))

    async def press(self, data: str) -> None:
        query = CallbackQuery(
            id=str(self._id()),
            from_user=self.user,
            chat_instance="test",
            data=data,
            message=self._message("menu"),
        )
        await self.dp.feed_update(self.bot, Update(update_id=self._id(), callback_query=query))


@pytest.fixture
async def chat() -> Chatter:
    return Chatter()


# --- /start and language ---


async def test_start_greets_in_the_telegram_language_and_shows_the_menu(chat):
    await chat.say("/start")
    assert "Ivan" in chat.session.last_text()
    assert "menu:tasks" in chat.session.last_buttons()
    assert await db.get_lang(chat.uid) == "en"


async def test_language_can_be_switched(chat):
    await chat.say("/start")
    await chat.press("lang:ru")
    assert await db.get_lang(chat.uid) == "ru"


async def test_forged_language_callback_is_ignored(chat):
    await chat.say("/start")
    await chat.press("lang:xx")
    assert await db.get_lang(chat.uid) == "en"


# --- tasks ---


async def test_task_can_be_added_completed_and_deleted(chat):
    await chat.say("/start")
    await chat.press("task:add")
    await chat.say("Buy train tickets")
    tasks = await db.list_tasks(chat.uid)
    assert [text for _id, text, _done in tasks] == ["Buy train tickets"]
    task_id = tasks[0][0]
    assert f"task:done:{task_id}" in chat.session.last_buttons()

    await chat.press(f"task:done:{task_id}")
    assert await db.list_tasks(chat.uid) == []
    assert len(await db.list_tasks(chat.uid, include_done=True)) == 1

    await chat.press(f"task:del:{task_id}")
    assert await db.list_tasks(chat.uid, include_done=True) == []


async def test_command_during_a_form_is_not_saved_as_a_task(chat):
    await chat.say("/start")
    await chat.press("task:add")
    await chat.say("/help")
    assert await db.list_tasks(chat.uid) == []


async def test_malformed_task_callback_does_not_crash(chat):
    await chat.say("/start")
    await chat.press("task:done:abc")
    assert isinstance(chat.session.calls[-1], AnswerCallbackQuery)


# --- rate alerts ---


async def test_rate_alert_is_created_through_the_buttons(chat):
    await chat.say("/start")
    await chat.press("watch:add")
    await chat.press("watch:cur:EUR")
    await chat.press("watch:dir:EUR:below")
    await chat.say("43,5")
    [watcher] = await db.list_user_watchers(chat.uid)
    assert (watcher.currency, watcher.direction, watcher.threshold) == ("EUR", "below", 43.5)


@pytest.mark.parametrize("raw", ["abc", "nan", "inf", "-5", "0"])
async def test_alert_threshold_must_be_a_positive_number(chat, raw):
    await chat.say("/start")
    await chat.press("watch:dir:USD:above")
    await chat.say(raw)
    assert await db.list_user_watchers(chat.uid) == []
    assert "positive number" in chat.session.last_text()


async def test_forged_alert_currency_is_ignored(chat):
    await chat.say("/start")
    await chat.press("watch:dir:BTC:above")
    await chat.say("100")
    assert await db.list_user_watchers(chat.uid) == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("42", 42.0), (" 41,7 ", 41.7), ("1e3", 1000.0), ("nan", None), ("-1", None), ("10000000", None)],
)
def test_parse_threshold(raw, expected):
    assert handlers.parse_threshold(raw) == expected


# --- weather and rates (external APIs faked) ---


async def test_weather_answers_with_the_found_city(chat, monkeypatch):
    async def geocode(session, city, preferred="en"):
        return {"name": "Lemgo", "country_code": "DE", "latitude": 52.0, "longitude": 8.9}

    async def weather(session, lat, lon):
        return {"temperature": 7.5, "windspeed": 12.0, "weathercode": 3}

    monkeypatch.setattr(handlers, "_geocode_city", geocode)
    monkeypatch.setattr(handlers, "_fetch_weather", weather)
    await chat.say("/start")
    await chat.say("/weather")
    await chat.say("Lemgo")
    assert "Lemgo, DE" in chat.session.last_text()
    assert "7.5" in chat.session.last_text()


async def test_weather_outage_gets_a_reply_and_frees_the_user(chat, monkeypatch):
    async def broken(session, city, preferred="en"):
        raise OSError("network down")

    monkeypatch.setattr(handlers, "_geocode_city", broken)
    await chat.say("/start")
    await chat.say("/weather")
    await chat.say("Lemgo")
    assert "unavailable" in chat.session.last_text()

    # The form is closed: the next text is not treated as a city.
    sent = len(chat.session.calls)
    await chat.say("Bielefeld")
    assert len(chat.session.calls) == sent


async def test_currency_shows_rates_or_an_error(chat, monkeypatch):
    async def rate(session, base):
        return {"USD": 41.5, "EUR": 45.25}[base]

    monkeypatch.setattr(handlers, "_uah_rate", rate)
    await chat.say("/start")
    await chat.say("/currency")
    assert "41.5" in chat.session.last_text() and "45.25" in chat.session.last_text()

    async def missing(session, base):
        return None

    monkeypatch.setattr(handlers, "_uah_rate", missing)
    await chat.say("/currency")
    assert chat.session.last_text() != chat.session.texts()[-3]


# --- admin and payments ---


async def test_broadcast_is_refused_to_non_admins(chat):
    await chat.say("/start")
    await chat.say("/broadcast hello everyone")
    assert not any(call.text == "hello everyone" for call in chat.session.calls if isinstance(call, SendMessage))


async def test_stars_button_sends_an_invoice_in_telegram_stars(chat):
    await chat.say("/start")
    await chat.press("menu:stars")
    [invoice] = [call for call in chat.session.calls if isinstance(call, SendInvoice)]
    assert invoice.currency == "XTR"
    assert invoice.provider_token == ""


# --- button presses Telegram makes awkward ---


class NotModifiedSession(RecordingSession):
    """Telegram's answer when an edit would leave the message unchanged."""

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None):
        if isinstance(method, EditMessageText):
            self.calls.append(method)
            raise TelegramBadRequest(method=method, message="Bad Request: message is not modified")
        return await super().make_request(bot, method, timeout)


async def test_button_under_an_inaccessible_message_gets_an_alert(chat):
    await chat.say("/start")
    query = CallbackQuery(
        id="old",
        from_user=chat.user,
        chat_instance="test",
        data="menu:help",
        message=InaccessibleMessage(chat=Chat(id=chat.user.id, type="private"), message_id=1),
    )
    await chat.dp.feed_update(chat.bot, Update(update_id=999, callback_query=query))

    answer = chat.session.calls[-1]
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.show_alert is True
    assert "/start" in answer.text
    assert not any(isinstance(call, EditMessageText) for call in chat.session.calls)


async def test_pressing_the_same_button_twice_is_answered_quietly(chat):
    await chat.say("/start")
    chat.session = NotModifiedSession()
    chat.bot = Bot("123456:TEST-TOKEN-not-a-real-one", session=chat.session)

    await chat.press("menu:help")  # must not raise

    assert isinstance(chat.session.calls[-1], AnswerCallbackQuery)
