"""Twitch の配信通知（サーバーごと）。Web ダッシュボードの「Twitch通知」で設定する。

- 設定は 1 サーバー 1 行の JSON（twitch_settings）。何も設定していないサーバーでは動かない（enabled=False）。
- BOT が数分ごとに Twitch の API（Helix）で配信中かを調べ、始まったら通知を送り、終わったらその通知を「配信終了」に書き換える
  （cogs/twitch_notify.py）。送った通知は twitch_live に残す。
- キーは環境変数 TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET（アプリのトークンを自分で取り直す）。
  シークレットが無ければ、配信情報の編集パネルで使っている TWITCH_ACCESS_TOKEN で代わりに調べる。
- ここは判定・保存・API だけ。テストしやすいように時刻は引数で受け取る。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time

import aiohttp

from economy import db as edb

HELIX = "https://api.twitch.tv/helix"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
STREAMERS_MAX = 100
MESSAGE_MAX = 200
DEFAULT_MESSAGE = "{name} さんが配信を始めました"
END_AFTER_MISSES = 2          # 続けてこの回数見つからなければ「終わった」とみなす（API の一時的な抜けで終わらせない）
RESUME_WITHIN = 15 * 60       # 終わってからこの秒数のうちに始め直したら、新しく送らず前の通知を配信中に戻す
LOGIN_RE = re.compile(r"^[a-z0-9_]{3,25}$")
URL_RE = re.compile(r"(?:https?://)?(?:www\.|m\.)?twitch\.tv/([A-Za-z0-9_]+)", re.I)


class TwitchError(Exception):
    """画面にそのまま出せる理由"""


# ==========================================
# 設定
# ==========================================
def parse_login(text: str) -> str | None:
    """「name」「@name」「https://www.twitch.tv/name」→ name（小文字）。形が違えば None"""
    text = (text or "").strip()
    m = URL_RE.search(text)
    login = (m.group(1) if m else text.lstrip("@")).lower()
    return login if LOGIN_RE.match(login) else None


def default_settings() -> dict:
    return {"enabled": False, "channel": None, "role": None, "message": DEFAULT_MESSAGE, "streamers": []}


def _id(value) -> str | None:
    value = str(value or "").strip()
    return value if value.isdigit() else None


def normalize(data) -> dict:
    """ダッシュボードから来た設定を、決まった形に直す（読めない名前は捨てる。重複は 1 つに）"""
    data = data if isinstance(data, dict) else {}
    out = default_settings()
    out["enabled"] = bool(data.get("enabled", False))
    out["channel"] = _id(data.get("channel"))
    out["role"] = _id(data.get("role"))
    message = str(data.get("message") if data.get("message") is not None else DEFAULT_MESSAGE).strip()
    out["message"] = message[:MESSAGE_MAX]
    raw = data.get("streamers")
    if isinstance(raw, str):
        raw = raw.splitlines()
    streamers = []
    for item in raw if isinstance(raw, list) else []:
        login = parse_login(str(item))
        if login and login not in streamers:
            streamers.append(login)
    out["streamers"] = streamers[:STREAMERS_MAX]
    return out


def invalid_names(raw) -> list[str]:
    """形が違って読めなかった名前（画面で知らせる）"""
    items = raw.splitlines() if isinstance(raw, str) else raw if isinstance(raw, list) else []
    return [str(i).strip() for i in items if str(i).strip() and not parse_login(str(i))]


def render_message(template: str, name: str) -> str:
    """通知の文。{name} を配信者の名前にする（ほかの {} はそのまま）"""
    return (template or "").replace("{name}", name).strip()


# ==========================================
# 判定
# ==========================================
def decide(state: dict | None, stream: dict | None, now: float) -> str:
    """配信者 1 人ぶんの、今回すること
    - "start": 新しく通知を送る / "resume": 前の通知を配信中に戻す（一瞬切れて始め直したとき）
    - "update": 配信中の通知を直す（タイトル・ゲーム）
    - "miss": 見つからなかった回数を足す / "end": 通知を「配信終了」に書き換える / "none": 何もしない
    """
    has_message = bool(state and state.get("message_id"))
    if stream:
        if has_message and state.get("stream_id") == stream["id"]:
            return "resume" if state.get("ended_at") else "update"
        last = (state or {}).get("ended_at") or (state or {}).get("seen_at")
        started = parse_time(stream.get("started_at")) or now
        if has_message and last and started - last <= RESUME_WITHIN:
            return "resume"
        return "start"
    if has_message and not state.get("ended_at"):
        return "end" if (state.get("missed") or 0) + 1 >= END_AFTER_MISSES else "miss"
    return "none"


def duration_text(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    h, m = divmod(minutes, 60)
    return f"{h}時間{m}分" if h else f"{m}分"


def preview_url(stream: dict, now: float) -> str | None:
    url = stream.get("thumbnail_url") or ""
    if not url:
        return None
    # 同じ URL だと Discord が古い画像を出し続けるので、時刻を付ける
    return url.replace("{width}", "1280").replace("{height}", "720") + f"?t={int(now) // 300}"


def parse_time(text: str | None) -> float | None:
    import datetime
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ==========================================
# API
# ==========================================
class TwitchAPI:
    def __init__(self, client_id: str | None = None, secret: str | None = None, token: str | None = None):
        self.client_id = (os.environ.get("TWITCH_CLIENT_ID", "") if client_id is None else client_id).strip()
        self.secret = (os.environ.get("TWITCH_CLIENT_SECRET", "") if secret is None else secret).strip()
        self.user_token = (os.environ.get("TWITCH_ACCESS_TOKEN", "") if token is None else token).strip()
        self.helix, self.token_url = HELIX, TOKEN_URL
        self.session: aiohttp.ClientSession | None = None
        self._token: str | None = None
        self._expires = 0.0
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and (self.secret or self.user_token))

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def _session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        return self.session

    async def _get_token(self, force: bool = False) -> str:
        async with self._lock:
            if not self.secret:
                return self.user_token
            if self._token and not force and time.time() < self._expires - 300:
                return self._token
            data = {"client_id": self.client_id, "client_secret": self.secret, "grant_type": "client_credentials"}
            try:
                async with self._session().post(self.token_url, data=data) as resp:
                    body = await resp.json(content_type=None)
                    if resp.status != 200 or not body.get("access_token"):
                        raise TwitchError("Twitch のキーが正しくありません（TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET を確認してください）。")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                raise TwitchError("Twitch につながりませんでした。少し時間をおいて試してください。")
            self._token = body["access_token"]
            self._expires = time.time() + int(body.get("expires_in") or 3600)
            return self._token

    async def _get(self, path: str, params: list[tuple[str, str]]) -> list[dict]:
        if not self.enabled:
            raise TwitchError("Twitch のキーが設定されていません（環境変数 TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET）。")
        for attempt in range(2):
            token = await self._get_token(force=attempt > 0)
            headers = {"Client-Id": self.client_id, "Authorization": f"Bearer {token}"}
            try:
                async with self._session().get(f"{self.helix}/{path}", params=params, headers=headers) as resp:
                    if resp.status == 401 and attempt == 0 and self.secret:
                        continue  # トークンが切れた: 取り直してもう一度
                    if resp.status == 401:
                        if not self.secret:
                            raise TwitchError("TWITCH_CLIENT_SECRET が BOT に読み込まれていません（代わりに使った TWITCH_ACCESS_TOKEN は期限切れでした）。"
                                              "コードのフォルダの .env に TWITCH_CLIENT_SECRET を書いて、スタックを Update してください。")
                        raise TwitchError("Twitch のキーが通りませんでした。TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET が同じアプリのものか確認してください。")
                    if resp.status == 429:
                        raise TwitchError("Twitch の回数制限に当たりました。少し時間をおいて試してください。")
                    if resp.status != 200:
                        raise TwitchError(f"Twitch から情報を取れませんでした（{resp.status}）。")
                    body = await resp.json(content_type=None)
                    return body.get("data") or []
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                raise TwitchError("Twitch につながりませんでした。少し時間をおいて試してください。")
        return []

    async def streams(self, logins: list[str]) -> dict[str, dict]:
        """配信中の人だけ: login → 配信の情報"""
        out = {}
        for i in range(0, len(logins), 100):
            chunk = logins[i:i + 100]
            for s in await self._get("streams", [("user_login", l) for l in chunk] + [("first", "100")]):
                if s.get("type", "live") == "live" and s.get("user_login"):
                    out[s["user_login"].lower()] = s
        return out

    async def users(self, logins: list[str]) -> dict[str, dict]:
        """login → ユーザーの情報（名前・アイコン）。見つからない人は入らない"""
        out = {}
        for i in range(0, len(logins), 100):
            for u in await self._get("users", [("login", l) for l in logins[i:i + 100]]):
                if u.get("login"):
                    out[u["login"].lower()] = u
        return out


# ==========================================
# DB
# ==========================================
_cache: dict[tuple[str, str], dict] = {}


def clear_cache():
    _cache.clear()


async def get(guild_id) -> dict:
    key = (edb.DB_PATH, str(guild_id))
    if key not in _cache:
        db = await edb.EconomyDB._connect()
        try:
            async with db.execute("SELECT data FROM twitch_settings WHERE guild_id = ?", (str(guild_id),)) as cur:
                row = await cur.fetchone()
        finally:
            await db.close()
        try:
            _cache[key] = normalize(json.loads(row["data"])) if row else default_settings()
        except ValueError:
            _cache[key] = default_settings()
    return json.loads(json.dumps(_cache[key]))


async def save(guild_id, data: dict) -> dict:
    settings = normalize(data)
    db = await edb.EconomyDB._connect()
    try:
        await db.execute("INSERT INTO twitch_settings (guild_id, data) VALUES (?, ?) "
                         "ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
                         (str(guild_id), json.dumps(settings, ensure_ascii=False)))
        # 外した配信者の状態は消す
        marks = ",".join("?" * len(settings["streamers"]))
        if settings["streamers"]:
            await db.execute(f"DELETE FROM twitch_live WHERE guild_id = ? AND login NOT IN ({marks})",
                             (str(guild_id), *settings["streamers"]))
        else:
            await db.execute("DELETE FROM twitch_live WHERE guild_id = ?", (str(guild_id),))
        await db.commit()
    finally:
        await db.close()
    _cache[(edb.DB_PATH, str(guild_id))] = settings
    return settings


async def all_settings() -> dict[str, dict]:
    """設定のあるサーバー: guild_id → 設定"""
    db = await edb.EconomyDB._connect()
    try:
        async with db.execute("SELECT guild_id, data FROM twitch_settings") as cur:
            rows = await cur.fetchall()
    finally:
        await db.close()
    out = {}
    for r in rows:
        try:
            out[r["guild_id"]] = normalize(json.loads(r["data"]))
        except ValueError:
            continue
    return out


async def states(guild_id) -> dict[str, dict]:
    db = await edb.EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM twitch_live WHERE guild_id = ?", (str(guild_id),)) as cur:
            return {r["login"]: dict(r) for r in await cur.fetchall()}
    finally:
        await db.close()


async def put_state(guild_id, login: str, **values):
    """状態を書き込む（無ければ作る）。values に無い列はそのまま"""
    db = await edb.EconomyDB._connect()
    try:
        await db.execute("INSERT OR IGNORE INTO twitch_live (guild_id, login) VALUES (?, ?)", (str(guild_id), login))
        if values:
            cols = ", ".join(f"{k} = ?" for k in values)
            await db.execute(f"UPDATE twitch_live SET {cols} WHERE guild_id = ? AND login = ?",
                             (*values.values(), str(guild_id), login))
        await db.commit()
    finally:
        await db.close()
