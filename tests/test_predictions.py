"""試合ごとの予想: 払い戻しの計算・返金・二重精算の防止・成績・自動作成の判定。

公開リポジトリなので、試合のデータは架空のチーム（Team A / Team B）だけを使う。
"""
import asyncio
import copy
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import config
from economy import predictions as P
from economy.db import EconomyDB

NOW = 1_800_000_000  # テストの「今」（unix 秒）


def use_temp_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")


def iso(ts: int) -> str:
    import datetime
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def fake_match(mid=1, start=NOW + 3600, status="upcoming", winner=None, tbd2=False, time_tbd=False):
    return {
        "id": mid, "url": f"https://example.invalid/matches/{mid}", "status": status, "start": iso(start),
        "time_tbd": time_tbd, "best_of": 3, "round": "Round 1", "stage": "Group Stage",
        "tournament": {"slug": "test-cup", "name": "Test Cup", "short": "Test"},
        "team1": {"name": "Team A", "short": "TA", "slug": "team-a", "tbd": False, "score": None},
        "team2": {"name": "TBD" if tbd2 else "Team B", "short": "TBD" if tbd2 else "TB", "slug": "team-b", "tbd": tbd2, "score": None},
        "winner": winner, "maps": [],
    }


async def new_pred(gid="g", closes_at=NOW + 3600, **kw):
    return await P.create(gid, title="Team A vs Team B", option1="Team A", option2="Team B", closes_at=closes_at, **kw)


async def wallet(gid, uid, dp=None):
    await EconomyDB.create_wallet(gid, uid)
    if dp is not None:
        await EconomyDB.set_member_value(gid, uid, "dp", dp)


async def dp_of(gid, uid):
    return (await EconomyDB.get_member(gid, uid))["dp"]


# ==========================================
# 払い戻しの計算
# ==========================================
def test_payouts_split_losers_pool_by_stake():
    payouts, refunded = P.compute_payouts([("a", 1, 100), ("b", 1, 300), ("c", 2, 200)], winner=1)
    assert not refunded
    assert payouts == {"a": 150, "b": 450, "c": 0}


def test_payouts_conserve_the_pool_with_rounding():
    bets = [("a", 1, 10), ("b", 1, 10), ("c", 1, 10), ("d", 2, 11)]
    payouts, refunded = P.compute_payouts(bets, winner=1)
    assert not refunded
    assert sum(payouts.values()) == 41  # 端数も含めて賭け金の合計と同じ
    assert sorted(payouts[u] for u in "abc") == [13, 14, 14]
    assert payouts["d"] == 0


def test_payouts_refund_when_one_sided():
    # 勝った側にしか賭けがない
    assert P.compute_payouts([("a", 1, 100), ("b", 1, 50)], winner=1) == ({"a": 100, "b": 50}, True)
    # 負けた側にしか賭けがない（当たった人が誰も賭けていない）
    assert P.compute_payouts([("a", 2, 100), ("b", 0, 0)], winner=1) == ({"a": 100}, True)
    # 誰も賭けていない
    assert P.compute_payouts([("a", 1, 0)], winner=1) == ({}, True)


def test_streaks():
    assert P.streaks([]) == (0, 0)
    assert P.streaks([True, True, False, True]) == (1, 2)
    assert P.streaks([False, True, True, True]) == (3, 3)
    assert P.streaks([True, True, True, False]) == (0, 3)


# ==========================================
# 自動作成・締切の判定（VCT FAN の試合データ）
# ==========================================
def test_should_open_window():
    assert P.should_open(fake_match(start=NOW + 3600), NOW)
    assert P.should_open(fake_match(start=NOW + P.OPEN_WINDOW), NOW)
    assert not P.should_open(fake_match(start=NOW + P.OPEN_WINDOW + 1), NOW)  # まだ先
    assert not P.should_open(fake_match(start=NOW - 60), NOW)                  # もう始まっている
    assert not P.should_open(fake_match(tbd2=True), NOW)                        # 相手が未定
    assert not P.should_open(fake_match(time_tbd=True), NOW)                    # 時刻が未定
    assert not P.should_open(fake_match(status="live"), NOW)
    assert P.should_open(fake_match(start=NOW + 100 * 3600), NOW, window=200 * 3600)


def test_match_winner_and_close():
    assert P.match_winner(fake_match(status="finished", winner=2)) == 2
    assert P.match_winner(fake_match(status="finished", winner=None)) is None
    assert P.match_winner(fake_match(status="live", winner=1)) is None

    pred = {"status": "open", "closes_at": NOW + 600}
    assert not P.should_close(pred, fake_match(), NOW)
    assert P.should_close(pred, fake_match(), NOW + 600)                # 開始時刻になった
    assert P.should_close(pred, fake_match(status="live"), NOW)         # 予定より早く始まった
    assert P.should_close(pred, None, NOW + 601)                         # 手動の予想は時刻だけで締める
    assert not P.should_close({"status": "closed", "closes_at": 0}, None, NOW)


def test_match_fields():
    f = P.match_fields(fake_match(mid=7))
    assert f["title"] == "TA vs TB" and (f["option1"], f["option2"]) == ("TA", "TB")
    assert f["match_id"] == 7 and f["closes_at"] == NOW + 3600
    assert f["meta"]["tournament"] == "Test Cup" and f["meta"]["best_of"] == 3


def test_fixture_matches_are_handled():
    """実際の API の形（tests/fixtures）を読めること（結果の中身は判定に使わない）"""
    import json
    path = os.path.join(os.path.dirname(__file__), "fixtures", "vctfan_matches.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for m in (data.get("upcoming") or []) + (data.get("live") or []) + (data.get("results") or []):
        P.match_ready(m)
        P.match_winner(m)
        assert P.parse_time(m.get("start")) is not None


# ==========================================
# DB: 参加・賭け・精算・返金
# ==========================================
def test_pick_change_and_bet_lock(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        pid = await new_pred()
        r = await P.pick("g", pid, "u", 1, now=NOW)
        assert r.ok and r.previous is None
        assert (await P.pick("g", pid, "u", 1, now=NOW)).reason == "same"
        r = await P.pick("g", pid, "u", 2, now=NOW)  # DPを賭けるまでは選び直せる
        assert r.ok and r.previous == 1

        # 財布がないとDPは賭けられない
        assert (await P.add_bet("g", pid, "u", 2, 100, now=NOW)).reason == "no_wallet"
        await wallet("g", "u", 500)
        assert (await P.add_bet("g", pid, "u", 2, P.MIN_BET - 1, now=NOW)).reason == "min_bet"
        assert (await P.add_bet("g", pid, "u", 2, 600, now=NOW)).reason == "short"
        assert (await P.add_bet("g", pid, "u", 1, 100, now=NOW)).reason == "changed"  # 画面で見ていた側と違う
        r = await P.add_bet("g", pid, "u", 2, 100, now=NOW)
        assert r.ok and r.bet == 100 and r.balance == 400
        r = await P.add_bet("g", pid, "u", 2, 50, now=NOW)  # 同じ側への追加はできる
        assert r.ok and r.bet == 150 and await dp_of("g", "u") == 350

        # DPを賭けたあとはチームを変えられない
        assert (await P.pick("g", pid, "u", 1, now=NOW)).reason == "locked"
        assert (await P.add_bet("g", pid, "x", 1, 100, now=NOW)).reason == "no_pick"

        # 締切を過ぎたら参加できない
        assert (await P.pick("g", pid, "v", 1, now=NOW + 3600)).reason == "closed"
        assert (await P.add_bet("g", pid, "u", 2, 10, now=NOW + 3600)).reason == "closed"
        # 他のサーバーからは見えない
        assert (await P.pick("other", pid, "u", 1, now=NOW)).reason == "not_found"

        t = await P.tally(pid)
        assert t == {1: {"count": 0, "dp": 0}, 2: {"count": 1, "dp": 150}}

    asyncio.run(run())


def test_settle_pays_out_once(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        pid = await new_pred()
        for uid in ("a", "b", "c"):
            await wallet("g", uid, 1000)
        await P.pick("g", pid, "a", 1, now=NOW)
        await P.pick("g", pid, "b", 1, now=NOW)
        await P.pick("g", pid, "c", 2, now=NOW)
        await P.pick("g", pid, "n", 1, now=NOW)  # DPなしで参加
        await P.add_bet("g", pid, "a", 1, 100, now=NOW)
        await P.add_bet("g", pid, "b", 1, 300, now=NOW)
        await P.add_bet("g", pid, "c", 2, 200, now=NOW)

        assert await P.close(pid) and not await P.close(pid)
        s = await P.settle(pid, 1)
        assert s and s.winner == 1 and s.picks == 4 and s.correct == 3 and s.pool == 600 and not s.refunded
        assert (await dp_of("g", "a"), await dp_of("g", "b"), await dp_of("g", "c")) == (1050, 1150, 800)

        # 二重に精算・中止しても何も起きない
        assert await P.settle(pid, 1) is None
        assert await P.settle(pid, 2) is None
        assert await P.cancel(pid) is None
        assert (await dp_of("g", "a"), await dp_of("g", "b"), await dp_of("g", "c")) == (1050, 1150, 800)
        assert await EconomyDB.count_ledger("g", "a", "prediction_payout:%") == 1
        assert await EconomyDB.count_ledger("g", "c", "prediction_payout:%") == 0

        pred = await P.get(pid)
        assert pred["status"] == "settled" and pred["winner"] == 1

    asyncio.run(run())


def test_settle_concurrently_only_once(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        pid = await new_pred()
        for uid, side in (("a", 1), ("c", 2)):
            await wallet("g", uid, 1000)
            await P.pick("g", pid, uid, side, now=NOW)
            await P.add_bet("g", pid, uid, side, 100, now=NOW)
        results = await asyncio.gather(*(P.settle(pid, 1) for _ in range(5)), P.cancel(pid))
        assert sum(r is not None for r in results) == 1
        total = await dp_of("g", "a") + await dp_of("g", "c")
        assert total == 2000  # DPが増えも減りもしない

    asyncio.run(run())


def test_one_sided_bets_are_refunded(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        pid = await new_pred()
        await wallet("g", "a", 1000)
        await P.pick("g", pid, "a", 2, now=NOW)
        await P.pick("g", pid, "b", 1, now=NOW)  # 当たった人はDPを賭けていない
        await P.add_bet("g", pid, "a", 2, 300, now=NOW)
        s = await P.settle(pid, 1)
        assert s.refunded and s.payouts == {"a": 300}
        assert await dp_of("g", "a") == 1000
        assert await EconomyDB.count_ledger("g", "a", "prediction_refund:%") == 1
        stats = await P.prediction_stats("g")
        assert stats["a"]["profit"] == 0 and stats["a"]["correct"] == 0 and stats["b"]["correct"] == 1

    asyncio.run(run())


def test_cancel_refunds_everyone_once(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        pid = await new_pred()
        for uid, side in (("a", 1), ("b", 2)):
            await wallet("g", uid, 500)
            await P.pick("g", pid, uid, side, now=NOW)
            await P.add_bet("g", pid, uid, side, 200, now=NOW)
        s = await P.cancel(pid)
        assert s and s.winner is None and s.pool == 400
        assert await dp_of("g", "a") == 500 and await dp_of("g", "b") == 500
        assert await P.cancel(pid) is None and await P.settle(pid, 1) is None
        assert await dp_of("g", "a") == 500
        # 中止した予想は成績に入らない
        assert await P.prediction_stats("g") == {}
        assert await P.count_picks("g", "a") == 0

    asyncio.run(run())


def test_stats_streaks_and_profit(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        await wallet("g", "a", 1000)
        await wallet("g", "b", 1000)
        # a: 的中, 的中, ハズレ, 的中 / b: 的中, ハズレ, ハズレ, ハズレ
        for i, (a_side, b_side, bet) in enumerate(((1, 1, 0), (2, 1, 100), (1, 1, 0), (2, 1, 0))):
            pid = await new_pred(closes_at=NOW + 60 * (i + 1))
            winner = [1, 2, 2, 2][i]
            await P.pick("g", pid, "a", a_side, now=NOW)
            await P.pick("g", pid, "b", b_side, now=NOW)
            if bet:
                await P.add_bet("g", pid, "a", a_side, bet, now=NOW)
                await P.add_bet("g", pid, "b", b_side, bet, now=NOW)
            await P.settle(pid, winner)
        open_pid = await new_pred()  # 結果待ちの予想は成績に入らない
        await P.pick("g", open_pid, "a", 1, now=NOW)

        stats = await P.prediction_stats("g")
        assert stats["a"] == {"total": 4, "correct": 3, "current_streak": 1, "best_streak": 2, "profit": 100}
        assert stats["b"] == {"total": 4, "correct": 1, "current_streak": 0, "best_streak": 1, "profit": -100}
        assert await P.user_stats("g", "a") == stats["a"]
        assert await P.user_stats("g", "nobody") == {"total": 0, "correct": 0, "current_streak": 0, "best_streak": 0, "profit": 0}
        assert await P.count_picks("g", "a") == 5
        assert [uid for uid, _ in P.rank(stats, "correct")] == ["a", "b"]
        assert [uid for uid, _ in P.rank(stats, "profit")] == ["a", "b"]
        assert P.rank(stats, "streak") == [("a", stats["a"])]
        assert await P.prediction_stats("other") == {}

    asyncio.run(run())


def test_accuracy_ranking_needs_minimum_picks():
    stats = {
        "few": {"total": P.MIN_PICKS_FOR_ACCURACY - 1, "correct": P.MIN_PICKS_FOR_ACCURACY - 1, "current_streak": 0, "best_streak": 0, "profit": 0},
        "ok": {"total": P.MIN_PICKS_FOR_ACCURACY, "correct": 1, "current_streak": 0, "best_streak": 0, "profit": 0},
    }
    assert [uid for uid, _ in P.rank(stats, "accuracy")] == ["ok"]


def test_one_prediction_per_match(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        f = P.match_fields(fake_match(mid=5))
        pid = await P.create("g", kind="match", **f)
        assert pid and await P.create("g", kind="match", **f) is None
        assert await P.create("h", kind="match", **f)  # 別のサーバーなら作れる
        assert (await P.get_by_match("g", 5))["id"] == pid
        assert await P.match_ids("g") == {5}
        # 手動の予想（試合IDなし）はいくつでも作れる
        assert await new_pred() and await new_pred()
        # 投稿に失敗した予想は消せる（参加者がいなければ）
        assert await P.delete_unposted(pid)
        assert await P.match_ids("g") == set()

    asyncio.run(run())


def test_reset_predictions_keeps_active_bets(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        await wallet("g", "a", 1000)
        done = await new_pred()
        await P.pick("g", done, "a", 1, now=NOW)
        await P.settle(done, 1)
        active = await new_pred()
        await P.pick("g", active, "a", 1, now=NOW)
        await P.add_bet("g", active, "a", 1, 100, now=NOW)

        await EconomyDB.reset_member("g", "a", "predict")
        assert await P.prediction_stats("g") == {}
        assert (await P.get_pick(active, "a"))["bet"] == 100  # 動いている賭けは残る

    asyncio.run(run())


def test_prediction_achievements(tmp_path):
    import types

    from economy import achievements as ach

    use_temp_db(tmp_path)
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")

    async def run():
        member = types.SimpleNamespace(id="p", guild=types.SimpleNamespace(id="g"), joined_at=None)
        for i in range(3):
            pid = await new_pred(closes_at=NOW + i)
            await P.pick("g", pid, "p", 1, now=NOW - 10)
            await P.settle(pid, 1)
        got = {r.achievement.id for r in await ach.check_and_unlock(member)}
        assert {"predict_1", "predict_hit_1", "predict_streak_3"} <= got
        assert "predict_win_5" not in got

    asyncio.run(run())
