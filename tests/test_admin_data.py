import os
import sys
import asyncio
import datetime

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from economy import config
import economy.db as edb
from economy.db import EconomyDB


def use_temp_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")


async def seed(gid, uid):
    await EconomyDB.create_wallet(gid, uid)
    for i in range(5):
        await EconomyDB.record_message(gid, uid, 1000.0 + i * 60)
    await EconomyDB.record_reaction(gid, uid, 1000.0)
    await EconomyDB.record_vc_minute(gid, [uid], 1)
    await EconomyDB.claim_daily(gid, uid, datetime.datetime(2026, 11, 1, tzinfo=datetime.timezone.utc))
    await EconomyDB.set_bio(gid, uid, "hello")
    await EconomyDB.unlock_achievement(gid, uid, "chat_1")
    item = await EconomyDB.add_item(gid, "title", "称号", 100, value="称号")
    await EconomyDB.purchase(gid, uid, item)
    await EconomyDB.equip(gid, uid, "title", item)
    return item


def test_set_value_and_dp_ledger(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        await EconomyDB.create_wallet("g", "u")
        old = await EconomyDB.set_member_value("g", "u", "dp", 5000, admin_id="a")
        assert old == config.WALLET_START_BONUS
        assert (await EconomyDB.get_member("g", "u"))["dp"] == 5000
        assert await EconomyDB.count_ledger("g", "u", "admin_set:%") == 1
        await EconomyDB.set_member_value("g", "u", "messages", 1234)
        assert (await EconomyDB.get_member("g", "u"))["messages"] == 1234
        await EconomyDB.set_member_value("g", "u", "xp", -50)  # 負の値は0に
        assert (await EconomyDB.get_member("g", "u"))["xp"] == 0

    asyncio.run(run())


def test_reset_parts(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        item = await seed("g", "u")
        await EconomyDB.reset_member("g", "u", "stats")
        m = await EconomyDB.get_member("g", "u")
        assert (m["messages"], m["reactions"], m["vc_seconds"]) == (0, 0, 0) and m["xp"] > 0

        await EconomyDB.reset_member("g", "u", "items")
        m = await EconomyDB.get_member("g", "u")
        assert await EconomyDB.owned_item_ids("g", "u") == set() and m["title_item_id"] is None and m["bio"] == "hello"

        await EconomyDB.reset_member("g", "u", "dp")
        assert (await EconomyDB.get_member("g", "u"))["dp"] == 0

        await EconomyDB.reset_member("g", "u", "all")
        m = await EconomyDB.get_member("g", "u")
        assert (m["wallet"], m["xp"], m["daily_total"], m["bio"]) == (0, 0, 0, None)
        assert await EconomyDB.get_unlocked("g", "u") == {}

    asyncio.run(run())


def test_reset_guild_only_affects_that_guild(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        await seed("g", "a")
        await seed("g", "b")
        await seed("other", "a")
        assert await EconomyDB.reset_guild("g", "achievements") == 2
        assert await EconomyDB.get_unlocked("g", "a") == {}
        assert "chat_1" in await EconomyDB.get_unlocked("other", "a")
        await EconomyDB.reset_guild("g", "xp")
        assert (await EconomyDB.get_member("g", "b"))["xp"] == 0
        assert (await EconomyDB.get_member("other", "a"))["xp"] > 0

    asyncio.run(run())


def test_revoke_remove_and_log(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        item = await seed("g", "u")
        assert await EconomyDB.revoke_achievement("g", "u", "chat_1") is True
        assert await EconomyDB.revoke_achievement("g", "u", "chat_1") is False
        assert await EconomyDB.remove_item("g", "u", item) is True
        assert (await EconomyDB.get_member("g", "u"))["title_item_id"] is None

        await EconomyDB.log_admin("g", "admin", "u", "編集", "DP: 0 → 10")
        await EconomyDB.log_admin("g", "admin", None, "サーバーリセット", "XP")
        assert len(await EconomyDB.get_admin_log("g")) == 2
        rows = await EconomyDB.get_admin_log("g", "u")
        assert len(rows) == 1 and rows[0]["action"] == "編集"

    asyncio.run(run())
