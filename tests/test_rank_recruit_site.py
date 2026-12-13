"""ランク募集（cogs/valo.py）をサイトから見る・参加する。名前はすべて架空"""
import os
import sys
import time
import types

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import cogs.valo as valo
from tests.test_site_api import BOT_UID, GID, UID, fake_member, get, post, run

HOST = "100010"
MSG = 555000
CHANNEL = 777000
VC = 888000


class FakeChannel:
    def __init__(self, cid, guild, name="ランク募集"):
        self.id, self.guild, self.name = cid, guild, name
        self.perms, self.sent = {}, []

    async def set_permissions(self, member, **kw):
        self.perms[member.id] = kw

    async def send(self, text):
        self.sent.append(text)

    async def fetch_message(self, mid):
        self.fetched = mid
        raise valo.discord.HTTPException(types.SimpleNamespace(status=404, reason="x"), "x")


def setup_cog(bot, tmp_path, monkeypatch, rank=None):
    monkeypatch.setattr(valo, "ACTIVE_PATH", str(tmp_path / "active.json"))
    fake_member(bot.guild, HOST, name="ホスト")
    for m in bot.guild.members:
        m.mention = f"<@{m.id}>"
    channels = {CHANNEL: FakeChannel(CHANNEL, bot.guild), VC: FakeChannel(VC, bot.guild, "VALORANT 1")}
    bot.get_channel = channels.get
    cog = valo.RankRecruit(bot)
    cog.active_recruitments[MSG] = {
        "author_id": int(HOST), "participants": [int(HOST), "reserved"], "max_players": 3, "formation_name": "トリオ",
        "vc_id": VC, "created_at": time.time(), "post_channel_id": CHANNEL, "title": "まったりランク",
        "user_ranks": {HOST: "Gold 2"}, "vc_link": f"https://discord.com/channels/{GID}/{VC}", "scheduled_time": None, "is_temp_vc": True,
    }
    bot.get_cog = lambda name: cog if name == "RankRecruit" else None

    async def fake_rank(guild, member):
        return rank
    monkeypatch.setattr(valo, "lookup_rank", fake_rank)
    return cog, channels


def test_public_list_hides_names(tmp_path, monkeypatch):
    async def body(client, bot):
        setup_cog(bot, tmp_path, monkeypatch)
        status, data = await get(client, "/recruits", uid=None)
        assert status == 200
        r = data["recruits"][0]
        assert r["id"] == str(MSG) and r["count"] == 2 and r["max_players"] == 3 and r["vc"] == {"mode": "new", "name": "VALORANT 1"}
        assert r["slots"][0] == {"kind": "member", "host": True, "rank": {"tier": "gold", "division": 2, "label": "ゴールド2"}}
        assert r["slots"][1] == {"kind": "reserved"} and r["joined"] is False
        # メンバーには名前も見せる
        status, data = await get(client, "/recruits")
        assert data["recruits"][0]["slots"][0]["name"] == "ホスト"
    run(tmp_path, body)


def test_join_from_site(tmp_path, monkeypatch):
    async def body(client, bot):
        cog, channels = setup_cog(bot, tmp_path, monkeypatch, rank="Diamond 1")
        status, data = await post(client, "/recruits/join", {"recruit_id": str(MSG)})
        assert status == 200 and data["vc_url"].endswith(str(VC))
        assert data["recruit"]["joined"] is True and data["recruit"]["count"] == 3
        assert channels[VC].perms[int(UID)] == {"view_channel": True, "connect": True}  # 専用VCに入れるようになる
        assert cog.active_recruitments[MSG]["user_ranks"][UID] == "Diamond 1"
        # 保存されていて、再起動後も読み込める
        again = valo.RankRecruit(bot)
        assert again.active_recruitments[MSG]["participants"] == [int(HOST), "reserved", int(UID)]
        # 満員になったので一覧から消える
        status, data = await get(client, "/recruits")
        assert data["recruits"] == []
    run(tmp_path, body)


def test_join_needs_rank(tmp_path, monkeypatch):
    async def body(client, bot):
        setup_cog(bot, tmp_path, monkeypatch, rank=None)
        status, data = await post(client, "/recruits/join", {"recruit_id": str(MSG)})
        assert status == 409 and data["error"] == "no_rank"
        status, data = await post(client, "/recruits/join", {"recruit_id": "123456"})
        assert status == 409 and data["error"] == "closed"
    run(tmp_path, body)


def test_parse_rank():
    assert valo.parse_rank("Radiant") == ("radiant", None)
    assert valo.parse_rank("Iron 3") == ("iron", 3)
    assert valo.parse_rank("Unranked") == ("unranked", None)
    assert valo.parse_rank("???") == (None, None)
