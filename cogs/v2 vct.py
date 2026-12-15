import discord
from discord import app_commands
from discord.ext import commands
from discord.flags import MessageFlags
from discord.http import MultipartParameters
from economy.emojis import e as em, set_emojis

# ==========================================
# 📝 VALORANT用 モーダル群
# ==========================================
class BasicSetupModal(discord.ui.Modal, title="記事の基本設定"):
    ann_title = discord.ui.TextInput(label="タイトル (必須)", placeholder="例: VCT Pacific 2024 Week 1", style=discord.TextStyle.short)
    main_img = discord.ui.TextInput(label="特大バナー画像URL (任意)", placeholder="ヘッダーに表示する画像のURL", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view
        if view.ann_title: self.ann_title.default = view.ann_title
        if view.main_image: self.main_img.default = view.main_image

    async def on_submit(self, interaction: discord.Interaction):
        self.builder_view.ann_title = self.ann_title.value
        self.builder_view.main_image = self.main_img.value if self.main_img.value else None
        await self.builder_view.update_panel(interaction)

class ValoScheduleModal(discord.ui.Modal, title="スケジュールの追加"):
    date_info = discord.ui.TextInput(label="日時", placeholder="例: 5月12日(日) 17:00", style=discord.TextStyle.short)
    match_teams = discord.ui.TextInput(label="対戦カード", placeholder="例: ZETA DIVISION vs PRX", style=discord.TextStyle.short)
    event_name = discord.ui.TextInput(label="大会名・備考", placeholder="例: VCT Pacific 2024 Stage 1", style=discord.TextStyle.short)
    stream_url = discord.ui.TextInput(label="配信URL (任意)", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        self.builder_view.add_block({
            "type": "schedule", 
            "date": self.date_info.value,
            "teams": self.match_teams.value,
            "event": self.event_name.value,
            "url": self.stream_url.value
        })
        await self.builder_view.update_panel(interaction)

class ValoResultModal(discord.ui.Modal, title="試合結果の追加"):
    event_name = discord.ui.TextInput(label="大会名", placeholder="例: VCT Pacific Stage 1", style=discord.TextStyle.short)
    team1 = discord.ui.TextInput(label="チーム1 と スコア", placeholder="例: ZETA DIVISION 2", style=discord.TextStyle.short)
    team2 = discord.ui.TextInput(label="チーム2 と スコア", placeholder="例: DFM 1", style=discord.TextStyle.short)
    maps = discord.ui.TextInput(label="マップ情報", placeholder="例: Lotus, Ascent, Sunset", style=discord.TextStyle.short)
    mvp = discord.ui.TextInput(label="MVP (任意)", placeholder="例: Laz", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        self.builder_view.add_block({
            "type": "result", 
            "event": self.event_name.value,
            "team1": self.team1.value,
            "team2": self.team2.value,
            "maps": self.maps.value,
            "mvp": self.mvp.value
        })
        await self.builder_view.update_panel(interaction)

class UniversalBoxModal(discord.ui.Modal, title="万能箱 (フリートーク/解説用)"):
    box_text = discord.ui.TextInput(label="テキスト (任意)", style=discord.TextStyle.paragraph, required=False)
    box_img = discord.ui.TextInput(label="画像URL (任意)", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        if not self.box_text.value and not self.box_img.value:
            return await interaction.response.send_message(f"{em('cross')}文字か画像のいずれか1つは入力してください！", ephemeral=True)
        self.builder_view.add_block({"type": "universal_box", "text": self.box_text.value, "img": self.box_img.value})
        await self.builder_view.update_panel(interaction)

# ==========================================
# 🎛️ エディター本体 (一時View)
# ==========================================
class ValoBuilderView(discord.ui.View):
    def __init__(self, bot):
        super().__init__(timeout=None)
        set_emojis(self, btn_basic="gear", btn_add_schedule="calendar", btn_add_result="trophy", btn_add_box="board", btn_undo="back", btn_reset="trash", btn_send="megaphone")
        self.bot = bot
        self.ann_title = None
        self.main_image = None
        self.blocks = []
        self.target_channel = None

    def generate_preview_text(self):
        lines = [f"## {em('crosshair')}VALORANT 投稿ビルダー", "━━━━━━━━━━━━━━━━━━━━"]
        
        if self.main_image: lines.append(f"{em('image')}**[トップバナー]** 設定済み")
        if self.ann_title: lines.append(f"# {self.ann_title}")
        else: lines.append("*(※タイトル未設定)*")

        for b in self.blocks:
            if b["type"] == "schedule":
                lines.append(f"{em('calendar')}**[スケジュール]** {b['teams']} ({b['date']})")
            elif b["type"] == "result":
                lines.append(f"{em('trophy')}**[試合結果]** {b['team1']} vs {b['team2']}")
            elif b["type"] == "universal_box":
                lines.append(f"{em('board')}**[万能箱]** " + (f"{b['text'][:10]}..." if b['text'] else "画像のみ"))

        lines.append("━━━━━━━━━━━━━━━━━━━━")
        chan_mention = self.target_channel.mention if self.target_channel else f"{em('alert')}未選択"
        lines.append(f"**送信先チャンネル:** {chan_mention}")
        return "\n".join(lines)

    async def update_panel(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content=self.generate_preview_text(), view=self)

    # --- 行1: 追加アクション ---
    @discord.ui.button(label="タイトル/バナー設定", style=discord.ButtonStyle.primary, row=0)
    async def btn_basic(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BasicSetupModal(self))

    @discord.ui.button(label="スケジュール追加", style=discord.ButtonStyle.secondary, row=0)
    async def btn_add_schedule(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ValoScheduleModal(self))

    @discord.ui.button(label="試合結果追加", style=discord.ButtonStyle.secondary, row=0)
    async def btn_add_result(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ValoResultModal(self))

    @discord.ui.button(label="万能箱/解説追加", style=discord.ButtonStyle.secondary, row=0)
    async def btn_add_box(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(UniversalBoxModal(self))

    # --- 行2: 編集・リセットアクション ---
    @discord.ui.button(label="1つ戻す", style=discord.ButtonStyle.danger, row=1)
    async def btn_undo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.blocks: self.blocks.pop()
        await self.update_panel(interaction)

    @discord.ui.button(label="全てリセット", style=discord.ButtonStyle.danger, row=1)
    async def btn_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.blocks = []
        await self.update_panel(interaction)

    # --- 行3: チャンネル選択 ---
    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text, discord.ChannelType.news], placeholder="1. ここから送信先チャンネルを選択...", row=2)
    async def select_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        self.target_channel = select.values[0]
        await self.update_panel(interaction)

    # --- 行4: 送信アクション ---
    @discord.ui.button(label="選択したチャンネルへ送信", style=discord.ButtonStyle.success, row=3)
    async def btn_send(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.ann_title:
            return await interaction.response.send_message(f"{em('cross')}タイトル（{em('gear')}設定）は必須です！", ephemeral=True)
        if not self.target_channel:
            return await interaction.response.send_message(f"{em('cross')}セレクトメニューから送信先のチャンネルを選択してください！", ephemeral=True)
        
        await interaction.response.defer(ephemeral=True)
        components = []
        comp_id = 1

        if self.main_image:
            components.append({"type": 12, "id": comp_id, "items": [{"media": {"url": self.main_image, "spoiler": False}}]})
            comp_id += 1

        components.append({"type": 10, "id": comp_id, "content": f"# {self.ann_title}"})
        comp_id += 1

        for b in self.blocks:
            inner = []
            
            if b["type"] == "schedule":
                text = f"### {em('calendar')}配信スケジュール: {b['date']}\n# **{b['teams']}**\n> {em('trophy')}{b['event']}"
                if b["url"]: text += f"\n> {em('stream')}[配信リンク]({b['url']})"
                inner.append({"type": 10, "id": comp_id+1, "content": text})
                components.append({"type": 17, "id": comp_id, "spoiler": False, "components": inner})
                comp_id += 2
                
            elif b["type"] == "result":
                text = f"### {em('trophy')}試合結果: {b['event']}\n# **{b['team1']} - {b['team2']}**\n> {em('map')}マップ: {b['maps']}"
                if b["mvp"]: text += f"\n> {em('medal1')}MVP: **{b['mvp']}**"
                inner.append({"type": 10, "id": comp_id+1, "content": text})
                components.append({"type": 17, "id": comp_id, "spoiler": False, "components": inner})
                comp_id += 2
                
            elif b["type"] == "universal_box":
                if b["img"]:
                    inner.append({"type": 12, "id": comp_id+1, "items": [{"media": {"url": b["img"], "spoiler": False}}]})
                if b["text"]:
                    inner.append({"type": 10, "id": comp_id+2, "content": b["text"]})
                components.append({"type": 17, "id": comp_id, "spoiler": False, "components": inner})
                comp_id += 3
                
            # 各ブロックの間に透明な余白を入れて見やすくする
            components.append({"type": 14, "id": comp_id, "divider": False, "spacing": 2})
            comp_id += 1

        payload = {
            "content": "",
            "flags": MessageFlags(components_v2=True).value,
            "components": components,
        }

        try:
            params = MultipartParameters(payload=payload, multipart=None, files=None)
            await self.bot.http.send_message(self.target_channel.id, params=params)
            
            for child in self.children: child.disabled = True
            await interaction.edit_original_response(content=f"{em('check')}送信が完了しました！", view=self)
            await interaction.followup.send(f"{em('check')}{self.target_channel.mention} へ投稿しました！", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"{em('cross')}送信エラー: {e}", ephemeral=True)


# ==========================================
# 🎛️ 常設用 管理パネル (Persistent View)
# ==========================================
class ValoAdminPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        set_emojis(self, open_editor="crosshair")

    @discord.ui.button(label="VALORANT 投稿エディタを起動", style=discord.ButtonStyle.primary, custom_id="valo_board_open_editor")
    async def open_editor(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = ValoBuilderView(interaction.client)
        await interaction.response.send_message(view.generate_preview_text(), view=view, ephemeral=True)


# ==========================================
# ⚙️ コマンド & Cog
# ==========================================
class ValoEsportsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # Bot再起動時にも管理パネルのボタンが反応するように登録
    async def cog_load(self):
        self.bot.add_view(ValoAdminPanelView())

    @app_commands.command(name="setup_valo_panel", description="【管理者】VALORANT記事制作用の常設ダッシュボードを設置します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_valo_panel(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title=f"{em('crosshair')}VALORANT Esports 投稿パネル",
            description="下のボタンを押すと専用のエディターが起動し、指定したチャンネルに大会結果やスケジュールを投稿できます。",
            color=0xfa4454 # VALORANT Red
        )
        await interaction.channel.send(embed=embed, view=ValoAdminPanelView())
        await interaction.response.send_message(f"{em('check')}投稿パネルを設置しました。", ephemeral=True)

async def setup(bot):
    await bot.add_cog(ValoEsportsCog(bot))