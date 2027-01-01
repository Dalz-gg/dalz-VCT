"""Twitch の配信通知（サーバーごと）。Web ダッシュボードの「Twitch通知」で設定する。

- 設定は 1 サーバー 1 行の JSON（twitch_settings）。何も設定していないサーバーでは動かない（enabled=False）。
- BOT が数分ごとに Twitch の API（Helix）で配信中かを調べ、始まったら通知を送り、終わったらその通知を「配信終了」に書き換える
  （cogs/twitch_notify.py）。送った通知は twitch_live に残す。
- キーは環境変数 TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET（アプリのトークンを自分で取り直す）。
  シークレットが無ければ、以前の TWITCH_ACCESS_TOKEN で代わりに調べる（残っていれば）。
- 配信情報の編集パネル（cogs/twitch.py）用の、配信者本人の連携（BroadcasterAPI）もここ。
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
# 配信者本人の連携（配信情報の編集パネル用）
# ==========================================
BROADCAST_SCOPE = "channel:manage:broadcast"
AUTHORIZE_URL = "https://id.twitch.tv/oauth2/authorize"
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    from urllib.parse import urlencode
    return AUTHORIZE_URL + "?" + urlencode({"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
                                            "scope": BROADCAST_SCOPE, "state": state, "force_verify": "true"})


class BroadcasterAPI:
    """配信者本人のトークンで、配信のタイトル・カテゴリーを見る・変える（トークンは DB に保存し、切れる前に取り直す）"""

    def __init__(self, api: TwitchAPI):
        self.api = api
        self.validate_url = VALIDATE_URL
        self._locks: dict[str, asyncio.Lock] = {}

    async def _token_request(self, data: dict) -> dict:
        if not (self.api.client_id and self.api.secret):
            raise TwitchError("Twitch のキー（TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET）が設定されていません。")
        try:
            async with self.api._session().post(self.api.token_url, data={
                    "client_id": self.api.client_id, "client_secret": self.api.secret, **data}) as resp:
                body = await resp.json(content_type=None)
                if resp.status != 200 or not body.get("access_token"):
                    raise TwitchError("Twitch の連携が切れました。ダッシュボードの「Twitch通知」で連携し直してください。")
                return body
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            raise TwitchError("Twitch につながりませんでした。少し時間をおいて試してください。")

    async def link(self, guild_id, code: str, redirect_uri: str, linked_by, now: float) -> dict:
        """連携の画面から戻ってきたとき: コードをトークンに換えて保存する"""
        body = await self._token_request({"code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri})
        if BROADCAST_SCOPE not in (body.get("scope") or []):
            raise TwitchError("配信情報を変える許可がもらえませんでした。もう一度連携してください。")
        try:
            async with self.api._session().get(self.validate_url, headers={"Authorization": f"OAuth {body['access_token']}"}) as resp:
                who = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            raise TwitchError("Twitch につながりませんでした。少し時間をおいて試してください。")
        if not who.get("user_id"):
            raise TwitchError("Twitch のアカウントを確かめられませんでした。もう一度連携してください。")
        row = {"user_id": str(who["user_id"]), "login": who.get("login") or "", "name": who.get("login") or "",
               "access_token": body["access_token"], "refresh_token": body.get("refresh_token") or "",
               "expires_at": now + int(body.get("expires_in") or 3600), "linked_by": str(linked_by), "linked_at": now}
        await save_broadcaster(guild_id, row)
        return row

    async def token(self, guild_id) -> tuple[dict, str]:
        """(連携の情報, 使えるトークン)。切れそうなら取り直して保存する"""
        lock = self._locks.setdefault(str(guild_id), asyncio.Lock())
        async with lock:
            row = await get_broadcaster(guild_id)
            if not row:
                raise TwitchError("配信者の Twitch が連携されていません。ダッシュボードの「Twitch通知」で連携してください。")
            if time.time() < row["expires_at"] - 300:
                return row, row["access_token"]
            body = await self._token_request({"grant_type": "refresh_token", "refresh_token": row["refresh_token"]})
            row.update(access_token=body["access_token"], refresh_token=body.get("refresh_token") or row["refresh_token"],
                       expires_at=time.time() + int(body.get("expires_in") or 3600))
            await save_broadcaster(guild_id, row)
            return row, row["access_token"]

    async def _call(self, guild_id, method: str, path: str, params=None, json_body=None, retry=True):
        row, token = await self.token(guild_id)
        headers = {"Client-Id": self.api.client_id, "Authorization": f"Bearer {token}"}
        try:
            async with self.api._session().request(method, f"{self.api.helix}/{path}", params=params, json=json_body,
                                                  headers=headers) as resp:
                if resp.status == 401 and retry:
                    row["expires_at"] = 0  # 取り消された・切れた: 取り直してもう一度
                    await save_broadcaster(guild_id, row)
                    return await self._call(guild_id, method, path, params, json_body, retry=False)
                if resp.status == 204:
                    return row, {}
                body = await resp.json(content_type=None)
                if resp.status != 200:
                    raise TwitchError(f"Twitch で変更できませんでした（{body.get('message') or resp.status}）。")
                return row, body
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            raise TwitchError("Twitch につながりませんでした。少し時間をおいて試してください。")

    async def current(self, guild_id) -> dict:
        row = await get_broadcaster(guild_id)
        if not row:
            raise TwitchError("配信者の Twitch が連携されていません。ダッシュボードの「Twitch通知」で連携してください。")
        _, body = await self._call(guild_id, "GET", "channels", params={"broadcaster_id": row["user_id"]})
        return (body.get("data") or [{}])[0]

    async def find_category(self, guild_id, query: str) -> dict | None:
        _, body = await self._call(guild_id, "GET", "search/categories", params={"query": query, "first": "20"})
        games = body.get("data") or []
        exact = [g for g in games if g.get("name", "").lower() == query.strip().lower()]
        return (exact or games or [None])[0]

    async def update(self, guild_id, title: str, game_id: str | None):
        row = await get_broadcaster(guild_id)
        data = {"title": title}
        if game_id:
            data["game_id"] = game_id
        await self._call(guild_id, "PATCH", "channels", params={"broadcaster_id": row["user_id"]}, json_body=data)


async def get_broadcaster(guild_id) -> dict | None:
    db = await edb.EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM twitch_broadcaster WHERE guild_id = ?", (str(guild_id),)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None
    finally:
        await db.close()


async def save_broadcaster(guild_id, row: dict):
    db = await edb.EconomyDB._connect()
    try:
        await db.execute(
            "INSERT INTO twitch_broadcaster (guild_id, user_id, login, name, access_token, refresh_token, expires_at, linked_by, linked_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(guild_id) DO UPDATE SET user_id = excluded.user_id, login = excluded.login, "
            "name = excluded.name, access_token = excluded.access_token, refresh_token = excluded.refresh_token, "
            "expires_at = excluded.expires_at, linked_by = excluded.linked_by, linked_at = excluded.linked_at",
            (str(guild_id), row["user_id"], row["login"], row.get("name"), row["access_token"], row["refresh_token"],
             row["expires_at"], row.get("linked_by"), row.get("linked_at")))
        await db.commit()
    finally:
        await db.close()


async def delete_broadcaster(guild_id) -> bool:
    db = await edb.EconomyDB._connect()
    try:
        cur = await db.execute("DELETE FROM twitch_broadcaster WHERE guild_id = ?", (str(guild_id),))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()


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
