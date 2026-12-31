"""Apex Legends のアカウント連携（ランク・レベル・オンライン状況）。

- データは Apex Legends Status の API（bridge）から取る。キーは環境変数 APEX_API_KEY（マップ表示と同じ）
- 連携は Discord のユーザーごとに 1 つ（サーバーをまたいで共通）。同じ Apex アカウントは 1 人だけが連携できる
- 本人確認の仕組みは API に無いので、連携は自己申告（ほかの人の名前で登録された場合は、本人が登録すると取り戻せない。
  運営が解除する: ダッシュボードのメンバー詳細）
- API の回数制限があるので、呼ぶ間隔を空け、429 のときはしばらく呼ばない

ここには API・DB・Discord に送らない純粋な関数を置く（Discord の画面とロールの付け替えは cogs/apex_link.py）。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time

import aiohttp

from economy.db import EconomyDB, _now

BRIDGE_URL = "https://api.apexlegendsstatus.com/bridge"
NAMETOUID_URL = "https://api.apexlegendsstatus.com/nametouid"
ORIGIN_URL = "https://api.apexlegendsstatus.com/origin"   # EA アカウント名 → 番号（PC）
SITE_URL = "https://apexlegendsstatus.com/"   # UID（番号）を調べるサイト
URL_UID = re.compile(r"profile/uid/([A-Za-z0-9]+)/(\d{6,})")
SEARCH_WAITS = (3, 6, 0)    # 名前検索が混んでいたとき、やり直すまでの待ち時間（秒）。最後の 0 は「待たずに次へ」
MIN_INTERVAL = 2.0          # API を呼ぶ間隔（秒）
DEFAULT_COOLDOWN = 120      # 429 のとき、これだけ呼ばない（秒）
REFRESH_ONLINE = 10 * 60    # 前回オンラインだった人は 10 分で取り直す
REFRESH_OFFLINE = 60 * 60   # オフラインだった人は 60 分で取り直す

PLATFORMS = {"PC": "PC（Steam / EA app）", "PS4": "PlayStation", "X1": "Xbox", "SWITCH": "Nintendo Switch"}
RANK_ORDER = ["Rookie", "Bronze", "Silver", "Gold", "Platinum", "Diamond", "Master", "Apex Predator"]
RANK_JA = {"Rookie": "ルーキー", "Bronze": "ブロンズ", "Silver": "シルバー", "Gold": "ゴールド", "Platinum": "プラチナ",
           "Diamond": "ダイヤモンド", "Master": "マスター", "Apex Predator": "プレデター", "Unranked": "ランクなし"}
DIVISION_RANKS = {"Rookie", "Bronze", "Silver", "Gold", "Platinum", "Diamond"}  # 4〜1 の段階があるランク


NOT_FOUND = ("プレイヤーが見つかりません。機種と名前を確かめてください。"
             "PC は Steam の名前ではなく EA アカウントの名前です。名前で見つからないときは、"
             "apexlegendsstatus.com で自分を検索して出てくる番号（UID）を入れても連携できます。")


SEARCH_BUSY = ("名前ではうまく見つけられませんでした（Apex 側の名前検索が使えないことがあります）。"
               "UID（番号）で連携してください。調べ方は下のとおりです。")


def is_uid(text: str) -> bool:
    """数字だけ（6 桁以上）なら、名前ではなく Apex の番号（UID）として探す"""
    return text.isdigit() and len(text) >= 6


def parse_uid_input(text: str) -> tuple[str | None, str | None]:
    """入力から (UID, 機種) を読む。apexlegendsstatus.com のプロフィールの URL（…/profile/uid/PC/123…）なら機種も分かる。
    数字だけなら (UID, None)。どちらでもなければ (None, None)（名前として扱う）"""
    text = (text or "").strip()
    m = URL_UID.search(text)
    if m:
        platform = m.group(1).upper()
        return m.group(2), platform if platform in PLATFORMS else None
    compact = text.replace(" ", "")
    return (compact, None) if is_uid(compact) else (None, None)


class ApexError(Exception):
    """画面にそのまま出せる理由（code, message）"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# ==========================================
# 純粋な関数
# ==========================================
def parse_player(raw: dict) -> dict:
    """API の返事 → 保存する形。プレイヤーが見つからないなどは ApexError"""
    if not isinstance(raw, dict):
        raise ApexError("bad_response", "Apex の情報を読めませんでした。少し時間をおいて試してください。")
    if raw.get("Error"):
        text = str(raw["Error"]).lower()
        if "not found" in text or "never played" in text or "unknown" in text:
            raise ApexError("not_found", NOT_FOUND)
        raise ApexError("api_error", "Apex の情報を取れませんでした。少し時間をおいて試してください。")
    g = raw.get("global") or {}
    if not g.get("name") and not g.get("uid"):
        raise ApexError("not_found", NOT_FOUND)
    rank = g.get("rank") or {}
    rt = raw.get("realtime") or {}
    selected = (raw.get("legends") or {}).get("selected") or {}

    def num(value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def tracker(key):
        """合計のトラッカー（キル・ダメージ）。分からなければ None"""
        value = ((raw.get("total") or {}).get(key) or {}).get("value") if isinstance(raw.get("total"), dict) else None
        n = num(value, -1)
        return n if n >= 0 else None

    return {
        "name": str(g.get("name") or ""),
        "uid": str(g["uid"]) if g.get("uid") not in (None, "", 0) else None,
        "platform": str(g.get("platform") or ""),
        "level": num(g.get("level")),
        "rank_name": str(rank.get("rankName") or "Unranked"),
        "rank_div": num(rank.get("rankDiv")),
        "rank_score": num(rank.get("rankScore")),
        "ladder_pos": num(rank.get("ladderPosPlatform"), -1),
        "rank_img": rank.get("rankImg") or None,
        "legend": selected.get("LegendName") or rt.get("selectedLegend") or None,
        "legend_icon": (selected.get("ImgAssets") or {}).get("icon") or None,
        "online": bool(num(rt.get("isOnline"))),
        "in_game": bool(num(rt.get("isInGame"))),
        "state_text": str(rt.get("currentStateAsText") or ""),
        "kills": tracker("kills"),
        "damage": tracker("damage"),
    }


def rank_label(d: dict) -> str:
    """「ゴールド 2」「マスター」「プレデター #123」「ランクなし」"""
    name = d.get("rank_name") or "Unranked"
    ja = RANK_JA.get(name, name)
    if name == "Apex Predator" and (d.get("ladder_pos") or -1) > 0:
        return f"{ja} #{d['ladder_pos']}"
    if name in DIVISION_RANKS and d.get("rank_div"):
        return f"{ja} {d['rank_div']}"
    return ja


def rank_index(d: dict) -> int:
    """ランクの高さ（ランクなしは -1）"""
    name = d.get("rank_name")
    return RANK_ORDER.index(name) if name in RANK_ORDER else -1


def status(d: dict) -> str:
    """playing / lobby / offline"""
    if d.get("online") and d.get("in_game"):
        return "playing"
    if d.get("online"):
        return "lobby"
    return "offline"


STATUS_JA = {"playing": "試合中", "lobby": "ロビー", "offline": "オフライン"}


def ago(fetched_at: float | None, now: float) -> str:
    if not fetched_at:
        return "未取得"
    sec = max(0, int(now - fetched_at))
    if sec < 60:
        return "たった今"
    if sec < 3600:
        return f"{sec // 60}分前"
    if sec < 86400:
        return f"{sec // 3600}時間前"
    return f"{sec // 86400}日前"


def sort_ranking(rows: list[dict], by: str) -> list[dict]:
    """rows: {"user_id", "data"}。by: rp（ランクポイント）/ level"""
    if by == "level":
        key = lambda r: (r["data"].get("level", 0), r["data"].get("rank_score", 0))
    else:
        key = lambda r: (r["data"].get("rank_score", 0), r["data"].get("level", 0))
    return sorted(rows, key=key, reverse=True)


def is_pending(row: dict | None) -> bool:
    """以前の「確認中」の受付（名前で見つかるまで探し直していた。今は作らない。起動時に片付ける）"""
    return bool(row and (row.get("data") or {}).get("pending"))


def is_linked(row: dict | None) -> bool:
    return bool(row and row.get("data") and not is_pending(row))


def needs_refresh(row: dict, now: float) -> bool:
    if not row.get("fetched_at"):
        return True
    limit = REFRESH_ONLINE if (row.get("data") or {}).get("online") else REFRESH_OFFLINE
    return now - row["fetched_at"] >= limit


# ==========================================
# 戦績の記録（取り直すたびに、変わっていれば保存する。Apex の API には試合ごとの記録が無いため）
# ==========================================
HISTORY_KEEP_DAYS = 120
SNAPSHOT_KEYS = ("rank_name", "rank_div", "rank_score", "level", "kills", "damage")


def snapshot(data: dict) -> dict:
    return {"uid": data.get("uid"), "legend": data.get("legend"), **{k: data.get(k) for k in SNAPSHOT_KEYS}}


def changed(a: dict | None, b: dict) -> bool:
    return a is None or any(a.get(k) != b.get(k) for k in SNAPSHOT_KEYS)


def _diff(a, b):
    """増えた分（どちらかが分からない・減ったときは None。トラッカーを付け替えると減ることがある）"""
    if a is None or b is None or b < a:
        return None
    return b - a


def history_changes(rows: list[dict]) -> list[dict]:
    """記録（古い順）→ 変化の一覧（新しい順）。1 つの変化に 2 試合ぶん入ることもある"""
    out = []
    for prev, cur in zip(rows, rows[1:]):
        rp = (cur.get("rank_score") or 0) - (prev.get("rank_score") or 0)
        item = {
            "at": cur["at"], "since": prev["at"], "rp": rp,
            "kills": _diff(prev.get("kills"), cur.get("kills")),
            "damage": _diff(prev.get("damage"), cur.get("damage")),
            "level": _diff(prev.get("level"), cur.get("level")),
            "legend": cur.get("legend") or prev.get("legend"),
            "rank_before": rank_label(prev), "rank_after": rank_label(cur),
            "rank_move": rank_index(cur) - rank_index(prev),
        }
        if rp or item["kills"] or item["damage"] or item["level"] or item["rank_before"] != item["rank_after"]:
            out.append(item)
    return out[::-1]


def period_summary(rows: list[dict], since: float, inside: bool = False) -> dict | None:
    """since からの成績。inside=True なら since より後の最初の記録から数える（スプリットの始めの RP のリセットを含めない）"""
    if not rows:
        return None
    before = [r for r in rows if r["at"] <= since]
    after = [r for r in rows if r["at"] > since]
    base = after[0] if inside and after else (before[-1] if before else (after[0] if after else None))
    if base is None or not after:
        return None
    last = rows[-1]
    window = [base] + [r for r in after if r["at"] >= base["at"]]
    changes = [c for c in history_changes(window) if c["at"] > since]
    return {
        "rp": (last.get("rank_score") or 0) - (base.get("rank_score") or 0),
        "level": _diff(base.get("level"), last.get("level")),
        "kills": _diff(base.get("kills"), last.get("kills")),
        "count": len(changes),
        "peak": max((r.get("rank_score") or 0) for r in window),
    }


def rp_points(rows: list[dict], since: float) -> list[tuple[float, int]]:
    """グラフ用の (時刻, RP)。since の時点の値から始める"""
    before = [r for r in rows if r["at"] <= since]
    pts = [(since, before[-1].get("rank_score") or 0)] if before else []
    return pts + [(r["at"], r.get("rank_score") or 0) for r in rows if r["at"] > since]


async def add_history(user_id, data: dict, now: float) -> bool:
    """前の記録と変わっていれば 1 行足す（別のアカウントになっていたら、前の記録は消す）"""
    snap = snapshot(data)
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM apex_history WHERE user_id = ? ORDER BY at DESC LIMIT 1", (str(user_id),)) as cur:
            row = await cur.fetchone()
        last = dict(row) if row else None
        if last and snap["uid"] and last.get("uid") and last["uid"] != snap["uid"]:
            await db.execute("DELETE FROM apex_history WHERE user_id = ?", (str(user_id),))
            last = None
        if not changed(last, snap):
            return False
        await db.execute(
            "INSERT INTO apex_history (user_id, at, uid, rank_name, rank_div, rank_score, level, legend, kills, damage) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(user_id), now, snap["uid"], snap["rank_name"], snap["rank_div"], snap["rank_score"], snap["level"],
             snap["legend"], snap["kills"], snap["damage"]))
        await db.execute("DELETE FROM apex_history WHERE user_id = ? AND at < ?", (str(user_id), now - HISTORY_KEEP_DAYS * 86400))
        await db.commit()
        return True
    finally:
        await db.close()


async def get_history(user_id, since: float = 0) -> list[dict]:
    """記録（古い順）。since より前の最後の 1 行も入れる（そこからの差を出すため）"""
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM apex_history WHERE user_id = ? AND at < ? ORDER BY at DESC LIMIT 1",
                              (str(user_id), since)) as cur:
            head = [dict(r) for r in await cur.fetchall()]
        async with db.execute("SELECT * FROM apex_history WHERE user_id = ? AND at >= ? ORDER BY at",
                              (str(user_id), since)) as cur:
            return head + [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def delete_history(user_id):
    db = await EconomyDB._connect()
    try:
        await db.execute("DELETE FROM apex_history WHERE user_id = ?", (str(user_id),))
        await db.commit()
    finally:
        await db.close()


# ==========================================
# API
# ==========================================
class ApexAPI:
    def __init__(self, key: str | None = None):
        self.key = (os.environ.get("APEX_API_KEY", "") if key is None else key).strip()
        self.session: aiohttp.ClientSession | None = None
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._retry_after = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def player(self, name: str, platform: str) -> dict:
        """プレイヤーの情報（parse_player の形）。name が数字だけなら UID で探す。だめなら ApexError

        名前で探すときは、API の「名前検索」が混んでいて失敗することがある（"low priority search service"）。
        そのときは間を空けて数回やり直し、それでもだめなら名前 → 番号（nametouid）で探してから番号で取る。"""
        if not self.enabled:
            raise ApexError("disabled", "Apex の API キー（環境変数 APEX_API_KEY）が設定されていません。運営に伝えてください。")
        if platform not in PLATFORMS:
            raise ApexError("bad_platform", "機種を選んでください。")
        if is_uid(name):
            return await self._bridge(platform, uid=name)
        for wait in SEARCH_WAITS:
            try:
                return await self._bridge(platform, player=name)
            except ApexError as err:
                if err.code != "search_busy":
                    raise
            await asyncio.sleep(wait)
        uid = await self._name_to_uid(name, platform)
        if not uid and platform == "PC":
            uid = await self._origin_uid(name)
        if uid:
            return await self._bridge(platform, uid=uid)
        raise ApexError("search_busy", SEARCH_BUSY)

    async def _origin_uid(self, name: str) -> str | None:
        """EA アカウント名 → 番号（PC だけ。名前検索とは別の窓口）"""
        try:
            _, text, raw = await self._get(ORIGIN_URL, "PC", {"player": name, "showAllHits": "1"})
        except ApexError as err:
            if err.code in ("rate_limited", "bad_key"):
                raise
            return None
        hits = []
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            hits = [h for h in parsed if isinstance(h, dict)]
        elif isinstance(raw, dict) and not raw.get("Error"):
            hits = [raw]
        exact = [h for h in hits if str(h.get("name", "")).casefold() == name.casefold()]
        for h in exact or hits[:1]:
            uid = str(h.get("uid") or "")
            if is_uid(uid):
                return uid
        return None

    async def _bridge(self, platform: str, **who) -> dict:
        status, text, raw = await self._get(BRIDGE_URL, platform, who)
        if "low priority search" in text.lower():
            raise ApexError("search_busy", SEARCH_BUSY)
        if raw is None:  # キーの間違いなどは、JSON ではなく「Error: ...」の文字で返ってくる
            low = text.lower()
            if "api key" in low or "auth" in low:
                raise ApexError("bad_key", "Apex の API キーが使えません。運営に伝えてください。")
            if "not found" in low or status == 404:
                raise ApexError("not_found", NOT_FOUND)
            raise ApexError("api_error", "Apex の情報を取れませんでした。少し時間をおいて試してください。")
        if status == 404:
            raise ApexError("not_found", NOT_FOUND)
        if status != 200 and not raw.get("global"):
            raise ApexError("api_error", "Apex の情報を取れませんでした。少し時間をおいて試してください。")
        return parse_player(raw)

    async def _name_to_uid(self, name: str, platform: str) -> str | None:
        """名前 → Apex の番号（見つからなければ None）"""
        try:
            _, _, raw = await self._get(NAMETOUID_URL, platform, {"player": name})
        except ApexError as err:
            if err.code in ("rate_limited", "bad_key"):
                raise
            return None
        if isinstance(raw, dict) and not raw.get("Error"):
            uid = raw.get("uid") or (raw.get("result") if isinstance(raw.get("result"), (str, int)) else None)
            if uid and is_uid(str(uid)):
                return str(uid)
        return None

    async def _get(self, url: str, platform: str, who: dict) -> tuple[int, str, dict | None]:
        """API を 1 回呼ぶ（間隔を空ける・429 のあとは待つ）。(状態コード, 本文, JSON) を返す"""
        async with self._lock:
            now = time.monotonic()
            if now < self._retry_after:
                raise ApexError("rate_limited", f"Apex の情報を取りすぎたため、少し待っています（あと約{int(self._retry_after - now) + 1}秒）。")
            await asyncio.sleep(max(0.0, self._last + MIN_INTERVAL - now))
            if self.session is None or self.session.closed:
                self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                                     headers={"User-Agent": "DalzBot/1.0"})
            try:
                async with self.session.get(url, params={"auth": self.key, "platform": platform, **who}) as resp:
                    self._last = time.monotonic()
                    if resp.status == 429:
                        try:
                            cooldown = max(10, min(600, int(resp.headers.get("Retry-After", ""))))
                        except ValueError:
                            cooldown = DEFAULT_COOLDOWN
                        self._retry_after = time.monotonic() + cooldown
                        raise ApexError("rate_limited", "Apex の情報を取りすぎたため、少し待っています。時間をおいて試してください。")
                    if resp.status in (401, 403):
                        raise ApexError("bad_key", "Apex の API キーが使えません。運営に伝えてください。")
                    text = await resp.text()
            except (aiohttp.ClientError, asyncio.TimeoutError):
                self._last = time.monotonic()
                raise ApexError("network", "Apex の情報を取れませんでした。少し時間をおいて試してください。")
        if resp.status != 200 or not text.lstrip().startswith("{") or '"Error"' in text[:300]:
            # 原因を調べられるよう、API の返事をログに残す（キーは残さない）
            where = url.rsplit("/", 1)[-1]
            print(f"[ApexLink] {where} {resp.status} platform={platform} {who} body={text[:200]!r}")
        try:
            raw = json.loads(text)
        except ValueError:
            raw = None
        return resp.status, text, raw if isinstance(raw, dict) else None


# ==========================================
# DB
# ==========================================
def _row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["data"] = json.loads(d["data"]) if d.get("data") else {}
    return d


async def get_link(user_id) -> dict | None:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM apex_links WHERE user_id = ?", (str(user_id),)) as cur:
            return _row(await cur.fetchone())
    finally:
        await db.close()


async def links_for(user_ids) -> list[dict]:
    ids = [str(u) for u in user_ids]
    if not ids:
        return []
    db = await EconomyDB._connect()
    try:
        out = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            async with db.execute(f"SELECT * FROM apex_links WHERE user_id IN ({marks})", chunk) as cur:
                out += [_row(r) for r in await cur.fetchall()]
        return out
    finally:
        await db.close()


async def all_links() -> list[dict]:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM apex_links") as cur:
            return [_row(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def save_link(user_id, player: str, platform: str, data: dict, now: float):
    """連携する（前の連携は置き換える）。同じ Apex アカウントをほかの人が連携していたら ApexError"""
    db = await EconomyDB._connect()
    try:
        if data.get("uid"):
            async with db.execute("SELECT user_id FROM apex_links WHERE uid = ? AND user_id != ?", (data["uid"], str(user_id))) as cur:
                if await cur.fetchone():
                    raise ApexError("taken", "この Apex アカウントは、ほかのメンバーが連携しています。心当たりが無いときは運営に伝えてください。")
        await db.execute(
            "INSERT INTO apex_links (user_id, player, platform, uid, data, fetched_at, linked_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET player = excluded.player, platform = excluded.platform, uid = excluded.uid, "
            "data = excluded.data, fetched_at = excluded.fetched_at, linked_at = excluded.linked_at",
            (str(user_id), player, platform, data.get("uid"), json.dumps(data, ensure_ascii=False), now, _now().isoformat()))
        await db.commit()
    finally:
        await db.close()


async def update_data(user_id, data: dict, now: float):
    """取り直した情報を保存する（番号も入れる。同じ番号をほかの人が連携していたら ApexError）"""
    db = await EconomyDB._connect()
    try:
        if data.get("uid"):
            async with db.execute("SELECT user_id FROM apex_links WHERE uid = ? AND user_id != ?", (data["uid"], str(user_id))) as cur:
                if await cur.fetchone():
                    raise ApexError("taken", "この Apex アカウントは、ほかのメンバーが連携しています。心当たりが無いときは運営に伝えてください。")
        await db.execute("UPDATE apex_links SET data = ?, fetched_at = ?, uid = COALESCE(?, uid), "
                         "player = COALESCE(NULLIF(?, ''), player) WHERE user_id = ?",
                         (json.dumps(data, ensure_ascii=False), now, data.get("uid"), data.get("name") or "", str(user_id)))
        await db.commit()
    finally:
        await db.close()


async def delete_pending() -> int:
    """以前の「確認中」の受付を消す（名前では見つからなかったもの。UID で連携し直してもらう）"""
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT user_id, data FROM apex_links") as cur:
            ids = [r[0] for r in await cur.fetchall() if r[1] and json.loads(r[1]).get("pending")]
        for uid in ids:
            await db.execute("DELETE FROM apex_links WHERE user_id = ?", (uid,))
        await db.commit()
        return len(ids)
    finally:
        await db.close()


async def touch(user_id, now: float):
    """取り直しに失敗したとき: すぐにまた同じ人を呼ばないよう、時刻だけ進める"""
    db = await EconomyDB._connect()
    try:
        await db.execute("UPDATE apex_links SET fetched_at = ? WHERE user_id = ?", (now, str(user_id)))
        await db.commit()
    finally:
        await db.close()


async def delete_link(user_id) -> bool:
    db = await EconomyDB._connect()
    try:
        cur = await db.execute("DELETE FROM apex_links WHERE user_id = ?", (str(user_id),))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()
