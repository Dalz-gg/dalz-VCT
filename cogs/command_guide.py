"""コマンドチャンネルにピン止めする、ワンタップで実行できるコマンド一覧"""
import discord
from discord import app_commands
from discord.ext import commands

from economy.emojis import e
from economy.sticky import sticky_panel


# (見出し, [(コマンド名, 説明), ...]) — 上から順に表示
SECTIONS = [
    ("プロフィール・レベル", [
        ("profile", "プロフィールカードを表示"),
        ("profile_bio", "カードに表示する一言を設定"),
        ("intro", "自己紹介を書いてカードを投稿"),
        ("daily", "デイリー報酬を受け取る"),
        ("ranking", "様々なランキングを表示"),
    ]),
    ("実績・ショップ", [
        ("achievement", "クエストボードで実績を確認"),
        ("shop", "FPで背景・フォント・称号・カラーを購入"),
        ("customize", "持っているアイテムでカードを着せ替え"),
    ]),
    ("試合予想", [
        ("predict list", "受付中の試合予想を表示"),
        ("predict me", "予想の成績（的中率・連続的中）"),
        ("predict ranking", "予想の的中率ランキング"),
    ]),
    ("VALORANT", [
        ("valo-rank", "VALORANTのランクを表示"),
        ("valo-status", "直近の試合履歴を表示"),
    ]),
]


def build_guide_text(ids: dict[str, int]) -> str:
    """ids: コマンド名 → コマンドID。IDが分かるものはタップで実行できるメンションにする"""
    # 絵文字はBOTのアプリ絵文字（economy/emojis.py）。他のサーバーの絵文字はBOTが変わると表示されないので使わない
    lines = [f"## {e('command')}𝙲𝚘𝚖𝚖𝚊𝚗𝚍", "-# コマンド名をタップするとそのまま実行できます"]
    for title, commands_ in SECTIONS:
        lines.append(f"\n**{title}**")
        for name, desc in commands_:
            root = name.split()[0]  # サブコマンド（predict me など）は親コマンドのIDで呼べる
            mention = f"</{name}:{ids[root]}>" if root in ids else f"`/{name}`"
            lines.append(f"-# {e('dot_red')}{mention} {desc}")
    return "\n".join(lines)


@sticky_panel("command_guide", "コマンド一覧")
async def build_panel(bot, channel):
    cog = bot.get_cog("CommandGuideCog")
    ids = await cog.command_ids() if cog else {}
    return {"content": build_guide_text(ids), "allowed_mentions": discord.AllowedMentions.none()}


class CommandGuideCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.ids = {}  # コマンド名 → ID（ピン止めの送り直しのたびに取りに行かないよう覚えておく）

    async def command_ids(self, refresh=False) -> dict[str, int]:
        if refresh or not self.ids:
            self.ids = {c.name: c.id for c in await self.bot.tree.fetch_commands()}
        return self.ids

    @app_commands.command(name="command_guide", description="[管理者] コマンド一覧のパネルをこのチャンネルに設置します")
    @app_commands.describe(pin="ピン止めする（新しいメッセージが来ても常に一番下に表示し直す）")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def command_guide(self, interaction: discord.Interaction, pin: bool = True):
        await interaction.response.defer(ephemeral=True)
        ids = await self.command_ids(refresh=True)
        missing = [name for _, cmds in SECTIONS for name, _ in cmds if name.split()[0] not in ids]

        sticky = self.bot.get_cog("StickyCog")
        try:
            if pin and sticky:
                await sticky.pin(interaction.channel, "command_guide")
            else:
                await interaction.channel.send(**await build_panel(self.bot, interaction.channel))
        except discord.HTTPException as err:
            return await interaction.followup.send(f"{e('alert')}設置できませんでした（{err.text or err.status}）。BOTの権限を確認してください。", ephemeral=True)
        result = f"{e('check')}コマンド一覧を{'ピン止め' if pin and sticky else '設置'}しました。"
        if missing:
            result += f"\n{e('alert')}次のコマンドは見つからなかったため、タップ実行できない表示になっています: " + ", ".join(f"/{m}" for m in missing)
        await interaction.followup.send(result, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(CommandGuideCog(bot))
