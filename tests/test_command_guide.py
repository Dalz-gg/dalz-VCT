import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import discord
from discord import app_commands
from discord.ext import commands

from cogs import command_guide as cg


class FakeResponse:
    def __init__(self):
        self.sent = []
        self.modal = None

    def is_done(self):
        return bool(self.sent or self.modal)

    async def send_message(self, content=None, **kwargs):
        self.sent.append((content, kwargs))

    async def send_modal(self, modal):
        self.modal = modal


class FakeInteraction:
    def __init__(self, custom_id, values=None):
        self.type = discord.InteractionType.component
        self.data = {"custom_id": custom_id, **({"values": values} if values else {})}
        self.response = FakeResponse()


class Sample(commands.Cog):
    """コマンド一覧に載っているコマンドの代わり（呼ばれた引数を覚えておく）"""

    def __init__(self):
        self.calls = []

    @app_commands.command(name="daily", description="d")
    async def daily(self, interaction):
        self.calls.append(("daily", {}))

    @app_commands.command(name="profile_bio", description="b")
    async def profile_bio(self, interaction, text: str = None):
        self.calls.append(("profile_bio", {"text": text}))

    @app_commands.command(name="ranking", description="r")
    @app_commands.choices(category=[app_commands.Choice(name="レベル", value="xp"), app_commands.Choice(name="FP", value="dp")])
    async def ranking(self, interaction, category: app_commands.Choice[str]):
        self.calls.append(("ranking", {"category": category.value}))

    predict = app_commands.Group(name="predict", description="p")

    @predict.command(name="me", description="m")
    async def me(self, interaction, member: discord.Member = None):
        self.calls.append(("predict me", {"member": member}))


def test_buttons_run_commands():
    async def run():
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        sample = Sample()
        await bot.add_cog(sample)
        guide = cg.CommandGuideCog(bot)

        assert cg.find_command(bot, "predict me") is not None
        assert cg.find_command(bot, "predict nothing") is None and cg.find_command(bot, "shop") is None

        # 種類のボタン → 自分だけに見えるリスト（登録されていないコマンドは出さない）
        i = FakeInteraction("cmdg:sec:0")
        await guide.on_interaction(i)
        _, kwargs = i.response.sent[0]
        assert kwargs["ephemeral"] and "プロフィール・レベル" in kwargs["embed"].description
        buttons = [(b.label, b.custom_id) for b in kwargs["view"].children]
        assert buttons == [("一言を設定", "cmdg:run:profile_bio"), ("デイリー報酬", "cmdg:run:daily"), ("ランキング", "cmdg:run:ranking")]

        # 引数のいらないコマンドはそのまま実行（サブコマンドも）
        await guide.on_interaction(FakeInteraction("cmdg:run:daily"))
        await guide.on_interaction(FakeInteraction("cmdg:run:predict.me"))
        assert sample.calls == [("daily", {}), ("predict me", {"member": None})]

        # 一言は入力欄を出す（空のまま実行して消してしまわない）
        i = FakeInteraction("cmdg:run:profile_bio")
        await guide.on_interaction(i)
        assert isinstance(i.response.modal, cg.BioModal) and len(sample.calls) == 2

        # ランキングは項目を選んでから
        i = FakeInteraction("cmdg:run:ranking")
        await guide.on_interaction(i)
        select = i.response.sent[0][1]["view"].children[0]
        assert [o.value for o in select.options] == ["xp", "dp"]
        await guide.on_interaction(FakeInteraction("cmdg:rank:x", ["dp"]))
        assert sample.calls[-1] == ("ranking", {"category": "dp"})

        # 一覧にないコマンドや知らないボタンは実行しない
        i = FakeInteraction("cmdg:run:command_guide")
        await guide.on_interaction(i)
        assert "使えなく" in i.response.sent[0][0]
        await guide.on_interaction(FakeInteraction("other:run:daily"))
        assert len(sample.calls) == 3

    asyncio.run(run())
