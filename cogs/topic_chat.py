import discord
from discord import app_commands, ui
from discord.ext import commands
import datetime
import json
import os
import io
import hashlib
import asyncio
from economy import settings
from economy.emojis import e as em, set_emojis

# 設定
DATA_PATH = "data/bbs_threads.json"
PANEL_DATA_PATH = "data/bbs_panel.json"

class BBSConfig:
    @staticmethod
    def load_all():
        if not os.path.exists(DATA_PATH): return {}
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            try: return json.load(f)
            except: return {}

    @staticmethod
    def save_all(data):
        os.makedirs("data", exist_ok=True)
        with open(DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    @staticmethod
    # msg_id を保存できるように引数を追加
    def register_thread(thread_id, creator_id, msg_id):
        data = BBSConfig.load_all()
        data[str(thread_id)] = {"owner": creator_id, "count": 1, "msg_id": msg_id}
        BBSConfig.save_all(data)

    @staticmethod
    def get_next_num(thread_id):
        data = BBSConfig.load_all()
        tid = str(thread_id)
        if tid in data:
            data[tid]["count"] += 1
            num = data[tid]["count"]
            BBSConfig.save_all(data)
            return num
        return 0

    @staticmethod
    def get_user_id_hash(user_id, thread_id):
        # 日本時間 (JST) でハッシュのシードを生成
        jst = datetime.timezone(datetime.timedelta(hours=9))
        date_str = datetime.datetime.now(jst).strftime("%Y%m%d")
        seed = f"{user_id}{thread_id}{date_str}"
        return hashlib.sha256(seed.encode()).hexdigest()[:8]

# パネルのメッセージIDを管理するクラスを追加
class PanelConfig:
    @staticmethod
    def load():
        if not os.path.exists(PANEL_DATA_PATH): return {}
        with open(PANEL_DATA_PATH, "r", encoding="utf-8") as f:
            try: return json.load(f)
            except: return {}

    @staticmethod
    def save(data):
        os.makedirs("data", exist_ok=True)
        with open(PANEL_DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    @staticmethod
    def get_panel():
        return PanelConfig.load().get("panel_msg_id")

    @staticmethod
    def set_panel(msg_id):
        data = PanelConfig.load()
        data["panel_msg_id"] = msg_id
        PanelConfig.save(data)

class ReplyModal(ui.Modal, title="書き込み"):
    anchor = ui.TextInput(label="安価 (返信先番号)", placeholder="数字のみ", required=False, max_length=5)
    content = ui.TextInput(label="メッセージ", style=discord.TextStyle.paragraph, max_length=1000)

    async def on_submit(self, interaction: discord.Interaction):
        tid = str(interaction.channel.id)
        data = BBSConfig.load_all()
        if tid not in data: return
        
        await interaction.response.defer(ephemeral=True)
        post_num = BBSConfig.get_next_num(interaction.channel.id)
        name = "イッチ" if data[tid]["owner"] == interaction.user.id else "名無しさん"
        user_hash = BBSConfig.get_user_id_hash(interaction.user.id, interaction.channel.id)
        
        # 日本時間 (JST) に修正
        jst = datetime.timezone(datetime.timedelta(hours=9))
        now = datetime.datetime.now(jst).strftime("%Y/%m/%d %H:%M:%S")
        anchor_text = f">>{self.anchor.value}\n" if self.anchor.value.isdigit() else ""

        # 追加するテキスト
        reply_text = f"\n{post_num} : **{name}** [ID:{user_hash}] {now}\n{anchor_text}{self.content.value}\n---"

        msg_id = data[tid].get("msg_id")
        if msg_id:
            try:
                # 最初のメッセージを取得して追記（編集）する
                target_msg = await interaction.channel.fetch_message(msg_id)
                await target_msg.edit(content=target_msg.content + reply_text)
                await interaction.followup.send(f"{em('check')}書き込みました", ephemeral=True)
            except Exception as e:
                # 最初のメッセージが削除されている場合や、Discordの2000文字制限に引っかかった場合の保険
                await interaction.channel.send(reply_text.strip())
                await interaction.followup.send(f"{em('check')}書き込みました（追記に失敗したため新規送信しました）", ephemeral=True)
        else:
            await interaction.channel.send(reply_text.strip())
            await interaction.followup.send(f"{em('check')}書き込みました", ephemeral=True)

class ThreadControlView(ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        set_emojis(self, reply="plus", close_thread="lock", delete_thread="trash")
        self.cog = cog

    @ui.button(label="書き込む", style=discord.ButtonStyle.success, custom_id="bbs_reply_btn")
    async def reply(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(ReplyModal())

    @ui.button(label="閉じる", style=discord.ButtonStyle.secondary, custom_id="bbs_close_btn")
    async def close_thread(self, interaction: discord.Interaction, button: ui.Button):
        data = BBSConfig.load_all()
        owner_id = data.get(str(interaction.channel.id), {}).get("owner")
        if interaction.user.id == owner_id or interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(f"{em('lock')}スレッドを終了しました。")
            await interaction.channel.edit(locked=True, archived=True)
        else:
            await interaction.response.send_message(f"{em('cross')}権限がありません。", ephemeral=True)

    @ui.button(label="削除", style=discord.ButtonStyle.danger, custom_id="bbs_delete_btn")
    async def delete_thread(self, interaction: discord.Interaction, button: ui.Button):
        if interaction.user.guild_permissions.administrator:
            try:
                parent_msg = await interaction.channel.parent.fetch_message(interaction.channel.id)
                if parent_msg: await parent_msg.delete()
            except: pass
            await interaction.channel.delete()
        else:
            await interaction.response.send_message(f"{em('cross')}管理者のみ可能です。", ephemeral=True)

class TopicModal(ui.Modal, title="新規スレッド作成"):
    topic_title = ui.TextInput(label="タイトル", min_length=2, max_length=50)
    content = ui.TextInput(label="内容", style=discord.TextStyle.paragraph)

    async def on_submit(self, interaction: discord.Interaction):
        post_channel = await settings.channel(interaction.guild, "topic_post_channel")
        if not post_channel:
            return await interaction.response.send_message("話題チャンネルが設定されていません（Web ダッシュボードの「BOTの設定」で決めます）。", ephemeral=True)
        await interaction.response.defer(ephemeral=True)

        embed = discord.Embed(title=f"{em('list')}{self.topic_title.value}", color=0x2f3136)
        msg = await post_channel.send(embed=embed)
        thread = await msg.create_thread(name=self.topic_title.value)
        
        # 先に操作ボタンを送信
        await thread.send(view=ThreadControlView(None), silent=True)

        # その後にイッチの最初の投稿を送信し、変数に格納する
        user_hash = BBSConfig.get_user_id_hash(interaction.user.id, thread.id)
        jst = datetime.timezone(datetime.timedelta(hours=9)) # 日本時間 (JST) に修正
        now = datetime.datetime.now(jst).strftime("%Y/%m/%d %H:%M:%S")
        
        first_msg = await thread.send(f"1 : **イッチ** [ID:{user_hash}] {now}\n{self.content.value}\n---")
        
        # 最初のメッセージのIDを登録（追記用）
        BBSConfig.register_thread(thread.id, interaction.user.id, first_msg.id)
        
        await interaction.followup.send(f"{em('check')}投稿しました", ephemeral=True)

class TopicStartView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        set_emojis(self, start="edit")

    @ui.button(label="新規投稿", style=discord.ButtonStyle.primary, custom_id="bbs_start_btn")
    async def start(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(TopicModal())

class BBSCog(commands.Cog):
    def __init__(self, bot): 
        self.bot = bot
        self.panel_lock = asyncio.Lock() # パネル移動時の競合を防ぐロック

    @commands.Cog.listener()
    async def on_ready(self):
        self.bot.add_view(TopicStartView())
        self.bot.add_view(ThreadControlView(self))

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # 投稿チャンネル以外は無視
        if message.guild is None or message.channel.id != await settings.get_id(message.guild.id, "topic_post_channel"): return
        
        panel_id = PanelConfig.get_panel()
        # パネル自身のメッセージなら無視（無限ループ防止）
        if message.id == panel_id: return
        
        # 新しいメッセージが来たのでパネルを一番下に更新する
        await self.refresh_panel(message.channel)

    async def refresh_panel(self, channel: discord.TextChannel):
        """パネルを最新化（一番下にサイレントメッセージで移動）"""
        async with self.panel_lock:
            panel_id = PanelConfig.get_panel()
            if not panel_id: return
            
            # 既に最新のメッセージがパネルなら何もしない
            last_msg_id = None
            async for msg in channel.history(limit=1):
                last_msg_id = msg.id
            if last_msg_id == panel_id:
                return

            # 古いパネルの取得と削除
            try:
                old_msg = await channel.fetch_message(panel_id)
                embed = old_msg.embeds[0] if old_msg.embeds else None
                await old_msg.delete()
            except Exception:
                return

            # 新しいパネルの送信（サイレント）
            if embed:
                new_msg = await channel.send(embed=embed, view=TopicStartView(), silent=True)
                PanelConfig.set_panel(new_msg.id)

    @app_commands.command(name="topic_setup", description="【管理者】匿名掲示板パネルを設置します")
    @app_commands.describe(image="パネル画像")
    @app_commands.default_permissions(administrator=True)
    async def setup(self, interaction: discord.Interaction, image: discord.Attachment = None):
        # Embedに説明(description)を追加
        embed = discord.Embed(
            title=f"{em('mail')}匿名掲示板",
            description=f"下の「{em('edit')}新規投稿」ボタンを押して、新しいスレッドを作成してください。\n※完全匿名でスレッド作成や書き込みが可能です。",
            color=0x3498db
        )
        file = None
        if image:
            file = discord.File(io.BytesIO(await image.read()), filename="panel.png")
            embed.set_image(url="attachment://panel.png")
            
        # 以前のパネルがあれば削除
        panel_id = PanelConfig.get_panel()
        if panel_id:
            try:
                old_msg = await interaction.channel.fetch_message(panel_id)
                await old_msg.delete()
            except: pass

        msg = await interaction.channel.send(embed=embed, file=file, view=TopicStartView())
        PanelConfig.set_panel(msg.id)
        
        await interaction.response.send_message(f"{em('check')}設置完了", ephemeral=True)

async def setup(bot): await bot.add_cog(BBSCog(bot))