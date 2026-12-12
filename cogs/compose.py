"""ダッシュボードで作ったメッセージのボタン・メニューが押されたときの動き（返事 / ロールの付け外し）。

custom_id は "dzp:<投稿ID>:<部品ID>"。動きは保存してある内容（economy/compose.py）から探すので、
BOTを再起動してもそのまま動く。
"""
import discord
from discord.ext import commands

from economy import compose
from economy.emojis import e


class ComposeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component or not interaction.guild:
            return
        data = interaction.data or {}
        parts = str(data.get("custom_id", "")).split(":")
        if len(parts) != 3 or parts[0] != compose.CUSTOM_PREFIX or not parts[1].isdigit():
            return
        post = await compose.get_post(interaction.guild.id, int(parts[1]))
        value = (data.get("values") or [None])[0]
        action = compose.find_action(post["doc"], parts[2], value) if post else None
        if not action:
            return await interaction.response.send_message(f"{e('alert')}このボタンは使えなくなりました。", ephemeral=True)
        if action.get("role_id"):
            return await self.toggle_role(interaction, int(action["role_id"]))
        await interaction.response.send_message(action["reply"], ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    async def toggle_role(self, interaction: discord.Interaction, role_id: int):
        guild, member = interaction.guild, interaction.user
        role = guild.get_role(role_id)
        if not role or role.managed or role >= guild.me.top_role or not isinstance(member, discord.Member):
            return await interaction.response.send_message(
                f"{e('cross')}このロールは付けられません。運営に知らせてください。", ephemeral=True)
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="ダッシュボードのボタン")
                text = f"{e('check')}{role.mention} を外しました。"
            else:
                await member.add_roles(role, reason="ダッシュボードのボタン")
                text = f"{e('check')}{role.mention} を付けました。"
        except discord.HTTPException:
            text = f"{e('cross')}ロールを変更できませんでした。BOTの権限を確認してください。"
        await interaction.response.send_message(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot: commands.Bot):
    await bot.add_cog(ComposeCog(bot))
