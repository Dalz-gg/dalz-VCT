"""試合ごとの予想（VCT FAN の試合に連動する予想と、運営が手動で作る2択の予想）。

- 予想は「チームを選ぶだけ」でも参加できる（的中率などの成績はこれで数える）
- DPも賭けた人どうしでパリミュチュエル方式: 負けた側の賭け金を、勝った側に賭け金の割合で分ける
  （片側にしか賭けがなければ全員に返金）
- DPの移動と状態の切り替えは1つのトランザクションで行い、二重の精算・返金が起きないようにする

ここにはDBの操作と、ネットワークを使わない純粋な関数だけを置く（Discord の表示は cogs/predict.py）。
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field

import aiosqlite

from economy.db import EconomyDB, _now

OPEN_WINDOW = 48 * 3600   # 開始までこの秒数を切った試合の予想を自動で作る
MIN_BET = 10              # DPを賭けるときの最低額
MIN_PICKS_FOR_ACCURACY = 5  # 的中率ランキングに載る最低の予想数
ACTIVE = ("open", "closed")  # まだ精算・中止していない状態


# ==========================================
# 純粋な関数（テストしやすいようにDBを使わない）
# ==========================================
def parse_time(iso: str | None) -> int | None:
    """ISO の日時 → unix 秒（読めなければ None）"""
    if not iso:
        return None
    try:
        return int(dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def team_decided(team: dict | None) -> bool:
    if not team or team.get("tbd"):
        return False
    name = (team.get("short") or team.get("name") or "").strip()
    return bool(name) and name.upper() != "TBD"


def match_ready(m: dict) -> bool:
    """予想を作れる試合か（開始前・両チーム決定・開始時刻が決まっている）"""
    return (m.get("status") == "upcoming" and not m.get("time_tbd") and parse_time(m.get("start")) is not None
            and team_decided(m.get("team1")) and team_decided(m.get("team2")))


def should_open(m: dict, now: float, window: int = OPEN_WINDOW) -> bool:
    """自動で予想を作る試合か（開始まで window 秒以内で、まだ始まっていない）"""
    if not match_ready(m):
        return False
    start = parse_time(m.get("start"))
    return 0 < start - now <= window


def match_winner(m: dict) -> int | None:
    """終わった試合の勝者（1 / 2）。まだ・不明なら None"""
    if m.get("status") != "finished":
        return None
    return m.get("winner") if m.get("winner") in (1, 2) else None


def should_close(pred: dict, m: dict | None, now: float) -> bool:
    """受付を締め切るか（開始時刻を過ぎた / API で試合が始まった・終わった）"""
    if pred["status"] != "open":
        return False
    if now >= pred["closes_at"]:
        return True
    return bool(m) and m.get("status") in ("live", "finished")


def team_label(team: dict) -> str:
    return (team.get("short") or team.get("name") or "TBD").strip()


def match_fields(m: dict) -> dict:
    """VCT FAN の試合 → 予想の作成に使う値"""
    t = m.get("tournament") or {}
    t1, t2 = m.get("team1") or {}, m.get("team2") or {}
    meta = {
        "tournament": t.get("name"), "tournament_short": t.get("short"), "stage": m.get("stage"),
        "round": m.get("round"), "best_of": m.get("best_of"),
        "team1": t1.get("name"), "team2": t2.get("name"),
    }
    return {
        "title": f"{team_label(t1)} vs {team_label(t2)}",
        "option1": team_label(t1), "option2": team_label(t2),
        "closes_at": parse_time(m.get("start")), "match_id": int(m["id"]), "url": m.get("url"),
        "meta": {k: v for k, v in meta.items() if v},
    }


def compute_payouts(bets: list[tuple[str, int, int]], winner: int) -> tuple[dict[str, int], bool]:
    """bets: [(user_id, 選んだ側, 賭けたDP)] → ({user_id: 払い戻し額}, 返金かどうか)。

    勝った側には「自分の賭け金 + 負けた側の合計 × 自分の賭け金 / 勝った側の合計」を払う。
    端数は余りの大きい人から1ずつ配り、払い戻しの合計が賭け金の合計とちょうど同じになるようにする。
    片側にしか賭けがない（相手がいない）ときは全員に賭け金をそのまま返す。
    """
    bets = [(str(u), c, int(b)) for u, c, b in bets if b and b > 0]
    win_pool = sum(b for _, c, b in bets if c == winner)
    lose_pool = sum(b for _, c, b in bets if c != winner)
    if win_pool == 0 or lose_pool == 0:
        return {u: b for u, _, b in bets}, True

    payouts = {u: 0 for u, _, _ in bets}
    remainders = []
    for u, c, b in bets:
        if c != winner:
            continue
        share, rem = divmod(b * lose_pool, win_pool)
        payouts[u] = b + share
        remainders.append((rem, b, u))
    leftover = win_pool + lose_pool - sum(payouts.values())
    for _, _, u in sorted(remainders, key=lambda x: (-x[0], -x[1], x[2]))[:leftover]:
        payouts[u] += 1
    return payouts, False


def streaks(results: list[bool]) -> tuple[int, int]:
    """古い順の的中/ハズレ → (今の連続的中, 最長の連続的中)"""
    best = run = 0
    for ok in results:
        run = run + 1 if ok else 0
        best = max(best, run)
    return run, best


def summarize(rows: list[dict]) -> dict:
    """1人分の精算済みの予想（古い順。choice / winner / bet / payout）→ 成績"""
    results = [r["choice"] == r["winner"] for r in rows]
    current, best = streaks(results)
    profit = sum((r["payout"] or 0) - r["bet"] for r in rows if r["bet"])
    return {"total": len(rows), "correct": sum(results), "current_streak": current, "best_streak": best, "profit": profit}


def accuracy(stats: dict) -> float:
    return stats["correct"] / stats["total"] if stats["total"] else 0.0


RANKING_VIEWS = {
    # 表示名, 並べ方（大きい順）, 載せる条件
    "accuracy": ("的中率", lambda s: (accuracy(s), s["correct"]), lambda s: s["total"] >= MIN_PICKS_FOR_ACCURACY),
    "correct": ("的中数", lambda s: (s["correct"], accuracy(s)), lambda s: s["correct"] > 0),
    "streak": ("連続的中（現在）", lambda s: (s["current_streak"], s["best_streak"]), lambda s: s["current_streak"] > 0),
    "best_streak": ("最長連続的中", lambda s: (s["best_streak"], s["correct"]), lambda s: s["best_streak"] > 0),
    "profit": ("DP収支", lambda s: (s["profit"], s["correct"]), lambda s: s["profit"] != 0),
}


def rank(stats: dict[str, dict], view: str) -> list[tuple[str, dict]]:
    """prediction_stats の結果を項目ごとに並べる"""
    _, key, ok = RANKING_VIEWS[view]
    rows = [(uid, s) for uid, s in stats.items() if ok(s)]
    return sorted(rows, key=lambda x: key(x[1]), reverse=True)


# ==========================================
# 結果の型
# ==========================================
@dataclass
class PickResult:
    ok: bool
    reason: str = ""          # 失敗の理由: not_found / closed / locked / same
    choice: int = 0
    previous: int | None = None  # 変更前に選んでいた側（初めてなら None）
    bet: int = 0


@dataclass
class BetResult:
    ok: bool
    reason: str = ""          # 失敗の理由: not_found / closed / no_pick / changed / min_bet / no_wallet / short
    bet: int = 0              # この予想に賭けている合計
    balance: int = 0


@dataclass
class Settlement:
    prediction: dict
    winner: int | None        # 中止なら None
    picks: int = 0            # 予想した人数
    correct: int = 0          # 的中した人数
    pool: int = 0             # 賭けられたDPの合計
    refunded: bool = False    # 賭けを全額返したか（片側のみ・中止）
    payouts: dict[str, int] = field(default_factory=dict)
    user_ids: list[str] = field(default_factory=list)


# ==========================================
# DB
# ==========================================
def _row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["meta"] = json.loads(d["meta"]) if d.get("meta") else {}
    return d


async def _get(db, pid) -> dict | None:
    async with db.execute("SELECT * FROM predictions WHERE id = ?", (int(pid),)) as cur:
        return _row(await cur.fetchone())


async def create(gid, *, title, option1, option2, closes_at, kind="custom", match_id=None, url=None,
                 meta=None, created_by=None) -> int | None:
    """予想を作る。同じ試合の予想がこのサーバーにすでにあれば None"""
    db = await EconomyDB._connect()
    try:
        cur = await db.execute(
            "INSERT INTO predictions (guild_id, kind, match_id, title, option1, option2, url, closes_at, meta, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(gid), kind, match_id, title, option1, option2, url, int(closes_at),
             json.dumps(meta or {}, ensure_ascii=False), str(created_by) if created_by else None, _now().isoformat())
        )
        await db.commit()
        return cur.lastrowid
    except aiosqlite.IntegrityError:
        return None
    finally:
        await db.close()


async def delete_unposted(pid) -> bool:
    """投稿に失敗した予想を消す（まだ誰も参加していないものだけ）"""
    db = await EconomyDB._connect()
    try:
        cur = await db.execute(
            "DELETE FROM predictions WHERE id = ? AND message_id IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM prediction_picks WHERE prediction_id = ?)", (int(pid), int(pid)))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()


async def set_message(pid, channel_id, message_id):
    db = await EconomyDB._connect()
    try:
        await db.execute("UPDATE predictions SET channel_id = ?, message_id = ? WHERE id = ?", (channel_id, message_id, int(pid)))
        await db.commit()
    finally:
        await db.close()


async def set_closes_at(pid, closes_at: int) -> bool:
    """受付中の予想の締切を変える（試合の開始時刻が変わったとき）"""
    db = await EconomyDB._connect()
    try:
        cur = await db.execute("UPDATE predictions SET closes_at = ? WHERE id = ? AND status = 'open'", (int(closes_at), int(pid)))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()


async def get(pid) -> dict | None:
    db = await EconomyDB._connect()
    try:
        return await _get(db, pid)
    finally:
        await db.close()


async def get_by_match(gid, match_id) -> dict | None:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM predictions WHERE guild_id = ? AND match_id = ?", (str(gid), int(match_id))) as cur:
            return _row(await cur.fetchone())
    finally:
        await db.close()


async def match_ids(gid) -> set[int]:
    """このサーバーで予想を作ったことのある試合ID（中止・精算済みも含む。同じ試合を作り直さない）"""
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT match_id FROM predictions WHERE guild_id = ? AND match_id IS NOT NULL", (str(gid),)) as cur:
            return {r[0] for r in await cur.fetchall()}
    finally:
        await db.close()


async def list_active(gid=None) -> list[dict]:
    """受付中・集計待ちの予想（締切の早い順）"""
    query = "SELECT * FROM predictions WHERE status IN ('open', 'closed')"
    params = []
    if gid is not None:
        query += " AND guild_id = ?"
        params.append(str(gid))
    db = await EconomyDB._connect()
    try:
        async with db.execute(query + " ORDER BY closes_at, id", params) as cur:
            return [_row(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def get_picks(pid) -> list[dict]:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM prediction_picks WHERE prediction_id = ? ORDER BY picked_at", (int(pid),)) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def get_pick(pid, uid) -> dict | None:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM prediction_picks WHERE prediction_id = ? AND user_id = ?", (int(pid), str(uid))) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def tally(pid) -> dict[int, dict]:
    """{側: {"count": 人数, "dp": 賭けられたDP}}"""
    out = {1: {"count": 0, "dp": 0}, 2: {"count": 0, "dp": 0}}
    db = await EconomyDB._connect()
    try:
        async with db.execute(
            "SELECT choice, COUNT(*), COALESCE(SUM(bet), 0) FROM prediction_picks WHERE prediction_id = ? GROUP BY choice", (int(pid),)
        ) as cur:
            for choice, count, dp in await cur.fetchall():
                if choice in out:
                    out[choice] = {"count": count, "dp": dp}
        return out
    finally:
        await db.close()


def _accepting(pred: dict | None, gid, now: float) -> str:
    """参加できるか（できなければ理由）"""
    if not pred or pred["guild_id"] != str(gid):
        return "not_found"
    if pred["status"] != "open" or now >= pred["closes_at"]:
        return "closed"
    return ""


async def pick(gid, pid, uid, choice: int, now: float | None = None) -> PickResult:
    """チームを選ぶ（DPなし）。DPを賭けたあとは選び直せない"""
    if choice not in (1, 2):
        raise ValueError(choice)
    now = _now().timestamp() if now is None else now
    gid, uid = str(gid), str(uid)
    db = await EconomyDB._connect()
    try:
        await db.execute("BEGIN IMMEDIATE")
        reason = _accepting(await _get(db, pid), gid, now)
        if reason:
            await db.rollback()
            return PickResult(False, reason)
        async with db.execute("SELECT choice, bet FROM prediction_picks WHERE prediction_id = ? AND user_id = ?", (int(pid), uid)) as cur:
            row = await cur.fetchone()
        if row and row["choice"] == choice:
            await db.rollback()
            return PickResult(False, "same", choice, choice, row["bet"])
        if row and row["bet"] > 0:
            await db.rollback()
            return PickResult(False, "locked", row["choice"], row["choice"], row["bet"])
        if row:
            await db.execute("UPDATE prediction_picks SET choice = ?, picked_at = ? WHERE prediction_id = ? AND user_id = ?",
                             (choice, _now().isoformat(), int(pid), uid))
        else:
            await db.execute("INSERT INTO prediction_picks (prediction_id, guild_id, user_id, choice, bet, picked_at) VALUES (?, ?, ?, ?, 0, ?)",
                             (int(pid), gid, uid, choice, _now().isoformat()))
        await db.commit()
        return PickResult(True, "", choice, row["choice"] if row else None, 0)
    finally:
        await db.close()


async def add_bet(gid, pid, uid, choice: int, amount: int, now: float | None = None) -> BetResult:
    """選んだ側にDPを賭ける（追加で賭けることもできる）。choice は画面で見ていた側で、変わっていたら断る"""
    now = _now().timestamp() if now is None else now
    gid, uid, amount = str(gid), str(uid), int(amount)
    if amount < MIN_BET:
        return BetResult(False, "min_bet")
    db = await EconomyDB._connect()
    try:
        await db.execute("BEGIN IMMEDIATE")
        reason = _accepting(await _get(db, pid), gid, now)
        if reason:
            await db.rollback()
            return BetResult(False, reason)
        async with db.execute("SELECT choice, bet FROM prediction_picks WHERE prediction_id = ? AND user_id = ?", (int(pid), uid)) as cur:
            row = await cur.fetchone()
        if not row:
            await db.rollback()
            return BetResult(False, "no_pick")
        if row["choice"] != choice:
            await db.rollback()
            return BetResult(False, "changed", row["bet"])
        member = await EconomyDB._fetch_member(db, gid, uid)
        if not member["wallet"]:
            await db.rollback()
            return BetResult(False, "no_wallet", row["bet"], member["dp"])
        if member["dp"] < amount:
            await db.rollback()
            return BetResult(False, "short", row["bet"], member["dp"])
        balance = await EconomyDB._change_dp(db, gid, uid, -amount, f"prediction_bet:{int(pid)}")
        await db.execute("UPDATE prediction_picks SET bet = bet + ? WHERE prediction_id = ? AND user_id = ?", (amount, int(pid), uid))
        await db.commit()
        return BetResult(True, "", row["bet"] + amount, balance)
    finally:
        await db.close()


async def close(pid) -> bool:
    """受付を締め切る（受付中のときだけ。締め切ったら True）"""
    db = await EconomyDB._connect()
    try:
        cur = await db.execute("UPDATE predictions SET status = 'closed' WHERE id = ? AND status = 'open'", (int(pid),))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()


async def settle(pid, winner: int) -> Settlement | None:
    """結果を確定して払い戻す。すでに精算・中止済みなら None（二重に払わない）"""
    if winner not in (1, 2):
        raise ValueError(winner)
    db = await EconomyDB._connect()
    try:
        await db.execute("BEGIN IMMEDIATE")
        pred = await _get(db, pid)
        if not pred or pred["status"] not in ACTIVE:
            await db.rollback()
            return None
        gid = pred["guild_id"]
        async with db.execute("SELECT user_id, choice, bet FROM prediction_picks WHERE prediction_id = ?", (int(pid),)) as cur:
            picks = [dict(r) for r in await cur.fetchall()]
        payouts, refunded = compute_payouts([(p["user_id"], p["choice"], p["bet"]) for p in picks], winner)
        reason = "prediction_refund" if refunded else "prediction_payout"
        for p in picks:
            paid = payouts.get(p["user_id"], 0)
            if paid:
                await EconomyDB._change_dp(db, gid, p["user_id"], paid, f"{reason}:{int(pid)}")
            await db.execute("UPDATE prediction_picks SET payout = ?, correct = ? WHERE prediction_id = ? AND user_id = ?",
                             (paid if p["bet"] else None, int(p["choice"] == winner), int(pid), p["user_id"]))
        await db.execute("UPDATE predictions SET status = 'settled', winner = ?, settled_at = ? WHERE id = ?",
                         (winner, _now().isoformat(), int(pid)))
        await db.commit()
        pred.update(status="settled", winner=winner)
        return Settlement(pred, winner, len(picks), sum(p["choice"] == winner for p in picks),
                          sum(p["bet"] for p in picks), refunded, payouts, [p["user_id"] for p in picks])
    finally:
        await db.close()


async def cancel(pid) -> Settlement | None:
    """予想を中止して賭けたDPを全額返す。すでに精算・中止済みなら None"""
    db = await EconomyDB._connect()
    try:
        await db.execute("BEGIN IMMEDIATE")
        pred = await _get(db, pid)
        if not pred or pred["status"] not in ACTIVE:
            await db.rollback()
            return None
        gid = pred["guild_id"]
        async with db.execute("SELECT user_id, bet FROM prediction_picks WHERE prediction_id = ?", (int(pid),)) as cur:
            picks = [dict(r) for r in await cur.fetchall()]
        refunds = {p["user_id"]: p["bet"] for p in picks if p["bet"] > 0}
        for uid, bet in refunds.items():
            await EconomyDB._change_dp(db, gid, uid, bet, f"prediction_refund:{int(pid)}")
        await db.execute("UPDATE prediction_picks SET payout = bet WHERE prediction_id = ? AND bet > 0", (int(pid),))
        await db.execute("UPDATE predictions SET status = 'cancelled', settled_at = ? WHERE id = ?", (_now().isoformat(), int(pid)))
        await db.commit()
        pred.update(status="cancelled")
        return Settlement(pred, None, len(picks), 0, sum(refunds.values()), True, refunds, [p["user_id"] for p in picks])
    finally:
        await db.close()


# --- 成績 ---
_SETTLED_ROWS = (
    "SELECT k.user_id, k.choice, k.bet, k.payout, p.winner FROM prediction_picks k "
    "JOIN predictions p ON p.id = k.prediction_id WHERE p.guild_id = ? AND p.status = 'settled'"
)


async def prediction_stats(guild_id) -> dict[str, dict]:
    """サーバー全員の予想の成績 {user_id: {total, correct, current_streak, best_streak, profit}}（Webサイトとの同期用）"""
    db = await EconomyDB._connect()
    try:
        async with db.execute(_SETTLED_ROWS + " ORDER BY p.settled_at, p.id", (str(guild_id),)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()
    by_user: dict[str, list[dict]] = {}
    for r in rows:
        by_user.setdefault(r["user_id"], []).append(r)
    return {uid: summarize(rs) for uid, rs in by_user.items()}


async def user_stats(guild_id, user_id) -> dict:
    """1人分の成績（prediction_stats と同じ形）"""
    db = await EconomyDB._connect()
    try:
        async with db.execute(_SETTLED_ROWS + " AND k.user_id = ? ORDER BY p.settled_at, p.id", (str(guild_id), str(user_id))) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()
    return summarize(rows)


async def count_picks(guild_id, user_id) -> int:
    """参加した予想の数（中止になったものは数えない）"""
    db = await EconomyDB._connect()
    try:
        async with db.execute(
            "SELECT COUNT(*) FROM prediction_picks k JOIN predictions p ON p.id = k.prediction_id "
            "WHERE p.guild_id = ? AND k.user_id = ? AND p.status != 'cancelled'", (str(guild_id), str(user_id))
        ) as cur:
            return (await cur.fetchone())[0]
    finally:
        await db.close()


async def user_active_picks(guild_id, user_id) -> list[dict]:
    """受付中・集計待ちの予想のうち、この人が参加しているもの"""
    db = await EconomyDB._connect()
    try:
        async with db.execute(
            "SELECT p.*, k.choice, k.bet FROM prediction_picks k JOIN predictions p ON p.id = k.prediction_id "
            "WHERE p.guild_id = ? AND k.user_id = ? AND p.status IN ('open', 'closed') ORDER BY p.closes_at, p.id",
            (str(guild_id), str(user_id))
        ) as cur:
            return [_row(r) for r in await cur.fetchall()]
    finally:
        await db.close()
