"""Test setup.

config.py reads the environment at import time and refuses to start without a
BOT_TOKEN, so the test environment is set here, before any project module is
imported. Every test gets an empty SQLite database in a temp directory.
"""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_DB_DIR = tempfile.mkdtemp(prefix="relaybot-tests-")
os.environ["BOT_TOKEN"] = "123456:TEST-TOKEN-not-a-real-one"
os.environ["DATABASE_URL"] = ""
os.environ["DB_PATH"] = str(Path(_DB_DIR) / "test.db")
for key in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "WEBHOOK_HOST", "ADMIN_ID"):
    os.environ.pop(key, None)

import pytest  # noqa: E402

import db  # noqa: E402


@pytest.fixture(autouse=True)
async def fresh_database():
    async with db._engine.begin() as conn:
        await conn.run_sync(db.Base.metadata.drop_all)
        await conn.run_sync(db.Base.metadata.create_all)
    yield
