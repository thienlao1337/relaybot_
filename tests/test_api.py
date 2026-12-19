"""Mini App HTTP API (api.py): authentication and input handling."""

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import api
import db
from tests.test_security import fields, sign

AUTH = {"X-Telegram-Init-Data": sign(fields())}  # user 42


async def client() -> TestClient:
    app = web.Application()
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
            response = await c.post(
                "/api/tasks", data=body, headers={**AUTH, "Content-Type": "application/json"}
            )
            assert response.status == 400, body
        assert await db.list_tasks(42, include_done=True) == []
    finally:
        await c.close()


async def test_body_must_be_a_json_object():
    c = await client()
    try:
        for body in ("not json", "[1, 2]", '"text"'):
            response = await c.post(
                "/api/tasks", data=body, headers={**AUTH, "Content-Type": "application/json"}
            )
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
