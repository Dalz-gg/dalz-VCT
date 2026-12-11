import os
import sys
import asyncio
from io import BytesIO

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from PIL import Image

import economy.db as edb
from economy.db import EconomyDB
from economy.emoji_art import ICONS, SIZE, render_icon


def test_sticky_panel_rows(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")

    async def run():
        await EconomyDB.save_sticky_panel(10, 1, "intro_panel", 100)
        await EconomyDB.save_sticky_panel(10, 1, "intro_panel", 101)  # 送り直したら上書き
        assert await EconomyDB.get_sticky_panels() == [{"channel_id": 10, "guild_id": "1", "kind": "intro_panel", "message_id": 101}]
        await EconomyDB.delete_sticky_panel(10)
        assert await EconomyDB.get_sticky_panels() == []

    asyncio.run(run())


def test_every_icon_renders_square_png():
    for key in ICONS:
        img = Image.open(BytesIO(render_icon(key)))
        assert img.size == (SIZE, SIZE) and img.mode == "RGBA", key
        assert img.getpixel((SIZE - 1, 0))[3] == 0, key  # 右上は斜めに落としてあるので透明
