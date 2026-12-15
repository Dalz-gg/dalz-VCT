"""運営専用: サーバー全員のデータのリセット。

メンバー1人ずつの確認・編集・リセット・実績・アイテム・操作ログは Web ダッシュボードの「メンバー」で行う。
"""
import discord
from discord import app_commands
from discord.ext import commands

from economy.db import RESET_PARTS, EconomyDB
from economy.emojis import e, pe


def is_admin(user) -> bool:
    return isinstance(user, discord.Member) and user.guild_permissions.administrator


# ==========================================
# 確認ダイアログ
# ==========================================
class ConfirmView(discord.ui.View):
    def __init__(self, admin_id: int, on_confirm, confirm_label="実行する"):
        super().__init__(timeout=60)
        self.admin_id = admin_id
        self.on_confirm = on_confirm
        self.children[0].label = confirm_label
        self.confirm.emoji = pe("alert")
        self.cancel.emoji = pe("back")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.admin_id:
            await interaction.response.send_message(f"{e('cross')}操作した運営のみ押せます。", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="実行する", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await self.on_confirm(interaction)

    @discord.ui.button(label="キャンセル", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content=f"{e('back')}キャンセルしました。", embed=None, view=None)


class TypeToConfirmModal(discord.ui.Modal, title="サーバー全体のリセット"):
    answer = discord.ui.TextInput(label="確認のため「リセット」と入力してください", max_length=10)

    def __init__(self, on_confirm):
        super().__init__()
        self.on_confirm = on_confirm

    async def on_submit(self, interaction: discord.Interaction):
        if self.answer.value.strip() != "リセット":
            return await interaction.response.edit_message(content=f"{e('back')}入力が一致しなかったため中止しました。", view=None)
        await self.on_confirm(interaction)

class AdminDataCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    data = app_commands.Group(name="data", description="【管理者】メンバーデータのリセット",
                              default_permissions=discord.Permissions(administrator=True), guild_only=True)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # 権限の表示設定がサーバー側で変更されていても、実行時に管理者か確認する
        if not is_admin(interaction.user):
            await interaction.response.send_message(f"{e('cross')}このコマンドは運営（管理者）のみ使用できます。", ephemeral=True)
            return False
        return True

    async def cog_app_command_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            return
        print(f"[AdminData] {error}")
        msg = f"{e('cross')}エラーが発生しました: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    @data.command(name="reset_server", description="【管理者】サーバー全員のデータを項目ごとにリセットします（元に戻せません）")
    @app_commands.describe(part="リセットする項目")
    @app_commands.choices(part=[app_commands.Choice(name=label, value=key) for key, (label, _) in RESET_PARTS.items()])
    async def data_reset_server(self, interaction: discord.Interaction, part: app_commands.Choice[str]):
        async def finally_reset(i: discord.Interaction):
            count = await EconomyDB.reset_guild(i.guild_id, part.value)
            await EconomyDB.log_admin(i.guild_id, i.user.id, None, "サーバーリセット", f"{part.name} をリセット（{count}人）")
            await i.response.edit_message(content=f"{e('check')}サーバー全員（{count}人）の **{part.name}** をリセットしました。", view=None)

        async def ask_text(i: discord.Interaction):
            await i.response.send_modal(TypeToConfirmModal(finally_reset))

        await interaction.response.send_message(
            f"{e('alert')}**サーバー全員の「{part.name}」をリセットします。元に戻せません。**\n"
            "次の画面で「リセット」と入力すると実行されます。",
            view=ConfirmView(interaction.user.id, ask_text, "続ける"), ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(AdminDataCog(bot))
