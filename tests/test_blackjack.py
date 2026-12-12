"""ブラックジャック（economy/blackjack.py）: ルール・払い戻し・FPの記録・放置の精算・サイト用API。

山札は決まった順に並べて渡す（new_state は末尾から引く: あなた・ディーラー・あなた・ディーラー、その後は引いた順）。
"""
import asyncio
import datetime
import os
import sys

import pytest

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.blackjack as bj
import economy.db as edb
from economy.db import EconomyDB

from tests.test_site_api import GID, UID, get, post, run


def deck(*cards):
    """引く順に並べたカードを、new_state 用の山札（末尾から引く）にする"""
    return list(reversed(cards))


# ==========================================
# ルール
# ==========================================
def test_score_soft_and_blackjack():
    assert bj.score(["s1", "h13"]) == (21, True)
    assert bj.is_blackjack(["s1", "h13"])
    assert bj.score(["s1", "h1", "d9"]) == (21, True)
    assert bj.score(["s1", "h9", "d5"]) == (15, False)
    assert bj.score(["s13", "h12", "d2"]) == (22, False)
    assert not bj.is_blackjack(["s10", "h5", "d6"])


def test_win_and_dealer_draws_to_17():
    # あなた 10,9 / ディーラー 6,10 → スタンドでディーラーが 5 を引いて 21 → 負け
    s = bj.new_state(100, deck("s10", "h6", "s9", "h10", "d5", "c2"))
    assert bj.allowed(s, 1000) == ["hit", "stand", "double"]
    bj.apply(s, "stand")
    assert s["finished"] and bj.score(s["dealer"])[0] == 21
    assert s["hands"][0]["result"] == "lose" and bj.totals(s) == (100, 0)
    # ディーラーがバースト → 2倍
    s = bj.new_state(100, deck("s10", "h6", "s9", "h10", "d13"))
    bj.apply(s, "stand")
    assert s["hands"][0]["result"] == "win" and bj.totals(s) == (100, 200)


def test_natural_blackjack_pays_3_to_2_and_dealer_blackjack():
    s = bj.new_state(100, deck("s1", "h6", "s13", "h10"))
    assert s["finished"] and s["hands"][0]["result"] == "blackjack" and bj.totals(s) == (100, 250)
    assert len(s["dealer"]) == 2  # ディーラーは引かない
    s = bj.new_state(100, deck("s9", "h1", "s8", "h13"))
    assert s["finished"] and s["hands"][0]["result"] == "lose"
    s = bj.new_state(100, deck("s1", "h1", "s13", "h13"))
    assert s["hands"][0]["result"] == "push" and bj.totals(s) == (100, 100)
    s = bj.new_state(15, deck("s1", "h6", "s13", "h10"))
    assert bj.totals(s) == (15, 15 + 22)  # 1.5倍は切り捨て


def test_bust_ends_and_dealer_does_not_draw():
    s = bj.new_state(100, deck("s10", "h6", "s6", "h10", "d13", "c5"))
    bj.apply(s, "hit")
    assert s["finished"] and s["hands"][0]["result"] == "lose" and len(s["dealer"]) == 2


def test_double_down():
    s = bj.new_state(100, deck("s5", "h10", "s6", "h7", "d10"))
    assert "double" in bj.allowed(s, 100) and "double" not in bj.allowed(s, 99)
    assert bj.extra_cost(s, "double") == 100
    bj.apply(s, "double")
    h = s["hands"][0]
    assert h["doubled"] and h["bet"] == 200 and len(h["cards"]) == 3
    assert s["finished"] and h["result"] == "win" and bj.totals(s) == (200, 400)


def test_split_plays_two_hands_and_no_blackjack_after_split():
    # 8,8 を分ける → 1手目 8+1(=19) スタンド / 2手目 8+3 にヒット 10 → 21
    s = bj.new_state(50, deck("s8", "h10", "d8", "h7", "c1", "s3", "d10"))
    assert "split" in bj.allowed(s, 50)
    bj.apply(s, "split")
    assert len(s["hands"]) == 2 and s["idx"] == 0 and s["hands"][0]["cards"] == ["s8", "c1"]
    assert "split" not in bj.allowed(s, 1000) and "double" in bj.allowed(s, 1000)
    bj.apply(s, "stand")
    assert s["idx"] == 1
    bj.apply(s, "hit")
    assert s["finished"]
    assert [h["result"] for h in s["hands"]] == ["win", "win"] and bj.totals(s) == (100, 200)
    # 10 と A を分けて 21 になってもブラックジャックではない（2倍）
    s = bj.new_state(50, deck("s10", "h10", "d10", "h8", "c1", "s9"))
    bj.apply(s, "split")
    assert s["hands"][0]["cards"] == ["s10", "c1"] and s["hands"][0]["done"]
    bj.apply(s, "stand")
    assert s["hands"][0]["result"] == "win" and s["hands"][0]["payout"] == 100


def test_split_aces_get_one_card_each():
    s = bj.new_state(20, deck("s1", "h10", "d1", "h7", "c5", "s9"))
    bj.apply(s, "split")
    assert s["finished"] and all(len(h["cards"]) == 2 for h in s["hands"])


def test_public_hides_hole_card_and_deck():
    s = bj.new_state(100, deck("s10", "h6", "s9", "h10", "d5"))
    row = {"id": "x", "bet": 100, "state": s, "created_at": "t"}
    p = bj.public(row, 1000)
    assert p["dealer"]["cards"] == ["h6", None] and p["dealer"]["score"] == 6
    assert "deck" not in str(p.keys()) and "h10" not in str(p["dealer"])
    assert p["actions"] == ["hit", "stand", "double"] and p["result"] is None
    bj.apply(s, "stand")
    p = bj.public(row, 1000)
    assert p["dealer"]["cards"][1] == "h10" and p["result"]["net"] == -100 and p["actions"] == []


# ==========================================
# FPとDB
# ==========================================
def use_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")


def test_start_act_and_fp_ledger(tmp_path, monkeypatch):
    use_db(tmp_path)
    monkeypatch.setattr(bj, "new_deck", lambda: deck("s10", "h6", "s9", "h10", "d13"))

    async def main():
        start = (await EconomyDB.get_member(GID, UID))["dp"]
        earned_before = sum(r["dp"] for r in await EconomyDB.get_daily_activity(GID, UID, "2000-01-01"))
        g = await bj.Blackjack.start(GID, UID, 100, source="site")
        assert g["status"] == "playing"
        assert (await EconomyDB.get_member(GID, UID))["dp"] == start - 100
        with pytest.raises(bj.BlackjackError) as e:
            await bj.Blackjack.start(GID, UID, 100)
        assert e.value.code == "game_in_progress"
        with pytest.raises(bj.BlackjackError) as e:
            await bj.Blackjack.act(GID, UID, g["id"], "split")
        assert e.value.code == "bad_action"
        done = await bj.Blackjack.act(GID, UID, g["id"], "stand")
        assert done["status"] == "finished" and done["result"]["net"] == 100
        assert (await EconomyDB.get_member(GID, UID))["dp"] == start + 100
        with pytest.raises(bj.BlackjackError) as e:
            await bj.Blackjack.act(GID, UID, g["id"], "hit")
        assert e.value.code == "no_game"
        ledger = await EconomyDB.get_ledger(GID, UID)
        reasons = [r["reason"].partition(":")[0] for r in ledger]
        assert "blackjack_bet" in reasons and "blackjack_payout" in reasons
        summary = await bj.Blackjack.summary(GID, UID)
        assert summary["games"] == 1 and summary["wins"] == 1 and summary["net"] == 100
        assert summary["recent"][0]["result"] == "win"
        # 払い戻し(200)ではなく勝ち越した分(100)だけが「稼いだFP」
        rows = await EconomyDB.get_daily_activity(GID, UID, "2000-01-01")
        assert sum(r["dp"] for r in rows) == earned_before + 100

    asyncio.run(main())


def test_bet_limits_and_insufficient(tmp_path):
    use_db(tmp_path)

    async def main():
        for bad in (bj.MIN_BET - 1, bj.MAX_BET + 1, "100", True):
            with pytest.raises(bj.BlackjackError) as e:
                await bj.Blackjack.start(GID, UID, bad)
            assert e.value.code == "bad_bet"
        await EconomyDB.adjust_dp(GID, UID, -100000)
        with pytest.raises(bj.BlackjackError) as e:
            await bj.Blackjack.start(GID, UID, bj.MIN_BET)
        assert e.value.code == "insufficient_fp"

    asyncio.run(main())


def test_double_needs_fp(tmp_path, monkeypatch):
    use_db(tmp_path)
    monkeypatch.setattr(bj, "new_deck", lambda: deck("s5", "h10", "s6", "h7", "d10"))

    async def main():
        balance = (await EconomyDB.get_member(GID, UID))["dp"]
        await EconomyDB.adjust_dp(GID, UID, -(balance - 150))
        g = await bj.Blackjack.start(GID, UID, 100)
        assert "double" not in g["actions"]
        with pytest.raises(bj.BlackjackError) as e:
            await bj.Blackjack.act(GID, UID, g["id"], "double")
        assert e.value.code == "insufficient_fp"

    asyncio.run(main())


def test_stale_game_is_settled(tmp_path, monkeypatch):
    use_db(tmp_path)
    monkeypatch.setattr(bj, "new_deck", lambda: deck("s10", "h6", "s9", "h10", "d13"))

    async def main():
        start = (await EconomyDB.get_member(GID, UID))["dp"]
        g = await bj.Blackjack.start(GID, UID, 100)
        later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=bj.STALE_MINUTES + 1)
        monkeypatch.setattr(edb, "_now", lambda: later)
        assert await bj.Blackjack.close_stale() == 1
        game, balance = await bj.Blackjack.current(GID, UID)
        assert game is None and balance == start + 100  # 19 でスタンド → ディーラーがバースト
        with pytest.raises(bj.BlackjackError):
            await bj.Blackjack.act(GID, UID, g["id"], "hit")

    asyncio.run(main())


# ==========================================
# サイト用API
# ==========================================
def test_site_api_blackjack(tmp_path, monkeypatch):
    monkeypatch.setattr(bj, "new_deck", lambda: deck("s10", "h6", "s9", "h10", "d13"))

    async def body(client, bot):
        status, data = await get(client, "/games/blackjack")
        assert status == 200 and data["game"] is None and data["limits"] == {"min": bj.MIN_BET, "max": bj.MAX_BET}
        balance = data["balance"]
        status, data = await post(client, "/games/blackjack/start", {"bet": "100"})
        assert status == 400 and data["error"] == "bad_bet"
        status, data = await post(client, "/games/blackjack/start", {"bet": 100})
        assert status == 200 and data["game"]["dealer"]["cards"][1] is None and data["balance"] == balance - 100
        gid = data["game"]["id"]
        status, data = await post(client, "/games/blackjack/start", {"bet": 100})
        assert status == 409 and data["error"] == "game_in_progress"
        status, data = await get(client, "/games/blackjack")
        assert data["game"]["id"] == gid
        status, data = await post(client, "/games/blackjack/action", {"game_id": gid, "action": "jump"})
        assert status == 409 and data["error"] == "bad_action"
        status, data = await post(client, "/games/blackjack/action", {"game_id": "nope", "action": "hit"})
        assert status == 400
        status, data = await post(client, "/games/blackjack/action", {"game_id": gid, "action": "stand"})
        assert status == 200 and data["game"]["status"] == "finished" and data["balance"] == balance + 100
        assert data["summary"]["games"] == 1
        assert any(name == "economy_activity" for name, _ in bot.events)
        status, data = await get(client, "/me/history")
        labels = [r["label"] for r in data["ledger"]]
        assert "ブラックジャックの払い戻し" in labels and "ブラックジャックにベット" in labels

    run(tmp_path, body)
