import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import settings


def use_temp_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    settings.clear_cache()


def test_defaults_and_override(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        default = settings.SETTINGS["vc_log_channel"].default
        assert await settings.get_id(1, "vc_log_channel") == default
        await settings.set_id(1, "vc_log_channel", 42)
        assert await settings.get_id(1, "vc_log_channel") == 42
        # 他のサーバーには影響しない
        assert await settings.get_id(2, "vc_log_channel") == default
        assert await settings.overrides(1) == {"vc_log_channel": 42}
        # 上書き
        await settings.set_id(1, "vc_log_channel", 43)
        assert await settings.get_id(1, "vc_log_channel") == 43
        # 初期値に戻す
        await settings.set_id(1, "vc_log_channel", None)
        assert await settings.get_id(1, "vc_log_channel") == default
        # 初期値がない項目は None
        assert await settings.get_id(1, "event_role_channel") is None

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


def test_show_lines_and_chunk():
    from cogs import settings as cog

    g = FakeGuild(channels=[], roles=[])
    lines = cog.build_lines(g, {"wallet_role": 99})
    role_lines = "\n".join(lines["role"])
    assert "<@&99>" in role_lines and "見つかりません" in role_lines
    assert any("未設定" in line for line in lines["channel"])  # event_role_channel
    parts = cog.chunk(["x" * 600, "y" * 600, "z" * 10])
    assert len(parts) == 2 and all(len(p) <= 1024 for p in parts)
