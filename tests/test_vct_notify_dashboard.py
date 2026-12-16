"""ダッシュボードの「VCT の自動お知らせ」: 投稿先の保存・止める・試しに送る"""
import asyncio
import os
import sys
import types

import discord
from aiohttp.test_utils import TestClient, TestServer

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import cogs.vct as vct  # noqa: E402
import economy.db as edb  # noqa: E402
from economy import config  # noqa: E402
from web.server import SESSION_COOKIE, Dashboard  # noqa: E402

GID, ADMIN, NOBODY, BOT_UID = 300000, 300001, 300002, 300009
NEWS_CH, BLOCKED_CH, ROLE = 310001, 310002, 320001
ORIGIN = "http://localhost"


class FakeText(discord.TextChannel):
    """isinstance(…, discord.TextChannel) を通るテスト用チャンネル"""
    category = None
    position = 0

    def permissions_for(self, member):
        ok = self.id != BLOCKED_CH
        return types.SimpleNamespace(view_channel=True, send_messages=ok, embed_links=ok)

    async def send(self, content=None, embed=None, allowed_mentions=None):
        self.sent.append((content, embed))


def text_channel(cid, name):
    ch = object.__new__(FakeText)
    ch.id, ch.name, ch.sent = cid, name, []
    return ch


class FakeRole:
    def __init__(self, rid, name):
        self.id, self.name, self.managed = rid, name, False
        self.color = types.SimpleNamespace(value=0)

    def is_default(self):
        return False


class FakeGuild:
    def __init__(self):
        self.id, self.name, self.icon, self.member_count = GID, "テストサーバー", None, 3
        self.text_channels = [text_channel(NEWS_CH, "vct-news"), text_channel(BLOCKED_CH, "読み取り専用")]
        self.forums, self.categories = [], []
        self.roles = [FakeRole(ROLE, "VCT通知")]
        self.members = []
        self.me = None

    def get_member(self, uid):
        return next((m for m in self.members if m.id == uid), None)

    def get_channel(self, cid):
        return next((c for c in self.text_channels if c.id == cid), None)

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)


class FakeBot:
    def __init__(self, guild):
        self.guild, self.guilds, self.cogs = guild, [guild], {}

    def get_guild(self, gid):
        return self.guild if gid == self.guild.id else None

    def get_channel(self, cid):
        return self.guild.get_channel(cid)

    def get_cog(self, name):
        return self.cogs.get(name)


def add_member(guild, uid, manage, bot=False):
    m = types.SimpleNamespace(id=uid, display_name=f"user{uid}", bot=bot, nick=None, guild_avatar=None,
                              display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
                              guild_permissions=types.SimpleNamespace(manage_guild=manage, administrator=manage))
    guild.members.append(m)
    return m


def run(tmp_path, body, monkeypatch):
    edb.DB_PATH = str(tmp_path / "economy.db")
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")
    monkeypatch.setattr(vct, "DB_PATH", str(tmp_path / "vct.db"))
    guild = FakeGuild()
    add_member(guild, ADMIN, True)
    add_member(guild, NOBODY, False)
    guild.me = add_member(guild, BOT_UID, True, bot=True)
    bot = FakeBot(guild)
    cog = vct.VCTCog(bot)
    bot.cogs["VCTCog"] = cog

    async def main():
        await cog.init_db()
        dashboard = Dashboard(bot, ORIGIN, "dummy", 0)
        for uid in (ADMIN, NOBODY):
            dashboard.sessions[dashboard._sid_key(f"sid{uid}")] = {"user": {"id": str(uid), "name": "x", "avatar": ""}, "expires": 10 ** 12}
        async with TestClient(TestServer(dashboard.app)) as client:
            await body(client, guild, cog)

    asyncio.run(main())


async def call(client, method, path, uid=ADMIN, json=None):
    client.session.cookie_jar.clear()
    client.session.cookie_jar.update_cookies({SESSION_COOKIE: f"sid{uid}"})
    res = await client.request(method, f"/api/guilds/{GID}{path}", json=json, headers={"Origin": ORIGIN})
    return res.status, await res.json()


def test_save_show_and_stop(tmp_path, monkeypatch):
    async def body(client, guild, cog):
        status, data = await call(client, "GET", "")
        assert status == 200
        assert data["vct_notify"]["news"] == {"channel_id": None, "role_id": None, "found": None}

        status, data = await call(client, "POST", "/vct-notify",
                                  json={"kind": "news", "channel_id": str(NEWS_CH), "role_id": str(ROLE)})
        assert status == 200, data
        assert "#vct-news" in data["message"]
        assert await cog.notify_settings(GID) == {"news": (NEWS_CH, ROLE)}

        _, data = await call(client, "GET", "")
        assert data["vct_notify"]["news"] == {"channel_id": str(NEWS_CH), "role_id": str(ROLE), "found": True}
        assert data["vct_notify"]["start"]["channel_id"] is None

        status, data = await call(client, "POST", "/vct-notify", json={"kind": "news", "channel_id": None})
        assert status == 200
        assert await cog.notify_settings(GID) == {}
    run(tmp_path, body, monkeypatch)


def test_rejects_bad_input_and_non_staff(tmp_path, monkeypatch):
    async def body(client, guild, cog):
        status, data = await call(client, "POST", "/vct-notify", json={"kind": "news", "channel_id": str(BLOCKED_CH)})
        assert status == 400 and "投稿できません" in data["error"]
        status, data = await call(client, "POST", "/vct-notify",
                                  json={"kind": "news", "channel_id": str(NEWS_CH), "role_id": "999"})
        assert status == 400 and "ロール" in data["error"]
        status, _ = await call(client, "POST", "/vct-notify", json={"kind": "weather", "channel_id": str(NEWS_CH)})
        assert status == 400
        status, _ = await call(client, "POST", "/vct-notify", uid=NOBODY, json={"kind": "news", "channel_id": str(NEWS_CH)})
        assert status == 403
        assert await cog.notify_settings(GID) == {}
    run(tmp_path, body, monkeypatch)


def test_send_latest_news(tmp_path, monkeypatch):
    async def fake_news(session):
        return [{"id": "b", "title": "新しい記事", "url": "https://example.com/news/b", "published": "2026-12-11T09:00:00+09:00"},
                {"id": "a", "title": "古い記事", "url": "https://example.com/news/a"}]

    async def fake_image(session, url):
        return None

    monkeypatch.setattr(vct.client, "fetch_news", fake_news)
    monkeypatch.setattr(vct.client, "fetch_og_image", fake_image)

    async def body(client, guild, cog):
        status, data = await call(client, "POST", "/vct-notify/test")
        assert status == 400 and "先に" in data["error"]

        await call(client, "POST", "/vct-notify", json={"kind": "news", "channel_id": str(NEWS_CH), "role_id": str(ROLE)})
        status, data = await call(client, "POST", "/vct-notify/test")
        assert status == 200, data
        assert "新しい記事" in data["message"]
        content, embed = guild.get_channel(NEWS_CH).sent[-1]
        assert content == f"<@&{ROLE}>"
        assert embed.title == "新しい記事"
        assert not embed.fields  # 埋め込みはフィールドを使わない
    run(tmp_path, body, monkeypatch)


def test_news_loop_sends_articles_added_late(tmp_path, monkeypatch):
    """発表日(公開日)から数日たってサイトに入った記事も流す。7日より前のものは流さない"""
    now = 1_800_000_000.0
    day = 86400
    iso = lambda t: __import__("datetime").datetime.fromtimestamp(t, __import__("datetime").timezone.utc).isoformat()
    feed = [{"id": "old", "title": "前からある記事", "url": "https://example.com/news/old", "published": iso(now - 10 * day)}]

    async def fake_news(session):
        return list(feed)

    async def fake_image(session, url):
        return None

    monkeypatch.setattr(vct.client, "fetch_news", fake_news)
    monkeypatch.setattr(vct.client, "fetch_og_image", fake_image)
    monkeypatch.setattr(vct.time, "time", lambda: now)

    async def body(client, guild, cog):
        await call(client, "POST", "/vct-notify", json={"kind": "news", "channel_id": str(NEWS_CH)})
        sent = guild.get_channel(NEWS_CH).sent
        await cog.news_loop.coro(cog)  # 初回は今ある記事を「見た」にするだけ
        assert sent == []
        feed[:0] = [
            {"id": "late", "title": "3日前に発表・今日入った記事", "url": "https://example.com/news/late", "published": iso(now - 3 * day)},
            {"id": "stale", "title": "8日前の記事", "url": "https://example.com/news/stale", "published": iso(now - 8 * day)},
        ]
        await cog.news_loop.coro(cog)
        assert [e.title for _, e in sent] == ["3日前に発表・今日入った記事"]
        await cog.news_loop.coro(cog)  # 同じ記事は2回流さない
        assert len(sent) == 1
    run(tmp_path, body, monkeypatch)
