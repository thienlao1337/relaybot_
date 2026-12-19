"""Mini App HTTP API (api.py): authentication and input handling."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import api
import db
from tests.test_security import fields, sign

AUTH = {"X-Telegram-Init-Data": sign(fields())}  # user 42


async def client(bot=None) -> TestClient:
    app = web.Application()
    if bot is not None:
        app["bot"] = bot  # main.py stores the bot under this key for the broadcast route
    api.register(app, "/webapp")
    test_client = TestClient(TestServer(app))
    await test_client.start_server()
    return test_client


async def test_requests_without_valid_init_data_are_rejected():
    c = await client()
    try:
        assert (await c.get("/api/tasks")).status == 401
        assert (await c.get("/api/tasks", headers={"X-Telegram-Init-Data": "user=1&hash=forged"})).status == 401
    finally:
        await c.close()


async def test_tasks_round_trip():
    c = await client()
    try:
        created = await c.post("/api/tasks", json={"text": "  Pack the charger  "}, headers=AUTH)
        task_id = (await created.json())["id"]
        assert (await c.post(f"/api/tasks/{task_id}/toggle", headers=AUTH)).status == 200
        tasks = (await (await c.get("/api/tasks", headers=AUTH)).json())["tasks"]
        assert tasks == [{"id": task_id, "text": "Pack the charger", "done": True}]
        assert (await c.delete(f"/api/tasks/{task_id}", headers=AUTH)).status == 200
        assert await db.list_tasks(42, include_done=True) == []
    finally:
        await c.close()


async def test_non_numeric_task_id_is_a_404_not_a_crash():
    c = await client()
    try:
        assert (await c.post("/api/tasks/abc/toggle", headers=AUTH)).status == 404
        assert (await c.delete("/api/tasks/1;drop", headers=AUTH)).status == 404
    finally:
        await c.close()


async def test_out_of_range_task_id_is_a_404_not_a_crash():
    """SQLite integers are 64-bit; a longer id used to overflow the driver with a 500."""
    c = await client()
    try:
        assert (await c.post("/api/tasks/99999999999999999999999/toggle", headers=AUTH)).status == 404
        assert (await c.delete("/api/tasks/99999999999999999999999", headers=AUTH)).status == 404
        assert (await c.post("/api/tasks/999999999999999999/toggle", headers=AUTH)).status == 200
    finally:
        await c.close()


async def test_task_text_must_be_a_storable_string():
    c = await client()
    try:
        for body in ('{"text": 12345}', '{"text": {"a": 1}}', '{"text": "\\ud83d"}'):
            response = await c.post("/api/tasks", data=body, headers={**AUTH, "Content-Type": "application/json"})
            assert response.status == 400, body
        assert await db.list_tasks(42, include_done=True) == []
    finally:
        await c.close()


async def test_body_must_be_a_json_object():
    c = await client()
    try:
        for body in ("not json", "[1, 2]", '"text"'):
            response = await c.post("/api/tasks", data=body, headers={**AUTH, "Content-Type": "application/json"})
            assert response.status == 400, body
    finally:
        await c.close()


async def test_admin_routes_need_the_admin():
    c = await client()
    try:
        assert (await c.get("/api/admin/stats", headers=AUTH)).status == 403
        assert (await c.post("/api/admin/broadcast", json={"text": "hi"}, headers=AUTH)).status == 403
    finally:
        await c.close()


# --- weather and rates (external APIs faked) ---


async def test_weather_needs_a_city_and_reports_what_it_found(monkeypatch):
    async def geocode(session, city, preferred="en"):
        return {"name": "Lemgo", "country_code": "DE", "latitude": 52.0, "longitude": 8.9} if city == "Lemgo" else None

    async def weather(session, lat, lon):
        return {"temperature": 7.5, "windspeed": 12.0, "weathercode": 3}

    monkeypatch.setattr(api, "_geocode_city", geocode)
    monkeypatch.setattr(api, "_fetch_weather", weather)
    c = await client()
    try:
        assert (await c.get("/api/weather?city=%20", headers=AUTH)).status == 400
        assert (await c.get("/api/weather?city=Atlantis", headers=AUTH)).status == 404
        found = await c.get("/api/weather?city=Lemgo", headers=AUTH)
        body = await found.json()
        assert found.status == 200
        assert body["city"] == "Lemgo, DE" and body["temp"] == 7.5
    finally:
        await c.close()


async def test_upstream_failures_are_a_502_not_a_crash(monkeypatch):
    async def broken(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(api, "_geocode_city", broken)
    monkeypatch.setattr(api, "_uah_rate", broken)
    c = await client()
    try:
        assert (await c.get("/api/weather?city=Lemgo", headers=AUTH)).status == 502
        assert (await c.get("/api/currency", headers=AUTH)).status == 502
    finally:
        await c.close()


async def test_currency_returns_both_rates(monkeypatch):
    async def rate(session, base):
        return {"USD": 41.5, "EUR": 45.25}[base]

    monkeypatch.setattr(api, "_uah_rate", rate)
    c = await client()
    try:
        response = await c.get("/api/currency", headers=AUTH)
        assert await response.json() == {"usd": 41.5, "eur": 45.25}
    finally:
        await c.close()


# --- admin ---


class FakeBot:
    def __init__(self, fail_for: int | None = None) -> None:
        self.sent: list[tuple[int, str]] = []
        self.fail_for = fail_for

    async def send_message(self, chat_id: int, text: str) -> None:
        if chat_id == self.fail_for:
            raise RuntimeError("blocked by user")
        self.sent.append((chat_id, text))


async def test_admin_sees_stats_and_broadcasts_to_every_user(monkeypatch):
    monkeypatch.setattr(api, "ADMIN_ID", 42)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _s: real_sleep(0))  # skip the anti-flood pauses
    for uid in (42, 7, 8):
        await db.ensure_user(uid)
    bot = FakeBot(fail_for=8)
    c = await client(bot)
    try:
        stats = await c.get("/api/admin/stats", headers=AUTH)
        assert stats.status == 200
        response = await c.post("/api/admin/broadcast", json={"text": "  New feature  "}, headers=AUTH)
        assert await response.json() == {"sent": 2, "total": 3}
        assert sorted(bot.sent) == [(7, "New feature"), (42, "New feature")]
        assert (await c.post("/api/admin/broadcast", json={"text": ""}, headers=AUTH)).status == 400
    finally:
        await c.close()


async def test_broadcast_without_a_running_bot_is_a_503(monkeypatch):
    monkeypatch.setattr(api, "ADMIN_ID", 42)
    c = await client()
    try:
        assert (await c.post("/api/admin/broadcast", json={"text": "hi"}, headers=AUTH)).status == 503
    finally:
        await c.close()
