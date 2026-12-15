import discord
from discord import app_commands, ui
from discord.ext import commands
import asyncio

from economy import settings

# 担当者は Web ダッシュボードの「BOTの設定」で変えられる

# --- 1. チケットを閉じるボタン (永続View) ---
class TicketCloseView(ui.View):
    def __init__(self):
        # timeout=None にすることでBot再起動後も有効になります
        super().__init__(timeout=None)

    @ui.button(label="🔒 チケットを閉じる", style=discord.ButtonStyle.red, custom_id="persistent:ticket_close")
    async def close(self, interaction: discord.Interaction, button: ui.Button):
        # 管理者権限チェック
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("❌ この操作は管理者のみが実行できます。", ephemeral=True)
            return

        await interaction.response.send_message("このチケットを閉じます。5秒後にチャンネルを削除します。")
        await asyncio.sleep(5)
        await interaction.channel.delete()

# --- 2. お問い合わせ内容記入モーダル ---
class TicketModal(ui.Modal, title="お問い合わせ内容の記入"):
    content = ui.TextInput(
        label="内容を詳しく記入してください",
        style=discord.TextStyle.paragraph,
        placeholder="例：不具合報告、質問など",
        required=True,
        min_length=10,
        max_length=1000
    )

    def __init__(self, ticket_type, category_id):
        super().__init__()
        self.ticket_type = ticket_type
        self.category_id = category_id

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        user = interaction.user
        category = guild.get_channel(self.category_id)

        # 権限設定 (本人・Bot・管理者のみ)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True, embed_links=True, attach_files=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        
        channel_name = f"ticket-{user.name}"
        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites
        )

        await interaction.response.send_message(f"✅ チケットを作成しました: {ticket_channel.mention}", ephemeral=True)

        embed = discord.Embed(
            title="🎫 新規お問い合わせ",
            description=f"**種類:** {self.ticket_type}",
            color=discord.Color.blue()
        )
        embed.add_field(name="内容", value=self.content.value, inline=False)
        embed.set_footer(text=f"User ID: {user.id}")

        owner_id = await settings.get_id(interaction.guild.id, "ticket_owner")
        owner = f"<@{owner_id}>" if owner_id else "担当者"
        welcome_msg = f"{user.mention} さん報告ありがとうございます。{owner} が対応にあたるまで今しばらくお待ちください。"
        
        # 閉じるボタン付きでメッセージ送信
        await ticket_channel.send(content=welcome_msg, embed=embed, view=TicketCloseView())

# --- 3. 最初の種類選択ボタン (永続View) ---
class TicketTypeView(ui.View):
    def __init__(self, category_id=None):
        super().__init__(timeout=None)
        self.category_id = category_id

    @ui.button(label="不具合・バグ", style=discord.ButtonStyle.danger, custom_id="persistent:ticket_bug")
    async def bug(self, interaction: discord.Interaction, button: ui.Button):
        cog = interaction.client.get_cog("Ticket")
        category_id = self.category_id or (cog.target_category_id if cog else None)
        if not category_id:
            return await interaction.response.send_message("⚠️ カテゴリーが設定されていません。管理者にお知らせください。", ephemeral=True)
        await interaction.response.send_modal(TicketModal("不具合・バグ", category_id))

    @ui.button(label="質問・相談", style=discord.ButtonStyle.primary, custom_id="persistent:ticket_question")
    async def question(self, interaction: discord.Interaction, button: ui.Button):
        cog = interaction.client.get_cog("Ticket")
        category_id = self.category_id or (cog.target_category_id if cog else None)
        await interaction.response.send_modal(TicketModal("質問・相談", category_id))

    @ui.button(label="その他", style=discord.ButtonStyle.secondary, custom_id="persistent:ticket_other")
    async def other(self, interaction: discord.Interaction, button: ui.Button):
        cog = interaction.client.get_cog("Ticket")
        category_id = self.category_id or (cog.target_category_id if cog else None)
        await interaction.response.send_modal(TicketModal("その他", category_id))

# --- 4. Cog本体 ---
class Ticket(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.target_category_id = None

    @app_commands.command(name="set_ticket_category", description="【管理者】チケットを作成するカテゴリーを指定します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def set_category(self, interaction: discord.Interaction, category: discord.CategoryChannel):
        self.target_category_id = category.id
        await interaction.response.send_message(f"✅ チケット作成先を {category.name} に設定しました。", ephemeral=True)

    @commands.command(name="setticket")
    @commands.has_permissions(administrator=True)
    async def setup_ticket(self, ctx):
        if not self.target_category_id:
            await ctx.send("⚠️ 先に `/set_ticket_category` でカテゴリーを指定してください。")
            return

        embed = discord.Embed(
            title="🎫 お問い合わせサポート",
            description="下のボタンを押してチケットを作成してください。",
            color=discord.Color.green()
        )
        await ctx.send(embed=embed, view=TicketTypeView(self.target_category_id))
        await ctx.message.delete()

# --- ★ エラー解決の鍵：再起動時の登録 ★ ---
async def setup(bot):
    cog = Ticket(bot)
    await bot.add_cog(cog)
    # Bot起動時にこれらのViewを登録することで「インタラクション失敗」を防ぐ
    bot.add_view(TicketTypeView())
    bot.add_view(TicketCloseView())