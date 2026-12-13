"""別のPC（Windows など）から移したデータでも、ショップの画像を読めるようにする"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import economy.config as config
import economy.db as edb
from economy import shop_admin
from economy.db import EconomyDB

GID = 123


def setup(tmp_path, monkeypatch):
    edb.DB_PATH = str(tmp_path / "economy.db")
    monkeypatch.setattr(config, "SHOP_ASSET_DIR", str(tmp_path / "data" / "shop"))


def test_local_asset_path_windows_and_foreign(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    want = os.path.join(config.SHOP_ASSET_DIR, "123", "background", "a.png")
    assert shop_admin.local_asset_path("data\\shop\\123\\background\\a.png") == want
    assert shop_admin.local_asset_path("C:\\Users\\x\\bot\\data\\shop\\123\\background\\a.png") == want
    assert shop_admin.local_asset_path("/home/old/bot/data/shop/123/background/a.png") == want
    assert shop_admin.local_asset_path(None) is None


def test_repair_assets_fixes_paths_and_regenerates_starters(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)

    async def body():
        # アップロード画像：ファイルはあるが、場所が Windows の書き方
        real = os.path.join(config.SHOP_ASSET_DIR, str(GID), "background")
        os.makedirs(real)
        with open(os.path.join(real, "up.png"), "wb") as f:
            f.write(b"x")
        up = await EconomyDB.add_item(GID, "background", "アップロード", 100, asset_path="data\\shop\\123\\background\\up.png")
        # スターター背景：ファイルを移し忘れた
        starter = await EconomyDB.add_item(GID, "background", "ネオンレッド", 1500, asset_path="data\\shop\\123\\background\\starter_ab.png")
        # 作り直せないもの
        gone = await EconomyDB.add_item(GID, "font", "消えたフォント", 100, asset_path="data\\shop\\123\\font\\gone.ttf")

        r = await shop_admin.repair_assets()
        assert r == {"fixed": 2, "regenerated": 1, "missing": 1}
        assert (await EconomyDB.get_item(GID, up))["asset_path"] == os.path.join(real, "up.png")
        path = (await EconomyDB.get_item(GID, starter))["asset_path"]
        assert path == os.path.join(real, "starter_ab.png") and os.path.getsize(path) > 0
        assert (await EconomyDB.get_item(GID, gone))["asset_path"].endswith("gone.ttf")
        # 2回目は何もしない
        assert await shop_admin.repair_assets() == {"fixed": 0, "regenerated": 0, "missing": 1}

    asyncio.run(body())
