"""荒らし対策（economy/antispam.py・cogs/antispam.py・ダッシュボードの API）。

公開リポジトリなので、IDや名前はすべて架空のもの（サーバー 700000 など）。
Discord には何も送らない（メッセージ・メンバーは呼ばれた操作を記録するだけの偽物）。
"""
import asyncio
import datetime
import os
import sys
import types

import discord

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import antispam as guard
from cogs.antispam import AntiSpamCog

GID, UID, UID2, CH, CH2, LOG, ROLE_OK = 700000, 700001, 700002, 710001, 710002, 710009, 720001


def on_settings(**rules):
    s = guard.default_settings()
    s["enabled"] = True
    for key, conf in rules.items():
        (s["escalation"] if key == "escalation" else s["rules"][key]).update(conf)
    return guard.normalize(s)


# ==========================================
# 設定の正規化
# ==========================================
def test_normalize_fills_defaults_and_clamps():
    s = guard.normalize({"enabled": True, "rules": {"flood": {"count": 999, "seconds": -5, "action": "explode"}},
                         "exempt_roles": ["1", "x", "1", 2], "log_channel": "abc"})
    assert s["enabled"] is True
    assert s["rules"]["flood"]["count"] == 30 and s["rules"]["flood"]["seconds"] == 2
    assert s["rules"]["flood"]["action"] == "timeout"  # 知らない対処は初期値のまま
    assert s["exempt_roles"] == ["1", "2"]
    assert s["log_channel"] is None
    assert set(s["rules"]) == set(guard.RULE_MAP)
    assert guard.normalize(None) == guard.default_settings()
    assert guard.default_settings()["enabled"] is False  # 何も設定していないサーバーでは動かない


def test_normalize_lists():
    s = guard.normalize({"rules": {"links": {"allow": "https://www.YouTube.com/watch\nexample\n  twitch.tv  "},
                                   "words": {"words": ["  ばか ", "", "ばか", "x" * 100]}}})
    assert s["rules"]["links"]["allow"] == ["youtube.com", "twitch.tv"]
    assert s["rules"]["words"]["words"] == ["ばか", "x" * guard.ITEM_MAX]
    # 参加のルールに「注意する」は無い
    assert guard.normalize({"rules": {"raid": {"action": "warn"}}})["rules"]["raid"]["action"] == "notify"


# ==========================================
# 中身の判定
# ==========================================
def test_check_content_rules():
    s = on_settings(links={"on": True}, words={"on": True, "words": ["ＮＧ"]}, emoji={"on": True, "count": 5},
                    lines={"on": True, "count": 5})
    rules = lambda text, **kw: [v.rule for v in guard.check_content(s, text, **kw)]
    assert rules("こんにちは") == []
    assert rules("hi", mentions=6) == ["mentions"]
    assert rules("@everyone 見て") == ["everyone"]
    assert rules("@everyone 見て", can_everyone=True) == []
    assert rules("discord.gg/abcde 来て") == ["invites"]
    assert rules("https://discord.gg/mine", own_invite=lambda c: c == "mine") == []
    assert rules("https://www.youtube.com/watch?v=1 と https://m.twitch.tv/x") == []
    assert rules("https://evil.example.com/x") == ["links"]
    assert rules("これはng です") == ["words"]  # 全角・大文字小文字の違いは無視
    assert rules("😀😀😀<:a:123456789012345678>😀") == ["emoji"]
    assert rules("a\nb\nc\nd\ne") == ["lines"]


def test_strongest_prefers_heavier_action():
    s = on_settings(invites={"action": "warn"}, mentions={"action": "ban"})
    v = guard.strongest(s, guard.check_content(s, "discord.gg/abc", mentions=10))
    assert v.rule == "mentions"


def test_tracker_flood_duplicate_and_escalation():
    s = on_settings(flood={"count": 4, "seconds": 5}, duplicate={"count": 3, "seconds": 30},
                    escalation={"on": True, "count": 2, "hours": 1})
    t = guard.Tracker()
    hits = []
    for i in range(4):
        hits = t.add_message(GID, UID, guard.Sent(100 + i, CH, i, guard.content_key(f"msg{i}")), s)
    assert [v.rule for v, _ in hits] == ["flood"] and len(hits[0][1]) == 4
    t2 = guard.Tracker()
    for i in range(3):  # チャンネルをまたいでも同じ内容を数える
        hits = t2.add_message(GID, UID, guard.Sent(100 + i * 10, CH if i % 2 else CH2, i, guard.content_key("買って！ ")), s)
    assert [v.rule for v, _ in hits] == ["duplicate"]
    assert t2.add_message(GID, UID2, guard.Sent(200, CH, 9, guard.content_key("買って！")), s) == []  # 別の人は別に数える
    assert t.strike(GID, UID, 0, s) is False
    assert t.strike(GID, UID, 10, s) is True
    assert t.strike(GID, UID, 20, s) is False  # 数え直し
    assert t.strike(GID, UID, 20 + 3601 + 10, s) is False  # 1時間より前の違反は数えない


def test_tracker_raid():
    s = on_settings(raid={"on": True, "count": 3, "seconds": 10, "lock_minutes": 1})
    t = guard.Tracker()
    assert t.add_join(GID, 1, 0, s) == (False, [])
    assert t.add_join(GID, 2, 1, s) == (False, [])
    assert t.add_join(GID, 3, 2, s) == (True, [1, 2, 3])
    assert t.add_join(GID, 4, 30, s) == (False, [4])  # 警戒中は1人ずつ
    assert t.add_join(GID, 5, 200, s) == (False, [])  # 警戒が終わった


# ==========================================
# BOT（cogs/antispam.py）
# ==========================================
class Perms:
    def __init__(self, **kw):
        for k in ("administrator", "manage_messages", "manage_guild", "mention_everyone"):
            setattr(self, k, kw.get(k, False))


class FakeChannel:
    def __init__(self, cid, guild):
        self.id, self.guild, self.name, self.parent_id, self.category_id = cid, guild, f"ch{cid}", None, None
        self.mention = f"<#{cid}>"
        self.deleted, self.sent = [], []
        self.staff = set()

    def permissions_for(self, member):
        return Perms(manage_messages=member.id in self.staff)

    async def delete_messages(self, objs):
        self.deleted += [o.id for o in objs]

    def get_partial_message(self, mid):
        channel = self

        class P:
            async def delete(self):
                channel.deleted.append(mid)
        return P()

    async def send(self, content=None, **kw):
        self.sent.append((content, kw))


class FakeMember:
    def __init__(self, uid, guild, roles=(), created_days=365):
        self.id, self.guild, self.bot = uid, guild, False
        self.roles = [types.SimpleNamespace(id=r) for r in roles]
        self.display_name = f"user{uid}"
        self.mention = f"<@{uid}>"
        self.created_at = discord.utils.utcnow() - datetime.timedelta(days=created_days)
        self.actions = []

    def __str__(self):
        return self.display_name

    async def timeout(self, delta, reason=None):
        self.actions.append(("timeout", int(delta.total_seconds() // 60)))

    async def kick(self, reason=None):
        self.actions.append(("kick",))

    async def send(self, **kw):
        self.actions.append(("dm",))


class FakeGuild:
    def __init__(self):
        self.id, self.name, self.vanity_url_code = GID, "テストサーバー", None
        self.channels = {}
        self.members = {}
        self.bans = []

    def get_channel(self, cid):
        return self.channels.get(cid)

    get_channel_or_thread = get_channel

    def get_member(self, uid):
        return self.members.get(uid)

    async def ban(self, member, reason=None, delete_message_seconds=0):
        self.bans.append(member.id)


class FakeMessage:
    _next = 1

    def __init__(self, guild, channel, author, content="", mentions=()):
        FakeMessage._next += 1
        self.id, self.guild, self.channel, self.author, self.content = FakeMessage._next, guild, channel, author, content
        self.webhook_id, self.type, self.attachments = None, discord.MessageType.default, []
        self.raw_mentions, self.raw_role_mentions = list(mentions), []


def make_world(tmp_path, **rules):
    edb.DB_PATH = str(tmp_path / "economy.db")
    guard.clear_cache()
    guild = FakeGuild()
    for cid in (CH, CH2):
        guild.channels[cid] = FakeChannel(cid, guild)
    member = FakeMember(UID, guild)
    guild.members[UID] = member
    async def fetch_invite(code, with_counts=False):  # 招待コード "own..." はこのサーバー、ほかは別のサーバー
        return types.SimpleNamespace(guild=types.SimpleNamespace(id=GID if code.startswith("own") else 799999))
    bot = types.SimpleNamespace(fetch_invite=fetch_invite)
    cog = AntiSpamCog(bot)
    now = [1000.0]
    cog.clock = lambda: now[0]
    return guild, member, cog, now


def test_cog_flood_deletes_and_times_out(tmp_path):
    guild, member, cog, now = make_world(tmp_path)

    async def main():
        await guard.save(GID, on_settings(flood={"count": 3, "seconds": 5, "action": "timeout", "minutes": 10},
                                          escalation={"on": False}))
        ch = guild.channels[CH]
        for i in range(3):
            now[0] += 1
            await cog.on_message(FakeMessage(guild, ch, member, f"spam {i}"))
        assert len(ch.deleted) == 3
        assert ("timeout", 10) in member.actions
        assert ("dm",) in member.actions
        # 続けて送っても、もう一度タイムアウトはしない（消すだけ）
        now[0] += 1
        await cog.on_message(FakeMessage(guild, ch, member, "spam 4"))
        assert member.actions.count(("timeout", 10)) == 1
        assert len(ch.deleted) == 4
        events = await guard.events(GID)
        assert len(events) == 1 and events[0]["rule"] == "flood"

    asyncio.run(main())


def test_cog_disabled_exempt_and_staff(tmp_path):
    guild, member, cog, now = make_world(tmp_path)
    ch = guild.channels[CH]

    async def main():
        msg = lambda: FakeMessage(guild, ch, member, "@everyone discord.gg/zzz")
        await cog.on_message(msg())  # 何も設定していない（無効）
        assert ch.deleted == []
        s = on_settings()
        s["exempt_channels"] = [str(CH)]
        await guard.save(GID, s)
        await cog.on_message(msg())
        assert ch.deleted == []
        s["exempt_channels"] = []
        await guard.save(GID, s)
        ch.staff.add(UID)  # メッセージ管理の権限がある人は見ない
        await cog.on_message(msg())
        assert ch.deleted == []
        ch.staff.clear()
        await cog.on_message(msg())
        assert len(ch.deleted) == 1
        assert ch.sent and "<@700001>" in ch.sent[0][0]  # 注意のメッセージ
        await cog.on_message(FakeMessage(guild, ch, member, "うちの招待 discord.gg/own123"))
        assert len(ch.deleted) == 1  # このサーバーの招待リンクはそのまま

    asyncio.run(main())


def test_cog_escalation_bans(tmp_path):
    guild, member, cog, now = make_world(tmp_path)
    ch = guild.channels[CH]

    async def main():
        await guard.save(GID, on_settings(words={"on": True, "words": ["荒らし語"], "action": "warn"},
                                          escalation={"on": True, "count": 2, "hours": 1, "action": "ban"}))
        await cog.on_message(FakeMessage(guild, ch, member, "荒らし語"))
        assert guild.bans == []
        now[0] += 60  # 同じルールで続けて対処しない時間（30秒）が過ぎた
        await cog.on_message(FakeMessage(guild, ch, member, "また荒らし語"))
        assert guild.bans == [UID]

    asyncio.run(main())


def test_cog_edit_is_checked(tmp_path):
    guild, member, cog, now = make_world(tmp_path)
    ch = guild.channels[CH]

    async def main():
        await guard.save(GID, on_settings(words={"on": True, "words": ["ダメ"], "action": "none"}))
        before = FakeMessage(guild, ch, member, "ふつう")
        after = FakeMessage(guild, ch, member, "ダメな言葉")
        after.id = before.id
        await cog.on_message_edit(before, after)
        assert ch.deleted == [before.id]

    asyncio.run(main())


def test_cog_new_account_and_raid(tmp_path):
    guild, member, cog, now = make_world(tmp_path)

    async def main():
        await guard.save(GID, on_settings(new_account={"on": True, "days": 7, "action": "kick"},
                                          raid={"on": True, "count": 3, "seconds": 60, "action": "timeout", "minutes": 30}))
        young = FakeMember(UID2, guild, created_days=1)
        guild.members[UID2] = young
        await cog.on_member_join(young)
        assert young.actions[-1] == ("kick",)
        joiners = [FakeMember(730000 + i, guild) for i in range(3)]
        for m in joiners:
            guild.members[m.id] = m
            now[0] += 1
            await cog.on_member_join(m)
        # 3人目で検知（作ったばかりの人を含めて数える）→ まだ残っている人をタイムアウト
        assert all(("timeout", 30) in m.actions for m in joiners)
        rules = [e["rule"] for e in await guard.events(GID)]
        assert "raid" in rules and "new_account" in rules

    asyncio.run(main())


# ==========================================
# ダッシュボードの API
# ==========================================
def test_dashboard_antispam_api(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from web.server import SESSION_COOKIE, Dashboard

    edb.DB_PATH = str(tmp_path / "economy.db")
    guard.clear_cache()
    ADMIN, STAFF, ORIGIN = 700101, 700102, "http://localhost"

    def perms(**kw):
        base = dict(manage_guild=False, administrator=False, ban_members=False, kick_members=False,
                    manage_messages=False, moderate_members=False)
        base.update(kw)
        return types.SimpleNamespace(**base)

    class G:
        id, name = GID, "テストサーバー"

        def __init__(self):
            self.me = types.SimpleNamespace(id=1, guild_permissions=perms(manage_messages=True, moderate_members=True),
                                            top_role=types.SimpleNamespace(name="テストBOT"))
            self.people = {
                ADMIN: types.SimpleNamespace(id=ADMIN, guild_permissions=perms(manage_guild=True, administrator=True)),
                STAFF: types.SimpleNamespace(id=STAFF, guild_permissions=perms(manage_guild=True)),
            }

        def get_member(self, uid):
            return self.people.get(uid)

        def get_role(self, rid):
            return types.SimpleNamespace(id=rid) if rid == ROLE_OK else None

        def get_channel(self, cid):
            return None

        get_channel_or_thread = get_channel

    guild = G()
    bot = types.SimpleNamespace(guilds=[guild], get_guild=lambda gid: guild if gid == GID else None, get_cog=lambda n: None)

    async def main():
        dash = Dashboard(bot, ORIGIN, "dummy", 0)
        for uid in (ADMIN, STAFF):
            dash.sessions[dash._sid_key(f"sid{uid}")] = {"user": {"id": str(uid), "name": "x", "avatar": ""}, "expires": 10 ** 12}
        async with TestClient(TestServer(dash.app)) as client:
            async def call(method, path="", uid=ADMIN, json=None):
                client.session.cookie_jar.clear()
                client.session.cookie_jar.update_cookies({SESSION_COOKIE: f"sid{uid}"})
                res = await client.request(method, f"/api/guilds/{GID}/antispam{path}", json=json, headers={"Origin": ORIGIN})
                return res.status, await res.json()

            status, body = await call("GET")
            assert status == 200 and body["settings"]["enabled"] is False
            assert {r["key"] for r in body["meta"]["rules"]} == set(guard.RULE_MAP)

            s = body["settings"]
            s["enabled"] = True
            s["exempt_roles"] = [str(ROLE_OK), "123"]  # 無いロールは外す
            s["rules"]["flood"]["count"] = 500
            status, body = await call("PUT", json={"settings": s})
            assert status == 200, body
            assert body["settings"]["enabled"] is True
            assert body["settings"]["exempt_roles"] == [str(ROLE_OK)]
            assert body["settings"]["rules"]["flood"]["count"] == 30
            assert (await guard.get(GID))["enabled"] is True

            # BOT にキック・BAN の権限が無いことを知らせる / BAN の設定は BAN の権限が要る
            s = body["settings"]
            s["escalation"]["action"] = "ban"
            status, body = await call("PUT", uid=STAFF, json={"settings": s})
            assert status == 403
            status, body = await call("PUT", json={"settings": s})
            assert status == 200 and "BAN" in (body["note"] or "")
            assert any(p["key"] == "ban_members" and p["needed"] and not p["ok"] for p in body["perms"])

            s["log_channel"] = "999"
            status, _ = await call("PUT", json={"settings": s})
            assert status == 400
            status, _ = await call("POST", "/test")
            assert status == 400  # ログのチャンネルが未設定

    asyncio.run(main())
