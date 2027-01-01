"""Webダッシュボード: Discordでログインして、サーバーの設定やショップを画面から操作する。

BOTと同じプロセスで動くので、データベースの読み書きやパネルの設置をBOTに直接頼める。
入れるのは、そのサーバーで「サーバー管理」権限を持つメンバーだけ。
"""
import asyncio
import csv
import datetime
import hashlib
from html import escape as html_escape
import io
import json
import os
import secrets
import time
from io import BytesIO
from urllib.parse import urlencode, urlparse

import aiohttp
import discord
from aiohttp import web
from PIL import Image

from economy import achievements as ach_mod
from economy import antispam
from economy import twitch_notify as TN
from economy import config, features, member_admin, rank_roles, shop_admin
from economy import polls as PL
from economy import apex_link as AX
from economy.member_actions import ledger_label
from economy import compose
from economy import settings as bot_settings
from economy.achievements import ACHIEVEMENT_MAP, ACHIEVEMENTS, CATEGORIES, CATEGORY_MAP
from economy.db import EQUIP_COLUMNS, RESET_PARTS, EconomyDB, get_level_progress
from economy.emoji_art import ICON_VERSION, ICONS, render_icon
from economy.profile import build_profile_card
from economy.shop_admin import render_thumb
from economy.sticky import PANELS
from web.member_api import MY_PREFIX, MemberAPI
from web.site_api import SITE_PREFIX, SiteAPI
from economy import card_art

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
DISCORD_API = "https://discord.com/api/v10"
SESSION_COOKIE = "dz_session"
STATE_COOKIE = "dz_state"
TWITCH_STATE_COOKIE = "dz_twitch_state"
SESSION_SECONDS = 30 * 24 * 3600
SESSIONS_PATH = os.path.join(config.DATA_DIR, "dashboard_sessions.json")  # 再起動してもログインを保つ（Git には入れない）
NOTIFY_MODES = ("same", "channel", "off")
PANEL_KINDS = ("command_guide", "wallet_panel", "level_panel", "achievement_panel", "apex_panel", "apex_board")  # 画面から置けるピン止めパネル（wallet_panel は FPの案内パネル。種類名は互換のため。自己紹介は専用の設定から）
MEMBER_SORTS = ("xp", "dp", "messages", "reactions", "vc_seconds", "achievements", "joined")
PAGE_SIZE = 50
VIA = "（Web）"

# Discordサーバーそのものの設定（サーバー設定タブ）。選べる値と画面に出す名前
AFK_TIMEOUTS = {60: "1分", 300: "5分", 900: "15分", 1800: "30分", 3600: "1時間"}
VERIFICATION_LEVELS = {
    "none": ("なし", "制限しません"),
    "low": ("低", "メール認証が済んだアカウントだけ"),
    "medium": ("中", "Discordに登録して5分以上たったアカウントだけ"),
    "high": ("高", "サーバーに参加して10分以上たったメンバーだけ"),
    "highest": ("最高", "電話番号の認証が済んだアカウントだけ"),
}
CONTENT_FILTERS = {
    "disabled": ("スキャンしない", "画像や動画を確認しません"),
    "no_role": ("ロールのないメンバーだけ", "ロールを持っていないメンバーの投稿を確認します"),
    "all_members": ("すべてのメンバー", "全員の投稿を確認します"),
}
NOTIFICATION_LEVELS = {
    "all_messages": ("すべてのメッセージ", "メッセージが来るたびに通知"),
    "only_mentions": ("@メンションのみ", "メンションされたときだけ通知"),
}
SYSTEM_FLAGS = {
    "join_notifications": "メンバーが参加したときにお知らせを送る",
    "join_notification_replies": "参加のお知らせに「あいさつ」ボタンを付ける",
    "premium_subscriptions": "サーバーがブーストされたときにお知らせを送る",
    "guild_reminder_notifications": "サーバー設定のヒントを送る",
}
GUILD_FIELDS = {  # 項目 → 操作ログに出す名前
    "name": "サーバー名", "description": "サーバーの説明", "system_channel": "システムメッセージのチャンネル",
    "system_flags": "システムメッセージの種類", "rules_channel": "ルールのチャンネル",
    "public_updates_channel": "コミュニティの更新を受け取るチャンネル", "afk_channel": "AFKチャンネル",
    "afk_timeout": "AFKになるまでの時間", "verification_level": "認証レベル",
    "explicit_content_filter": "不適切なメディアのフィルター", "default_notifications": "通知のデフォルト",
    "premium_progress_bar": "ブーストの進捗バー",
}
MISSING_MANAGE_GUILD = ("BOTに「サーバー管理」の権限がありません。Discordの「サーバー設定 → ロール」で、"
                        "BOTのロールに「サーバー管理」を付けてから、もう一度お試しください。")
DEFAULT_AVATAR = "https://cdn.discordapp.com/embed/avatars/0.png"

def member_json(member: discord.Member, row: dict = None) -> dict:
    """一覧に出すメンバー1人分（記録がなければ0）"""
    row = row or {}
    xp = row.get("xp", 0)
    level, xp_in, needed, progress = get_level_progress(xp)
    return {
        "id": str(member.id), "name": member.display_name, "username": member.name,
        "avatar": member.display_avatar.url, "joined_at": member.joined_at.isoformat() if member.joined_at else None,
        "level": level, "xp": xp, "progress": round(progress, 3), "dp": row.get("dp", 0),
        "messages": row.get("messages", 0), "reactions": row.get("reactions", 0), "vc_seconds": row.get("vc_seconds", 0),
        "achievements": row.get("achievements", 0), "daily_streak": row.get("daily_streak", 0),
    }


def user_brief(guild, user_id) -> dict:
    member = guild.get_member(int(user_id)) if user_id else None
    if member:
        return {"id": str(member.id), "name": member.display_name, "avatar": member.display_avatar.url}
    return {"id": str(user_id) if user_id else None, "name": f"ID {user_id}" if user_id else "サーバー全体", "avatar": DEFAULT_AVATAR}


def _http_error(status, message):
    """画面に出すエラー（JSON）"""
    cls = {400: web.HTTPBadRequest, 401: web.HTTPUnauthorized, 403: web.HTTPForbidden, 404: web.HTTPNotFound}[status]
    return cls(text=json.dumps({"error": message}, ensure_ascii=False), content_type="application/json")


def ok(data=None, **extra):
    return web.json_response({**(data or {}), **extra}, dumps=lambda o: json.dumps(o, ensure_ascii=False))


def item_json(gid, item: dict) -> dict:
    has_image = item["kind"] in ("background", "font") and item.get("asset_path") and os.path.exists(item["asset_path"])
    return {
        "id": item["id"], "kind": item["kind"], "name": item["name"], "description": item["description"] or "",
        "price": item["price"], "active": bool(item["active"]), "value": item["value"],
        "thumb": f"/api/guilds/{gid}/items/{item['id']}/thumb.png" if has_image else None,
        "missing_file": item["kind"] in ("background", "font") and not has_image,
    }


VCT_NOTIFY_LABELS = {"news": "ニュース", "start": "試合開始", "result": "試合結果"}  # cogs/vct.py の NOTIFY_LABELS と同じ


class Dashboard:
    def __init__(self, bot, base_url: str, client_secret: str, port: int):
        self.bot = bot
        self.base_url = base_url.rstrip("/")
        self.client_secret = client_secret
        self.port = port
        self.secure = self.base_url.startswith("https://")
        self.origin = "{0.scheme}://{0.netloc}".format(urlparse(self.base_url))
        self.sessions = self._load_sessions()  # セッションIDのハッシュ → {"user": {...}, "expires": 時刻}
        self.icon_cache = {}  # アイコンのPNG
        self.thumb_cache = {} # (商品ID, 更新時刻) → サムネイルのPNG
        self.runner = None

        app = web.Application(middlewares=[self.guard], client_max_size=25 * 1024 * 1024)
        app.add_routes([
            web.get("/", self.index),
            web.get("/me", self.my_page),
            web.get("/login", self.login),
            web.get("/callback", self.callback),
            web.get("/logout", self.logout),
            web.get("/twitch/connect", self.twitch_connect),
            web.get("/twitch/callback", self.twitch_callback),
            web.get("/icons/{key}.png", self.icon),
            web.get("/font.ttf", self.font),
            web.get("/cards/{key}.png", self.card_image),
            web.get("/api/me", self.me),
            web.get("/api/guilds/{gid}", self.guild_overview),
            web.post("/api/guilds/{gid}/notify", self.set_notify),
            web.post("/api/guilds/{gid}/vct-notify", self.set_vct_notify),
            web.post("/api/guilds/{gid}/vct-notify/test", self.test_vct_notify),
            web.post("/api/guilds/{gid}/intro", self.set_intro),
            web.post("/api/guilds/{gid}/panels", self.add_panel),
            web.post("/api/guilds/{gid}/bot-settings", self.set_bot_setting),
            web.post("/api/guilds/{gid}/features", self.set_feature),
            web.patch("/api/guilds/{gid}/bot-profile", self.set_bot_profile),
            web.post("/api/guilds/{gid}/bot-profile/avatar", self.set_bot_avatar),
            web.post("/api/guilds/{gid}/points", self.bulk_points),
            web.post("/api/guilds/{gid}/reset-server", self.reset_server),
            web.get("/api/guilds/{gid}/polls", self.list_polls),
            web.post("/api/guilds/{gid}/polls", self.create_poll),
            web.post("/api/guilds/{gid}/polls/{pid}/close", self.close_poll),
            web.delete("/api/guilds/{gid}/polls/{pid}", self.delete_poll),
            web.post("/api/guilds/{gid}/rank-roles", self.create_rank_roles),
            web.get("/api/guilds/{gid}/posts", self.list_posts),
            web.post("/api/guilds/{gid}/posts", self.save_post),
            web.get("/api/guilds/{gid}/posts/{pid}", self.get_post),
            web.put("/api/guilds/{gid}/posts/{pid}", self.save_post),
            web.delete("/api/guilds/{gid}/posts/{pid}", self.delete_post),
            web.post("/api/guilds/{gid}/posts/{pid}/send", self.send_post),
            web.post("/api/guilds/{gid}/uploads", self.upload_image),
            web.get("/api/guilds/{gid}/uploads/{key}", self.uploaded_image),
            web.delete("/api/guilds/{gid}/panels/{cid}", self.remove_panel),
            web.get("/api/guilds/{gid}/items", self.list_items),
            web.post("/api/guilds/{gid}/items", self.add_item),
            web.post("/api/guilds/{gid}/items/seed", self.seed_items),
            web.patch("/api/guilds/{gid}/items/{iid}", self.edit_item),
            web.get("/api/guilds/{gid}/items/{iid}/thumb.png", self.item_thumb),
            web.get("/api/guilds/{gid}/items/{iid}/preview.png", self.item_preview),
            web.get("/api/guilds/{gid}/overview", self.overview),
            web.get("/api/guilds/{gid}/members", self.list_members),
            web.get("/api/guilds/{gid}/members.csv", self.members_csv),
            web.get("/api/guilds/{gid}/members/{uid}", self.member_detail),
            web.get("/api/guilds/{gid}/members/{uid}/card.png", self.member_card),
            web.post("/api/guilds/{gid}/members/{uid}/set", self.member_set),
            web.post("/api/guilds/{gid}/members/{uid}/reset", self.member_reset),
            web.post("/api/guilds/{gid}/members/{uid}/achievements", self.member_grant),
            web.delete("/api/guilds/{gid}/members/{uid}/achievements/{aid}", self.member_revoke),
            web.post("/api/guilds/{gid}/members/{uid}/items", self.member_give_item),
            web.delete("/api/guilds/{gid}/members/{uid}/items/{iid}", self.member_remove_item),
            web.delete("/api/guilds/{gid}/members/{uid}/apex", self.member_unlink_apex),
            web.get("/api/guilds/{gid}/achievements", self.achievement_stats),
            web.get("/api/guilds/{gid}/logs", self.logs),
            web.get("/api/guilds/{gid}/antispam", self.get_antispam),
            web.put("/api/guilds/{gid}/antispam", self.set_antispam),
            web.post("/api/guilds/{gid}/antispam/test", self.test_antispam),
            web.get("/api/guilds/{gid}/twitch", self.get_twitch),
            web.put("/api/guilds/{gid}/twitch", self.set_twitch),
            web.post("/api/guilds/{gid}/twitch/test", self.test_twitch),
            web.delete("/api/guilds/{gid}/twitch/broadcaster", self.unlink_twitch_broadcaster),
            web.get("/api/guilds/{gid}/discord", self.discord_settings),
            web.patch("/api/guilds/{gid}/discord", self.set_discord_settings),
            web.post("/api/guilds/{gid}/discord/image", self.set_discord_image),
        ])
        app.router.add_static("/static/", STATIC_DIR)
        app.on_response_prepare.append(self._static_cache)
        # ファンサイト用のメンバーAPI（認証は SITE_API_SECRET。web/site_api.py）
        self.site = SiteAPI(bot)
        app.add_subapp(SITE_PREFIX, self.site.app)
        # マイページ用のAPI（サーバー管理の権限が無いメンバー。中身はサイト用と同じ。web/member_api.py）
        self.my = MemberAPI(bot)
        app.add_subapp(MY_PREFIX, self.my.app)
        self.card_cache = {}
        self.app = app

    @staticmethod
    async def _static_cache(request, response):
        """画面の部品（/static/ の JS・CSS など）は、毎回ブラウザに新しいか確かめさせる。
        BOT を Restart して画面を新しくしたのに、古い部品が使われ続けないようにする（変わっていなければ 304 で軽い）"""
        if request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"

    # ==========================================
    # 起動・停止
    # ==========================================
    async def start(self):
        self.runner = web.AppRunner(self.app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", self.port).start()
        print(f"[Dashboard] {self.base_url} （ポート {self.port}）で起動しました")

    async def stop(self):
        if self.runner:
            await self.runner.cleanup()

    # ==========================================
    # ログイン状態・権限のチェック
    # ==========================================
    @web.middleware
    async def guard(self, request: web.Request, handler):
        # ファンサイト用API（/api/site/v1/...）はログインではなく秘密の値で確かめる（SiteAPI.guard）
        # マイページ用API（/api/my/...）はここでログインを確かめ、本人は MemberAPI が request["user"] から決める
        if request.path.startswith("/api/") and not request.path.startswith(SITE_PREFIX + "/"):
            request["user"] = self.session_user(request)
            if not request["user"]:
                raise _http_error(401, "ログインしてください。")
            # 他のサイトから勝手に操作されないよう、書き換えは自分のサイトからの送信だけ受け付ける
            if request.method not in ("GET", "HEAD") and request.headers.get("Origin") != self.origin:
                raise _http_error(403, "不正なリクエストです。ページを開き直してください。")
        return await handler(request)

    @staticmethod
    def _sid_key(sid: str) -> str:
        """保存するのは Cookie の値そのものではなくハッシュ（ファイルを見られてもなりすませない）"""
        return hashlib.sha256(sid.encode()).hexdigest() if sid else ""

    @staticmethod
    def _load_sessions() -> dict:
        try:
            with open(SESSIONS_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        now = time.time()
        return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("expires", 0) > now and "user" in v}

    def _save_sessions(self):
        try:
            os.makedirs(os.path.dirname(SESSIONS_PATH) or ".", exist_ok=True)
            tmp = SESSIONS_PATH + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.sessions, f, ensure_ascii=False)
            os.replace(tmp, SESSIONS_PATH)
        except OSError as e:
            print(f"[Dashboard] ログイン情報を保存できませんでした: {e}")

    def session_user(self, request):
        session = self.sessions.get(self._sid_key(request.cookies.get(SESSION_COOKIE, "")))
        if not session or session["expires"] < time.time():
            return None
        return session["user"]

    def member_of(self, request, admin=False) -> tuple:
        """URLのサーバーと、そこでの自分（サーバー管理権限がなければ403）。
        admin=True はメンバーデータの書き換えなど、「管理者」権限が要る操作"""
        try:
            guild = self.bot.get_guild(int(request.match_info["gid"]))
        except ValueError:
            guild = None
        member = guild.get_member(int(request["user"]["id"])) if guild else None
        if not member or not member.guild_permissions.manage_guild:
            raise _http_error(403, "このサーバーを管理する権限がありません。")
        if admin and not member.guild_permissions.administrator:
            raise _http_error(403, "メンバーデータの変更は「管理者」権限を持つ人だけができます。")
        return guild, member

    def target_of(self, guild, request) -> discord.Member:
        try:
            target = guild.get_member(int(request.match_info["uid"]))
        except ValueError:
            target = None
        if not target or target.bot:
            raise _http_error(404, "メンバーが見つかりません（サーバーを抜けた可能性があります）。")
        return target

    def channel_of(self, guild, channel_id, kinds=(discord.TextChannel, discord.ForumChannel)):
        try:
            channel = guild.get_channel(int(channel_id))
        except (TypeError, ValueError):
            channel = None
        if not isinstance(channel, kinds):
            raise _http_error(400, "チャンネルを選んでください。")
        return channel

    async def log(self, guild, member, action, detail):
        await EconomyDB.log_admin(guild.id, member.id, None, action, f"{detail}（Web）")

    # ==========================================
    # ページ・ログイン
    # ==========================================
    def _page(self, *path) -> web.Response:
        """HTML を返す。リンクのプレビュー（og:image など）は絶対URLが要るので、__BASE__ をこのダッシュボードのURLにする"""
        with open(os.path.join(STATIC_DIR, *path), encoding="utf-8") as f:
            html = f.read().replace("__BASE__", html_escape(self.base_url, quote=True))
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})

    async def index(self, request):
        return self._page("index.html")

    async def my_page(self, request):
        """マイページ（サーバー管理の権限が無い人の画面。サイトのマイページと同じ見た目。web/static/me/）。
        ログインしていなくても HTML は返す（リンクのプレビュー用。データは /api/my/... がログインを確かめ、未ログインならログイン画面へ戻す）"""
        return self._page("me", "index.html")

    def _cookie(self, response, name, value, max_age):
        response.set_cookie(name, value, max_age=max_age, httponly=True, secure=self.secure, samesite="Lax", path="/")

    async def login(self, request):
        state = secrets.token_urlsafe(24)
        query = urlencode({
            "client_id": self.bot.application_id, "response_type": "code", "scope": "identify",
            "redirect_uri": f"{self.base_url}/callback", "state": state, "prompt": "none",
        })
        response = web.HTTPFound(f"https://discord.com/oauth2/authorize?{query}")
        self._cookie(response, STATE_COOKIE, state, 600)
        return response

    async def callback(self, request):
        code, state = request.query.get("code"), request.query.get("state")
        if not code or not state or state != request.cookies.get(STATE_COOKIE):
            raise web.HTTPFound("/?error=login")
        async with aiohttp.ClientSession() as http:
            token_res = await http.post(f"{DISCORD_API}/oauth2/token", data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": f"{self.base_url}/callback",
                "client_id": str(self.bot.application_id), "client_secret": self.client_secret,
            })
            if token_res.status != 200:
                print(f"[Dashboard] token error {token_res.status}: {await token_res.text()}")
                raise web.HTTPFound("/?error=login")
            access = (await token_res.json())["access_token"]
            user_res = await http.get(f"{DISCORD_API}/users/@me", headers={"Authorization": f"Bearer {access}"})
            user = await user_res.json()
        avatar = (f"https://cdn.discordapp.com/avatars/{user['id']}/{user['avatar']}.png?size=128" if user.get("avatar")
                  else "https://cdn.discordapp.com/embed/avatars/0.png")
        sid = secrets.token_urlsafe(32)
        self.sessions = {k: v for k, v in self.sessions.items() if v["expires"] > time.time()}  # 期限切れを掃除
        self.sessions[self._sid_key(sid)] = {"user": {"id": user["id"], "name": user.get("global_name") or user["username"], "avatar": avatar},
                              "expires": time.time() + SESSION_SECONDS}
        self._save_sessions()
        response = web.HTTPFound("/")
        self._cookie(response, SESSION_COOKIE, sid, SESSION_SECONDS)
        response.del_cookie(STATE_COOKIE, path="/")
        return response

    async def logout(self, request):
        if self.sessions.pop(self._sid_key(request.cookies.get(SESSION_COOKIE, "")), None):
            self._save_sessions()
        response = web.HTTPFound("/")
        response.del_cookie(SESSION_COOKIE, path="/")
        return response

    async def icon(self, request):
        key = request.match_info["key"]
        if key not in ICONS:
            raise web.HTTPNotFound()
        # 絵柄を変えたら（ICON_VERSION が変わったら）ブラウザに残っている古い画像を使わせない
        etag = f'"icon-{ICON_VERSION}"'
        headers = {"Cache-Control": "no-cache", "ETag": etag}
        if request.headers.get("If-None-Match") == etag:
            return web.Response(status=304, headers=headers)
        if key not in self.icon_cache:
            self.icon_cache[key] = await asyncio.to_thread(render_icon, key)
        return web.Response(body=self.icon_cache[key], content_type="image/png", headers=headers)

    async def card_image(self, request):
        """トランプの絵（マイページのブラックジャック。Discord の絵文字と同じ絵）"""
        key = f"card_{request.match_info['key']}"
        if key not in card_art.KEYS:
            raise web.HTTPNotFound()
        if key not in self.card_cache:
            self.card_cache[key] = await asyncio.to_thread(card_art.render_card, key)
        return web.Response(body=self.card_cache[key], content_type="image/png",
                            headers={"Cache-Control": "public, max-age=86400", "ETag": f'"card-{card_art.CARD_VERSION}"'})

    async def font(self, request):
        return web.FileResponse(config.DEFAULT_FONT_PATH, headers={"Cache-Control": "public, max-age=86400"})

    # ==========================================
    # API: 自分・サーバー設定
    # ==========================================
    async def me(self, request):
        user = request["user"]
        guilds = []
        for guild in self.bot.guilds:
            member = guild.get_member(int(user["id"]))
            if not member:
                continue
            # manage = サーバー管理の権限あり（今までの管理画面）。無い人はマイページ
            manage = member.guild_permissions.manage_guild
            guilds.append({"id": str(guild.id), "name": guild.name, "icon": guild.icon.url if guild.icon else None,
                           "admin": member.guild_permissions.administrator, "manage": manage,
                           "features": None if manage else {k: await features.is_on(guild.id, k) for k in features.FEATURES}})
        guilds.sort(key=lambda g: not g["manage"])  # 管理できるサーバーを先に
        return ok(user=user, guilds=guilds, kinds=config.ITEM_KINDS, brand=config.BRAND_NAME, icon_version=ICON_VERSION)

    async def guild_overview(self, request):
        guild, _ = self.member_of(request)
        me = guild.me
        channels = []
        for channel in sorted(guild.text_channels + list(guild.forums), key=lambda c: (c.category.position if c.category else -1, c.position)):
            perms = channel.permissions_for(me)
            channels.append({
                "id": str(channel.id), "name": channel.name, "category": channel.category.name if channel.category else "",
                "kind": "forum" if isinstance(channel, discord.ForumChannel) else "text",
                "ok": perms.view_channel and perms.send_messages,
            })
        settings = await EconomyDB.get_settings(guild.id)
        sticky = self.bot.get_cog("StickyCog")
        panels = [{"channel_id": str(cid), "label": label, "kind": sticky.panels[cid]["kind"]}
                  for cid, label in (sticky.panels_in(guild.id) if sticky else [])]

        def notify(target):
            cid = settings[f"{target}_channel_id"]
            return {"mode": settings[f"{target}_mode"], "channel_id": str(cid) if cid else None}
        return ok(
            guild={"id": str(guild.id), "name": guild.name, "icon": guild.icon.url if guild.icon else None,
                   "members": guild.member_count},
            channels=channels,
            notify={"levelup": notify("levelup"), "achievement": notify("achievement")},
            intro={"channel_id": str(settings["intro_forum_id"]) if settings["intro_forum_id"] else None},
            panels=panels,
            bot_settings=await self.bot_settings_json(guild),
            vct_notify=await self.vct_notify_json(guild),
            features=await features.states(guild.id),
            bot_profile=self.bot_profile_json(guild),
            resets=[{"key": k, "label": label} for k, (label, _) in RESET_PARTS.items()],
        )

    # ==========================================
    # API: 機能の ON/OFF・BOTの見た目（サーバーごと）
    # ==========================================
    async def set_feature(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        key = body.get("key")
        if key not in features.FEATURES or not isinstance(body.get("enabled"), bool):
            raise _http_error(400, "設定の内容が正しくありません。")
        await features.set_enabled(guild.id, key, body["enabled"])
        label = features.FEATURES[key].label
        state = "ON" if body["enabled"] else "OFF"
        await self.log(guild, member, "設定", f"機能「{label}」: {state}")
        return ok(features=await features.states(guild.id), message=f"「{label}」を {state} にしました。")

    def bot_profile_json(self, guild) -> dict:
        me = guild.me
        user = getattr(self.bot, "user", None)
        return {
            "name": me.display_name, "nick": getattr(me, "nick", None) or "",
            "default_name": (user.global_name or user.name) if user else me.display_name,
            "avatar": me.display_avatar.url, "custom_avatar": getattr(me, "guild_avatar", None) is not None,
            "default_avatar": user.display_avatar.url if user else me.display_avatar.url,
            "can_nick": getattr(me.guild_permissions, "change_nickname", False),
        }

    async def _edit_me(self, guild, member, **changes):
        try:
            return await guild.me.edit(**changes, reason=f"Webダッシュボードから変更（{member}）")
        except TypeError:  # discord.py が古い（2.7 より前）とアイコンを変えられない
            raise _http_error(400, "BOTの部品が古いため変更できません。Portainer で dalz-bot を Restart してから試してください。")
        except discord.Forbidden:
            if "nick" in changes:
                raise _http_error(400, "BOTに「ニックネームの変更」の権限がありません。Discordの「サーバー設定 → ロール」で、BOTのロールに付けてください。")
            raise _http_error(400, "Discordに変更を断られました。BOTの権限を確認してください。")
        except discord.HTTPException as err:
            raise _http_error(400, f"変更できませんでした（{err.text or err.status}）。少し時間をおいて試してください。")

    async def set_bot_profile(self, request):
        """このサーバーでのBOTの名前（ニックネーム）。空にすると元の名前に戻す"""
        guild, member = self.member_of(request)
        body = await request.json()
        nick = str(body.get("nick") or "").strip()
        if len(nick) > 32:
            raise _http_error(400, "名前は32文字までです。")
        await self._edit_me(guild, member, nick=nick or None)
        shown = nick or "元の名前"
        await self.log(guild, member, "BOTの見た目", f"名前: {shown}")
        return ok(bot_profile=self.bot_profile_json(guild), message=f"このサーバーでのBOTの名前を「{shown}」にしました。")

    async def set_bot_avatar(self, request):
        """このサーバーでのBOTのアイコン（remove=1 で元のアイコンに戻す）"""
        guild, member = self.member_of(request)
        form = await request.post()
        if form.get("remove") == "1":
            new = await self._edit_me(guild, member, avatar=None)
            await self.log(guild, member, "BOTの見た目", "アイコンを元に戻す")
            message = "BOTのアイコンを元に戻しました。"
        else:
            upload = form.get("file")
            if not isinstance(upload, web.FileField):
                raise _http_error(400, "画像を選んでください。")
            data = upload.file.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                raise _http_error(400, "画像は10MBまでです。")
            try:
                fmt = Image.open(BytesIO(data)).format
            except Exception:
                fmt = None
            if fmt not in ("PNG", "JPEG", "GIF"):
                raise _http_error(400, "PNG・JPEG・GIF の画像を選んでください。")
            new = await self._edit_me(guild, member, avatar=data)
            await self.log(guild, member, "BOTの見た目", "アイコンを変更")
            message = "このサーバーでのBOTのアイコンを変えました。"
        profile = self.bot_profile_json(guild)
        if new is not None:  # キャッシュの更新を待たずに、新しいアイコンを返す
            profile.update(avatar=new.display_avatar.url, custom_avatar=new.guild_avatar is not None)
        return ok(bot_profile=profile, message=message)

    # ==========================================
    # API: 投票
    # ==========================================
    def poll_cog(self):
        cog = self.bot.get_cog("PollCog")
        if not cog:
            raise _http_error(400, "投票の機能が読み込まれていません。")
        return cog

    async def poll_json(self, guild, poll) -> dict:
        counts, voters = await PL.counts(poll["id"])
        channel = guild.get_channel(poll["channel_id"]) if poll.get("channel_id") else None
        return {
            "id": poll["id"], "title": poll["title"], "description": poll["description"] or "",
            "status": poll["status"], "closes_at": poll["closes_at"], "max_choices": poll["max_choices"],
            "hide_results": poll["hide_results"], "created_at": poll["created_at"], "closed_at": poll["closed_at"],
            "created_by": user_brief(guild, poll["created_by"]) if poll["created_by"] else None,
            "channel": f"#{channel.name}" if channel else None,
            "url": f"https://discord.com/channels/{guild.id}/{poll['channel_id']}/{poll['message_id']}" if poll.get("message_id") else None,
            "voters": voters, "total": sum(counts.values()),
            "results": [{k: r[k] for k in ("label", "count", "ratio", "leader")} for r in PL.results(poll, counts)],
        }

    async def poll_of(self, guild, request) -> dict:
        try:
            poll = await PL.get(int(request.match_info["pid"]))
        except ValueError:
            poll = None
        if not poll or poll["guild_id"] != str(guild.id):
            raise _http_error(404, "その投票は見つかりません。")
        return poll

    async def list_polls(self, request):
        guild, _ = self.member_of(request)
        return ok(polls=[await self.poll_json(guild, p) for p in await PL.list_guild(guild.id)])

    async def create_poll(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        channel = self.channel_of(guild, body.get("channel_id"), (discord.TextChannel,))
        closes_at = body.get("closes_at")
        try:
            closes_at = int(closes_at) if closes_at not in (None, "") else None
        except (TypeError, ValueError):
            raise _http_error(400, "締め切りの日時が正しくありません。")
        options = body.get("options")
        if not isinstance(options, list):
            raise _http_error(400, "選択肢を入力してください。")
        try:
            poll = await self.poll_cog().create(guild, channel, member, title=body.get("title"), description=body.get("description"),
                                                options=options, max_choices=body.get("max_choices") or 1,
                                                closes_at=closes_at, hide_results=bool(body.get("hide_results")))
        except PL.PollError as err:
            raise _http_error(400, str(err))
        await self.log(guild, member, "投票", f"「{poll['title']}」を #{channel.name} に投稿")
        return ok(poll=await self.poll_json(guild, poll), message=f"投票を #{channel.name} に投稿しました。")

    async def close_poll(self, request):
        guild, member = self.member_of(request)
        poll = await self.poll_of(guild, request)
        if not await self.poll_cog().close_one(poll["id"]):
            raise _http_error(400, "この投票はもう締め切られています。")
        await self.log(guild, member, "投票", f"「{poll['title']}」を締め切り")
        return ok(poll=await self.poll_json(guild, await PL.get(poll["id"])), message="締め切りました。")

    async def delete_poll(self, request):
        guild, member = self.member_of(request)
        poll = await self.poll_of(guild, request)
        await self.poll_cog().delete_one(poll["id"])
        await self.log(guild, member, "投票", f"「{poll['title']}」を削除")
        return ok(message="投票を削除しました（パネルのメッセージも消しました）。")

    # ==========================================
    # API: FP・XP のまとめて操作・サーバー全員のリセット
    # ==========================================
    async def bulk_points(self, request):
        guild, admin = self.member_of(request, admin=True)
        body = await request.json()
        kind, mode, target = body.get("kind"), body.get("mode"), body.get("target")
        if kind not in member_admin.POINT_KINDS or mode not in member_admin.POINT_MODES or (kind == "xp" and mode == "set"):
            raise _http_error(400, "操作を選んでください。")
        try:
            amount = int(str(body.get("amount")).replace(",", ""))
        except ValueError:
            raise _http_error(400, "数字を入力してください。")
        if amount < (0 if mode == "set" else 1) or amount > member_admin.MAX_POINTS:
            raise _http_error(400, f"{'0' if mode == 'set' else '1'}〜{member_admin.MAX_POINTS:,} の数字を入力してください。")
        target_id = None
        if target == "all":
            targets, label = [m for m in guild.members if not m.bot], "全員"
        elif target == "role":
            try:
                role = guild.get_role(int(body.get("target_id")))
            except (TypeError, ValueError):
                role = None
            if role is None or role.is_default():
                raise _http_error(400, "ロールを選んでください。")
            targets, label = [m for m in role.members if not m.bot], f"ロール {role.name}"
        elif target == "member":
            try:
                one = guild.get_member(int(body.get("target_id")))
            except (TypeError, ValueError):
                one = None
            if one is None or one.bot:
                raise _http_error(404, "メンバーが見つかりません（サーバーを抜けた可能性があります）。")
            targets, label, target_id = [one], one.display_name, one.id
        else:
            raise _http_error(400, "対象を選んでください。")
        if not targets:
            raise _http_error(400, "対象のメンバーがいません。")
        detail = await member_admin.bulk_points(self.bot, guild, admin, targets, kind, mode, amount, label, target_id, via=VIA)
        return ok(message=f"{detail}しました。")

    async def reset_server(self, request):
        guild, admin = self.member_of(request, admin=True)
        body = await request.json()
        part = body.get("part")
        if part not in RESET_PARTS:
            raise _http_error(400, "リセットする項目を選んでください。")
        if str(body.get("confirm") or "").strip() != "リセット":
            raise _http_error(400, "確認のため「リセット」と入力してください。")
        detail = await member_admin.reset_server(guild, admin, part, via=VIA)
        return ok(message=f"サーバー全員の{detail}しました。")

    async def vct_notify_json(self, guild) -> dict | None:
        """VCT の自動お知らせ（ニュース・試合開始・試合結果）の投稿先。VCT の機能が無いときは None"""
        cog = self.bot.get_cog("VCTCog")
        if not cog:
            return None
        current = await cog.notify_settings(guild.id)
        out = {}
        for kind in VCT_NOTIFY_LABELS:
            channel_id, role_id = current.get(kind, (None, None))
            out[kind] = {
                "channel_id": str(channel_id) if channel_id else None,
                "role_id": str(role_id) if role_id else None,
                "found": guild.get_channel(channel_id) is not None if channel_id else None,
            }
        return out

    async def bot_settings_json(self, guild) -> dict:
        """BOTの設定の項目（ページごと）と、選べる候補"""
        values = await bot_settings.overrides(guild.id)

        def found(kind, value):
            if kind == "role":
                return guild.get_role(value) is not None
            if kind == "user":
                return guild.get_member(value) is not None
            ch = guild.get_channel(value)
            return ch is not None and isinstance(ch, discord.CategoryChannel) == (kind == "category")

        pages = [{"title": title, "items": [{
            "key": key, "label": bot_settings.SETTINGS[key].label, "kind": bot_settings.SETTINGS[key].kind,
            "value": str(values[key]) if key in values else None,
            "found": found(bot_settings.SETTINGS[key].kind, values[key]) if key in values else None,
        } for key in keys]} for title, keys in bot_settings.PAGES]
        roles = [{"id": str(r.id), "name": r.name, "color": str(r.color) if r.color.value else None}
                 for r in reversed(guild.roles) if not r.is_default() and not r.managed]
        categories = [{"id": str(c.id), "name": c.name} for c in guild.categories]
        staff = [{"id": str(m.id), "name": m.display_name} for m in guild.members
                 if not m.bot and m.guild_permissions.manage_guild]
        return {"pages": pages, "roles": roles, "categories": categories, "staff": staff}

    async def create_rank_roles(self, request):
        """ランクロール（game: valorant / apex）をまとめて作り、設定に入れる"""
        guild, member = self.member_of(request)
        try:
            game = (await request.json()).get("game") or "valorant"
        except ValueError:
            game = "valorant"
        if game not in rank_roles.GAMES:
            raise _http_error(400, "ゲームを選んでください。")
        if not guild.me.guild_permissions.manage_roles:
            raise _http_error(400, "BOTに「ロールの管理」権限がありません。サーバー設定のロールでBOTに付けてください。")
        try:
            r = await rank_roles.create_rank_roles(guild, reason=f"ダッシュボード（{member.display_name}）", game=game)
        except discord.Forbidden:
            raise _http_error(400, "ロールを作れませんでした。BOTのロールを、ほかのロールより上に移してください。")
        parts = [f"作成 {len(r['created'])}", f"既存を使用 {len(r['linked'])}", f"設定済み {len(r['kept'])}"]
        label = "Apexランクロール" if game == "apex" else "ランクロール"
        await self.log(guild, member, "設定", f"{label}をまとめて作成（" + "・".join(parts) + "）")
        return ok(result=r, message=f"{label}: " + "・".join(parts))

    async def set_bot_setting(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        key = body.get("key")
        setting = bot_settings.SETTINGS.get(key)
        if not setting:
            raise _http_error(400, "その項目はありません。")
        raw = body.get("value")
        if raw in (None, ""):
            await bot_settings.set_id(guild.id, key, None)
            await self.log(guild, member, "設定", f"{setting.label}: 未設定")
            return ok(message=f"{setting.label}を未設定にしました。")
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise _http_error(400, "選び直してください。")
        if setting.kind == "role":
            target = guild.get_role(value)
            name = f"@{target.name}" if target else None
        elif setting.kind == "user":
            target = guild.get_member(value)
            name = target.display_name if target else None
        else:
            target = guild.get_channel(value)
            if target is not None and isinstance(target, discord.CategoryChannel) != (setting.kind == "category"):
                target = None
            name = f"#{target.name}" if target else None
        if not name:
            raise _http_error(400, "このサーバーで見つかりません。選び直してください。")
        await bot_settings.set_id(guild.id, key, value)
        await self.log(guild, member, "設定", f"{setting.label}: {name}")
        return ok(message=f"{setting.label}を「{name}」にしました。")

    # ==========================================
    # API: 荒らし対策（economy/antispam.py・cogs/antispam.py）
    # ==========================================
    ANTISPAM_PERMS = (("manage_messages", "メッセージの管理", "メッセージを消す"),
                      ("moderate_members", "メンバーをタイムアウト", "タイムアウト"),
                      ("kick_members", "メンバーをキック", "キック"),
                      ("ban_members", "メンバーをBAN", "BAN"))

    @staticmethod
    def _antispam_uses(settings) -> set[str]:
        """設定で使っている対処（ON のルールだけ）"""
        uses = set()
        for key, rule in settings["rules"].items():
            if rule["on"]:
                uses.add(rule["action"])
                if rule.get("delete"):
                    uses.add("delete")
        if settings["escalation"]["on"]:
            uses.add(settings["escalation"]["action"])
        return uses

    def _antispam_perms(self, guild, settings) -> list[dict]:
        need = {"manage_messages": "delete", "moderate_members": "timeout", "kick_members": "kick", "ban_members": "ban"}
        mine = guild.me.guild_permissions
        return [{"key": key, "label": label, "for": what, "ok": bool(getattr(mine, key, False)),
                 "needed": need[key] in self._antispam_uses(settings)} for key, label, what in self.ANTISPAM_PERMS]

    async def _antispam_json(self, guild) -> dict:
        settings = await antispam.get(guild.id)
        events = []
        for e in await antispam.events(guild.id):
            user = guild.get_member(int(e["user_id"])) if e["user_id"].isdigit() and e["user_id"] != "0" else None
            channel = guild.get_channel_or_thread(int(e["channel_id"])) if e["channel_id"] else None
            events.append({
                "at": e["created_at"], "rule": e["rule"], "label": antispam.rule_label(e["rule"]),
                "user_id": e["user_id"] if e["user_id"] != "0" else None,
                "user": user.display_name if user else e["user_name"] or None,
                "avatar": user.display_avatar.url if user else None,
                "channel": f"#{channel.name}" if channel else None,
                "action": e["action"], "detail": e["detail"],
            })
        return {"settings": settings, "meta": antispam.meta(), "events": events,
                "perms": self._antispam_perms(guild, settings),
                "bot_role": guild.me.top_role.name if getattr(guild.me, "top_role", None) else None}

    async def get_antispam(self, request):
        guild, _ = self.member_of(request)
        return ok(**await self._antispam_json(guild))

    async def set_antispam(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        settings = antispam.normalize(body.get("settings"))
        if settings["log_channel"]:
            log = guild.get_channel(int(settings["log_channel"]))
            if not isinstance(log, discord.TextChannel):
                raise _http_error(400, "ログを送るチャンネルが見つかりません。選び直してください。")
            perms = log.permissions_for(guild.me)
            if not (perms.view_channel and perms.send_messages and perms.embed_links):
                raise _http_error(400, f"BOTが #{log.name} に投稿できません。チャンネルの権限で「メッセージを送信」と「埋め込みリンク」を許可してください。")
        settings["exempt_roles"] = [r for r in settings["exempt_roles"] if guild.get_role(int(r))]
        settings["exempt_channels"] = [c for c in settings["exempt_channels"] if guild.get_channel(int(c))]
        # キック・BAN を自動でさせる設定は、自分もその権限を持っている人だけが保存できる
        uses, mine = self._antispam_uses(settings), member.guild_permissions
        if "ban" in uses and not (mine.administrator or getattr(mine, "ban_members", False)):
            raise _http_error(403, "BAN を使う設定は、「メンバーをBAN」の権限を持つ人だけが保存できます。")
        if "kick" in uses and not (mine.administrator or getattr(mine, "kick_members", False)):
            raise _http_error(403, "キックを使う設定は、「メンバーをキック」の権限を持つ人だけが保存できます。")
        before = await antispam.get(guild.id)
        await antispam.save(guild.id, settings)
        on = [antispam.rule_label(k) for k, r in settings["rules"].items() if r["on"]]
        state = "有効" if settings["enabled"] else "無効"
        await self.log(guild, member, "設定", f"荒らし対策: {state}（ON のルール: {'・'.join(on) or 'なし'}）")
        message = "荒らし対策の設定を保存しました。"
        if settings["enabled"] != before["enabled"]:
            message = f"荒らし対策を{state}にしました。"
        result = await self._antispam_json(guild)
        missing = [p["label"] for p in result["perms"] if p["needed"] and not p["ok"]]
        note = f"BOTに「{'」「'.join(missing)}」の権限がありません。サーバー設定のロールで付けてください。" if settings["enabled"] and missing else None
        return ok(message=message, note=note, **result)

    async def test_antispam(self, request):
        """ログのチャンネルに、試しのお知らせを1件送る"""
        guild, member = self.member_of(request)
        settings = await antispam.get(guild.id)
        log = guild.get_channel(int(settings["log_channel"])) if settings["log_channel"] else None
        if not isinstance(log, discord.TextChannel):
            raise _http_error(400, "先にログを送るチャンネルを選んで保存してください。")
        embed = discord.Embed(description="### 荒らし対策: テスト\nダッシュボードからの試しの送信です。"
                                          "荒らしを見つけて対処すると、ここにお知らせが届きます。", color=0xFF4655)
        try:
            await log.send(embed=embed)
        except discord.HTTPException as err:
            raise _http_error(400, f"送れませんでした（{err.text or err.status}）。BOTの権限を確認してください。")
        await self.log(guild, member, "設定", f"荒らし対策のログを試しに送信: #{log.name}")
        return ok(message=f"#{log.name} に試しのお知らせを送りました。")

    # ==========================================
    # API: Twitch の配信通知（economy/twitch_notify.py・cogs/twitch_notify.py）
    # ==========================================
    def _twitch_cog(self):
        return self.bot.get_cog("TwitchNotifyCog")

    async def _twitch_json(self, guild) -> dict:
        settings = await TN.get(guild.id)
        states = await TN.states(guild.id)
        cog = self._twitch_cog()
        api = cog.api if cog else TN.TwitchAPI()
        streamers = []
        for login in settings["streamers"]:
            st = states.get(login) or {}
            live = bool(st.get("message_id") and not st.get("ended_at"))
            user = (cog.user_cache.get(login) or (0, {}))[1] if cog else {}
            streamers.append({"login": login, "name": user.get("display_name") or login, "icon": user.get("profile_image_url"),
                              "live": live, "title": st.get("title") if live else None,
                              "started_at": st.get("started_at") if live else None})
        link = await TN.get_broadcaster(guild.id)
        broadcaster = {"login": link["login"], "name": link.get("name") or link["login"]} if link else None
        return {"settings": settings, "streamers": streamers, "default_message": TN.DEFAULT_MESSAGE,
                "broadcaster": broadcaster, "redirect_url": f"{self.base_url}/twitch/callback",
                "max": TN.STREAMERS_MAX, "poll_minutes": 2,
                "api": {"ok": api.enabled, "secret": bool(api.secret), "error": cog.last_error if cog else None}}

    async def get_twitch(self, request):
        guild, _ = self.member_of(request)
        return ok(**await self._twitch_json(guild))

    async def set_twitch(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        raw = body.get("settings") if isinstance(body.get("settings"), dict) else {}
        bad = TN.invalid_names(raw.get("streamers"))
        settings = TN.normalize(raw)
        if settings["channel"]:
            ch = guild.get_channel(int(settings["channel"]))
            if not isinstance(ch, discord.TextChannel):
                raise _http_error(400, "通知を送るチャンネルが見つかりません。選び直してください。")
            perms = ch.permissions_for(guild.me)
            if not (perms.view_channel and perms.send_messages and perms.embed_links):
                raise _http_error(400, f"BOTが #{ch.name} に投稿できません。チャンネルの権限で「メッセージを送信」と「埋め込みリンク」を許可してください。")
        elif settings["enabled"]:
            raise _http_error(400, "通知を送るチャンネルを選んでください。")
        if settings["role"] and not guild.get_role(int(settings["role"])):
            settings["role"] = None
        notes = []
        if bad:
            notes.append(f"読めない名前を外しました: {'、'.join(bad[:5])}")
        cog = self._twitch_cog()
        if cog and cog.api.enabled and settings["streamers"]:
            try:
                found = await cog.api.users(settings["streamers"])
                now = time.time()
                for login, user in found.items():
                    cog.user_cache[login] = (now, user)
                missing = [l for l in settings["streamers"] if l not in found]
                if missing:
                    notes.append(f"Twitch に見つからない名前があります: {'、'.join(missing[:5])}（つづりを確認してください）")
            except TN.TwitchError as err:
                notes.append(str(err))
        await TN.save(guild.id, settings)
        state = "有効" if settings["enabled"] else "無効"
        await self.log(guild, member, "設定", f"Twitch 通知: {state}（配信者 {len(settings['streamers'])}人）")
        return ok(message="Twitch 通知の設定を保存しました。", note=" ".join(notes) or None, **await self._twitch_json(guild))

    def _manager_guild(self, request, gid):
        """/twitch/… はページなので、ログインと管理の権限をここで確かめる"""
        user = self.session_user(request)
        guild = self.bot.get_guild(int(gid)) if str(gid).isdigit() else None
        member = guild.get_member(int(user["id"])) if guild and user else None
        if not member or not member.guild_permissions.manage_guild:
            raise web.HTTPFound("/")
        return guild, member

    async def twitch_connect(self, request):
        """配信者本人の Twitch と連携する（Twitch の許可の画面へ）"""
        guild, _ = self._manager_guild(request, request.query.get("guild", ""))
        cog = self.bot.get_cog("TwitchManager")
        if not cog or not (cog.api.client_id and cog.api.secret):
            raise web.HTTPFound(f"/?twitch=nokey#/{guild.id}/twitch")
        state = f"{guild.id}.{secrets.token_urlsafe(24)}"
        response = web.HTTPFound(TN.authorize_url(cog.api.client_id, f"{self.base_url}/twitch/callback", state))
        self._cookie(response, TWITCH_STATE_COOKIE, state, 600)
        return response

    async def twitch_callback(self, request):
        state = request.query.get("state", "")
        gid = state.split(".", 1)[0]
        if not state or state != request.cookies.get(TWITCH_STATE_COOKIE):
            raise web.HTTPFound("/")
        guild, member = self._manager_guild(request, gid)
        back = f"#/{guild.id}/twitch"
        response = None
        code = request.query.get("code")
        cog = self.bot.get_cog("TwitchManager")
        if not code or not cog:
            response = web.HTTPFound(f"/?twitch=cancel{back}")
        else:
            try:
                row = await cog.broadcaster.link(guild.id, code, f"{self.base_url}/twitch/callback", member.id, time.time())
                await self.log(guild, member, "設定", f"Twitch の配信者を連携: {row['login']}")
                response = web.HTTPFound(f"/?twitch=ok{back}")
            except TN.TwitchError as err:
                print(f"[Dashboard] Twitch の連携に失敗: {err}")
                response = web.HTTPFound(f"/?twitch=error{back}")
        response.del_cookie(TWITCH_STATE_COOKIE, path="/")
        return response

    async def unlink_twitch_broadcaster(self, request):
        guild, member = self.member_of(request)
        if await TN.delete_broadcaster(guild.id):
            await self.log(guild, member, "設定", "Twitch の配信者の連携を解除")
        return ok(message="配信者の Twitch の連携を解除しました。", **await self._twitch_json(guild))

    async def test_twitch(self, request):
        guild, member = self.member_of(request)
        cog = self._twitch_cog()
        if not cog or not cog.api.enabled:
            raise _http_error(400, "Twitch のキーが設定されていません。運営者に TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET を入れてもらってください。")
        try:
            channel = await cog.send_test(guild, await TN.get(guild.id))
        except TN.TwitchError as err:
            raise _http_error(400, str(err))
        except discord.HTTPException as err:
            raise _http_error(400, f"送れませんでした（{err.text or err.status}）。BOTの権限を確認してください。")
        await self.log(guild, member, "設定", f"Twitch 通知を試しに送信: #{channel.name}")
        return ok(message=f"#{channel.name} に通知の見本を送りました。")

    async def set_notify(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        target, mode = body.get("target"), body.get("mode")
        if target not in ("levelup", "achievement") or mode not in NOTIFY_MODES:
            raise _http_error(400, "設定の内容が正しくありません。")
        channel = self.channel_of(guild, body.get("channel_id"), (discord.TextChannel,)) if mode == "channel" else None
        await EconomyDB.set_notify_mode(guild.id, target, mode, channel.id if channel else None)
        label = {"levelup": "レベルアップ通知", "achievement": "実績解除の通知"}[target]
        where = {"same": "達成したチャンネル", "off": "通知しない"}.get(mode) or f"#{channel.name}"
        await self.log(guild, member, "設定", f"{label}: {where}")
        return ok(message=f"{label}を「{where}」にしました。")

    def vct_cog(self):
        cog = self.bot.get_cog("VCTCog")
        if not cog:
            raise _http_error(400, "VCT の機能が読み込まれていません。")
        return cog

    async def set_vct_notify(self, request):
        """VCT の自動お知らせの投稿先を決める（channel_id が空なら止める）"""
        guild, member = self.member_of(request)
        body = await request.json()
        kind = body.get("kind")
        if kind not in VCT_NOTIFY_LABELS:
            raise _http_error(400, "お知らせの種類が正しくありません。")
        label = VCT_NOTIFY_LABELS[kind]
        cog = self.vct_cog()
        if not body.get("channel_id"):
            await cog.set_notify_target(guild.id, kind, None)
            await self.log(guild, member, "設定", f"VCT の{label}のお知らせ: 止める")
            return ok(message=f"{label}のお知らせを止めました。")
        channel = self.channel_of(guild, body.get("channel_id"), (discord.TextChannel,))
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            raise _http_error(400, f"BOTが #{channel.name} に投稿できません。チャンネルの権限で「メッセージを送信」と「埋め込みリンク」を許可してください。")
        role = None
        if body.get("role_id"):
            try:
                role = guild.get_role(int(body["role_id"]))
            except (TypeError, ValueError):
                role = None
            if role is None:
                raise _http_error(400, "メンションするロールが見つかりません。選び直してください。")
        await cog.set_notify_target(guild.id, kind, channel.id, role.id if role else None)
        mention = f"（@{role.name} をメンション）" if role else ""
        await self.log(guild, member, "設定", f"VCT の{label}のお知らせ: #{channel.name}{mention}")
        return ok(message=f"{label}のお知らせを #{channel.name} に投稿します{mention}。")

    async def test_vct_notify(self, request):
        """設定したニュースのチャンネルに、いちばん新しいニュースを1件送ってみる"""
        guild, member = self.member_of(request)
        cog = self.vct_cog()
        target = (await cog.notify_settings(guild.id)).get("news")
        channel = guild.get_channel(target[0]) if target else None
        if not isinstance(channel, discord.TextChannel):
            raise _http_error(400, "先にニュースのチャンネルを設定して保存してください。")
        try:
            title = await cog.send_latest_news(channel, target[1])
        except discord.HTTPException as err:
            raise _http_error(400, f"送れませんでした（{err.text or err.status}）。BOTの権限を確認してください。")
        if title is None:
            raise _http_error(400, "VCT FAN のニュースを読み込めませんでした。少し時間をおいて試してください。")
        await self.log(guild, member, "設定", f"VCT のニュースを試しに送信: #{channel.name}")
        return ok(message=f"#{channel.name} に「{title}」を送りました。")

    async def set_intro(self, request):
        guild, member = self.member_of(request)
        channel = self.channel_of(guild, (await request.json()).get("channel_id"))
        cog = self.bot.get_cog("IntroCog")
        if not cog:
            raise _http_error(400, "自己紹介機能が読み込まれていません。")
        success, message = await cog.setup_channel(channel)
        await self.log(guild, member, "設定", f"自己紹介チャンネル: #{channel.name}")
        if not success:
            raise _http_error(400, message)
        return ok(message=message)

    async def add_panel(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        kind = body.get("kind")
        if kind not in PANEL_KINDS or kind not in PANELS:
            raise _http_error(400, "このパネルは置けません。")
        channel = self.channel_of(guild, body.get("channel_id"), (discord.TextChannel,))
        sticky = self.bot.get_cog("StickyCog")
        try:
            await sticky.pin(channel, kind)
        except discord.HTTPException as err:
            raise _http_error(400, f"パネルを送れませんでした（{err.text or err.status}）。BOTの権限を確認してください。")
        label = PANELS[kind][0]
        await self.log(guild, member, "設定", f"{label}を #{channel.name} にピン止め")
        return ok(message=f"{label}を #{channel.name} にピン止めしました。")

    async def remove_panel(self, request):
        guild, member = self.member_of(request)
        sticky = self.bot.get_cog("StickyCog")
        cid = int(request.match_info["cid"])
        panel = sticky.panels.get(cid) if sticky else None
        if not panel or str(panel["guild_id"]) != str(guild.id):
            raise _http_error(404, "そのパネルは見つかりません。")
        await sticky.unpin(cid)
        await self.log(guild, member, "設定", f"{PANELS.get(panel['kind'], (panel['kind'],))[0]}のピン止めを解除")
        return ok(message="ピン止めを解除しました。")

    # ==========================================
    # API: メッセージ作成（埋め込み / コンポーネントV2）
    # ==========================================
    def post_json(self, guild, post: dict, full=False) -> dict:
        data = {
            "id": post["id"], "name": post["name"], "mode": post["mode"], "summary": compose.summary(post["doc"]),
            "channel_id": post["channel_id"], "message_id": post["message_id"], "updated_at": post["updated_at"],
            "sent_at": post["sent_at"], "as_user": bool(post["webhook_id"]),
            "link": (f"https://discord.com/channels/{guild.id}/{post['channel_id']}/{post['message_id']}"
                     if post["message_id"] else None),
        }
        if full:
            data["doc"] = post["doc"]
        return data

    async def _post(self, guild, request) -> dict:
        try:
            post = await compose.get_post(guild.id, int(request.match_info["pid"]))
        except ValueError:
            post = None
        if not post:
            raise _http_error(404, "メッセージが見つかりません。")
        return post

    async def list_posts(self, request):
        guild, _ = self.member_of(request)
        return ok(posts=[self.post_json(guild, p) for p in await compose.list_posts(guild.id)])

    async def get_post(self, request):
        guild, _ = self.member_of(request)
        return ok(post=self.post_json(guild, await self._post(guild, request), full=True))

    async def save_post(self, request):
        guild, member = self.member_of(request)
        body = await request.json()
        try:
            doc = compose.normalize(body.get("doc"))
        except compose.ComposeError as err:
            raise _http_error(400, str(err))
        name = (body.get("name") or "").strip()[:50] or compose.summary(doc) or "無題"
        post_id = None
        if "pid" in request.match_info:
            post_id = (await self._post(guild, request))["id"]
        post_id = await compose.save_post(guild.id, post_id, name, doc, member.id)
        return ok(post=self.post_json(guild, await compose.get_post(guild.id, post_id), full=True), message="保存しました。")

    async def delete_post(self, request):
        guild, member = self.member_of(request)
        post = await self._post(guild, request)
        removed = False
        if request.query.get("message") == "1" and post["message_id"]:
            channel = guild.get_channel(int(post["channel_id"]))
            try:
                if post["webhook_id"] and channel:
                    hook = await self._webhook(channel, int(post["webhook_id"]))
                    if hook:
                        await self.bot.http.request(discord.http.Route(
                            "DELETE", f"/webhooks/{hook.id}/{hook.token}/messages/{post['message_id']}"))
                        removed = True
                else:
                    await self.bot.http.delete_message(post["channel_id"], post["message_id"])
                    removed = True
            except discord.NotFound:
                removed = True
            except discord.HTTPException as err:
                raise _http_error(400, f"Discordのメッセージを消せませんでした（{err.text or err.status}）。")
        await compose.delete_post(guild.id, post["id"])
        await self.log(guild, member, "投稿", f"「{post['name']}」を削除" + ("（Discordのメッセージも削除）" if removed else ""))
        return ok(message="削除しました。" + ("Discordのメッセージも消しました。" if removed else ""))

    async def upload_image(self, request):
        guild, _ = self.member_of(request)
        form = await request.post()
        upload = form.get("file")
        if not isinstance(upload, web.FileField):
            raise _http_error(400, "画像を選んでください。")
        data = upload.file.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise _http_error(400, "画像は8MBまでです。")
        try:
            fmt = Image.open(BytesIO(data)).format
        except Exception:
            fmt = None
        ext = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}.get(fmt)
        if not ext:
            raise _http_error(400, "PNG・JPEG・GIF・WebP の画像を選んでください。")
        key = f"{hashlib.sha256(data).hexdigest()[:16]}.{ext}"
        path = compose.upload_path(guild.id, key)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        return ok(ref=f"upload:{key}", url=f"/api/guilds/{guild.id}/uploads/{key}")

    async def uploaded_image(self, request):
        guild, _ = self.member_of(request)
        key = request.match_info["key"]
        if not compose.UPLOAD_RE.match(f"upload:{key}"):
            raise web.HTTPNotFound()
        path = compose.upload_path(guild.id, key)
        if not os.path.exists(path):
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    async def _webhook(self, channel, webhook_id=None, create=False):
        """「自分の名前で送る」ときのWebhook（BOTが作ったもの）"""
        hooks = await channel.webhooks()
        for hook in hooks:
            if hook.token and (hook.id == webhook_id if webhook_id else hook.name == "DALZ Announcer"):
                return hook
        return await channel.create_webhook(name="DALZ Announcer") if create else None

    def _check_roles(self, guild, member, doc):
        for rid in compose.role_ids(doc):
            role = guild.get_role(int(rid))
            if not role or role.is_default() or role.managed:
                raise _http_error(400, "付け外しするロールが見つかりません。選び直してください。")
            if role >= guild.me.top_role:
                raise _http_error(400, f"@{role.name} はBOTより上のロールなので付けられません。サーバー設定でBOTのロールを上に動かしてください。")
            if member.id != guild.owner_id and role >= member.top_role:
                raise _http_error(400, f"@{role.name} はあなたより上のロールなので、ボタンにできません。")

    async def send_post(self, request):
        guild, member = self.member_of(request)
        post = await self._post(guild, request)
        body = await request.json()
        channel = self.channel_of(guild, body.get("channel_id"), (discord.TextChannel,))
        as_user = bool(body.get("as_user"))
        doc = post["doc"]
        mine, bots = channel.permissions_for(member), channel.permissions_for(guild.me)
        if not (mine.view_channel and mine.send_messages):
            raise _http_error(403, f"あなたは #{channel.name} に投稿できません。")
        if not (bots.view_channel and bots.send_messages and bots.embed_links and bots.attach_files):
            raise _http_error(400, f"BOTが #{channel.name} に投稿できません（メッセージの送信・埋め込みリンク・ファイル添付の権限が必要です）。")
        self._check_roles(guild, member, doc)

        payload, uploads = compose.build_payload(doc, post["id"])
        payload["allowed_mentions"] = {"parse": ["users", "roles"] + (["everyone"] if mine.mention_everyone else [])}
        files = []
        for key in uploads:
            path = compose.upload_path(guild.id, key)
            if not os.path.exists(path):
                raise _http_error(400, "上げた画像が見つかりません。画像を上げ直してください。")
            files.append(discord.File(path, filename=key))
        payload["attachments"] = [{"id": i, "filename": f.filename} for i, f in enumerate(files)]

        # 同じチャンネル・同じ形式で送ったことがあれば、そのメッセージを書き換える
        edit = bool(post["message_id"] and post["channel_id"] == str(channel.id) and post["sent_mode"] == doc["mode"])
        hook = None
        try:
            if edit and post["webhook_id"]:
                hook = await self._webhook(channel, int(post["webhook_id"]))
                if not hook:
                    edit = False
            if not edit and as_user:
                if not bots.manage_webhooks:
                    raise _http_error(400, "自分の名前で送るには、BOTに「ウェブフックの管理」権限が必要です。")
                hook = await self._webhook(channel, create=True)
                payload["username"] = member.display_name[:80]
                payload["avatar_url"] = member.display_avatar.url
            elif not edit:
                hook = None
            route = self._route(channel, hook, post["message_id"] if edit else None)
            try:
                result = await self._request(route, payload, files)
            except discord.NotFound:
                if not edit:
                    raise
                # 書き換えるはずのメッセージが消されていたら、新しく送る
                edit = False
                for f in files:
                    f.reset()
                if hook and not as_user:
                    hook = None
                if hook:
                    payload["username"] = member.display_name[:80]
                    payload["avatar_url"] = member.display_avatar.url
                result = await self._request(self._route(channel, hook, None), payload, files)
        except discord.HTTPException as err:
            raise _http_error(400, f"送れませんでした（{err.text or err.status}）。")
        finally:
            for f in files:
                f.close()

        message_id = result["id"] if isinstance(result, dict) else post["message_id"]
        await compose.mark_sent(guild.id, post["id"], channel.id, message_id, doc["mode"], hook.id if hook else None)
        link = f"https://discord.com/channels/{guild.id}/{channel.id}/{message_id}"
        await self.log(guild, member, "投稿", f"「{post['name']}」を #{channel.name} に{'更新' if edit else '送信'}")
        return ok(message=f"#{channel.name} のメッセージを更新しました。" if edit else f"#{channel.name} に送りました。",
                  link=link, edited=edit, post=self.post_json(guild, await compose.get_post(guild.id, post["id"]), full=True))

    @staticmethod
    def _route(channel, hook, message_id):
        Route = discord.http.Route
        if hook:
            path = f"/webhooks/{hook.id}/{hook.token}"
            if message_id:
                return Route("PATCH", f"{path}/messages/{message_id}?with_components=true")
            return Route("POST", f"{path}?wait=true&with_components=true")
        if message_id:
            return Route("PATCH", "/channels/{channel_id}/messages/{message_id}", channel_id=channel.id, message_id=message_id)
        return Route("POST", "/channels/{channel_id}/messages", channel_id=channel.id)

    async def _request(self, route, payload, files):
        body = dict(payload)
        if route.method == "PATCH":
            body.pop("username", None)
            body.pop("avatar_url", None)
        if not files:
            return await self.bot.http.request(route, json=body)
        form = [{"name": "payload_json", "value": json.dumps(body, ensure_ascii=False)}]
        for i, f in enumerate(files):
            form.append({"name": f"files[{i}]", "value": f.fp, "filename": f.filename, "content_type": "application/octet-stream"})
        return await self.bot.http.request(route, form=form, files=files)

    # ==========================================
    # API: ショップ
    # ==========================================
    async def list_items(self, request):
        guild, _ = self.member_of(request)
        items = await EconomyDB.list_items(guild.id, active_only=False)
        return ok(items=[item_json(guild.id, i) for i in items])

    async def _item(self, guild, request):
        try:
            item = await EconomyDB.get_item(guild.id, int(request.match_info["iid"]))
        except ValueError:
            item = None
        if not item:
            raise _http_error(404, "商品が見つかりません。")
        return item

    @staticmethod
    def _validate(name, price, description, kind):
        name = (name or "").strip()
        limit = 30 if kind == "title" else 50
        if not 1 <= len(name) <= limit:
            raise _http_error(400, f"名前は1〜{limit}文字で入力してください。")
        try:
            price = int(price)
        except (TypeError, ValueError):
            raise _http_error(400, "価格は数字で入力してください。")
        if price < 0:
            raise _http_error(400, "価格は0以上にしてください。")
        description = (description or "").strip() or None
        if description and len(description) > 80:
            raise _http_error(400, "説明は80文字までです。")
        return name, price, description

    async def add_item(self, request):
        guild, member = self.member_of(request)
        form = await request.post()
        kind = form.get("kind")
        if kind not in config.ITEM_KINDS:
            raise _http_error(400, "種類を選んでください。")
        name, price, description = self._validate(form.get("name"), form.get("price"), form.get("description"), kind)
        upload = form.get("file")
        note = None
        try:
            if kind in ("background", "font"):
                if not isinstance(upload, web.FileField):
                    raise _http_error(400, "ファイルを選んでください。")
                data = upload.file.read()
                if kind == "background":
                    item_id = await shop_admin.add_background(guild.id, name, price, description, data)
                else:
                    item_id, has_japanese = await shop_admin.add_font(guild.id, name, price, description, upload.filename, data)
                    if not has_japanese:
                        note = "このフォントは日本語を含まないため、日本語部分はデフォルトフォントで表示されます。"
            elif kind == "title":
                item_id = await shop_admin.add_title(guild.id, name, price, description)
            else:
                item_id = await shop_admin.add_color(guild.id, name, price, description, form.get("color"))
        except shop_admin.ShopError as err:
            raise _http_error(400, str(err))
        await self.log(guild, member, "ショップ", f"{config.ITEM_KINDS[kind]}「{name}」を登録")
        item = await EconomyDB.get_item(guild.id, item_id)
        return ok(item=item_json(guild.id, item), message=f"「{name}」を登録しました。", note=note)

    async def seed_items(self, request):
        guild, member = self.member_of(request)
        added = await shop_admin.seed_starter_items(guild.id)
        await self.log(guild, member, "ショップ", f"スターター商品を{added}個登録")
        return ok(message=f"スターター商品を {added} 個登録しました。" if added else "スターター商品はすべて登録済みです。")

    async def edit_item(self, request):
        guild, member = self.member_of(request)
        item = await self._item(guild, request)
        body = await request.json()
        name, price, description = self._validate(body.get("name", item["name"]), body.get("price", item["price"]),
                                                  body.get("description", item["description"]), item["kind"])
        fields = {"name": name, "price": price, "description": description or "", "active": int(bool(body.get("active", item["active"])))}
        if item["kind"] == "title":
            fields["value"] = name
        elif item["kind"] == "color" and body.get("value"):
            try:
                fields["value"] = shop_admin.normalize_color(body["value"])
            except shop_admin.ShopError as err:
                raise _http_error(400, str(err))
        await EconomyDB.update_item(guild.id, item["id"], **fields)
        await self.log(guild, member, "ショップ", f"#{item['id']}「{name}」を編集")
        return ok(item=item_json(guild.id, await EconomyDB.get_item(guild.id, item["id"])), message=f"「{name}」を保存しました。")

    async def item_thumb(self, request):
        guild, _ = self.member_of(request)
        item = await self._item(guild, request)
        path = item.get("asset_path")
        if item["kind"] not in ("background", "font") or not path or not os.path.exists(path):
            raise web.HTTPNotFound()
        key = (item["id"], os.path.getmtime(path))
        if key not in self.thumb_cache:
            self.thumb_cache[key] = await asyncio.to_thread(render_thumb, item["kind"], path)
        return web.Response(body=self.thumb_cache[key], content_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    async def item_preview(self, request):
        """管理者自身のプロフィールカードで、この商品を試着した画像"""
        guild, member = self.member_of(request)
        item = await self._item(guild, request)
        image = await build_profile_card(member, preview={item["kind"]: item})
        return web.Response(body=image.getvalue(), content_type="image/png", headers={"Cache-Control": "no-store"})


    # ==========================================
    # API: ホーム（サーバーの概要）
    # ==========================================
    async def overview(self, request):
        guild, _ = self.member_of(request)
        rows = {r["user_id"]: r for r in await EconomyDB.list_members(guild.id)}
        people = [member_json(m, rows.get(str(m.id))) for m in guild.members if not m.bot]
        active = [p for p in people if p["xp"] > 0]
        buckets = [("Lv.1〜4", 1, 4), ("Lv.5〜9", 5, 9), ("Lv.10〜19", 10, 19), ("Lv.20〜29", 20, 29), ("Lv.30〜", 30, 10 ** 9)]
        items = await EconomyDB.list_items(guild.id, active_only=True)
        created = getattr(guild, "created_at", None)
        return ok(
            stats={
                "members": len(people), "active": len(active),
                "dp_total": sum(p["dp"] for p in people), "messages": sum(p["messages"] for p in people),
                "vc_hours": sum(p["vc_seconds"] for p in people) // 3600,
                "achievements": sum(p["achievements"] for p in people), "items": len(items),
            },
            guild={
                "created_at": created.isoformat() if created else None,
                "boost_tier": getattr(guild, "premium_tier", 0) or 0,
                "boosts": getattr(guild, "premium_subscription_count", 0) or 0,
                "channels": len(getattr(guild, "channels", []) or []),
                "roles": max(0, len(getattr(guild, "roles", []) or []) - 1),  # @everyone を除く
            },
            top=sorted(active, key=lambda p: -p["xp"])[:5],
            rich=sorted([p for p in people if p["dp"] > 0], key=lambda p: -p["dp"])[:5],
            newest=sorted([p for p in people if p["joined_at"]], key=lambda p: p["joined_at"], reverse=True)[:5],
            levels=[{"label": label, "count": sum(lo <= p["level"] <= hi for p in active)} for label, lo, hi in buckets],
        )

    def log_json(self, guild, row) -> dict:
        return {"id": row["id"], "at": row["created_at"], "action": row["action"], "detail": row["detail"] or "",
                "admin": user_brief(guild, row["admin_id"]), "target": user_brief(guild, row["target_id"])}

    # ==========================================
    # API: メンバー
    # ==========================================
    async def _people(self, guild, request):
        """検索・並べ替えをしたメンバーの一覧"""
        rows = {r["user_id"]: r for r in await EconomyDB.list_members(guild.id)}
        people = [member_json(m, rows.get(str(m.id))) for m in guild.members if not m.bot]
        q = request.query.get("q", "").strip().lower()
        if q:
            people = [p for p in people if q in p["name"].lower() or q in p["username"].lower() or q == p["id"]]
        sort = request.query.get("sort", "xp")
        sort = sort if sort in MEMBER_SORTS else "xp"
        if sort == "joined":
            people.sort(key=lambda p: p["joined_at"] or "", reverse=True)
        else:
            people.sort(key=lambda p: (-p[sort], p["name"].lower()))
        return people

    async def list_members(self, request):
        guild, _ = self.member_of(request)
        people = await self._people(guild, request)
        try:
            page = max(0, int(request.query.get("page", 0)))
        except ValueError:
            page = 0
        return ok(members=people[page * PAGE_SIZE:(page + 1) * PAGE_SIZE], total=len(people), page=page, page_size=PAGE_SIZE)

    async def members_csv(self, request):
        guild, _ = self.member_of(request)
        people = await self._people(guild, request)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["ユーザーID", "表示名", "ユーザー名", "レベル", "XP", "FP", "メッセージ", "リアクション", "VC(分)", "実績", "参加日"])
        for p in people:
            writer.writerow([p["id"], p["name"], p["username"], p["level"], p["xp"], p["dp"],
                             p["messages"], p["reactions"], p["vc_seconds"] // 60, p["achievements"], (p["joined_at"] or "")[:10]])
        name = f"members_{datetime.date.today():%Y%m%d}.csv"
        return web.Response(body=("﻿" + buf.getvalue()).encode("utf-8"), content_type="text/csv",  # Excelで文字化けしないようBOM付き
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    async def member_detail(self, request):
        guild, viewer = self.member_of(request)
        target = self.target_of(guild, request)
        gid, uid = guild.id, target.id
        stats = await EconomyDB.get_member(gid, uid)
        row = next((r for r in await EconomyDB.list_members(gid) if r["user_id"] == str(uid)), stats)
        unlocked = await EconomyDB.get_unlocked(gid, uid)
        metrics = await ach_mod.collect_metrics(target)
        counts, total = await EconomyDB.achievement_rates(gid)
        all_items = {i["id"]: i for i in await EconomyDB.list_items(gid, active_only=False)}
        inventory = await EconomyDB.get_inventory(gid, uid)
        ledger = await EconomyDB.get_ledger(gid, uid, limit=80)
        logs = await EconomyDB.get_admin_log(gid, uid, limit=40)
        intro = await EconomyDB.get_intro(gid, uid)
        level, xp_in, needed, progress = get_level_progress(stats["xp"])

        achievements = []
        for a in ACHIEVEMENTS:
            current, goal = ach_mod.progress_of(a, metrics, unlocked)
            achievements.append({
                "id": a.id, "name": a.name, "desc": a.desc, "category": a.category, "secret": a.secret,
                "unlocked_at": unlocked.get(a.id), "label": ach_mod.progress_label(a, metrics, unlocked),
                "ratio": 1.0 if a.id in unlocked else (min(1.0, current / goal) if goal else 0.0),
                "rate": counts.get(a.id, 0) / total if total else 0, "reward_dp": a.reward_dp, "reward_xp": a.reward_xp,
            })

        # 行動履歴: FPの増減・実績の解除・アイテムの入手・運営の操作を時間順にまとめる
        purchased = {int(r["reason"].split(":")[1]) for r in ledger if r["reason"].startswith("purchase:") and r["reason"].split(":")[1].isdigit()}
        timeline = [{"at": r["created_at"], "type": "dp", "amount": r["amount"], "balance": r["balance"],
                     "text": ledger_label(r["reason"], all_items)} for r in ledger]
        timeline += [{"at": at, "type": "achievement", "text": f"実績「{ACHIEVEMENT_MAP[a].name}」を解除"}
                     for a, at in unlocked.items() if a in ACHIEVEMENT_MAP]
        timeline += [{"at": i["acquired_at"], "type": "item", "text": f"アイテム「{i['name'] or '削除された商品'}」を入手"}
                     for i in inventory if i["item_id"] not in purchased]
        timeline += [{"at": r["created_at"], "type": "admin", "text": f"{r['action']}: {r['detail'] or ''}",
                      "by": user_brief(guild, r["admin_id"])["name"]} for r in logs]
        timeline.sort(key=lambda t: t["at"] or "", reverse=True)

        equipped = {kind: all_items.get(stats[col]) for kind, col in EQUIP_COLUMNS.items()}
        owned = {i["item_id"] for i in inventory}
        roles = [r for r in reversed(target.roles) if not r.is_default()][:10]
        return ok(
            member={**member_json(target, row), "created_at": target.created_at.isoformat(),
                    "roles": [{"name": r.name, "color": f"#{r.color.value:06X}" if r.color.value else None} for r in roles]},
            stats={"level": level, "xp": stats["xp"], "xp_in_level": xp_in, "xp_needed": needed, "progress": round(progress, 3),
                   "dp": stats["dp"], "messages": stats["messages"], "reactions": stats["reactions"],
                   "vc_seconds": stats["vc_seconds"], "daily_total": stats["daily_total"], "daily_streak": stats["daily_streak"],
                   "best_streak": stats["best_streak"], "last_daily_at": stats["last_daily_at"], "bio": stats["bio"]},
            equipped={kind: (item["name"] if item else None) for kind, item in equipped.items()},
            intro={k: intro.get(k) for k in ("nickname", "personality", "games", "playtime", "about")} if intro else None,
            achievements=achievements,
            categories=[{"key": c.key, "name": c.name, "color": c.color} for c in CATEGORIES],
            inventory=[{"id": i["item_id"], "name": i["name"] or "削除された商品", "kind": i["kind"], "acquired_at": i["acquired_at"],
                        "equipped": any(item and item["id"] == i["item_id"] for item in equipped.values())} for i in inventory],
            giftable=[{"id": i["id"], "name": i["name"], "kind": i["kind"]} for i in all_items.values() if i["id"] not in owned],
            timeline=timeline[:120],
            fields=[{"key": k, "label": label, "value": member_admin.field_value(stats, k)} for k, (label, _, _) in member_admin.FIELDS.items()],
            resets=[{"key": k, "label": label} for k, (label, _) in RESET_PARTS.items()],
            can_edit=viewer.guild_permissions.administrator,
            apex=await self.apex_json(target),
        )

    async def apex_json(self, member) -> dict | None:
        """Apex の連携（無ければ None）"""
        link = await AX.get_link(member.id)
        if not link:
            return None
        d = link["data"]
        if AX.is_pending(link):
            return {"player": link["player"], "platform": AX.PLATFORMS.get(link["platform"], link["platform"]),
                    "rank": "確認中（BOT が自動で探し直しています）", "rp": 0, "level": 0, "status": "—",
                    "updated": AX.ago(link.get("fetched_at"), time.time())}
        return {"player": link["player"], "platform": AX.PLATFORMS.get(link["platform"], link["platform"]),
                "rank": AX.rank_label(d), "rp": d.get("rank_score", 0), "level": d.get("level", 0),
                "status": AX.STATUS_JA[AX.status(d)], "updated": AX.ago(link.get("fetched_at"), time.time())}

    async def member_unlink_apex(self, request):
        """運営が Apex の連携を解除する（ほかの人の名前で登録されたときなど）。ランクロールも外す"""
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        cog = self.bot.get_cog("ApexLinkCog")
        removed = await cog.unlink(target) if cog else await AX.delete_link(target.id)
        if not removed:
            raise _http_error(400, "このメンバーは Apex を連携していません。")
        await EconomyDB.log_admin(guild.id, admin.id, target.id, "Apex", f"Apex の連携を解除{VIA}")
        return ok(message=f"{target.display_name} の Apex の連携を解除しました。")

    async def member_card(self, request):
        guild, _ = self.member_of(request)
        image = await build_profile_card(self.target_of(guild, request))
        return web.Response(body=image.getvalue(), content_type="image/png", headers={"Cache-Control": "no-store"})

    async def member_set(self, request):
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        body = await request.json()
        key = body.get("field")
        if key not in member_admin.FIELDS:
            raise _http_error(400, "編集する項目を選んでください。")
        try:
            value = int(str(body.get("value")).replace(",", ""))
        except ValueError:
            raise _http_error(400, "数字を入力してください。")
        if value < 0:
            raise _http_error(400, "0以上の数字を入力してください。")
        detail = await member_admin.apply_set(guild, admin, target, key, value, via=VIA)
        return ok(message=f"{target.display_name} の {detail} にしました。")

    async def member_reset(self, request):
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        part = (await request.json()).get("part")
        if part not in RESET_PARTS:
            raise _http_error(400, "リセットする項目を選んでください。")
        detail = await member_admin.apply_reset(guild, admin, target, part, via=VIA)
        return ok(message=f"{target.display_name} の{detail}しました。")

    async def member_grant(self, request):
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        ach = ACHIEVEMENT_MAP.get((await request.json()).get("achievement"))
        cog = self.bot.get_cog("AchievementCog")
        if not ach or not cog:
            raise _http_error(400, "実績が見つかりません。")
        if not await cog.grant_and_announce(target, ach):  # 報酬も付与。通知は設定どおり（指定チャンネルがあればそこへ）
            raise _http_error(400, "すでに解除済みです。")
        await EconomyDB.log_admin(guild.id, admin.id, target.id, "実績", f"実績「{ach.name}」を付与{VIA}")
        return ok(message=f"{target.display_name} の実績「{ach.name}」を解除しました。")

    async def member_revoke(self, request):
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        success, detail = await member_admin.revoke_achievement(guild, admin, target, request.match_info["aid"], via=VIA)
        if not success:
            raise _http_error(400, detail)
        return ok(message=f"{target.display_name} の{detail}ました。")

    async def member_give_item(self, request):
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        try:
            item_id = int((await request.json()).get("item_id"))
        except (TypeError, ValueError):
            raise _http_error(400, "アイテムを選んでください。")
        success, detail = await member_admin.give_item(guild, admin, target, item_id, via=VIA)
        if not success:
            raise _http_error(400, detail)
        return ok(message=f"{target.display_name} に{detail}しました。")

    async def member_remove_item(self, request):
        guild, admin = self.member_of(request, admin=True)
        target = self.target_of(guild, request)
        success, detail = await member_admin.remove_item(guild, admin, target, int(request.match_info["iid"]), via=VIA)
        if not success:
            raise _http_error(400, detail)
        return ok(message=f"{target.display_name} の{detail}しました。")

    # ==========================================
    # API: 実績の達成状況・操作ログ
    # ==========================================
    async def achievement_stats(self, request):
        guild, _ = self.member_of(request)
        counts, total = await EconomyDB.achievement_rates(guild.id)
        return ok(total=total, categories=[{
            "key": c.key, "name": c.name, "color": c.color,
            "achievements": [{"id": a.id, "name": a.name, "desc": a.desc, "secret": a.secret, "auto": a.auto,
                              "count": counts.get(a.id, 0), "rate": counts.get(a.id, 0) / total if total else 0,
                              "reward_dp": a.reward_dp, "reward_xp": a.reward_xp, "reward_title": a.reward_title}
                             for a in ACHIEVEMENTS if a.category == c.key],
        } for c in CATEGORIES])

    async def logs(self, request):
        guild, _ = self.member_of(request)
        rows = await EconomyDB.get_admin_log(guild.id, None, limit=200)
        return ok(logs=[self.log_json(guild, r) for r in rows])

    # ==========================================
    # API: Discordサーバーそのものの設定（サーバー名・アイコン・システムメッセージなど）
    # BOTが guild.edit で書き換えるので、BOTに「サーバー管理」の権限が要る
    # ==========================================
    def discord_json(self, guild) -> dict:
        features = set(getattr(guild, "features", []) or [])
        flags = guild.system_channel_flags
        cid = lambda ch: str(ch.id) if ch else None
        chans = lambda channels: [{"id": str(c.id), "name": c.name, "category": c.category.name if c.category else ""}
                                  for c in channels]
        choices = lambda table: [{"value": k, "label": label, "desc": desc} for k, (label, desc) in table.items()]
        return {
            "guild": {"id": str(guild.id), "name": guild.name, "icon": guild.icon.url if guild.icon else None,
                      "banner": guild.banner.url if guild.banner else None},
            "values": {
                "name": guild.name, "description": guild.description or "",
                "system_channel": cid(guild.system_channel),
                "system_flags": {k: bool(getattr(flags, k)) for k in SYSTEM_FLAGS},
                "rules_channel": cid(guild.rules_channel), "public_updates_channel": cid(guild.public_updates_channel),
                "afk_channel": cid(guild.afk_channel), "afk_timeout": guild.afk_timeout,
                "verification_level": guild.verification_level.name,
                "explicit_content_filter": guild.explicit_content_filter.name,
                "default_notifications": guild.default_notifications.name,
                "premium_progress_bar": bool(guild.premium_progress_bar_enabled),
            },
            "community": "COMMUNITY" in features,
            "banner_allowed": "BANNER" in features,
            "animated_icon": "ANIMATED_ICON" in features,
            "animated_banner": "ANIMATED_BANNER" in features,
            "bot_can_manage": guild.me.guild_permissions.manage_guild,
            "options": {
                "text": chans(guild.text_channels), "voice": chans(guild.voice_channels),
                "afk_timeouts": [{"value": k, "label": v} for k, v in AFK_TIMEOUTS.items()],
                "verification": choices(VERIFICATION_LEVELS), "content_filter": choices(CONTENT_FILTERS),
                "notifications": choices(NOTIFICATION_LEVELS),
                "system_flags": [{"key": k, "label": v} for k, v in SYSTEM_FLAGS.items()],
            },
        }

    def _check_bot_manage(self, guild):
        if not guild.me.guild_permissions.manage_guild:
            raise _http_error(400, MISSING_MANAGE_GUILD)

    async def _edit_guild(self, guild, member, changes):
        try:
            return await guild.edit(reason=f"Webダッシュボードから変更（{member.display_name}）"[:512], **changes)
        except discord.Forbidden:
            raise _http_error(400, MISSING_MANAGE_GUILD)
        except discord.HTTPException as err:
            raise _http_error(400, f"Discordが変更を受け付けませんでした（{err.text or err.status}）。")

    @staticmethod
    def _pick_channel(guild, raw, kind):
        """kind: "text"（テキストチャンネル）か "voice"（ボイスチャンネル）。空なら None"""
        if raw in (None, ""):
            return None
        try:
            channel_id = int(raw)
        except (TypeError, ValueError):
            raise _http_error(400, "チャンネルを選び直してください。")
        pool = guild.text_channels if kind == "text" else guild.voice_channels
        channel = next((c for c in pool if c.id == channel_id), None)
        if not channel:
            raise _http_error(400, "チャンネルが見つかりません。選び直してください。")
        return channel

    async def discord_settings(self, request):
        guild, _ = self.member_of(request)
        return ok(self.discord_json(guild))

    async def set_discord_settings(self, request):
        guild, member = self.member_of(request)
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict) or not body:
            raise _http_error(400, "変更する内容がありません。")
        unknown = set(body) - set(GUILD_FIELDS)
        if unknown:
            raise _http_error(400, "変更できない項目が含まれています。")
        self._check_bot_manage(guild)
        community = "COMMUNITY" in (getattr(guild, "features", []) or [])
        changes, applied, notes = {}, {}, []

        def change(key, edit_key, value, shown, front=None):
            changes[edit_key] = value
            applied[key] = value if front is None else front
            notes.append(f"{GUILD_FIELDS[key]}: {shown}")

        if "name" in body:
            name = str(body["name"] or "").strip()
            if not 2 <= len(name) <= 100:
                raise _http_error(400, "サーバー名は2〜100文字で入力してください。")
            if name != guild.name:
                change("name", "name", name, name)
        if "description" in body:
            if not community:
                raise _http_error(400, "サーバーの説明はコミュニティサーバーだけで設定できます。")
            desc = str(body["description"] or "").strip()
            if len(desc) > 120:
                raise _http_error(400, "サーバーの説明は120文字までです。")
            if desc != (guild.description or ""):
                change("description", "description", desc or None, "変更" if desc else "なし", desc)
        for key in ("system_channel", "rules_channel", "public_updates_channel", "afk_channel"):
            if key not in body:
                continue
            if key in ("rules_channel", "public_updates_channel"):
                if not community:
                    raise _http_error(400, f"{GUILD_FIELDS[key]}はコミュニティサーバーだけで設定できます。")
                if body[key] in (None, ""):
                    raise _http_error(400, f"コミュニティサーバーでは{GUILD_FIELDS[key]}を空にできません。")
            channel = self._pick_channel(guild, body[key], "voice" if key == "afk_channel" else "text")
            current = getattr(guild, key)
            if (current.id if current else None) != (channel.id if channel else None):
                change(key, key, channel, f"#{channel.name}" if channel else "なし", str(channel.id) if channel else None)
        if "system_flags" in body:
            given = body["system_flags"]
            if not isinstance(given, dict) or set(given) - set(SYSTEM_FLAGS):
                raise _http_error(400, "システムメッセージの種類が正しくありません。")
            now = {k: bool(getattr(guild.system_channel_flags, k)) for k in SYSTEM_FLAGS}
            new = {**now, **{k: bool(v) for k, v in given.items()}}
            if new != now:
                shown = "、".join(f"{SYSTEM_FLAGS[k]}={'オン' if v else 'オフ'}" for k, v in new.items() if v != now[k])
                change("system_flags", "system_channel_flags", discord.SystemChannelFlags(**new), shown, new)
        if "afk_timeout" in body:
            try:
                timeout = int(body["afk_timeout"])
            except (TypeError, ValueError):
                timeout = None
            if timeout not in AFK_TIMEOUTS:
                raise _http_error(400, "AFKになるまでの時間を選び直してください。")
            if timeout != guild.afk_timeout:
                change("afk_timeout", "afk_timeout", timeout, AFK_TIMEOUTS[timeout])
        for key, table, enum in (("verification_level", VERIFICATION_LEVELS, discord.VerificationLevel),
                                 ("explicit_content_filter", CONTENT_FILTERS, discord.ContentFilter),
                                 ("default_notifications", NOTIFICATION_LEVELS, discord.NotificationLevel)):
            if key not in body:
                continue
            value = body[key]
            if value not in table:
                raise _http_error(400, f"{GUILD_FIELDS[key]}を選び直してください。")
            if community and key == "verification_level" and value == "none":
                raise _http_error(400, "コミュニティサーバーでは認証レベルを「なし」にできません。")
            if community and key == "explicit_content_filter" and value != "all_members":
                raise _http_error(400, "コミュニティサーバーでは、フィルターは「すべてのメンバー」にする必要があります。")
            if value != getattr(guild, key).name:
                change(key, key, enum[value], table[value][0], value)
        if "premium_progress_bar" in body:
            value = bool(body["premium_progress_bar"])
            if value != bool(guild.premium_progress_bar_enabled):
                change("premium_progress_bar", "premium_progress_bar_enabled", value, "表示" if value else "非表示")

        if not changes:
            return ok(self.discord_json(guild), message="変更はありませんでした。")
        await self._edit_guild(guild, member, changes)
        await self.log(guild, member, "サーバー設定", " / ".join(notes))
        data = self.discord_json(guild)
        data["values"].update(applied)  # キャッシュはDiscordからの更新通知で後から変わるので、保存した値を返す
        if "name" in applied:
            data["guild"]["name"] = applied["name"]
        return ok(data, message="Discordのサーバー設定を保存しました。")

    async def set_discord_image(self, request):
        """サーバーのアイコン・バナーを変える（remove=1 で外す）"""
        guild, member = self.member_of(request)
        form = await request.post()
        kind = form.get("kind")
        features = set(getattr(guild, "features", []) or [])
        if kind not in ("icon", "banner"):
            raise _http_error(400, "変更する画像を選んでください。")
        label = {"icon": "サーバーアイコン", "banner": "サーバーバナー"}[kind]
        if kind == "banner" and "BANNER" not in features:
            raise _http_error(400, "バナーはサーバーブーストのレベル2以上で使えます。")
        self._check_bot_manage(guild)
        if form.get("remove") == "1":
            new = await self._edit_guild(guild, member, {kind: None})
            await self.log(guild, member, "サーバー設定", f"{label}を削除")
            message = f"{label}を外しました。"
        else:
            upload = form.get("file")
            if not isinstance(upload, web.FileField):
                raise _http_error(400, "画像を選んでください。")
            data = upload.file.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                raise _http_error(400, "画像は10MBまでです。")
            try:
                fmt = Image.open(BytesIO(data)).format
            except Exception:
                fmt = None
            if fmt not in ("PNG", "JPEG", "GIF"):
                raise _http_error(400, "PNG・JPEG・GIF の画像を選んでください。")
            if fmt == "GIF" and ("ANIMATED_ICON" if kind == "icon" else "ANIMATED_BANNER") not in features:
                raise _http_error(400, f"動く{label}（GIF）は、このサーバーのブーストレベルでは使えません。PNGかJPEGを選んでください。")
            new = await self._edit_guild(guild, member, {kind: data})
            await self.log(guild, member, "サーバー設定", f"{label}を変更")
            message = f"{label}を変更しました。"
        result = self.discord_json(guild)
        asset = getattr(new, kind, None) if new is not None else None
        result["guild"][kind] = asset.url if asset else None
        return ok(result, message=message)
