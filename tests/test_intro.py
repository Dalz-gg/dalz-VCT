import os
import sys
import asyncio
import types

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy.db import EconomyDB
from economy.achievements import ACHIEVEMENT_MAP, collect_metrics, newly_met
from economy.intro_render import wrap_text
from economy import config


def use_temp_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")


def test_save_and_update_intro(tmp_path):
    use_temp_db(tmp_path)

    async def run():
        assert await EconomyDB.get_intro("g", "u") is None
        await EconomyDB.save_intro("g", "u", nickname="だいち", about="よろしく", unknown="無視される")
        intro = await EconomyDB.get_intro("g", "u")
        assert (intro["nickname"], intro["about"], intro["post_message_id"]) == ("だいち", "よろしく", None)
        await EconomyDB.save_intro("g", "u", nickname="", games="VALORANT")
        intro = await EconomyDB.get_intro("g", "u")
        assert intro["nickname"] is None and intro["games"] == "VALORANT" and intro["about"] == "よろしく"
        await EconomyDB.set_intro_forum("g", 123)
        assert (await EconomyDB.get_settings("g"))["intro_forum_id"] == 123

    asyncio.run(run())


def test_intro_achievement_needs_posted_thread(tmp_path):
    use_temp_db(tmp_path)
    member = types.SimpleNamespace(id="u", guild=types.SimpleNamespace(id="g"), joined_at=None)

    async def met():
        metrics = await collect_metrics(member)
        return ACHIEVEMENT_MAP["intro"] in newly_met(metrics, await EconomyDB.get_unlocked("g", "u"))

    async def run():
        assert not await met()
        await EconomyDB.save_intro("g", "u", about="hi")
        assert not await met()  # 保存しただけ（投稿前）では解除しない
        await EconomyDB.set_intro_post("g", "u", 998, 999)
        assert await met()
        await EconomyDB.reset_member("g", "u", "intro")
        assert await EconomyDB.get_intro("g", "u") is None

    asyncio.run(run())


def test_wrap_text_limits_lines():
    font = config.DEFAULT_FONT_PATH
    lines = wrap_text("あ" * 300, font, 40, 400, 3)
    assert len(lines) == 3 and lines[-1].endswith("…")
    assert wrap_text("一行目\n二行目", font, 40, 2000, 5) == ["一行目", "二行目"]
