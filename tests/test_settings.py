import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import settings


def use_temp_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    settings.clear_cache()


def test_set_and_clear(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        # 何も設定していなければ未設定
        assert await settings.get_id(1, "vc_log_channel") is None
        await settings.set_id(1, "vc_log_channel", 42)
        assert await settings.get_id(1, "vc_log_channel") == 42
        # 他のサーバーには影響しない
        assert await settings.get_id(2, "vc_log_channel") is None
        assert await settings.overrides(1) == {"vc_log_channel": 42}
        await settings.set_id(1, "vc_log_channel", 43)
        assert await settings.get_id(1, "vc_log_channel") == 43
        await settings.set_id(1, "vc_log_channel", None)
        assert await settings.get_id(1, "vc_log_channel") is None

    asyncio.run(run())


def test_legacy_guild_seeded_once(tmp_path):
    use_temp_db(tmp_path)
    gid = settings.LEGACY_GUILD_ID

    async def run():
        legacy = settings.SETTINGS["vc_log_channel"].legacy
        assert await settings.get_id(gid, "vc_log_channel") == legacy
        assert await settings.get_id(gid, "event_role_channel") is None
        # 消した設定は、キャッシュを消しても（再起動しても）戻らない
        await settings.set_id(gid, "vc_log_channel", None)
        settings.clear_cache()
        assert await settings.get_id(gid, "vc_log_channel") is None
        assert await settings.get_id(gid, "wallet_role") == settings.SETTINGS["wallet_role"].legacy

    asyncio.run(run())


def test_unknown_key_rejected(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        try:
            await settings.set_id(1, "nope", 1)
        except KeyError:
            return
        raise AssertionError("unknown key accepted")

    asyncio.run(run())


class FakeGuild:
    id = 1

    def __init__(self, channels=(), roles=()):
        self.channels = {c: object() for c in channels}
        self.roles = {r: object() for r in roles}

    def get_channel(self, cid):
        return self.channels.get(cid)

    def get_role(self, rid):
        return self.roles.get(rid)


def test_helpers_resolve_in_guild(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        g = FakeGuild(channels=[10], roles=[20])
        await settings.set_id(1, "bug_report_channel", 10)
        await settings.set_id(1, "wallet_role", 20)
        assert await settings.channel(g, "bug_report_channel") is g.channels[10]
        assert await settings.role(g, "wallet_role") is g.roles[20]
        assert await settings.channel(g, "event_role_channel") is None
        assert await settings.channel_link(g, "bug_report_channel") == "https://discord.com/channels/1/10"
        assert await settings.channel_link(g, "event_role_channel") is None
        await settings.set_id(1, "art_channel", 10)
        assert await settings.keys_for_channel(1, 10, ["art_channel", "ramen_channel"]) == ["art_channel"]

    asyncio.run(run())


def test_every_kind_has_room_for_choices():
    # スラッシュコマンドの選択肢は25個まで
    for kind in ("channel", "category", "role", "user"):
        assert 0 < len(settings.keys_of(kind)) <= 25
    assert set(settings.RANK_KEYS.values()) <= set(settings.SETTINGS)


def test_pages_cover_every_setting():
    keys = [k for _, ks in settings.PAGES for k in ks]
    assert sorted(keys) == sorted(settings.SETTINGS)


def test_show_page():
    from cogs import settings as cog

    g = FakeGuild(channels=[10], roles=[])
    _, keys = settings.PAGES[0]
    text = cog.build_page(g, {"bug_report_channel": 10, "vc_log_channel": 11}, keys)
    assert "<#10>" in text and "<#11>" in text and "未設定" in text
    assert "見つかりません" not in text and "初期値" not in text
    for i in range(len(settings.PAGES)):
        assert len(cog.page_embed(g, {}, i).description) <= 4096
