import discord
from discord import app_commands
from discord.ext import commands
import json
import os
from economy.emojis import pe

CONFIG_PATH = "data/image_channels.json"

class ImageChannelManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.config_path = CONFIG_PATH
        # 保存用のファイルがなければ作成する
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        if not os.path.exists(self.config_path):
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump([], f)

    def load_config(self):
        with open(self.config_path, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return []

    def save_config(self, data):
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    # ==========================================
    # 画像専用チャンネルの設定コマンド (グループ化)
    # ==========================================
    image_channel = app_commands.Group(name="image_channel", description="画像専用チャンネルの設定")

    @image_channel.command(name="add", description="[管理者] 指定したチャンネルを画像専用チャンネルに設定します")
    @app_commands.describe(channel="設定するチャンネル（未指定の場合は現在のチャンネル）")
    @app_commands.default_permissions(administrator=True)
    async def add_channel(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        target_channel = channel or interaction.channel
        config = self.load_config()
        
        if target_channel.id in config:
            return await interaction.response.send_message(f"❌ {target_channel.mention} は既に画像専用チャンネルとして登録されています。", ephemeral=True)
        
        config.append(target_channel.id)
        self.save_config(config)
        await interaction.response.send_message(f"✅ {target_channel.mention} を画像専用チャンネルに設定しました！", ephemeral=True)

    @image_channel.command(name="remove", description="[管理者] 画像専用チャンネルの設定を解除します")
    @app_commands.describe(channel="解除するチャンネル（未指定の場合は現在のチャンネル）")
    @app_commands.default_permissions(administrator=True)
    async def remove_channel(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        target_channel = channel or interaction.channel
        config = self.load_config()
        
        if target_channel.id not in config:
            return await interaction.response.send_message(f"❌ {target_channel.mention} は画像専用チャンネルとして登録されていません。", ephemeral=True)
        
        config.remove(target_channel.id)
        self.save_config(config)
        await interaction.response.send_message(f"✅ {target_channel.mention} の画像専用チャンネル設定を解除しました。", ephemeral=True)

    @image_channel.command(name="list", description="[管理者] 登録されている画像専用チャンネルのリストを表示します")
    @app_commands.default_permissions(administrator=True)
    async def list_channels(self, interaction: discord.Interaction):
        config = self.load_config()
        if not config:
            return await interaction.response.send_message("⚠️ 現在、画像専用チャンネルは一つも登録されていません。", ephemeral=True)
        
        channels_text = "\n".join([f"・<#{cid}>" for cid in config])
        embed = discord.Embed(title="🖼️ 画像専用チャンネル一覧", description=channels_text, color=0x3498db)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ==========================================
    # メッセージ送信時の自動処理
    # ==========================================
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # Bot自身のメッセージには反応しない
        if message.author.bot:
            return
            
        config = self.load_config()
        
        # 送信されたチャンネルが画像専用チャンネルに設定されている場合
        if message.channel.id in config:
            # メッセージに添付ファイル（画像など）が含まれていない場合
            if not message.attachments:
                try:
                    await message.delete()
                    # ユーザーをメンションして注意（10秒後に自動でメッセージを消してチャットを綺麗に保ちます）
                    warning_msg = await message.channel.send(
                        f"{message.author.mention} ⚠️ このチャンネルは画像投稿専用です！テキストのみの送信はできません。"
                    )
                    await warning_msg.delete(delay=10.0)
                except discord.HTTPException as e:
                    print(f"画像チャンネル削除エラー: {e}")
                return
            
            # メッセージに添付ファイルがある場合
            try:
                # 既読リアクションを付ける
                await message.add_reaction(pe("check") or "✅")
                # メッセージにスレッドを作成する
                await message.create_thread(name="💬コメント欄")
            except discord.HTTPException as e:
                print(f"画像チャンネル スレッド/リアクション作成エラー: {e}")

async def setup(bot):
    await bot.add_cog(ImageChannelManager(bot))
