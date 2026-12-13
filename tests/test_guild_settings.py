"""ダッシュボードの「サーバー設定」タブ（Discordサーバーそのものの設定）と、ホームの概要API。

公開リポジトリなので、IDや名前はすべて架空のもの（サーバー 200000、メンバー 200001 など）。
guild.edit は呼ばれた引数を記録するだけの偽物で、Discordには何も送らない。
"""
import asyncio
import datetime
import os
import sys
import types
from io import BytesIO

import discord
import pytest
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import config
from economy.db import EconomyDB
from web.server import SESSION_COOKIE, Dashboard

GID, ADMIN, STAFF, NOBODY, BOT_UID = 200000, 200001, 200002, 200003, 200009
ORIGIN = "http://localhost"


class FakeAsset:
    def __init__(self, url="https://cdn.discordapp.com/embed/avatars/0.png"):
        self.url = url


def perms(manage=False, admin=False):
    return types.SimpleNamespace(manage_guild=manage or admin, administrator=admin)


def channel(cid, name, category=None):
    return types.SimpleNamespace(id=cid, name=name, category=category)


class FakeGuild:
    def __init__(self, features=()):
        self.id = GID
        self.name = "テストサーバー"
        self.icon = None
        self.banner = None
        self.description = None
        self.features = list(features)
        self.members = []
        self.text_channels = [channel(210001, "雑談"), channel(210002, "ルール"), channel(210003, "運営連絡")]
        self.voice_channels = [channel(220001, "VC1"), channel(220002, "寝落ち")]
        self.channels = self.text_channels + self.voice_channels
        self.roles = [object(), object()]
        self.system_channel = self.text_channels[0]
        self.system_channel_flags = discord.SystemChannelFlags(join_notifications=True, premium_subscriptions=True,
                                                               guild_reminder_notifications=True, join_notification_replies=True)
        self.rules_channel = None
        self.public_updates_channel = None
        self.afk_channel = None
        self.afk_timeout = 300
        self.verification_level = discord.VerificationLevel.low
        self.explicit_content_filter = discord.ContentFilter.disabled
        self.default_notifications = discord.NotificationLevel.only_mentions
        self.premium_progress_bar_enabled = False
        self.premium_tier = 1
        self.premium_subscription_count = 3
        self.created_at = datetime.datetime(2025, 5, 1, tzinfo=datetime.timezone.utc)
        self.member_count = 0
        self.edits = []
        self.edit_error = None
        self.me = None

    def get_member(self, uid):
        return next((m for m in self.members if m.id == uid), None)

    async def edit(self, **kwargs):
        if self.edit_error:
            raise self.edit_error
        self.edits.append(kwargs)
        new = types.SimpleNamespace(icon=FakeAsset("https://cdn.example/icon.png") if kwargs.get("icon") else None,
                                    banner=FakeAsset("https://cdn.example/banner.png") if kwargs.get("banner") else None)
        return new


def add_member(guild, uid, name, permissions, bot=False):
    m = types.SimpleNamespace(id=uid, guild=guild, display_name=name, name=f"user{uid}", bot=bot,
                              display_avatar=FakeAsset(), guild_permissions=permissions,
                              joined_at=datetime.datetime(2026, 1, uid % 28 + 1, tzinfo=datetime.timezone.utc))
    guild.members.append(m)
    return m


class FakeBot:
    def __init__(self, guild):
        self.guild = guild
        self.guilds = [guild]

    def get_guild(self, gid):
        return self.guild if gid == self.guild.id else None

    def get_cog(self, name):
        return None


def run(tmp_path, body, features=(), bot_manage=True):
    edb.DB_PATH = str(tmp_path / "economy.db")
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")
    guild = FakeGuild(features)
    add_member(guild, ADMIN, "管理者", perms(admin=True))
    add_member(guild, STAFF, "スタッフ", perms(manage=True))
    add_member(guild, NOBODY, "一般", perms())
    guild.me = add_member(guild, BOT_UID, "BOT", perms(manage=bot_manage), bot=True)
    bot = FakeBot(guild)

    async def main():
        dashboard = Dashboard(bot, ORIGIN, "dummy", 0)
        for uid in (ADMIN, STAFF, NOBODY):
            dashboard.sessions[dashboard._sid_key(f"sid{uid}")] = {"user": {"id": str(uid), "name": "x", "avatar": ""}, "expires": 10 ** 12}
        async with TestClient(TestServer(dashboard.app)) as client:
            await body(client, guild)

    asyncio.run(main())


def cookies(uid):
    return {SESSION_COOKIE: f"sid{uid}"}


async def call(client, method, path, uid=ADMIN, json=None, data=None):
    client.session.cookie_jar.clear()
    client.session.cookie_jar.update_cookies(cookies(uid))
    res = await client.request(method, f"/api/guilds/{GID}{path}", json=json, data=data, headers={"Origin": ORIGIN})
    return res.status, await res.json()


async def admin_logs():
    return await EconomyDB.get_admin_log(GID, None, limit=50)


def png_bytes(fmt="PNG"):
    buf = BytesIO()
    Image.new("RGB", (16, 16), (255, 70, 85)).save(buf, fmt)
    return buf.getvalue()


# ==========================================
# 読み取り
# ==========================================
def test_get_shows_values_and_options(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "GET", "/discord")
        assert status == 200
        assert data["values"]["name"] == "テストサーバー"
        assert data["values"]["system_channel"] == "210001"
        assert data["values"]["afk_timeout"] == 300
        assert data["values"]["verification_level"] == "low"
        assert data["values"]["system_flags"]["join_notifications"] is True
        assert data["community"] is False and data["banner_allowed"] is False
        assert data["bot_can_manage"] is True
        assert [c["name"] for c in data["options"]["voice"]] == ["VC1", "寝落ち"]
        assert {o["value"] for o in data["options"]["verification"]} == {"none", "low", "medium", "high", "highest"}
    run(tmp_path, body)


def test_requires_manage_guild_and_login(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "GET", "/discord", uid=NOBODY)
        assert status == 403
        status, _ = await call(client, "PATCH", "/discord", uid=NOBODY, json={"name": "乗っ取り"})
        assert status == 403
        # サーバー管理の権限があれば（管理者でなくても）変えられる。Discordと同じ条件
        status, _ = await call(client, "PATCH", "/discord", uid=STAFF, json={"name": "スタッフが変更"})
        assert status == 200
        # ログインしていない
        client.session.cookie_jar.clear()
        res = await client.get(f"/api/guilds/{GID}/discord")
        assert res.status == 401
        # 他のサイトからの書き換えは受け付けない
        client.session.cookie_jar.update_cookies(cookies(ADMIN))
        res = await client.patch(f"/api/guilds/{GID}/discord", json={"name": "外部"}, headers={"Origin": "https://evil.example"})
        assert res.status == 403
        assert len(guild.edits) == 1
    run(tmp_path, body)


# ==========================================
# 書き換え
# ==========================================
def test_edit_sends_only_changes_with_reason_and_logs(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "PATCH", "/discord", json={
            "name": "  新しい名前  ", "afk_channel": "220002", "afk_timeout": 900, "verification_level": "medium",
            "default_notifications": "only_mentions",  # 今と同じなので送らない
            "system_flags": {"guild_reminder_notifications": False},
            "premium_progress_bar": True,
        })
        assert status == 200, data
        assert len(guild.edits) == 1
        sent = guild.edits[0]
        assert sent["name"] == "新しい名前"
        assert sent["afk_channel"].id == 220002
        assert sent["afk_timeout"] == 900
        assert sent["verification_level"] is discord.VerificationLevel.medium
        assert sent["premium_progress_bar_enabled"] is True
        assert sent["system_channel_flags"].guild_reminder_notifications is False
        assert sent["system_channel_flags"].join_notifications is True
        assert "default_notifications" not in sent
        assert "管理者" in sent["reason"]
        # 保存した値がそのまま返る（キャッシュの更新を待たない）
        assert data["values"]["name"] == "新しい名前" and data["values"]["afk_channel"] == "220002"
        assert data["values"]["verification_level"] == "medium"
        logs = await admin_logs()
        assert logs[0]["action"] == "サーバー設定" and "サーバー名: 新しい名前" in logs[0]["detail"]
        assert logs[0]["detail"].endswith("（Web）")

        # 何も変わらなければ Discord には送らない
        status, data = await call(client, "PATCH", "/discord", json={"afk_timeout": 300})
        assert status == 200 and data["message"] == "変更はありませんでした。"
        assert len(guild.edits) == 1
        # システムメッセージのチャンネルは外せる
        status, _ = await call(client, "PATCH", "/discord", json={"system_channel": None})
        assert status == 200 and guild.edits[-1]["system_channel"] is None
    run(tmp_path, body)


@pytest.mark.parametrize("payload, message", [
    ({"name": "x"}, "2〜100文字"),
    ({"name": "あ" * 101}, "2〜100文字"),
    ({"afk_timeout": 120}, "AFK"),
    ({"afk_channel": "210001"}, "見つかりません"),     # テキストチャンネルはAFKにできない
    ({"system_channel": "220001"}, "見つかりません"),  # ボイスチャンネルはシステムメッセージにできない
    ({"system_channel": "abc"}, "選び直して"),
    ({"verification_level": "max"}, "認証レベル"),
    ({"system_flags": {"unknown": True}}, "種類"),
    ({"description": "説明"}, "コミュニティサーバーだけ"),
    ({"rules_channel": "210002"}, "コミュニティサーバーだけ"),
    ({"owner": "200002"}, "変更できない項目"),
    ({}, "変更する内容がありません"),
])
def test_edit_validation(tmp_path, payload, message):
    async def body(client, guild):
        status, data = await call(client, "PATCH", "/discord", json=payload)
        assert status == 400 and message in data["error"], data
        assert guild.edits == []
    run(tmp_path, body)


def test_community_only_fields(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "GET", "/discord")
        assert data["community"] is True
        status, data = await call(client, "PATCH", "/discord", json={
            "description": "VALORANTが好きな人のサーバー", "rules_channel": "210002", "public_updates_channel": "210003"})
        assert status == 200, data
        sent = guild.edits[-1]
        assert sent["description"] == "VALORANTが好きな人のサーバー"
        assert sent["rules_channel"].id == 210002 and sent["public_updates_channel"].id == 210003
        for payload, message in (({"rules_channel": ""}, "空にできません"),
                                 ({"verification_level": "none"}, "「なし」にできません"),
                                 ({"explicit_content_filter": "no_role"}, "すべてのメンバー"),
                                 ({"description": "あ" * 121}, "120文字")):
            status, data = await call(client, "PATCH", "/discord", json=payload)
            assert status == 400 and message in data["error"], (payload, data)
        assert len(guild.edits) == 1
    run(tmp_path, body, features=("COMMUNITY",))


def test_bot_without_manage_guild(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "GET", "/discord")
        assert status == 200 and data["bot_can_manage"] is False
        status, data = await call(client, "PATCH", "/discord", json={"name": "新しい名前"})
        assert status == 400 and "サーバー管理" in data["error"]
        assert guild.edits == []
    run(tmp_path, body, bot_manage=False)


def test_discord_rejects(tmp_path):
    class Resp:
        status, reason = 403, "Forbidden"

    async def body(client, guild):
        guild.edit_error = discord.Forbidden(Resp(), "Missing Permissions")
        status, data = await call(client, "PATCH", "/discord", json={"name": "新しい名前"})
        assert status == 400 and "サーバー管理" in data["error"]
        assert await admin_logs() == []
    run(tmp_path, body)


# ==========================================
# アイコン・バナー
# ==========================================
def test_icon_upload_and_remove(tmp_path):
    async def body(client, guild):
        form = FormData()
        form.add_field("kind", "icon")
        form.add_field("file", png_bytes(), filename="icon.png", content_type="image/png")
        status, data = await call(client, "POST", "/discord/image", data=form)
        assert status == 200, data
        assert guild.edits[-1]["icon"].startswith(b"\x89PNG")
        assert data["guild"]["icon"] == "https://cdn.example/icon.png"

        form = FormData()
        form.add_field("kind", "icon")
        form.add_field("remove", "1")
        status, data = await call(client, "POST", "/discord/image", data=form)
        assert status == 200 and guild.edits[-1] == {"icon": None, "reason": guild.edits[-1]["reason"]}
        assert data["guild"]["icon"] is None
        details = [r["detail"] for r in await admin_logs()]
        assert any("サーバーアイコンを変更" in d for d in details) and any("サーバーアイコンを削除" in d for d in details)

        # 画像でないもの・動くアイコンが使えないサーバーのGIF・バナーが使えないサーバー
        for kind, payload, message in (("icon", b"not an image", "PNG・JPEG・GIF"), ("icon", png_bytes("GIF"), "GIF"),
                                       ("banner", png_bytes(), "レベル2")):
            form = FormData()
            form.add_field("kind", kind)
            form.add_field("file", payload, filename="x.bin", content_type="application/octet-stream")
            status, data = await call(client, "POST", "/discord/image", data=form)
            assert status == 400 and message in data["error"], (kind, data)
        assert len(guild.edits) == 2
    run(tmp_path, body)


def test_banner_when_allowed(tmp_path):
    async def body(client, guild):
        form = FormData()
        form.add_field("kind", "banner")
        form.add_field("file", png_bytes("JPEG"), filename="b.jpg", content_type="image/jpeg")
        status, data = await call(client, "POST", "/discord/image", data=form)
        assert status == 200, data
        assert data["guild"]["banner"] == "https://cdn.example/banner.png"
    run(tmp_path, body, features=("BANNER",))


# ==========================================
# ホームの概要（運営の操作は操作ログのページだけで見る）
# ==========================================
def test_overview_has_no_admin_logs(tmp_path):
    async def body(client, guild):
        await EconomyDB.log_admin(GID, ADMIN, None, "設定", "テスト")
        status, data = await call(client, "GET", "/overview", uid=STAFF)
        assert status == 200
        assert "logs" not in data
        assert data["guild"]["boosts"] == 3 and data["guild"]["channels"] == 5 and data["guild"]["roles"] == 1
        assert len(data["newest"]) == 3  # BOTは入らない
        assert data["stats"]["members"] == 3
    run(tmp_path, body)
