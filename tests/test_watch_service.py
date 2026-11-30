"""Background rate alerts (watch_service._check_once) with the rate API and Telegram faked."""

import pytest

import db
import watch_service


class FakeBot:
    def __init__(self, fail: bool = False):
        self.sent: list[tuple[int, str]] = []
        self.fail = fail

    async def send_message(self, chat_id: int, text: str):
        if self.fail:
            raise RuntimeError("Forbidden: bot was blocked by the user")
        self.sent.append((chat_id, text))


@pytest.fixture
def rates(monkeypatch):
    current = {"USD": 41.5, "EUR": 45.0}

    async def fake_rate(_session, base):
        return current.get(base)

    monkeypatch.setattr(watch_service, "_uah_rate", fake_rate)
    return current


async def test_crossed_thresholds_notify_once_and_deactivate(rates):
    await db.ensure_user(1, "en")
    above = await db.add_watcher(1, "USD", "above", 41.0)  # 41.5 >= 41.0 -> fires
    below = await db.add_watcher(1, "EUR", "below", 44.0)  # 45.0 > 44.0 -> waits
    bot = FakeBot()

    await watch_service._check_once(bot)

    assert len(bot.sent) == 1
    chat_id, text = bot.sent[0]
    assert chat_id == 1 and "USD" in text and "41.5" in text
    assert [w.id for w in await db.list_active_watchers()] == [below]

    # Next pass: the fired alert is gone, so no duplicate message.
    await watch_service._check_once(bot)
    assert len(bot.sent) == 1
    assert above not in [w.id for w in await db.list_active_watchers()]


async def test_threshold_equal_to_rate_counts_as_crossed(rates):
    await db.add_watcher(1, "EUR", "below", 45.0)
    bot = FakeBot()
    await watch_service._check_once(bot)
    assert len(bot.sent) == 1


async def test_blocked_user_does_not_stop_the_loop_and_alert_still_deactivates(rates):
    await db.add_watcher(1, "USD", "above", 1.0)
    await db.add_watcher(2, "USD", "above", 1.0)
    await watch_service._check_once(FakeBot(fail=True))
    assert await db.list_active_watchers() == []


async def test_missing_rate_leaves_the_alert_active(rates):
    rates["USD"] = None
    await db.add_watcher(1, "USD", "above", 1.0)
    bot = FakeBot()
    await watch_service._check_once(bot)
    assert bot.sent == []
    assert len(await db.list_active_watchers()) == 1


async def test_no_watchers_means_no_network_calls(monkeypatch):
    async def boom(*_args):
        raise AssertionError("rates must not be fetched when nobody is watching")

    monkeypatch.setattr(watch_service, "_uah_rate", boom)
    await watch_service._check_once(FakeBot())
