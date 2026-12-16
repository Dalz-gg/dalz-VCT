"""ダッシュボードのマイページ用API（web/member_api.py、/api/my/...）。

サーバー管理の権限が無いメンバーがログインしたときに使う。中身はサイト用API（test_site_api.py）と同じなので、
ここでは「本人はログインで決まる」「ほかの人のデータは出さない」「OFF の機能は使えない」を確かめる。
公開リポジトリなので、IDや名前はすべて架空のもの（サーバー 100000 など。test_site_api.py と同じ）。
"""
import asyncio
import os
import sys
import types

from aiohttp.test_utils import TestClient, TestServer

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import config, features
from economy.db import EconomyDB
from web.server import SESSION_COOKIE, Dashboard
from test_site_api import BOT_UID, GID, OTHER, UID, FakeBot, FakeGuild, fake_member

STAFF = "100004"
ORIGIN = "http://localhost"


def perms(manage=False):
    return types.SimpleNamespace(manage_guild=manage, administrator=manage)


def run(tmp_path, body):
    edb.DB_PATH = str(tmp_path / "economy.db")
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")
    features.clear_cache()
    guild = FakeGuild(GID)
    fake_member(guild, UID).guild_permissions = perms()
    fake_member(guild, STAFF, name="スタッフ").guild_permissions = perms(manage=True)
    fake_member(guild, BOT_UID, bot=True, name="ボット").guild_permissions = perms()
    bot = FakeBot(guild)
    bot.guilds = [guild]

    async def main():
        dashboard = Dashboard(bot, ORIGIN, "dummy", 0)
        for uid in (UID, STAFF, OTHER):
            dashboard.sessions[dashboard._sid_key(f"sid{uid}")] = {"user": {"id": uid, "name": "x", "avatar": ""}, "expires": 10 ** 12}
        async with TestClient(TestServer(dashboard.app)) as client:
            await body(client, bot)

    asyncio.run(main())


async def call(client, method, path, uid=UID, json=None, origin=ORIGIN, **params):
    client.session.cookie_jar.clear()
    if uid:
        client.session.cookie_jar.update_cookies({SESSION_COOKIE: f"sid{uid}"})
    if method == "GET":
        params = {"guild_id": GID, **params}
    res = await client.request(method, path, params=params, json=json, headers={"Origin": origin} if origin else {})
    if res.content_type == "application/json":
        return res.status, await res.json()
    return res.status, await res.read()


def test_me_lists_member_guilds(tmp_path):
    async def body(client, bot):
        status, data = await call(client, "GET", "/api/me")
        g = data["guilds"][0]
        assert status == 200 and g["manage"] is False and g["features"]["economy"] is True  # 管理できなくても出る（マイページ）
        status, data = await call(client, "GET", "/api/me", uid=STAFF)
        assert data["guilds"][0]["manage"] is True and data["guilds"][0]["features"] is None
        status, data = await call(client, "GET", "/api/me", uid=OTHER)
        assert data["guilds"] == []  # メンバーでないサーバーは出ない
        # 管理画面のAPIは今までどおり、サーバー管理の権限が要る
        status, _ = await call(client, "GET", f"/api/guilds/{GID}")
        assert status == 403

    run(tmp_path, body)


def test_my_data_is_logged_in_member(tmp_path):
    async def body(client, bot):
        status, _ = await call(client, "GET", "/api/my/me", uid=None)
        assert status == 401
        status, data = await call(client, "GET", "/api/my/me")
        assert status == 200 and data["member"]["discord_id"] == UID
        status, data = await call(client, "GET", "/api/my/me", uid=OTHER)
        assert status == 404 and data["error"] == "not_member"
        # ほかのメンバーのカードは出さない
        status, _ = await call(client, "GET", f"/api/my/members/{STAFF}/card.png")
        assert status == 404
        # 書き換えは自分のサイトからだけ
        status, _ = await call(client, "POST", "/api/my/me/bio", json={"guild_id": GID, "bio": "よろしく"}, origin="https://evil.example")
        assert status == 403
        status, data = await call(client, "POST", "/api/my/me/bio", json={"guild_id": GID, "bio": "よろしく"})
        assert status == 200 and (await EconomyDB.get_member(GID, UID))["bio"] == "よろしく"
        assert (await EconomyDB.get_member(GID, STAFF))["bio"] is None
        status, data = await call(client, "POST", "/api/my/me/daily", json={"guild_id": GID})
        assert status == 200 and data["ok"]
        status, data = await call(client, "POST", "/api/my/me/daily", json={"guild_id": GID})
        assert status == 409 and "まだ受け取れません" in data["message"]

    run(tmp_path, body)


def test_feature_off_blocks(tmp_path):
    async def body(client, bot):
        await features.set_enabled(GID, "blackjack", False)
        status, data = await call(client, "GET", "/api/my/games/blackjack")
        assert status == 403 and data["error"] == "feature_off" and "ブラックジャック" in data["message"]
        status, _ = await call(client, "POST", "/api/my/games/blackjack/start", json={"guild_id": GID, "bet": 100})
        assert status == 403
        status, _ = await call(client, "GET", "/api/my/shop")
        assert status == 200
        await features.set_enabled(GID, "economy", False)  # レベル・FP が OFF ならショップも使えない
        status, _ = await call(client, "GET", "/api/my/shop")
        assert status == 403
        status, _ = await call(client, "POST", "/api/my/me/daily", json={"guild_id": GID})
        assert status == 403
        status, _ = await call(client, "GET", "/api/my/me")  # マイページの基本の情報は見られる
        assert status == 200

    run(tmp_path, body)


def test_card_images(tmp_path):
    async def body(client, bot):
        res = await client.get("/cards/s1.png")
        assert res.status == 200 and res.content_type == "image/png"
        res = await client.get("/cards/back.png")
        assert res.status == 200
        res = await client.get("/cards/x99.png")
        assert res.status == 404

    run(tmp_path, body)


def test_ranks_in_guild(tmp_path):
    async def body(client, bot):
        guild = bot.guild
        for uid, xp in ((UID, 500), ("100005", 2000)):
            if not guild.get_member(int(uid)):
                fake_member(guild, uid, name="ほかの人").guild_permissions = perms()
            await EconomyDB.grant_xp(GID, uid, xp)
        status, data = await call(client, "GET", "/api/my/me/ranks")
        assert status == 200
        assert data["ranks"]["level"] == {"rank": 2, "of": 2}
        assert data["ranks"]["accuracy"]["rank"] is None and data["min_picks"] >= 1
        await features.set_enabled(GID, "economy", False)
        status, _ = await call(client, "GET", "/api/my/me/ranks")
        assert status == 403

    run(tmp_path, body)


def test_my_page_route(tmp_path):
    async def body(client, bot):
        client.session.cookie_jar.clear()
        res = await client.get("/me", allow_redirects=False)
        # ログインしていなくても HTML は返す（Discord などのリンクのプレビュー用）。データの API は 401
        assert res.status == 200
        html = await res.text()
        assert 'property="og:image"' in html and "__BASE__" not in html and "/static/og/mypage.png" in html
        assert (await client.get("/api/my/guilds")).status == 401
        assert (await client.get("/static/og/mypage.png")).status == 200
        res = await client.get("/")
        assert "/static/og/mypage.png" in await res.text()  # ダッシュボードのリンクもマイページとして見せる
        client.session.cookie_jar.update_cookies({SESSION_COOKIE: f"sid{UID}"})
        res = await client.get("/me", allow_redirects=False)
        assert res.status == 200 and "/static/me/me.js" in await res.text()
        res = await client.get("/static/me/site/member.css")
        assert res.status == 200

    run(tmp_path, body)
