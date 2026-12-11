import discord
from discord import app_commands
from discord.ext import commands
import json
import os
import re
import aiohttp

CONFIG_PATH = "data/auto_reactions.json"

class ReactionManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.config_path = CONFIG_PATH
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        if not os.path.exists(self.config_path):
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump({}, f)

    def load_config(self):
        with open(self.config_path, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {}

    def save_config(self, data):
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    # 入力された絵文字文字列を、Discordが認識できる形式に変換する関数
    def parse_emoji(self, emoji_str: str):
        emoji_str = emoji_str.strip()
        # カスタム絵文字のフォーマット (<:name:id> または <a:name:id>) を抽出
        match = re.match(r'<(a?):([a-zA-Z0-9_]+):([0-9]+)>', emoji_str)
        if match:
            animated = bool(match.group(1))
            name = match.group(2)
            emoji_id = int(match.group(3))
            return discord.PartialEmoji(name=name, id=emoji_id, animated=animated)
        # 一般的なUnicode絵文字の場合はそのまま返す
        return emoji_str

    # ==========================================
    # 1. サーバーに新しい絵文字を追加する機能
    # ==========================================
    @app_commands.command(name="add_emoji", description="[管理者] 画像ファイルや他の絵文字からサーバーに新しい絵文字を追加します")
    @app_commands.describe(
        name="追加する絵文字の登録名（英数字・アンダーバー）",
        attachment="絵文字にする画像ファイル（こちらか emoji_str のどちらかを指定）",
        emoji_str="コピーしたい他のカスタム絵文字（こちらか attachment のどちらかを指定）"
    )
    @app_commands.default_permissions(administrator=True)
    async def add_emoji(self, interaction: discord.Interaction, name: str, attachment: discord.Attachment = None, emoji_str: str = None):
        await interaction.response.defer(ephemeral=True)

        image_bytes = None

        # パターンA: 画像ファイルが添付された場合
        if attachment:
            if not attachment.content_type or not attachment.content_type.startswith("image/"):
                return await interaction.followup.send("❌ 画像ファイルを指定してください。", ephemeral=True)
            image_bytes = await attachment.read()

        # パターンB: 他のカスタム絵文字が入力された場合
        elif emoji_str:
            match = re.match(r'<(a?):([a-zA-Z0-9_]+):([0-9]+)>', emoji_str.strip())
            if not match:
                return await interaction.followup.send("❌ 有効なカスタム絵文字を指定してください（標準の絵文字は追加できません）。", ephemeral=True)
            
            animated = bool(match.group(1))
            emoji_id = match.group(3)
            ext = "gif" if animated else "png"
            url = f"https://cdn.discordapp.com/emojis/{emoji_id}.{ext}"
            
            # 絵文字の画像をDiscordのサーバーからダウンロード
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        image_bytes = await resp.read()
                    else:
                        return await interaction.followup.send("❌ 絵文字の画像の取得に失敗しました。", ephemeral=True)
        else:
            return await interaction.followup.send("❌ `attachment` (画像) か `emoji_str` (他の絵文字) のどちらかを指定してください。", ephemeral=True)

        # 絵文字の追加処理
        try:
            new_emoji = await interaction.guild.create_custom_emoji(name=name, image=image_bytes)
            await interaction.followup.send(f"✅ サーバーに新しい絵文字を追加しました！ {new_emoji}", ephemeral=True)
        except discord.HTTPException as e:
            if e.code == 30008:
                await interaction.followup.send("❌ サーバーの絵文字スロットが上限に達しています。", ephemeral=True)
            elif e.code == 40005:
                await interaction.followup.send("❌ ファイルサイズが大きすぎます（256KB以下にしてください）。", ephemeral=True)
            else:
                await interaction.followup.send(f"❌ 絵文字の追加に失敗しました。\n詳細: {e}", ephemeral=True)

    # ==========================================
    # 2. 任意のメッセージにリアクションを追加する機能
    # ==========================================
    @app_commands.command(name="add_reaction", description="[管理者] 指定したメッセージに絵文字でリアクションします")
    @app_commands.describe(message_id="リアクションを付けるメッセージのID", emoji="追加する絵文字")
    @app_commands.default_permissions(administrator=True)
    async def add_reaction(self, interaction: discord.Interaction, message_id: str, emoji: str):
        await interaction.response.defer(ephemeral=True)
        try:
            msg = await interaction.channel.fetch_message(int(message_id))
            parsed_emoji = self.parse_emoji(emoji)
            await msg.add_reaction(parsed_emoji)
            await interaction.followup.send(f"✅ メッセージにリアクション {emoji} を追加しました！", ephemeral=True)
            
        except discord.NotFound:
            await interaction.followup.send("❌ 指定されたメッセージが見つかりません。対象のメッセージと同じチャンネルで実行してください。", ephemeral=True)
        except discord.HTTPException as e:
            if e.code == 10014:
                await interaction.followup.send("❌ エラー: Unknown Emoji\n入力した絵文字の形式が間違っているか、**Botがその絵文字の登録されているサーバーに参加していません。**\n`<:名前:ID>` の形式で入力できているか確認してください。", ephemeral=True)
            else:
                await interaction.followup.send(f"❌ リアクションの追加に失敗しました。\n詳細: {e}", ephemeral=True)
        except ValueError:
            await interaction.followup.send("❌ 無効なメッセージIDです。数字のみを入力してください。", ephemeral=True)

    # ==========================================
    # 3. 自動リアクションの設定・解除機能
    # ==========================================
    @app_commands.command(name="auto_reaction_set", description="[管理者] チャンネルに自動でリアクションする絵文字を設定します")
    @app_commands.describe(channel="設定するチャンネル", emojis="自動付与する絵文字（複数の場合はスペースで区切ってください）")
    @app_commands.default_permissions(administrator=True)
    async def auto_reaction_set(self, interaction: discord.Interaction, channel: discord.TextChannel, emojis: str):
        config = self.load_config()
        # スペース区切りでリスト化
        emoji_list = [e for e in emojis.split() if e]
        
        config[str(channel.id)] = emoji_list
        self.save_config(config)
        
        emoji_str = " ".join(emoji_list)
        await interaction.response.send_message(f"✅ {channel.mention} で送信されたメッセージに自動で {emoji_str} をリアクションするように設定しました。", ephemeral=True)

    @app_commands.command(name="auto_reaction_remove", description="[管理者] チャンネルの自動リアクション設定を解除します")
    @app_commands.describe(channel="設定を解除するチャンネル")
    @app_commands.default_permissions(administrator=True)
    async def auto_reaction_remove(self, interaction: discord.Interaction, channel: discord.TextChannel):
        config = self.load_config()
        channel_id = str(channel.id)
        
        if channel_id in config:
            del config[channel_id]
            self.save_config(config)
            await interaction.response.send_message(f"✅ {channel.mention} の自動リアクション設定を解除しました。", ephemeral=True)
        else:
            await interaction.response.send_message(f"⚠️ {channel.mention} には自動リアクションが設定されていません。", ephemeral=True)

    # ==========================================
    # 4. メッセージ送信時の自動リアクション処理
    # ==========================================
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
            
        config = self.load_config()
        channel_id = str(message.channel.id)
        
        if channel_id in config:
            emojis = config[channel_id]
            for emoji_str in emojis:
                try:
                    parsed_emoji = self.parse_emoji(emoji_str)
                    await message.add_reaction(parsed_emoji)
                except discord.HTTPException:
                    pass # エラーの絵文字は無視して次の絵文字の処理へ

async def setup(bot):
    await bot.add_cog(ReactionManager(bot))