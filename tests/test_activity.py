import asyncio

from economy import activity, config
from economy import db as edb
from economy.db import EconomyDB


def test_voice_clock_counts_join_to_leave():
    c = activity.VoiceClock()
    assert c.update(1, {5}, 100.0, flush=False) == {}           # 入った
    assert c.update(1, {5, 6}, 130.5, flush=False) == {}        # 6 が入った（5 は続けている）
    assert c.update(1, {5, 6}, 160.2, flush=True) == {5: 60, 6: 29}  # 1分ごとの見回り（端数は次へ）
    assert c.update(1, {6}, 170.9, flush=False) == {5: 10}      # 5 が出た
    assert c.update(2, {7}, 170.9, flush=False) == {}           # サーバーごとに別に数える
    assert c.stop(1, 220.0) == {6: 60}
    assert 1 not in c.since and 7 in c.since[2]


def test_voice_clock_caps_long_gap():
    c = activity.VoiceClock()
    c.update(1, {5}, 0.0, flush=False)
    assert c.update(1, {5}, 10_000.0, flush=True) == {5: activity.VC_MAX_GAP}


def test_emojis_in_text():
    text = "やった😂😂 <:pog:123456789012345678> ★ ♪ ✓ ❤ ❤️ 👍🏽 🇯🇵 1️⃣ <a:spin:223456789012345678>"
    keys = [k for k, _, _ in activity.emojis_in_text(text)]
    assert keys == ["c:123456789012345678", "c:223456789012345678", "😂", "❤️", "👍🏽", "🇯🇵", "1️⃣"]
    assert activity.emojis_in_text("ありがとう！★") == []
    assert activity.reaction_emoji(None, "❤️", False) == ("❤️", "", False)
    assert activity.reaction_emoji(42, "pog", True) == ("c:42", "pog", True)


def test_record_vc_seconds_grants_per_minute(tmp_path, monkeypatch):
    monkeypatch.setattr(edb, "DB_PATH", str(tmp_path / "e.db"))

    async def body():
        await EconomyDB.record_vc_seconds(1, {2: 59})
        m = await EconomyDB.get_member(1, 2)
        assert m["vc_seconds"] == 59 and m["xp"] == 0
        await EconomyDB.record_vc_seconds(1, {2: 61})  # 合計 2分
        m = await EconomyDB.get_member(1, 2)
        assert m["vc_seconds"] == 120 and m["xp"] == 2 * config.XP_PER_VC_MINUTE
        dp0 = m["dp"]
        await EconomyDB.record_vc_seconds(1, {2: 180})  # 合計 5分 → FP 1回
        m = await EconomyDB.get_member(1, 2)
        assert m["dp"] == dp0 + config.DP_PER_VC_MINUTES[0]
        rows = await EconomyDB.get_daily_activity(1, 2, edb.jst_date())
        assert rows[0]["vc_seconds"] == 300

    asyncio.run(body())
