import discord
from discord import app_commands
from discord.ext import commands
from discord.flags import MessageFlags
from discord.http import MultipartParameters
import json

# ==========================================
# 📝 モーダル(入力画面)群
# ==========================================
class BasicSetupModal(discord.ui.Modal, title="基本設定"):
    ann_title = discord.ui.TextInput(label="タイトル (必須)", style=discord.TextStyle.short)
    main_img = discord.ui.TextInput(label="特大バナー画像URL (任意)", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view
        if view.ann_title: self.ann_title.default = view.ann_title
        if view.main_image: self.main_img.default = view.main_image

    async def on_submit(self, interaction: discord.Interaction):
        self.builder_view.ann_title = self.ann_title.value
        self.builder_view.main_image = self.main_img.value if self.main_img.value else None
        await self.builder_view.update_panel(interaction)

class NormalTextModal(discord.ui.Modal, title="通常テキスト / 引用テキスト"):
    content = discord.ui.TextInput(label="本文", style=discord.TextStyle.paragraph)

    def __init__(self, view, is_quote=False):
        super().__init__()
        self.builder_view = view
        self.is_quote = is_quote

    async def on_submit(self, interaction: discord.Interaction):
        text = self.content.value
        if self.is_quote:
            text = "\n".join([f"> {line}" for line in text.split("\n")])
        
        self.builder_view.add_block({"type": "text", "content": text, "is_quote": self.is_quote})
        await self.builder_view.update_panel(interaction)

class UniversalBoxModal(discord.ui.Modal, title="万能箱 (Type 17) の追加"):
    box_text = discord.ui.TextInput(label="テキスト (任意)", style=discord.TextStyle.paragraph, required=False)
    box_img = discord.ui.TextInput(label="箱の中の画像URL (任意)", style=discord.TextStyle.short, required=False)
    btn_label = discord.ui.TextInput(label="箱の中のボタン文字 (任意)", style=discord.TextStyle.short, required=False)
    btn_url = discord.ui.TextInput(label="箱の中のボタンURL (任意)", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        if not self.box_text.value and not self.box_img.value and not self.btn_label.value:
            return await interaction.response.send_message("❌ 文字、画像、ボタンのいずれか1つは入力してください！", ephemeral=True)

        self.builder_view.add_block({
            "type": "universal_box", 
            "text": self.box_text.value,
            "img": self.box_img.value,
            "btn_label": self.btn_label.value,
            "btn_url": self.btn_url.value
        })
        await self.builder_view.update_panel(interaction)

class SingleImageModal(discord.ui.Modal, title="単体画像の追加"):
    img_url = discord.ui.TextInput(label="画像のURL", style=discord.TextStyle.short)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        self.builder_view.add_block({"type": "image", "url": self.img_url.value})
        await self.builder_view.update_panel(interaction)

class GalleryModal(discord.ui.Modal, title="メディアギャラリーの追加"):
    img1 = discord.ui.TextInput(label="画像1のURL (必須)", style=discord.TextStyle.short)
    img2 = discord.ui.TextInput(label="画像2のURL (任意)", style=discord.TextStyle.short, required=False)
    img3 = discord.ui.TextInput(label="画像3のURL (任意)", style=discord.TextStyle.short, required=False)
    img4 = discord.ui.TextInput(label="画像4のURL (任意)", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        urls = [u for u in [self.img1.value, self.img2.value, self.img3.value, self.img4.value] if u]
        self.builder_view.add_block({"type": "gallery", "urls": urls})
        await self.builder_view.update_panel(interaction)

class ButtonModal(discord.ui.Modal, title="独立リンクボタンの追加"):
    btn_label = discord.ui.TextInput(label="ボタンの文字", style=discord.TextStyle.short)
    btn_url = discord.ui.TextInput(label="リンク先URL", style=discord.TextStyle.short)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        self.builder_view.add_block({"type": "button", "label": self.btn_label.value, "url": self.btn_url.value})
        await self.builder_view.update_panel(interaction)

class SelectMenuModal(discord.ui.Modal, title="セレクトメニューの追加"):
    placeholder = discord.ui.TextInput(label="選択前の案内文", style=discord.TextStyle.short, placeholder="例: 参加する日程を選択...")
    opt1 = discord.ui.TextInput(label="選択肢1", style=discord.TextStyle.short)
    opt2 = discord.ui.TextInput(label="選択肢2 (任意)", style=discord.TextStyle.short, required=False)
    opt3 = discord.ui.TextInput(label="選択肢3 (任意)", style=discord.TextStyle.short, required=False)

    def __init__(self, view):
        super().__init__()
        self.builder_view = view

    async def on_submit(self, interaction: discord.Interaction):
        opts = [o for o in [self.opt1.value, self.opt2.value, self.opt3.value] if o]
        self.builder_view.add_block({"type": "select_menu", "placeholder": self.placeholder.value, "opts": opts})
        await self.builder_view.update_panel(interaction)

# ==========================================
# 🎛️ 操作パネル (View)
# ==========================================
class AnnounceBuilderView(discord.ui.View):
    def __init__(self, bot, target_channel):
        super().__init__(timeout=None)
        self.bot = bot
        self.target_channel = target_channel
        self.send_as_user = False
        
        self.ann_title = None
        self.main_image = None
        self.blocks = []

    def add_block(self, block_data):
        self.blocks.append(block_data)

    def generate_preview_text(self):
        lines = ["## 🎛️ アルティメット・ダッシュボード", "━━━━━━━━━━━━━━━━━━━━"]
        
        if self.main_image: lines.append(f"🖼️ **[トップバナー]** 設定済み")
        if self.ann_title: lines.append(f"# {self.ann_title}")
        else: lines.append("*(※タイトル未設定)*")

        for b in self.blocks:
            if b["type"] == "text":
                icon = "💬" if b["is_quote"] else "📝"
                lines.append(f"{icon} **[{'引用' if b['is_quote'] else '通常テキスト'}]** {b['content'][:15]}...")
            elif b["type"] == "universal_box":
                lines.append("📦 **[万能箱 (Type 17)]**")
                if b['img']: lines.append(" ├ 🖼️ 画像: あり")
                if b['text']: lines.append(f" ├ 📝 テキスト: {b['text'][:10]}...")
                if b['btn_label']: lines.append(f" └ 🔘 ボタン: {b['btn_label']}")
            elif b["type"] == "image":
                lines.append(f"🖼️ **[単体画像]** 設定済み")
            elif b["type"] == "gallery":
                lines.append(f"🎞️ **[ギャラリー]** 画像 {len(b['urls'])}枚")
            elif b["type"] == "separator":
                lines.append("➖➖➖➖➖➖ (区切り線) ➖➖➖➖➖➖")
            elif b["type"] == "spacer":
                lines.append("⬛⬛⬛⬛⬛⬛ (透明な余白) ⬛⬛⬛⬛⬛⬛")
            elif b["type"] == "button":
                lines.append(f"🔘 **[独立ボタン]** {b['label']}")
            elif b["type"] == "select_menu":
                lines.append(f"📋 **[メニュー]** 選択肢 {len(b['opts'])}個")

        lines.append("━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"**送信モード:** {'👤 実行者(あなた)として送信' if self.send_as_user else '🤖 Botとして送信'}")
        return "\n".join(lines)

    async def update_panel(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content=self.generate_preview_text(), view=self)

    @discord.ui.button(label="⚙️ 基本設定", style=discord.ButtonStyle.primary, row=0)
    async def btn_basic(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BasicSetupModal(self))

    @discord.ui.button(label="👤 送信者切替", style=discord.ButtonStyle.secondary, row=0)
    async def btn_toggle_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.send_as_user = not self.send_as_user
        await self.update_panel(interaction)

    @discord.ui.button(label="↩️ 1つ戻す", style=discord.ButtonStyle.danger, row=0)
    async def btn_undo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.blocks: self.blocks.pop()
        await self.update_panel(interaction)

    @discord.ui.button(label="🗑️ リセット", style=discord.ButtonStyle.danger, row=0)
    async def btn_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.blocks = []
        await self.update_panel(interaction)

    @discord.ui.button(label="📢 送信する", style=discord.ButtonStyle.success, row=0)
    async def btn_send(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.ann_title:
            return await interaction.response.send_message("❌ タイトル（⚙️ 基本設定）は必須です！", ephemeral=True)
        await interaction.response.defer(ephemeral=True)

        components = []
        comp_id = 1

        if self.main_image:
            components.append({"type": 12, "id": comp_id, "items": [{"media": {"url": self.main_image, "spoiler": False}}]})
            comp_id += 1

        components.append({"type": 10, "id": comp_id, "content": f"# {self.ann_title}"})
        comp_id += 1

        for b in self.blocks:
            if b["type"] == "text":
                components.append({"type": 10, "id": comp_id, "content": b["content"]})
                comp_id += 1
                
            elif b["type"] == "universal_box":
                inner = []
                if b["img"]:
                    inner.append({"type": 12, "id": comp_id+1, "items": [{"media": {"url": b["img"], "spoiler": False}}]})
                if b["text"]:
                    inner.append({"type": 10, "id": comp_id+2, "content": b["text"]})
                if b["btn_label"] and b["btn_url"]:
                    inner.append({"type": 1, "id": comp_id+3, "components": [{"type": 2, "style": 5, "label": b["btn_label"], "url": b["btn_url"]}]})
                
                if inner:
                    components.append({"type": 17, "id": comp_id, "spoiler": False, "components": inner})
                    comp_id += 4

            elif b["type"] == "image":
                components.append({"type": 12, "id": comp_id, "items": [{"media": {"url": b["url"], "spoiler": False}}]})
                comp_id += 1

            elif b["type"] == "gallery":
                items = [{"media": {"url": u}, "spoiler": False} for u in b["urls"]]
                components.append({"type": 12, "id": comp_id, "items": items})
                comp_id += 1
                
            elif b["type"] == "separator":
                components.append({"type": 14, "id": comp_id, "divider": True, "spacing": 2})
                comp_id += 1

            elif b["type"] == "spacer":
                # 【修正ポイント】 spacing を 4 から許容範囲である 2 に変更しました！
                components.append({"type": 14, "id": comp_id, "divider": False, "spacing": 2})
                comp_id += 1
                
            elif b["type"] == "button":
                components.append({"type": 1, "id": comp_id, "components": [{"type": 2, "style": 5, "label": b["label"], "url": b["url"]}]})
                comp_id += 1
                
            elif b["type"] == "select_menu":
                opts = [{"label": o, "value": o} for o in b["opts"]]
                components.append({
                    "type": 1, "id": comp_id, 
                    "components": [{"type": 3, "custom_id": "dash_menu", "options": opts, "placeholder": b["placeholder"]}]
                })
                comp_id += 1

        payload = {
            "content": "",
            "flags": MessageFlags(components_v2=True).value,
            "components": components,
        }

        try:
            if self.send_as_user:
                webhook = next((w for w in await interaction.channel.webhooks() if w.name == "RichAnnouncer"), None)
                if not webhook: webhook = await interaction.channel.create_webhook(name="RichAnnouncer")
                payload["username"] = interaction.user.display_name
                payload["avatar_url"] = str(interaction.user.display_avatar.url)
                route = discord.http.Route('POST', f"/webhooks/{webhook.id}/{webhook.token}?wait=true")
                await self.bot.http.request(route, json=payload)
            else:
                params = MultipartParameters(payload=payload, multipart=None, files=None)
                await self.bot.http.send_message(self.target_channel.id, params=params)
            
            for child in self.children: child.disabled = True
            await interaction.edit_original_response(content="✅ 送信が完了しました！", view=self)
            await interaction.followup.send("🎉 成功しました！", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ 送信エラー: {e}", ephemeral=True)

    @discord.ui.button(label="📝 通常テキスト", style=discord.ButtonStyle.secondary, row=1)
    async def btn_add_text_normal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(NormalTextModal(self, is_quote=False))

    @discord.ui.button(label="💬 引用テキスト", style=discord.ButtonStyle.secondary, row=1)
    async def btn_add_text_quote(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(NormalTextModal(self, is_quote=True))

    @discord.ui.button(label="📦 万能箱 (文字/画像/ボタン)", style=discord.ButtonStyle.primary, row=1)
    async def btn_add_box(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(UniversalBoxModal(self))

    @discord.ui.button(label="🖼️ 単体画像", style=discord.ButtonStyle.secondary, row=2)
    async def btn_add_img(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SingleImageModal(self))

    @discord.ui.button(label="🎞️ ギャラリー", style=discord.ButtonStyle.secondary, row=2)
    async def btn_add_gallery(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(GalleryModal(self))

    @discord.ui.button(label="➖ 区切り線", style=discord.ButtonStyle.secondary, row=2)
    async def btn_add_sep(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.add_block({"type": "separator"})
        await self.update_panel(interaction)

    @discord.ui.button(label="⬛ 余白 (透明)", style=discord.ButtonStyle.secondary, row=2)
    async def btn_add_spacer(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.add_block({"type": "spacer"})
        await self.update_panel(interaction)

    @discord.ui.button(label="🔘 独立ボタン", style=discord.ButtonStyle.secondary, row=3)
    async def btn_add_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ButtonModal(self))

    @discord.ui.button(label="📋 メニュー", style=discord.ButtonStyle.secondary, row=3)
    async def btn_add_menu(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SelectMenuModal(self))


class BuilderCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type == discord.InteractionType.component:
            if interaction.data.get("custom_id") == "dash_menu":
                val = interaction.data.get("values")[0]
                await interaction.response.send_message(f"✅ 「{val}」を選択しました！", ephemeral=True)

    @app_commands.command(name="announce_build", description="【管理者】パネルを操作してアナウンスを作成します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def announce_build(self, interaction: discord.Interaction):
        view = AnnounceBuilderView(self.bot, target_channel=interaction.channel)
        await interaction.response.send_message(view.generate_preview_text(), view=view, ephemeral=True)

async def setup(bot):
    await bot.add_cog(BuilderCog(bot))