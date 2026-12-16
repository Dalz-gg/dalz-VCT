import os
import sys
import asyncio
import datetime

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from economy import config, member_actions
import economy.db as edb
from economy.db import EconomyDB, calculate_level_from_xp, get_xp_for_next_level, level_up_dp_reward


def use_temp_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")


def test_level_progress():
    assert calculate_level_from_xp(0) == 1
    assert calculate_level_from_xp(99) == 1
    assert calculate_level_from_xp(100) == 2
    assert calculate_level_from_xp(400) == 3
    assert get_xp_for_next_level(1) == 100
    assert get_xp_for_next_level(2) == 300
    assert level_up_dp_reward(1, 3) == (50 + 20) + (50 + 30)


def test_start_bonus_and_adjust_dp(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        # 財布の作成なしで、初めて記録された時点で初期FPを受け取る（2回目以降は増えない）
        assert (await EconomyDB.get_member("g", "u"))["dp"] == config.START_BONUS
        assert (await EconomyDB.get_member("g", "u"))["dp"] == config.START_BONUS
        assert [r["reason"] for r in await EconomyDB.get_ledger("g", "u")] == ["start_bonus"]
        assert await EconomyDB.adjust_dp("g", "u", -200) == 800
        assert await EconomyDB.adjust_dp("g", "u", -5000) == 0  # 0未満にならない
        assert await EconomyDB.spend_dp("g", "u", 1, "test") is False
        await EconomyDB.adjust_dp("g", "u", 300)
        assert await EconomyDB.spend_dp("g", "u", 300, "test") is True

    asyncio.run(run())


def test_message_cooldown_and_dp(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        await EconomyDB.record_message("g", "a", 1000.0)
        await EconomyDB.record_message("g", "a", 1010.0)  # クールダウン中
        a = await EconomyDB.get_member("g", "a")
        assert a["messages"] == 2
        assert a["xp"] == config.XP_PER_MESSAGE
        assert a["dp"] == config.START_BONUS + config.DP_PER_MESSAGE

    asyncio.run(run())


def test_level_up_reward(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        lu = await EconomyDB.grant_xp("g", "u", 100)
        assert lu.old_level == 1 and lu.new_level == 2 and lu.dp_reward == 70
        assert (await EconomyDB.get_member("g", "u"))["dp"] == config.START_BONUS + 70

    asyncio.run(run())


def test_daily_streak(tmp_path):
    use_temp_db(tmp_path)
    t0 = datetime.datetime(2026, 11, 1, 12, tzinfo=datetime.timezone.utc)

    async def run():
        r1 = await EconomyDB.claim_daily("g", "u", t0)
        assert r1.claimed and r1.streak == 1 and r1.dp == config.DAILY_DP
        r2 = await EconomyDB.claim_daily("g", "u", t0 + datetime.timedelta(hours=5))
        assert not r2.claimed and r2.wait_seconds > 0
        r3 = await EconomyDB.claim_daily("g", "u", t0 + datetime.timedelta(hours=25))
        assert r3.claimed and r3.streak == 2 and r3.dp == config.DAILY_DP + config.DAILY_STREAK_BONUS
        r4 = await EconomyDB.claim_daily("g", "u", t0 + datetime.timedelta(hours=25 + 49))
        assert r4.claimed and r4.streak == 1

    asyncio.run(run())


def test_daily_resets_at_5am_jst(tmp_path):
    use_temp_db(tmp_path)
    utc = datetime.timezone.utc
    # 日本時間 11/2 4:30 に受け取る（デイリーの日は 11/1）
    t0 = datetime.datetime(2026, 11, 1, 19, 30, tzinfo=utc)

    async def run():
        assert (await EconomyDB.claim_daily("g", "u", t0)).claimed
        # 同じ日の 4:59 はまだ
        r = await EconomyDB.claim_daily("g", "u", datetime.datetime(2026, 11, 1, 19, 59, tzinfo=utc))
        assert not r.claimed and r.wait_seconds == 60
        st = member_actions.daily_state(await EconomyDB.get_member("g", "u"), datetime.datetime(2026, 11, 1, 19, 59, tzinfo=utc))
        assert not st["claimable"] and st["next_at"] == datetime.datetime(2026, 11, 1, 20, 0, tzinfo=utc) and st["streak"] == 1
        # 5:00（日本時間）になったら受け取れて、連続 2 日目
        r = await EconomyDB.claim_daily("g", "u", datetime.datetime(2026, 11, 1, 20, 0, tzinfo=utc))
        assert r.claimed and r.streak == 2
        # 次の日（11/3 の 5 時から 11/4 の 5 時まで）に受け取らず、11/4 の 6 時に受け取ると 1 日目に戻る
        st = member_actions.daily_state(await EconomyDB.get_member("g", "u"), datetime.datetime(2026, 11, 3, 21, 0, tzinfo=utc))
        assert st["claimable"] and st["streak"] == 0
        r = await EconomyDB.claim_daily("g", "u", datetime.datetime(2026, 11, 3, 21, 0, tzinfo=utc))
        assert r.claimed and r.streak == 1

    asyncio.run(run())


def test_purchase_and_equip(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        item_id = await EconomyDB.add_item("g", "title", "クラッチキング", 600, value="クラッチキング")
        r = await EconomyDB.purchase("g", "u", item_id)  # 財布なしでも初期FPで買える
        assert r.ok and r.balance == config.START_BONUS - 600
        r = await EconomyDB.purchase("g", "u", item_id)
        assert not r.ok  # 所持済み

        expensive = await EconomyDB.add_item("g", "color", "ゴールド", 99999, value="#FFC94A")
        r = await EconomyDB.purchase("g", "u", expensive)
        assert not r.ok and (await EconomyDB.get_member("g", "u"))["dp"] == 400

        await EconomyDB.equip("g", "u", "title", item_id)
        assert (await EconomyDB.get_member("g", "u"))["title_item_id"] == item_id
        assert await EconomyDB.owned_item_ids("g", "u") == {item_id}

        await EconomyDB.update_item("g", item_id, active=0)
        assert not (await EconomyDB.purchase("g", "other", item_id)).ok

    asyncio.run(run())


def test_start_bonus_for_existing_members(tmp_path):
    """財布を作っていなかった既存メンバーには、起動（DBの初期化）時に初期FPを1回だけ配る"""
    import sqlite3
    use_temp_db(tmp_path)

    async def run():
        await EconomyDB.get_member("g", "old")  # 財布の廃止前に作った人のつもり
        await EconomyDB.set_member_value("g", "old", "dp", 2500)
        con = sqlite3.connect(edb.DB_PATH)
        con.execute("INSERT INTO members (guild_id, user_id, xp, dp, wallet) VALUES ('g', 'nowallet', 500, 0, 0)")
        con.commit()
        con.close()
        edb._initialized_paths.discard(edb.DB_PATH)  # 再起動
        assert (await EconomyDB.get_member("g", "nowallet"))["dp"] == config.START_BONUS
        assert (await EconomyDB.get_member("g", "old"))["dp"] == 2500  # 財布を作った人の残高はそのまま
        edb._initialized_paths.discard(edb.DB_PATH)  # もう一度再起動しても二重に配らない
        assert (await EconomyDB.get_member("g", "nowallet"))["dp"] == config.START_BONUS

    asyncio.run(run())
