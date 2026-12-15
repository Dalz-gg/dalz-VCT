"""機能の ON/OFF（economy/features.py）と、ダッシュボードの
「機能の ON/OFF」「このサーバーでのBOTの見た目」「FP・XPをまとめて操作」「全員のリセット」。

公開リポジトリなので、IDや名前はすべて架空のもの（サーバー 300000 など）。
BOT の me.edit は呼ばれた引数を記録するだけの偽物で、Discord には何も送らない。
"""
import asyncio
import os
import sys
import types
from io import BytesIO

import discord
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import config, features
from economy.db import EconomyDB
from web.server import SESSION_COOKIE, Dashboard

GID, ADMIN, STAFF, M1, M2, BOT_UID, ROLE = 300000, 300001, 300002, 300003, 300004, 300009, 310001
ORIGIN = "http://localhost"


class FakeAsset:
    def __init__(self, url="https://cdn.discordapp.com/embed/avatars/0.png"):
        self.url = url


def perms(manage=False, admin=False, nick=True):
    return types.SimpleNamespace(manage_guild=manage or admin, administrator=admin, change_nickname=nick)


class FakeRole:
    def __init__(self, rid, name, members, default=False):
        self.id, self.name, self.members, self._default = rid, name, members, default

    def is_default(self):
        return self._default


class FakeMe:
    def __init__(self, guild):
        self.id = BOT_UID
        self.bot = True
        self.name = "testbot"
        self.nick = None
        self.guild_avatar = None
        self.guild = guild
        self.guild_permissions = perms(manage=True)
        self.edits = []

    @property
    def display_name(self):
        return self.nick or self.name

    @property
    def display_avatar(self):
        return self.guild_avatar or FakeAsset()

    async def edit(self, reason=None, **kwargs):
        self.edits.append(kwargs)
        if "nick" in kwargs:
            self.nick = kwargs["nick"]
        if "avatar" in kwargs:
            self.guild_avatar = FakeAsset("https://cdn.example/bot.png") if kwargs["avatar"] else None
        return self


class FakeGuild:
    def __init__(self):
        self.id = GID
        self.name = "テストサーバー"
        self.members = []
        self.roles = []
        self.me = FakeMe(self)

    def get_member(self, uid):
        return next((m for m in self.members + [self.me] if m.id == uid), None)

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)


def add_member(guild, uid, name, permissions):
    m = types.SimpleNamespace(id=uid, guild=guild, display_name=name, name=f"user{uid}", bot=False,
                              display_avatar=FakeAsset(), guild_permissions=permissions)
    guild.members.append(m)
    return m


class FakeBot:
    def __init__(self, guild):
        self.guild = guild
        self.guilds = [guild]
        self.user = types.SimpleNamespace(name="testbot", global_name="テストBOT", display_avatar=FakeAsset())

    def get_guild(self, gid):
        return self.guild if gid == self.guild.id else None

    def get_cog(self, name):
        return None


def setup_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    features.clear_cache()


def run(tmp_path, body):
    setup_db(tmp_path)
    guild = FakeGuild()
    add_member(guild, ADMIN, "管理者", perms(admin=True))
    add_member(guild, STAFF, "スタッフ", perms(manage=True))
    m1 = add_member(guild, M1, "メンバー1", perms())
    add_member(guild, M2, "メンバー2", perms())
    guild.roles = [FakeRole(ROLE, "イベント参加", [m1]), FakeRole(GID, "@everyone", guild.members, default=True)]
    bot = FakeBot(guild)

    async def main():
        dashboard = Dashboard(bot, ORIGIN, "dummy", 0)
        for uid in (ADMIN, STAFF):
            dashboard.sessions[dashboard._sid_key(f"sid{uid}")] = {"user": {"id": str(uid), "name": "x", "avatar": ""}, "expires": 10 ** 12}
        async with TestClient(TestServer(dashboard.app)) as client:
            await body(client, guild)

    asyncio.run(main())


async def call(client, method, path, uid=ADMIN, json=None, data=None):
    client.session.cookie_jar.clear()
    client.session.cookie_jar.update_cookies({SESSION_COOKIE: f"sid{uid}"})
    res = await client.request(method, f"/api/guilds/{GID}{path}", json=json, data=data, headers={"Origin": ORIGIN})
    return res.status, await res.json()


# ---------- 機能の ON/OFF ----------
def test_features_default_on_and_requires(tmp_path):
    setup_db(tmp_path)

    async def main():
        assert all([await features.is_on(GID, k) for k in features.FEATURES])
        await features.set_enabled(GID, "economy", False)
        assert not await features.is_on(GID, "economy")
        # レベル・FP が OFF なら、それを使う機能も使えない（設定そのものは ON のまま）
        assert not await features.is_on(GID, "achievements")
        assert not await features.is_on(GID, "shop")
        assert await features.is_on(GID, "vct")
        states = {s["key"]: s for s in await features.states(GID)}
        assert states["achievements"]["enabled"] and states["achievements"]["blocked_by"] == ["レベル・FP"]
        # 別のサーバーには影響しない
        assert await features.is_on(GID + 1, "economy")
        # 保存されている（キャッシュを消しても同じ）
        features.clear_cache()
        assert not await features.is_on(GID, "economy")
        await features.set_enabled(GID, "economy", True)
        assert await features.is_on(GID, "achievements")
        assert await features.is_on(None, "economy")  # DM などサーバーの外は判定しない

    asyncio.run(main())


def test_every_command_maps_to_a_feature():
    assert set(features.COMMANDS.values()) <= set(features.FEATURES)
    for f in features.FEATURES.values():
        assert set(f.requires) <= set(features.FEATURES)


def test_feature_of_subcommand():
    from discord import app_commands

    group = app_commands.Group(name="predict", description="p")

    @group.command(name="me", description="m")
    async def me(interaction):
        pass

    assert features.feature_of_command(me) == "predict"
    assert features.feature_of_command(None) is None


def test_deny_sends_ephemeral(tmp_path):
    setup_db(tmp_path)
    sent = []

    class Response:
        def is_done(self):
            return False

        async def send_message(self, content, ephemeral=False):
            sent.append((content, ephemeral))

    interaction = types.SimpleNamespace(guild_id=GID, type=discord.InteractionType.application_command, response=Response())

    async def main():
        assert not await features.deny(interaction, "blackjack")
        await features.set_enabled(GID, "blackjack", False)
        assert await features.deny(interaction, "blackjack")
        assert sent == [("「ブラックジャック」はこのサーバーでは使えません。", True)]
        assert not await features.deny(interaction, None)

    asyncio.run(main())


def test_dashboard_features(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "POST", "/features", uid=STAFF, json={"key": "achievements", "enabled": False})
        assert status == 200 and "OFF" in data["message"]
        assert not next(f for f in data["features"] if f["key"] == "achievements")["enabled"]
        assert not await features.is_on(GID, "achievements")
        status, _ = await call(client, "POST", "/features", json={"key": "nothing", "enabled": False})
        assert status == 400
        status, _ = await call(client, "POST", "/features", json={"key": "shop", "enabled": "no"})
        assert status == 400

    run(tmp_path, body)


# ---------- BOTの見た目 ----------
def png_bytes():
    buf = BytesIO()
    Image.new("RGB", (64, 64), (255, 70, 85)).save(buf, "PNG")
    return buf.getvalue()


def test_dashboard_bot_profile(tmp_path):
    async def body(client, guild):
        status, data = await call(client, "PATCH", "/bot-profile", uid=STAFF, json={"nick": "  別鯖のBOT  "})
        assert status == 200 and guild.me.nick == "別鯖のBOT" and data["bot_profile"]["name"] == "別鯖のBOT"
        status, data = await call(client, "PATCH", "/bot-profile", json={"nick": ""})
        assert status == 200 and guild.me.edits[-1] == {"nick": None} and data["bot_profile"]["nick"] == ""
        status, _ = await call(client, "PATCH", "/bot-profile", json={"nick": "x" * 33})
        assert status == 400

        form = FormData()
        form.add_field("file", png_bytes(), filename="a.png", content_type="image/png")
        status, data = await call(client, "POST", "/bot-profile/avatar", data=form)
        assert status == 200 and data["bot_profile"]["custom_avatar"] and guild.me.edits[-1]["avatar"][:4] == b"\x89PNG"
        form = FormData()
        form.add_field("file", b"not an image", filename="a.txt", content_type="text/plain")
        status, _ = await call(client, "POST", "/bot-profile/avatar", data=form)
        assert status == 400
        form = FormData()
        form.add_field("remove", "1")
        status, data = await call(client, "POST", "/bot-profile/avatar", data=form)
        assert status == 200 and not data["bot_profile"]["custom_avatar"] and guild.me.edits[-1] == {"avatar": None}

    run(tmp_path, body)


# ---------- FP・XP のまとめて操作 ----------
def test_dashboard_bulk_points(tmp_path):
    async def body(client, guild):
        # 管理者だけ（サーバー管理だけのスタッフは不可）
        status, _ = await call(client, "POST", "/points", uid=STAFF, json={"kind": "fp", "mode": "add", "amount": 10, "target": "all"})
        assert status == 403

        before = {uid: (await EconomyDB.get_member(GID, uid))["dp"] for uid in (M1, M2)}
        status, data = await call(client, "POST", "/points", json={"kind": "fp", "mode": "add", "amount": "1,000", "target": "role", "target_id": str(ROLE)})
        assert status == 200 and "1人" in data["message"]
        assert (await EconomyDB.get_member(GID, M1))["dp"] == before[M1] + 1000
        assert (await EconomyDB.get_member(GID, M2))["dp"] == before[M2]

        status, _ = await call(client, "POST", "/points", json={"kind": "fp", "mode": "set", "amount": 0, "target": "all"})
        assert status == 200
        assert all([(await EconomyDB.get_member(GID, m.id))["dp"] == 0 for m in guild.members])

        status, _ = await call(client, "POST", "/points", json={"kind": "xp", "mode": "add", "amount": 500, "target": "member", "target_id": str(M2)})
        assert status == 200 and (await EconomyDB.get_member(GID, M2))["xp"] == 500
        status, _ = await call(client, "POST", "/points", json={"kind": "xp", "mode": "remove", "amount": 200, "target": "member", "target_id": str(M2)})
        assert status == 200 and (await EconomyDB.get_member(GID, M2))["xp"] == 300

        bad = [
            {"kind": "xp", "mode": "set", "amount": 1, "target": "all"},          # XP の上書きはメンバー画面の「値を編集」で
            {"kind": "fp", "mode": "add", "amount": 0, "target": "all"},
            {"kind": "fp", "mode": "add", "amount": "abc", "target": "all"},
            {"kind": "fp", "mode": "add", "amount": 1, "target": "role", "target_id": str(GID)},  # @everyone はロール扱いしない
            {"kind": "fp", "mode": "add", "amount": 1, "target": "role", "target_id": "999"},
            {"kind": "fp", "mode": "add", "amount": 1, "target": "member", "target_id": str(BOT_UID)},
            {"kind": "fp", "mode": "add", "amount": 1, "target": "nobody"},
        ]
        for b in bad:
            status, _ = await call(client, "POST", "/points", json=b)
            assert status in (400, 404), b

        logs = await EconomyDB.get_admin_log(GID, None, limit=10)
        assert any("ロール イベント参加" in (r["detail"] or "") for r in logs)
        assert any(r["target_id"] == str(M2) for r in logs)

    run(tmp_path, body)


def test_dashboard_reset_server(tmp_path):
    async def body(client, guild):
        await EconomyDB.grant_xp(GID, M1, 1000)
        status, _ = await call(client, "POST", "/reset-server", json={"part": "xp", "confirm": "はい"})
        assert status == 400
        status, _ = await call(client, "POST", "/reset-server", uid=STAFF, json={"part": "xp", "confirm": "リセット"})
        assert status == 403
        status, data = await call(client, "POST", "/reset-server", json={"part": "xp", "confirm": "リセット"})
        assert status == 200 and "全員" in data["message"]
        assert (await EconomyDB.get_member(GID, M1))["xp"] == 0
        logs = await EconomyDB.get_admin_log(GID, None, limit=5)
        assert logs[0]["action"] == "サーバーリセット"

    run(tmp_path, body)
