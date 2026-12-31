"""Apex Legends の全体の情報（シーズン・サーバー状況・プレデターのボーダー・ランク分布）。

データ元（どれも取りすぎないよう、取ったものはしばらく使い回す）
- シーズン: Jumpmaster の公開 API（api.jumpmaster.xyz）。1 時間
- サーバー状況: Apex Legends Status の API（/servers。キーは APEX_API_KEY）。3 分
- プレデターのボーダー: Apex Legends Status の API（/predator）と、同サイトが公開している日ごとの記録（JSON）。30 分 / 3 時間
- ランク分布: Apex Legends Status の公開ページ（ranked-distribution）。3 時間
Apex Legends Status のデータを出すときは「Data from apexlegendsstatus.com」とリンクを付ける（API の決まり）。

ここには通信と、Discord に依存しない読み取り（parse_*）を置く。画像は economy/apex_charts.py、画面は cogs/apex_link.py。
"""
from __future__ import annotations

import asyncio
import datetime
import html
import json
import os
import re
import time

import aiohttp

ALS = "https://apexlegendsstatus.com"
PREDATOR_URL = "https://api.apexlegendsstatus.com/predator"
SERVERS_URL = "https://api.apexlegendsstatus.com/servers"
PREDATOR_HISTORY_URL = f"{ALS}/lib/data/predcap_BR.json"
DISTRIBUTION_URL = f"{ALS}/game-stats/ranked-distribution"
PREDATOR_PAGE_URL = f"{ALS}/points-for-predator"
SERVERS_PAGE_URL = ALS
SEASON_URL = "https://api.jumpmaster.xyz/seasons/Current?version=2"
SEASON_PAGE_URL = "https://www.ea.com/ja/games/apex-legends/apex-legends/seasons/{slug}"  # 公式サイトのシーズンのページ（画像を取る）
CREDIT = f"Data from [apexlegendsstatus.com]({ALS})"

TTL = {"season": 3600, "servers": 180, "predator": 1800, "history": 3 * 3600, "distribution": 3 * 3600, "season_art": 12 * 3600}
STALE_OK = 12 * 3600   # 取り直しに失敗したら、この時間までは前のデータを出す
JST = datetime.timezone(datetime.timedelta(hours=9))

PLATFORM_ORDER = ["PC", "PS4", "X1", "SWITCH"]
PLATFORM_NAMES = {"PC": "PC", "PS4": "PlayStation", "X1": "Xbox", "SWITCH": "Nintendo Switch"}
HISTORY_NAMES = {"PC": "PC", "Playstation": "PS4", "PlayStation": "PS4", "Xbox": "X1", "Switch": "SWITCH", "Nintendo Switch": "SWITCH"}

RANKS = ["Rookie", "Bronze", "Silver", "Gold", "Platinum", "Diamond", "Master", "Apex Predator"]

# サーバー状況: サービス・地域の名前
SERVICES = [
    ("Origin_login", "EA ログイン"),
    ("EA_novafusion", "EA のゲームサーバー"),
    ("EA_accounts", "EA アカウント"),
    ("ApexOauth_Crossplay", "クロスプレイ"),
]
REGIONS = [("Asia", "アジア"), ("US-West", "北米西"), ("US-Central", "北米中央"), ("US-East", "北米東"),
           ("EU-West", "欧州西"), ("EU-East", "欧州東"), ("SouthAmerica", "南米")]
OTHER_PLATFORMS = [("Playstation-Network", "PlayStation Network"), ("Xbox-Live", "Xbox Live")]
STATUS_JA = {"UP": "正常", "SLOW": "遅い", "DOWN": "停止", "OVERLOADED": "混雑", "UNKNOWN": "不明"}


class InfoError(Exception):
    """画面にそのまま出せる理由"""


# ==========================================
# 読み取り（純粋な関数）
# ==========================================
def _int(value, default=0):
    try:
        return int(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def parse_season(raw) -> dict:
    """Jumpmaster の返事 → {number, title, tagline, split, start, split_at, end, ranked_end, url}"""
    if not isinstance(raw, dict) or not isinstance(raw.get("info"), dict) or not isinstance(raw.get("dates"), dict):
        raise InfoError("シーズンの情報を読めませんでした。")
    info, dates = raw["info"], raw["dates"]
    end = dates.get("end") or {}
    data = info.get("data") or {}
    out = {
        "number": _int(info.get("season")),
        "title": str(info.get("title") or ""),
        "tagline": str(data.get("tagline") or info.get("description") or ""),
        "split": _int(info.get("split"), 1) or 1,
        "start": _int((dates.get("start") or {}).get("timestamp")),
        "split_at": _int((dates.get("split") or {}).get("timestamp")) or None,
        "end": _int(end.get("timestamp")),
        "ranked_end": _int(end.get("rankedEnd")) or None,
        "url": data.get("url") if str(data.get("url") or "").startswith("https://") else None,
    }
    if not out["number"] or not out["start"] or not out["end"]:
        raise InfoError("シーズンの情報を読めませんでした。")
    return out


def season_progress(season: dict, now: float) -> float:
    total = season["end"] - season["start"]
    return max(0.0, min(1.0, (now - season["start"]) / total)) if total > 0 else 0.0


def parse_servers(raw) -> dict:
    """/servers の返事 → {"services": [(名前, [(地域, 状態, 応答ms)])], "platforms": [(名前, 状態)]}"""
    if not isinstance(raw, dict) or raw.get("Error"):
        raise InfoError("サーバー状況を読めませんでした。")

    def state(entry) -> str:
        s = str((entry or {}).get("Status") or "UNKNOWN").upper()
        return s if s in STATUS_JA else "UNKNOWN"

    services = []
    for key, label in SERVICES:
        regions = raw.get(key)
        if not isinstance(regions, dict):
            continue
        services.append((label, [(ja, state(regions.get(code)), _int((regions.get(code) or {}).get("ResponseTime"), -1))
                                 for code, ja in REGIONS if isinstance(regions.get(code), dict)]))
    other = raw.get("otherPlatforms") if isinstance(raw.get("otherPlatforms"), dict) else {}
    platforms = [(label, state(other.get(code))) for code, label in OTHER_PLATFORMS if isinstance(other.get(code), dict)]
    if not services and not platforms:
        raise InfoError("サーバー状況を読めませんでした。")
    return {"services": services, "platforms": platforms}


def server_problems(servers: dict) -> list[str]:
    """正常でないところ（「EA ログイン: アジア（遅い）」など）"""
    out = []
    for label, regions in servers["services"]:
        bad = [f"{r}（{STATUS_JA[s]}）" for r, s, _ in regions if s not in ("UP", "UNKNOWN")]
        if bad:
            out.append(f"{label}: {'、'.join(bad)}")
    out += [f"{label}（{STATUS_JA[s]}）" for label, s in servers["platforms"] if s not in ("UP", "UNKNOWN")]
    return out


def parse_predator(raw) -> dict:
    """/predator の返事 → {機種: {"rp", "masters", "updated"}}（バトルロイヤルのランク = "RP"）"""
    if not isinstance(raw, dict) or raw.get("Error") or not isinstance(raw.get("RP"), dict):
        raise InfoError("プレデターのボーダーを読めませんでした。")
    out = {}
    for code in PLATFORM_ORDER:
        p = raw["RP"].get(code)
        if isinstance(p, dict) and _int(p.get("val")) > 0:
            out[code] = {"rp": _int(p.get("val")), "masters": _int(p.get("totalMastersAndPreds")),
                         "updated": _int(p.get("updateTimestamp")) or None}
    if not out:
        raise InfoError("プレデターのボーダーを読めませんでした。")
    return out


def parse_history(raw, today: datetime.date) -> dict:
    """日ごとのボーダーの記録 → {"dates": [date, ...], "series": {機種: [RP or None, ...]}}

    記録の日付は「月/日」だけなので、いちばん新しい日を today 以前で最も近い日とし、そこから 1 日ずつさかのぼって年を決める。"""
    if not isinstance(raw, list) or not raw or not isinstance(raw[0], dict):
        raise InfoError("プレデターの記録を読めませんでした。")
    labels = raw[0].get("data") or []
    dates: list[datetime.date] = []
    year = today.year
    for label in reversed(labels):
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", str(label).strip())
        if not m:
            raise InfoError("プレデターの記録を読めませんでした。")
        month, day = int(m.group(1)), int(m.group(2))
        while True:
            try:
                d = datetime.date(year, month, day)
            except ValueError:  # 2/29 など
                year -= 1
                continue
            if d <= (dates[-1] if dates else today):
                break
            year -= 1
        dates.append(d)
        year = d.year
    dates.reverse()
    series = {}
    for s in raw[1:]:
        if not isinstance(s, dict) or HISTORY_NAMES.get(str(s.get("name"))) is None:
            continue
        data = s.get("data") or []
        values = [(_int(v, None) if v not in (None, "") else None) for v in data][-len(dates):] if dates else []
        values = [None] * (len(dates) - len(values)) + values
        series[HISTORY_NAMES[str(s.get("name"))]] = values
    if not dates or not series:
        raise InfoError("プレデターの記録を読めませんでした。")
    return {"dates": dates, "series": series}


def history_since(history: dict, start: datetime.date | None, max_days: int = 120) -> dict:
    """start（シーズンの開始日など）からの記録。無ければ最近 max_days 日"""
    dates = history["dates"]
    first = 0
    if start:
        first = next((i for i, d in enumerate(dates) if d >= start), len(dates))
    first = max(first, len(dates) - max_days)
    return {"dates": dates[first:], "series": {k: v[first:] for k, v in history["series"].items()}}


def last_change(values: list) -> int | None:
    """最後の日と、その前の日との差"""
    nums = [v for v in values if v is not None]
    return nums[-1] - nums[-2] if len(nums) >= 2 else None


TIER_RE = re.compile(r'class="pfp-tier__name">([^<]+)</span>\s*<span class="pfp-tier__pct">([^<]+)</span>\s*'
                     r'<span class="pfp-tier__count">([^<]+)</span>')


def parse_distribution(page: str) -> dict:
    """ランク分布のページ → {"tiers": [{"rank", "pct", "count"}], "updated", "players", "season"}"""
    tiers = []
    for m in TIER_RE.finditer(page or ""):
        name = html.unescape(m.group(1)).strip()
        if name in RANKS and name not in [t["rank"] for t in tiers]:
            pct = float(re.sub(r"[^\d.]", "", m.group(2)) or 0)
            tiers.append({"rank": name, "pct": pct, "count": _int(re.sub(r"[^\d]", "", m.group(3)))})
    if len(tiers) < 6:
        raise InfoError("ランク分布を読めませんでした（ページの形が変わった可能性があります）。")
    tiers.sort(key=lambda t: RANKS.index(t["rank"]))
    hint = re.search(r"Rank distribution \(Battle Royale\)<span[^>]*>Updated ([^<,]+, [^<,]+?UTC), ([\d,]+) ranked players", page)
    season = re.search(r"Season (\d+) Split (\d+)", page)
    updated = None
    if hint:
        try:
            updated = int(datetime.datetime.strptime(hint.group(1), "%d %b %Y, %H:%M UTC")
                          .replace(tzinfo=datetime.timezone.utc).timestamp())
        except ValueError:
            updated = None
    return {
        "tiers": tiers,
        "updated": updated,
        "players": _int(hint.group(2)) if hint else sum(t["count"] for t in tiers),
        "season": (int(season.group(1)), int(season.group(2))) if season else None,
    }


def top_percent(dist: dict, rank_name: str) -> float | None:
    """そのランク以上の人の割合（上位 何%）"""
    if rank_name not in RANKS:
        return None
    idx = RANKS.index(rank_name)
    return round(sum(t["pct"] for t in dist["tiers"] if RANKS.index(t["rank"]) >= idx), 1)


# ==========================================
# 取ってくる（しばらく使い回す）
# ==========================================
OG_IMAGE_RE = re.compile(r'<meta\s+(?:content="([^"]+)"\s+property="og:image"|property="og:image"\s+content="([^"]+)")')


def season_slug(season: dict) -> str:
    """公式サイトのシーズンのページの名前（例: cipher）"""
    url = (season.get("url") or "").rstrip("/")
    if url:
        return url.rsplit("/", 1)[-1].lower()
    return re.sub(r"[^a-z0-9]+", "-", str(season.get("title", "")).lower()).strip("-")


def parse_og_image(page: str) -> str:
    m = OG_IMAGE_RE.search(page)
    if not m:
        raise InfoError("シーズンの画像が見つかりませんでした。")
    return html.unescape(m.group(1) or m.group(2))


def master_floor(history: dict | None, since: datetime.date | None) -> int | None:
    """マスターになる RP。スプリットの始めはどの機種もボーダー＝マスターの RP なので、since 以降でいちばん低い値"""
    if not history or not since:
        return None
    values = [v for day, *vals in zip(history["dates"], *history["series"].values()) if day >= since
              for v in vals if v]
    return min(values) if values else None


class ApexInfo:
    def __init__(self, key: str | None = None):
        self.key = (os.environ.get("APEX_API_KEY", "") if key is None else key).strip()
        self.session: aiohttp.ClientSession | None = None
        self.cache: dict[str, tuple[float, object]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.retry_after = 0.0  # ALS の API が 429 を返したら、この時刻まで呼ばない
        self.clock = time.time

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def _fetch(self, url: str, params: dict | None = None, as_json: bool = True):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                                 headers={"User-Agent": "DalzBot/1.0"})
        async with self.session.get(url, params=params or {}) as resp:
            if resp.status == 429:
                self.retry_after = time.monotonic() + 120
                raise InfoError("Apex の情報を取りすぎたため、少し待っています。時間をおいて試してください。")
            if resp.status in (401, 403) and params and "auth" in params:
                raise InfoError("Apex の API キーが使えません。運営に伝えてください。")
            if resp.status != 200:
                print(f"[ApexInfo] {url.rsplit('/', 1)[-1]} HTTP {resp.status}")
                raise InfoError("Apex の情報を取れませんでした。少し時間をおいて試してください。")
            text = await resp.text()
        if not as_json:
            return text
        try:
            return json.loads(text)
        except ValueError:
            print(f"[ApexInfo] {url.rsplit('/', 1)[-1]} JSON ではない返事: {text[:120]!r}")
            raise InfoError("Apex の情報を読めませんでした。少し時間をおいて試してください。")

    async def _cached(self, name: str, load):
        """name のデータ。新しければ使い回し、古ければ取り直す（失敗したら、古すぎなければ前のものを出す）"""
        lock = self.locks.setdefault(name, asyncio.Lock())
        async with lock:
            now = self.clock()
            hit = self.cache.get(name)
            if hit and now - hit[0] < TTL[name.split(":")[0]]:
                return hit[1]
            try:
                value = await load()
            except (InfoError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                if hit and now - hit[0] < STALE_OK:
                    return hit[1]
                if isinstance(err, InfoError):
                    raise
                raise InfoError("Apex の情報を取れませんでした。少し時間をおいて試してください。")
            self.cache[name] = (now, value)
            return value

    def _need_key(self):
        if not self.key:
            raise InfoError("Apex の API キー（環境変数 APEX_API_KEY）が設定されていません。運営に伝えてください。")
        if time.monotonic() < self.retry_after:
            raise InfoError("Apex の情報を取りすぎたため、少し待っています。時間をおいて試してください。")

    async def season(self) -> dict:
        async def load():
            return parse_season(await self._fetch(SEASON_URL))
        return await self._cached("season", load)

    async def servers(self) -> dict:
        async def load():
            self._need_key()
            return parse_servers(await self._fetch(SERVERS_URL, {"auth": self.key}))
        return await self._cached("servers", load)

    async def predator(self) -> dict:
        async def load():
            self._need_key()
            return parse_predator(await self._fetch(PREDATOR_URL, {"auth": self.key}))
        return await self._cached("predator", load)

    async def history(self) -> dict:
        async def load():
            today = datetime.datetime.fromtimestamp(self.clock(), JST).date()
            return parse_history(await self._fetch(PREDATOR_HISTORY_URL), today)
        return await self._cached("history", load)

    async def season_art(self, season: dict) -> str:
        """今のシーズンの画像の URL（公式サイトのシーズンのページの og:image）"""
        slug = season_slug(season)

        async def load():
            return parse_og_image(await self._fetch(SEASON_PAGE_URL.format(slug=slug), as_json=False))
        return await self._cached(f"season_art:{slug}", load)

    async def distribution(self) -> dict:
        async def load():
            return parse_distribution(await self._fetch(DISTRIBUTION_URL, as_json=False))
        return await self._cached("distribution", load)
