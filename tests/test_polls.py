"""投票（economy/polls.py・cogs/poll.py）と、ダッシュボードの「投票」タブのAPI。

公開リポジトリなので、IDや名前はすべて架空のもの（サーバー 400000 など）。
チャンネルへの投稿は記録するだけの偽物で、Discord には何も送らない。
"""
import asyncio
import os
import sys
import time
import types

import discord
import pytest
from aiohttp.test_utils import TestClient, TestServer

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import features, polls as PL
from web.server import SESSION_COOKIE, Dashboard

GID, ADMIN, NOBODY, U1, U2, BOT_UID, CH = 400000, 400001, 400002, 400003, 400004, 400009, 410001
ORIGIN = "http://localhost"
NOW = 1_800_000_000


def setup_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    features.clear_cache()


async def make(**kw):
    data = PL.validate(kw.get("title", "好きなマップは？"), kw.get("description"), kw.get("options", ["Ascent", "Bind", "Haven"]),
                       kw.get("max_choices", 1), kw.get("closes_at"), NOW)
    return await PL.create(GID, **data, hide_results=kw.get("hide_results", False), created_by=ADMIN)


# ---------- 純粋な関数 ----------
def test_parse_options():
    assert PL.parse_options("・Ascent\n- Bind\n\n1. Haven\n2) Lotus\n  Split  ") == ["Ascent", "Bind", "Haven", "Lotus", "Split"]


@pytest.mark.parametrize("kw, message", [
    ({"title": " "}, "タイトル"),
    ({"options": ["A"]}, "2〜10"),
    ({"options": [str(i) for i in range(11)]}, "2〜10"),
    ({"options": ["A", "a"]}, "同じ選択肢"),
    ({"options": ["A", "x" * 81]}, "80文字"),
    ({"max_choices": 4}, "1〜3"),
    ({"max_choices": "x"}, "数字"),
    ({"closes_at": NOW + 30}, "1分以上先"),
    ({"closes_at": NOW + 31 * 86400}, "30日以内"),
])
def test_validate_errors(kw, message):
    args = {"title": "t", "description": None, "options": ["A", "B", "C"], "max_choices": 1, "closes_at": None, **kw}
    with pytest.raises(PL.PollError, match=message):
        PL.validate(args["title"], args["description"], args["options"], args["max_choices"], args["closes_at"], NOW)


def test_validate_ok():
    d = PL.validate("  t ", " ", [" A ", "B", ""], "2", NOW + 3600, NOW)
    assert d == {"title": "t", "description": None, "options": ["A", "B"], "max_choices": 2, "closes_at": NOW + 3600}


def test_gauge():
    assert PL.gauge(0) == "░" * 12
    assert PL.gauge(1) == "█" * 12
    assert PL.gauge(0.5) == "█" * 6 + "░" * 6
    assert PL.gauge(0.01).startswith("█")  # 票があれば最低1マス


def test_panel_text():
    poll = {"title": "好きなマップは？", "description": "1つ選んでね", "options": ["Ascent", "Bind"], "status": "open",
            "hide_results": False, "max_choices": 1, "closes_at": NOW + 3600}
    text = PL.panel_text(poll, {0: 3, 1: 1}, 4)
    assert "**Ascent**" in text and "75%" in text and "3票" in text and "25%" in text
    assert f"<t:{NOW + 3600}:R>" in text and "4人が投票" in text and "👑" not in text
    hidden = PL.panel_text({**poll, "hide_results": True}, {0: 3, 1: 1}, 4)
    assert "75%" not in hidden and "締め切り後に表示" in hidden
    closed = PL.panel_text({**poll, "hide_results": True, "status": "closed"}, {0: 3, 1: 1}, 4)
    assert "75%" in closed and "👑" in closed and "締め切りました" in closed
    assert len(PL.panel_text({**poll, "description": "x" * 1000, "options": ["o" * 80] * 10}, {}, 0)) < 4096


# ---------- DB ----------
def test_vote_flow(tmp_path):
    setup_db(tmp_path)

    async def main():
        pid = await make(max_choices=2)
        await PL.vote(pid, GID, U1, [0], NOW)
        await PL.vote(pid, GID, U2, [0, 2], NOW)
        assert await PL.counts(pid) == ({0: 2, 2: 1}, 2)
        await PL.vote(pid, GID, U1, [1], NOW)  # 選び直すと入れ替わる
        assert await PL.my_choices(pid, U1) == [1]
        with pytest.raises(PL.PollError, match="2つまで"):
            await PL.vote(pid, GID, U1, [0, 1, 2], NOW)
        with pytest.raises(PL.PollError, match="選択肢"):
            await PL.vote(pid, GID, U1, [5], NOW)
        with pytest.raises(PL.PollError, match="見つかりません"):
            await PL.vote(pid, GID + 1, U1, [0], NOW)
        assert await PL.my_choices(pid, U1) == [1]  # 失敗したときは前の投票が残る
        await PL.vote(pid, GID, U1, [], NOW)  # 取り消し
        assert await PL.counts(pid) == ({0: 1, 2: 1}, 1)
        assert await PL.close(pid) and not await PL.close(pid)
        with pytest.raises(PL.PollError, match="締め切られて"):
            await PL.vote(pid, GID, U1, [0], NOW)

    asyncio.run(main())


def test_expired(tmp_path):
    setup_db(tmp_path)

    async def main():
        pid = await make(closes_at=NOW + 3600)
        await make()  # 締め切りなし
        assert await PL.list_expired(NOW) == []
        assert [p["id"] for p in await PL.list_expired(NOW + 3600)] == [pid]
        with pytest.raises(PL.PollError, match="締め切られて"):
            await PL.vote(pid, GID, U1, [0], NOW + 3601)  # 自動で締め切る前でも、時刻を過ぎたら受け付けない

    asyncio.run(main())


# ---------- Discord のパネル ----------
def test_panel_view_components():
    from cogs import poll as cog

    poll = {"id": 7, "options": ["A", "B", "C"], "max_choices": 2, "status": "open"}

    async def main():
        view = cog.panel_view(poll)
        select = view.children[0].item
        assert select.custom_id == "poll:7:pick" and select.max_values == 2 and len(select.options) == 3
        assert [c.item.custom_id for c in view.children[1:]] == ["poll:7:me", "poll:7:clear"]
        assert cog.panel_view({**poll, "status": "closed"}) is None

    asyncio.run(main())


# ---------- ダッシュボード ----------
class FakeMessage:
    def __init__(self, channel, mid, embed, view):
        self.channel, self.id, self.embed, self.view = channel, mid, embed, view
        self.jump_url = f"https://discord.com/channels/{GID}/{channel.id}/{mid}"
        self.deleted = False


class FakeChannel(discord.TextChannel):
    """isinstance(…, discord.TextChannel) を通るテスト用チャンネル"""

    def permissions_for(self, member):
        return types.SimpleNamespace(view_channel=True, send_messages=True, embed_links=True)

    async def send(self, embed=None, view=None, **kwargs):
        msg = FakeMessage(self, 500000 + len(self.sent), embed, view)
        self.sent.append(msg)
        return msg

    def get_partial_message(self, mid):
        msg = next(m for m in self.sent if m.id == mid)
        channel = self

        class Partial:
            async def edit(self, embed=None, view=None):
                msg.embed, msg.view = embed, view

            async def delete(self):
                msg.deleted = True

            async def reply(self, content, **kwargs):
                channel.replies.append(content)
        return Partial()


def fake_channel():
    ch = object.__new__(FakeChannel)
    ch.id, ch.name, ch.sent, ch.replies = CH, "投票", [], []
    return ch


class FakeGuild:
    def __init__(self):
        self.id, self.name = GID, "テストサーバー"
        self.channel = fake_channel()
        self.members = []
        self.me = None

    def get_member(self, uid):
        return next((m for m in self.members if m.id == uid), None)

    def get_channel(self, cid):
        return self.channel if cid == CH else None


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
    m = types.SimpleNamespace(id=uid, display_name=f"user{uid}", bot=bot,
                              display_avatar=types.SimpleNamespace(url="https://cdn.discordapp.com/embed/avatars/0.png"),
                              guild_permissions=types.SimpleNamespace(manage_guild=manage, administrator=manage))
    guild.members.append(m)
    return m


def run(tmp_path, body):
    from cogs import poll as cog_mod

    setup_db(tmp_path)
    guild = FakeGuild()
    add_member(guild, ADMIN, True)
    add_member(guild, NOBODY, False)
    guild.me = add_member(guild, BOT_UID, True, bot=True)
    bot = FakeBot(guild)
    cog = cog_mod.PollCog(bot)
    bot.cogs["PollCog"] = cog

    async def main():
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


def test_dashboard_polls(tmp_path):
    async def body(client, guild, cog):
        payload = {"channel_id": str(CH), "title": "好きなマップは？", "description": "", "options": ["Ascent", "Bind"],
                   "max_choices": 1, "closes_at": int(time.time()) + 3600, "hide_results": False}
        status, _ = await call(client, "POST", "/polls", uid=NOBODY, json=payload)
        assert status == 403
        status, data = await call(client, "POST", "/polls", json={**payload, "options": ["Ascent"]})
        assert status == 400 and "2〜10" in data["error"]

        status, data = await call(client, "POST", "/polls", json=payload)
        assert status == 200, data
        pid = data["poll"]["id"]
        msg = guild.channel.sent[0]
        assert "好きなマップは？" in msg.embed.description and msg.view is not None

        await PL.vote(pid, GID, ADMIN, [1], time.time())
        status, data = await call(client, "GET", "/polls")
        p = data["polls"][0]
        assert p["voters"] == 1 and p["results"][1]["count"] == 1 and p["results"][1]["leader"] and p["status"] == "open"

        status, data = await call(client, "POST", f"/polls/{pid}/close")
        assert status == 200 and data["poll"]["status"] == "closed"
        assert msg.view is None and "締め切りました" in msg.embed.description and guild.channel.replies
        status, _ = await call(client, "POST", f"/polls/{pid}/close")
        assert status == 400

        status, _ = await call(client, "DELETE", f"/polls/{pid}")
        assert status == 200 and msg.deleted and await PL.get(pid) is None
        status, _ = await call(client, "DELETE", f"/polls/{pid}")
        assert status == 404

    run(tmp_path, body)
