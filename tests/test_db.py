"""Storage layer against a real (SQLite) database through SQLAlchemy's async ORM."""

import db


async def test_new_user_gets_default_language_and_keeps_their_choice():
    assert await db.ensure_user(1, default_lang="en") == "en"
    await db.set_lang(1, "ru")
    assert await db.get_lang(1) == "ru"
    # A returning user keeps their stored language instead of the new default.
    assert await db.ensure_user(1, default_lang="en") == "ru"


async def test_unknown_user_reads_as_ukrainian():
    assert await db.get_lang(999) == "ua"


async def test_tasks_lifecycle_and_isolation_between_users():
    first = await db.add_task(1, "buy milk")
    second = await db.add_task(1, "write README")
    await db.add_task(2, "someone else's task")

    tasks = await db.list_tasks(1)
    assert [row.text for row in tasks] == ["write README", "buy milk"]  # newest first

    await db.complete_task(1, first)
    assert [row.id for row in await db.list_tasks(1)] == [second]
    assert len(await db.list_tasks(1, include_done=True)) == 2

    # User 2 cannot complete or delete user 1's task.
    await db.complete_task(2, second)
    await db.delete_task(2, second)
    assert [row.id for row in await db.list_tasks(1)] == [second]

    await db.delete_task(1, second)
    assert await db.list_tasks(1) == []


async def test_watchers_are_listed_per_user_and_deactivated_globally():
    usd = await db.add_watcher(1, "USD", "above", 42.0)
    await db.add_watcher(2, "EUR", "below", 40.0)

    assert [row.currency for row in await db.list_user_watchers(1)] == ["USD"]
    assert len(await db.list_active_watchers()) == 2

    await db.deactivate_watcher(usd)
    assert await db.list_user_watchers(1) == []
    assert [w.user_id for w in await db.list_active_watchers()] == [2]


async def test_stats_for_the_admin_panel():
    await db.ensure_user(1, "ua")
    await db.ensure_user(2, "en")
    await db.ensure_user(3, "en")
    done = await db.add_task(1, "a")
    await db.add_task(2, "b")
    await db.complete_task(1, done)
    await db.add_watcher(1, "USD", "above", 50)

    stats = await db.get_stats()
    assert stats == {
        "total_users": 3,
        "total_tasks": 2,
        "done_tasks": 1,
        "active_tasks": 1,
        "by_lang": {"ua": 1, "en": 2},
        "active_watchers": 1,
    }
    assert sorted(await db.all_user_ids()) == [1, 2, 3]
