"""ランクロールのまとめて作成（economy/rank_roles.py）。IDはすべて架空"""
import asyncio
import os
import sys
import types

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import rank_roles, settings

GID = 200000


class FakeRole:
    def __init__(self, rid, name):
        self.id, self.name, self.managed = rid, name, False

    def is_default(self):
        return False


class FakeGuild:
    def __init__(self, features=()):
        self.id = GID
        self.features = list(features)
        self.roles = [FakeRole(1, "ゴールド")]  # 同じ名前のロールが1つだけある
        self.calls = []

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)

    async def create_role(self, **kw):
        self.calls.append(kw)
        role = FakeRole(1000 + len(self.calls), kw["name"])
        self.roles.append(role)
        return role


def test_create_rank_roles(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    settings._cache.clear()

    async def main():
        guild = FakeGuild(features=["ROLE_ICONS"])
        await settings.set_id(GID, "rank_iron", 999)  # 見つからないロールが設定されている → 作り直す
        r = await rank_roles.create_rank_roles(guild)
        assert r["linked"] == ["ゴールド"] and r["kept"] == []
        assert r["created"] == ["アイアン", "ブロンズ", "シルバー", "プラチナ", "ダイヤモンド", "アセンダント", "イモータル", "レディアント"]
        assert guild.calls[0]["name"] == "レディアント"  # 上から作る
        assert all("display_icon" in c for c in guild.calls)  # data/rank の画像をアイコンに
        assert await settings.get_id(GID, "rank_gold") == 1
        iron = await settings.get_id(GID, "rank_iron")
        assert guild.get_role(iron).name == "アイアン"
        # 2回目は何も作らない
        r = await rank_roles.create_rank_roles(guild)
        assert r["created"] == [] and len(r["kept"]) == 9

    asyncio.run(main())
