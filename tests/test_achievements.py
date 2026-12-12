import os
import sys
import asyncio
import datetime
import types

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from economy import config
import economy.db as edb
from economy.db import EconomyDB
from economy import achievements as ach
from economy.achievements import ACHIEVEMENTS, ACHIEVEMENT_MAP, CATEGORY_MAP


def setup_env(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")


def fake_member(uid="u", days=0):
    joined = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    return types.SimpleNamespace(id=uid, guild=types.SimpleNamespace(id="g"), joined_at=joined)


def test_definitions_are_consistent():
    ids = [a.id for a in ACHIEVEMENTS]
    assert len(ids) == len(set(ids))
    for a in ACHIEVEMENTS:
        assert a.category in CATEGORY_MAP and a.reward_dp > 0 and a.reward_xp > 0
        assert not a.secret or a.hint, a.id
    assert "valorant" not in CATEGORY_MAP


def test_ranking_progress():
    top10 = ACHIEVEMENT_MAP["rank_lv_10"]
    many = {"ranked:xp": 40}
    assert ach.progress_of(top10, {**many, "rank:xp": 7}, {}) == (1, 1)
    assert ach.progress_of(top10, {**many, "rank:xp": 12}, {}) == (0, 1)
    assert ach.progress_of(top10, {**many, "rank:xp": None}, {}) == (0, 1)
    assert ach.progress_label(top10, {**many, "rank:xp": 12}, {}) == "現在 12位 / TOP10"
    assert ach.progress_label(ACHIEVEMENT_MAP["top1"], {**many, "rank:xp": None}, {}) == "圏外 / 1位"
    # 参加人数が少ないうちはTOP10に入っていても達成にならない
    assert ach.progress_of(top10, {"ranked:xp": 12, "rank:xp": 1}, {}) == (0, 1)
    assert ach.progress_label(top10, {"ranked:xp": 12, "rank:xp": 1}, {}) == "参加 12/30人で解放"


def test_progress_and_meta_excludes_itself():
    a = ACHIEVEMENT_MAP["chat_100"]
    assert ach.progress_of(a, {"messages": 40}, {}) == (40, 100)
    assert ach.progress_of(a, {"messages": 500}, {}) == (100, 100)
    meta = ACHIEVEMENT_MAP["achiever"]
    assert ach.progress_of(meta, {"achievements": 25}, {"achiever": "x"}) == (24, 25)
    assert ach.progress_of(ACHIEVEMENT_MAP["artist"], {}, {}) == (0, 1)


def test_unlock_with_rewards_and_title(tmp_path):
    setup_env(tmp_path)

    async def run():
        member = fake_member()
        for i in range(100):
            await EconomyDB.record_message("g", "u", 1000.0 + i * 60)
        results = await ach.check_and_unlock(member)
        got = {r.achievement.id for r in results}
        # chat_1 / chat_100 と、報酬XPでのレベル到達（lv_5 は届かない）
        assert {"chat_1", "chat_100"} <= got and "wallet" not in got
        assert "chat_1000" not in got
        # 2回目は何も解除されない
        assert await ach.check_and_unlock(member) == []

        # 報酬FPがFP履歴に残っている
        assert await EconomyDB.count_ledger("g", "u", "achievement:%") == len(got)

        # 限定称号つきの実績を手動で付与 → 非売品の称号を所持
        await EconomyDB.unlock_achievement("g", "u", "dummy")  # 関係ないIDは無視される
        result = await ach.grant(member, ACHIEVEMENT_MAP["chat_10000"])
        assert result.title == "伝説の口"
        owned = await EconomyDB.owned_item_ids("g", "u")
        items = [await EconomyDB.get_item("g", i) for i in owned]
        assert any(i["name"] == "伝説の口" and i["active"] == 0 for i in items)
        assert await ach.grant(member, ACHIEVEMENT_MAP["chat_10000"]) is None  # 二重付与しない

    asyncio.run(run())


def test_dp_reward_without_wallet(tmp_path):
    setup_env(tmp_path)

    async def run():
        # 財布の作成なしで、実績の報酬FPも受け取れる
        member = fake_member("n")
        await EconomyDB.record_message("g", "n", 1000.0)
        results = await ach.check_and_unlock(member)
        assert results and all(r.dp == r.achievement.reward_dp for r in results)
        got = sum(r.dp for r in results)
        assert got > 0 and (await EconomyDB.get_member("g", "n"))["dp"] >= config.START_BONUS + got

    asyncio.run(run())


def test_notify_settings_are_separate(tmp_path):
    setup_env(tmp_path)

    async def run():
        settings = await EconomyDB.get_settings("g")
        assert settings["achievement_mode"] == "same" and settings["levelup_mode"] == "same"
        await EconomyDB.set_notify_mode("g", "achievement", "channel", 123)
        await EconomyDB.set_levelup_mode("g", "off")
        settings = await EconomyDB.get_settings("g")
        assert (settings["achievement_mode"], settings["achievement_channel_id"]) == ("channel", 123)
        assert settings["levelup_mode"] == "off"

    asyncio.run(run())


def test_daily_counters_and_member_days(tmp_path):
    setup_env(tmp_path)
    t0 = datetime.datetime(2026, 11, 1, 12, tzinfo=datetime.timezone.utc)

    async def run():
        for day in range(3):
            await EconomyDB.claim_daily("g", "d", t0 + datetime.timedelta(hours=24 * day + 1))
        stats = await EconomyDB.get_member("g", "d")
        assert stats["daily_total"] == 3 and stats["best_streak"] == 3
        got = {r.achievement.id for r in await ach.check_and_unlock(fake_member("d", days=40))}
        assert {"daily_1", "streak_3", "days_30"} <= got

    asyncio.run(run())
