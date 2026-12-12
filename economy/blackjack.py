"""ブラックジャック（FPを賭けて遊ぶ）。

Discord の /blackjack（cogs/blackjack.py）とファンサイト（web/site_api.py の /games/blackjack）の両方から、
同じルール・同じFPの記録で遊ぶ。ゲームの状態は economy.db の blackjack_games に保存するので、
BOTを再起動してもベットは消えない。山札はBOTの中だけにあり、外には伏せたカードも山札も出さない。

ルール
- 1組（52枚）をゲームごとに切り混ぜる。ディーラーは17以上で止まる（ソフト17でも止まる）
- 配った2枚で21 = ブラックジャック。1.5倍の払い戻し（ベット100 → 250が戻る）。ディーラーもブラックジャックなら引き分け
- ダブルダウン: 最初の2枚のときだけ。同じ額を足して1枚だけ引く
- スプリット: 最初の2枚が同じ数字のとき1回だけ。Aを分けたら1枚ずつ配って終わり。分けた後の21はブラックジャックではない
- 30分操作がないゲームは、残りの手をスタンドして自動で精算する

FPの記録: ベットとダブル・スプリットの追加は blackjack_bet、払い戻しは blackjack_payout。
払い戻しには自分のベットが含まれるので「稼いだFP」には数えず、勝ち越した分だけを日別の活動に足す。
"""
import datetime
import json
import random
import secrets

from economy import config
from economy import db as _db
from economy.db import EconomyDB

MIN_BET = config.BLACKJACK_MIN_BET
MAX_BET = config.BLACKJACK_MAX_BET
STALE_MINUTES = 30
HISTORY_LIMIT = 10
SUITS = ("s", "h", "d", "c")
ACTIONS = ("hit", "stand", "double", "split")

_rng = random.SystemRandom()

SCHEMA = """
CREATE TABLE IF NOT EXISTS blackjack_games (
    id TEXT PRIMARY KEY,
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'playing',
    state TEXT NOT NULL,
    bet INTEGER NOT NULL,
    bet_total INTEGER NOT NULL,
    payout INTEGER NOT NULL DEFAULT 0,
    source TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS blackjack_member ON blackjack_games (guild_id, user_id, status);
"""


class BlackjackError(Exception):
    """遊べない理由（code, 日本語の説明）"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# ==========================================
# ルール（DBを使わない純粋な部分）
# ==========================================
def new_deck() -> list[str]:
    deck = [f"{s}{n}" for s in SUITS for n in range(1, 14)]
    _rng.shuffle(deck)
    return deck


def rank(card: str) -> int:
    return int(card[1:])


def score(cards: list[str]) -> tuple[int, bool]:
    """(合計, ソフトか)。Aは11で数えられるときは11"""
    total = sum(min(rank(c), 10) for c in cards)
    if any(rank(c) == 1 for c in cards) and total + 10 <= 21:
        return total + 10, True
    return total, False


def is_blackjack(cards: list[str]) -> bool:
    return len(cards) == 2 and score(cards)[0] == 21


def new_state(bet: int, deck: list[str] | None = None) -> dict:
    deck = list(deck) if deck is not None else new_deck()
    # 実際の配り方と同じ順（あなた・ディーラー・あなた・ディーラー）。山札は末尾から引く
    p1, d1, p2, d2 = deck.pop(), deck.pop(), deck.pop(), deck.pop()
    state = {
        "deck": deck,
        "dealer": [d1, d2],
        "hands": [{"cards": [p1, p2], "bet": bet, "doubled": False, "done": False, "split_aces": False}],
        "idx": 0,
        "split": False,
        "finished": False,
    }
    # どちらかがブラックジャックなら、その場で勝負がつく
    if is_blackjack(state["hands"][0]["cards"]) or is_blackjack(state["dealer"]):
        state["hands"][0]["done"] = True
        _finish(state)
    return state


def _hand(state) -> dict | None:
    return None if state["finished"] else state["hands"][state["idx"]]


def allowed(state: dict, balance: int) -> list[str]:
    """いまできる操作。balance は手元のFP（ダブル・スプリットの追加ベットに使う）"""
    hand = _hand(state)
    if not hand or hand["done"]:
        return []
    out = ["hit", "stand"]
    two = len(hand["cards"]) == 2
    if two and not hand["split_aces"] and balance >= hand["bet"]:
        out.append("double")
    if (two and not state["split"] and rank(hand["cards"][0]) == rank(hand["cards"][1])
            and balance >= hand["bet"]):
        out.append("split")
    return out


def extra_cost(state: dict, action: str) -> int:
    """その操作で追加でかかるFP"""
    hand = _hand(state)
    return hand["bet"] if hand and action in ("double", "split") else 0


def apply(state: dict, action: str) -> dict:
    """操作を1つ進める（state をその場で書き換えて返す）。できるかどうかは allowed で確かめてから呼ぶ"""
    hand = _hand(state)
    deck = state["deck"]
    if action == "hit":
        hand["cards"].append(deck.pop())
        if score(hand["cards"])[0] >= 21:
            hand["done"] = True
    elif action == "stand":
        hand["done"] = True
    elif action == "double":
        hand["bet"] *= 2
        hand["doubled"] = True
        hand["cards"].append(deck.pop())
        hand["done"] = True
    elif action == "split":
        a, b = hand["cards"]
        aces = rank(a) == 1
        state["hands"] = [
            {"cards": [a, deck.pop()], "bet": hand["bet"], "doubled": False, "done": aces, "split_aces": aces},
            {"cards": [b, deck.pop()], "bet": hand["bet"], "doubled": False, "done": aces, "split_aces": aces},
        ]
        state["split"] = True
        for h in state["hands"]:
            if score(h["cards"])[0] == 21:
                h["done"] = True
    else:
        raise ValueError(action)
    _advance(state)
    return state


def _advance(state: dict):
    while state["idx"] < len(state["hands"]) and state["hands"][state["idx"]]["done"]:
        state["idx"] += 1
    if state["idx"] >= len(state["hands"]):
        state["idx"] = len(state["hands"]) - 1
        _finish(state)


def stand_all(state: dict) -> dict:
    """残りの手をすべてスタンドして終わらせる（放置されたゲーム用）"""
    if not state["finished"]:
        for h in state["hands"]:
            h["done"] = True
        _finish(state)
    return state


def _finish(state: dict):
    """ディーラーが引いて、手ごとの結果と払い戻しを決める"""
    state["finished"] = True
    natural = not state["split"] and is_blackjack(state["hands"][0]["cards"])
    dealer_bj = is_blackjack(state["dealer"])
    live = [h for h in state["hands"] if score(h["cards"])[0] <= 21]
    if live and not natural and not dealer_bj:
        while score(state["dealer"])[0] < 17:
            state["dealer"].append(state["deck"].pop())
    d = score(state["dealer"])[0]
    for h in state["hands"]:
        p = score(h["cards"])[0]
        bj = natural and not state["split"]
        if p > 21:
            h["result"], h["payout"] = "lose", 0
        elif dealer_bj:
            h["result"], h["payout"] = ("push", h["bet"]) if bj else ("lose", 0)
        elif bj:
            h["result"], h["payout"] = "blackjack", h["bet"] + h["bet"] * 3 // 2
        elif d > 21 or p > d:
            h["result"], h["payout"] = "win", h["bet"] * 2
        elif p == d:
            h["result"], h["payout"] = "push", h["bet"]
        else:
            h["result"], h["payout"] = "lose", 0


def totals(state: dict) -> tuple[int, int]:
    """(賭けた合計, 戻ってくる合計)"""
    return sum(h["bet"] for h in state["hands"]), sum(h.get("payout", 0) for h in state["hands"])


def hand_status(state: dict, i: int) -> str:
    h = state["hands"][i]
    s = score(h["cards"])[0]
    if s > 21:
        return "bust"
    if not state["split"] and is_blackjack(h["cards"]):
        return "blackjack"
    if not state["finished"] and i == state["idx"] and not h["done"]:
        return "playing"
    return "done" if h["done"] or state["finished"] else "waiting"


def public(row: dict, balance: int | None = None) -> dict:
    """サイト・Discord に見せる形。終わるまでディーラーの2枚目は null（伏せたまま）。山札は出さない"""
    state = row["state"]
    finished = state["finished"]
    dealer = state["dealer"] if finished else [state["dealer"][0], None]
    shown = [c for c in dealer if c]
    d_score, d_soft = score(shown)
    hands = []
    for i, h in enumerate(state["hands"]):
        s, soft = score(h["cards"])
        hands.append({
            "cards": h["cards"], "score": s, "soft": soft and s < 21, "bet": h["bet"], "doubled": h["doubled"],
            "status": hand_status(state, i), "result": h.get("result"), "payout": h.get("payout"),
        })
    bet_total, payout = totals(state)
    return {
        "id": row["id"],
        "status": "finished" if finished else "playing",
        "bet": row["bet"],
        "dealer": {"cards": dealer, "score": d_score, "soft": d_soft and d_score < 21,
                   "blackjack": finished and is_blackjack(state["dealer"])},
        "hands": hands,
        "active": None if finished else state["idx"],
        "actions": [] if finished or balance is None else allowed(state, balance),
        "result": {"bet_total": bet_total, "payout": payout, "net": payout - bet_total} if finished else None,
        "created_at": row["created_at"],
    }


def card_text(card: str | None) -> str:
    """Discord 用のカードの文字（`A♠` など）。伏せたカードは `??`"""
    if not card:
        return "`??`"
    names = {1: "A", 11: "J", 12: "Q", 13: "K"}
    suit = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}[card[0]]
    return f"`{names.get(rank(card), rank(card))}{suit}`"


# ==========================================
# 保存とFP（DB）
# ==========================================
def _load(row) -> dict:
    d = dict(row)
    d["state"] = json.loads(d["state"])
    return d


async def _ensure_table(db):
    await db.executescript(SCHEMA)


async def _active(db, gid, uid):
    async with db.execute(
        "SELECT * FROM blackjack_games WHERE guild_id = ? AND user_id = ? AND status = 'playing' ORDER BY created_at DESC LIMIT 1",
        (gid, uid)
    ) as cur:
        row = await cur.fetchone()
    return _load(row) if row else None


async def _save(db, game: dict):
    state = game["state"]
    bet_total, payout = totals(state)
    await db.execute(
        "UPDATE blackjack_games SET status = ?, state = ?, bet_total = ?, payout = ?, updated_at = ? WHERE id = ?",
        ("finished" if state["finished"] else "playing", json.dumps(state), bet_total,
         payout if state["finished"] else 0, _db._now().isoformat(), game["id"])
    )


async def _settle(db, game: dict):
    """終わったゲームの払い戻しをFPに入れる（勝ち越した分は「稼いだFP」として日別の活動に足す）"""
    gid, uid = game["guild_id"], game["user_id"]
    bet_total, payout = totals(game["state"])
    if payout:
        await EconomyDB._change_dp(db, gid, uid, payout, f"blackjack_payout:{game['id']}")
    if payout > bet_total:
        await EconomyDB._bump_daily(db, gid, uid, dp=payout - bet_total)


async def _balance(db, gid, uid) -> int:
    return (await EconomyDB._fetch_member(db, gid, uid))["dp"]


def _stale(game: dict, now: datetime.datetime) -> bool:
    updated = datetime.datetime.fromisoformat(game["updated_at"])
    return now - updated > datetime.timedelta(minutes=STALE_MINUTES)


async def _close_if_stale(db, game):
    if game and _stale(game, _db._now()):
        stand_all(game["state"])
        await _save(db, game)
        await _settle(db, game)
        return None
    return game


class Blackjack:
    @staticmethod
    async def start(gid, uid, bet, source="discord") -> dict:
        """新しいゲーム。ベットを引き落として配る。返り値は public() の形"""
        gid, uid = str(gid), str(uid)
        if not isinstance(bet, int) or isinstance(bet, bool):
            raise BlackjackError("bad_bet", "ベットは数字で指定してください。")
        if bet < MIN_BET or bet > MAX_BET:
            raise BlackjackError("bad_bet", f"ベットは {MIN_BET:,}〜{MAX_BET:,} FP です。")
        db = await EconomyDB._connect()
        try:
            await _ensure_table(db)
            await db.execute("BEGIN IMMEDIATE")
            active = await _close_if_stale(db, await _active(db, gid, uid))
            if active:
                await db.rollback()
                raise BlackjackError("game_in_progress", "進行中のゲームがあります。先にそのゲームを終わらせてください。")
            if await _balance(db, gid, uid) < bet:
                await db.rollback()
                raise BlackjackError("insufficient_fp", "FPが足りません。")
            game_id = secrets.token_hex(8)
            now = _db._now().isoformat()
            state = new_state(bet)
            game = {"id": game_id, "guild_id": gid, "user_id": uid, "bet": bet, "state": state, "created_at": now, "updated_at": now}
            await db.execute(
                "INSERT INTO blackjack_games (id, guild_id, user_id, status, state, bet, bet_total, payout, source, created_at, updated_at) "
                "VALUES (?, ?, ?, 'playing', ?, ?, ?, 0, ?, ?, ?)",
                (game_id, gid, uid, json.dumps(state), bet, bet, source, now, now)
            )
            await EconomyDB._change_dp(db, gid, uid, -bet, f"blackjack_bet:{game_id}")
            await _save(db, game)
            if state["finished"]:
                await _settle(db, game)
            balance = await _balance(db, gid, uid)
            await db.commit()
            return public(game, balance)
        finally:
            await db.close()

    @staticmethod
    async def act(gid, uid, game_id, action) -> dict:
        gid, uid = str(gid), str(uid)
        if action not in ACTIONS:
            raise BlackjackError("bad_action", "操作は hit / stand / double / split のどれかです。")
        db = await EconomyDB._connect()
        try:
            await _ensure_table(db)
            await db.execute("BEGIN IMMEDIATE")
            game = await _close_if_stale(db, await _active(db, gid, uid))
            if not game or game["id"] != game_id:
                await db.commit()  # 放置で精算した分は残す
                raise BlackjackError("no_game", "このゲームはもう終わっています。")
            state = game["state"]
            balance = await _balance(db, gid, uid)
            if action not in allowed(state, balance):
                await db.rollback()
                if action in ("double", "split") and extra_cost(state, action) > balance:
                    raise BlackjackError("insufficient_fp", "FPが足りません。")
                raise BlackjackError("bad_action", "いまはその操作はできません。")
            cost = extra_cost(state, action)
            if cost:
                await EconomyDB._change_dp(db, gid, uid, -cost, f"blackjack_bet:{game['id']}")
            apply(state, action)
            await _save(db, game)
            if state["finished"]:
                await _settle(db, game)
            balance = await _balance(db, gid, uid)
            await db.commit()
            return public(game, balance)
        finally:
            await db.close()

    @staticmethod
    async def current(gid, uid) -> tuple[dict | None, int]:
        """(進行中のゲーム or None, 手元のFP)。放置されたゲームはここで精算する"""
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await _ensure_table(db)
            await db.execute("BEGIN IMMEDIATE")
            game = await _close_if_stale(db, await _active(db, gid, uid))
            balance = await _balance(db, gid, uid)
            await db.commit()
            return (public(game, balance) if game else None), balance
        finally:
            await db.close()

    @staticmethod
    async def summary(gid, uid) -> dict:
        """これまでの成績と直近の結果"""
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await _ensure_table(db)
            async with db.execute(
                "SELECT COUNT(*), COALESCE(SUM(payout > bet_total), 0), COALESCE(SUM(payout - bet_total), 0), "
                "COALESCE(MAX(payout - bet_total), 0) FROM blackjack_games WHERE guild_id = ? AND user_id = ? AND status = 'finished'",
                (gid, uid)
            ) as cur:
                games, wins, net, best = await cur.fetchone()
            async with db.execute(
                "SELECT * FROM blackjack_games WHERE guild_id = ? AND user_id = ? AND status = 'finished' "
                "ORDER BY updated_at DESC LIMIT ?", (gid, uid, HISTORY_LIMIT)
            ) as cur:
                rows = [_load(r) for r in await cur.fetchall()]
            recent = []
            for r in rows:
                results = [h.get("result") for h in r["state"]["hands"]]
                recent.append({"id": r["id"], "bet_total": r["bet_total"], "net": r["payout"] - r["bet_total"],
                               "result": _overall(results), "at": r["updated_at"]})
            return {"games": games, "wins": wins, "net": net, "best": best, "recent": recent}
        finally:
            await db.close()

    @staticmethod
    async def close_stale() -> int:
        """放置されたゲームをすべて精算する（定期実行）。精算した数を返す"""
        db = await EconomyDB._connect()
        try:
            await _ensure_table(db)
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute("SELECT * FROM blackjack_games WHERE status = 'playing'") as cur:
                rows = [_load(r) for r in await cur.fetchall()]
            n = 0
            for game in rows:
                if await _close_if_stale(db, game) is None:
                    n += 1
            await db.commit()
            return n
        finally:
            await db.close()


def _overall(results: list) -> str:
    """手が2つのときの全体の結果（勝ち越し・負け越し・引き分け）"""
    if len(results) == 1:
        return results[0] or "lose"
    win = sum(r in ("win", "blackjack") for r in results)
    lose = sum(r == "lose" for r in results)
    return "win" if win > lose else "lose" if lose > win else "push"
