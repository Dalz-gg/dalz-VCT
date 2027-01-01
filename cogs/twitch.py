"""Twitch の配信情報の編集パネル（Discord から配信のタイトル・カテゴリーを変える）。

- 配信者本人の Twitch は、ダッシュボードの「Twitch通知」で連携する（トークンは BOT が自動で取り直す。economy/twitch_notify.py の BroadcasterAPI）
- キーは TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET（配信通知と同じアプリ）
- パネルを使えるロールは、ダッシュボードの「BOT設定」→ ロール →「Twitch配信情報の編集パネルを使えるロール」
- パネルの設置は /setup_twitch_panel（管理者）
"""
import discord
from discord import app_commands
from discord.ext import commands

from economy import settings
from economy import twitch_notify as TN
from economy.emojis import e, pe

COLOR = 0x9146FF


def panel_embed() -> discord.Embed:
    return discord.Embed(description="\n".join([
        f"## {e('stream')}Twitch 配信コントロールパネル",
        "下のボタンから、配信のタイトルとカテゴリー（ゲーム）を変えられます。",
        "-# 使えるのは、決められたロールを持つ人だけです",
    ]), color=COLOR)


class TwitchManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api = TN.TwitchAPI()
        self.broadcaster = TN.BroadcasterAPI(self.api)

    async def cog_load(self):
        # 再起動してもボタンが効くように登録し直す
        self.bot.add_view(TwitchControlView(self))

    async def cog_unload(self):
        await self.api.close()

    @app_commands.command(name="setup_twitch_panel", description="【管理者】Twitch配信用コントロールパネルを設置します")
    @app_commands.default_permissions(administrator=True)
    async def setup_twitch_panel(self, interaction: discord.Interaction):
        await interaction.channel.send(embed=panel_embed(), view=TwitchControlView(self))
        note = ""
        if not await TN.get_broadcaster(interaction.guild.id):
            note = "\n-# 配信者の Twitch がまだ連携されていません。ダッシュボードの「Twitch通知」で連携してください。"
        await interaction.response.send_message(f"{e('check')}Twitchパネルを設置しました。{note}", ephemeral=True)


class TwitchControlView(discord.ui.View):
    def __init__(self, cog: TwitchManager):
        super().__init__(timeout=None)
        self.cog = cog
        self.edit_all.emoji = pe("edit")

    # custom_id は前のパネルと同じ（置いてあるパネルがそのまま使える）
    @discord.ui.button(label="配信情報の編集", style=discord.ButtonStyle.primary, custom_id="twitch:edit_all")
    async def edit_all(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message(f"{e('cross')}サーバー内で使ってください。", ephemeral=True)
        allowed_role_id = await settings.get_id(interaction.guild.id, "twitch_role")
        if not any(role.id == allowed_role_id for role in interaction.user.roles):
            return await interaction.response.send_message(f"{e('cross')}配信者ロールを持っていません。", ephemeral=True)
        try:
            info = await self.cog.broadcaster.current(interaction.guild.id)
        except TN.TwitchError as err:
            return await interaction.response.send_message(f"{e('cross')}{err}", ephemeral=True)
        await interaction.response.send_modal(TwitchStreamModal(self.cog, info.get("title", ""), info.get("game_name", "")))


class TwitchStreamModal(discord.ui.Modal, title="配信情報の編集"):
    def __init__(self, cog: TwitchManager, current_title: str, current_game: str):
        super().__init__()
        self.cog = cog
        self.stream_title = discord.ui.TextInput(label="配信タイトル", default=current_title[:140], max_length=140, required=True)
        self.category_name = discord.ui.TextInput(label="カテゴリー（ゲーム名）", default=current_game, max_length=100, required=True)
        self.add_item(self.stream_title)
        self.add_item(self.category_name)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        gid = interaction.guild.id
        try:
            game = await self.cog.broadcaster.find_category(gid, self.category_name.value)
            if not game:
                return await interaction.followup.send(
                    f"{e('cross')}「{self.category_name.value}」に合うカテゴリーが見つかりませんでした。", ephemeral=True)
            await self.cog.broadcaster.update(gid, self.stream_title.value, game["id"])
        except TN.TwitchError as err:
            return await interaction.followup.send(f"{e('cross')}{err}", ephemeral=True)
        embed = discord.Embed(description="\n".join([
            f"### {e('check')}配信情報を変えました",
            f"**タイトル**　{discord.utils.escape_markdown(self.stream_title.value)}",
            f"**カテゴリー**　{discord.utils.escape_markdown(game['name'])}",
        ]), color=COLOR)
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(TwitchManager(bot))
