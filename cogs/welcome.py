import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageOps
import io
import os
import json

# --- 設定パス ---
CONFIG_PATH = "data/welcome_config.json"
BG_PATH = "data/welcome_bg.png"
FONT_PATH = "data/font.ttf"

def load_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            try: return json.load(f)
            except: pass
    return {"welcome_channel_id": None}

def save_config(config):
    os.makedirs("data", exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)

class WelcomeCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def generate_welcome_image(self, member: discord.Member) -> discord.File:
        """背景画像にユーザーアイコンとテキストを合成して画像を生成する"""
        
        # 1. 背景画像を読み込む (RGBAモードに変換)
        try:
            bg = Image.open(BG_PATH).convert("RGBA")
        except FileNotFoundError:
            raise FileNotFoundError(f"背景画像が見つかりません: {BG_PATH}")

        # 2. ユーザーのアバターを取得 (PNG形式で256x256サイズを指定)
        avatar_bytes = await member.display_avatar.replace(format="png", size=256).read()
        avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
        avatar = avatar.resize((256, 256))

        # 3. アバターを丸く切り抜くためのマスクを作成
        mask = Image.new("L", (256, 256), 0)
        draw_mask = ImageDraw.Draw(mask)
        draw_mask.ellipse((0, 0, 256, 256), fill=255)
        
        # 丸く切り抜いたアバターを生成
        circular_avatar = ImageOps.fit(avatar, mask.size, centering=(0.5, 0.5))
        circular_avatar.putalpha(mask)

        # 4. 背景画像にアバターを貼り付け
        bg_w, bg_h = bg.size
        avatar_x = 30
        avatar_y = 30
        bg.paste(circular_avatar, (avatar_x, avatar_y), circular_avatar)

        # 5. テキストの描画準備
        draw = ImageDraw.Draw(bg)
        try:
            # フォントサイズを指定して読み込み (環境に合わせて調整)
            font_title = ImageFont.truetype(FONT_PATH, 50)
            font_name = ImageFont.truetype(FONT_PATH, 60)
        except IOError:
            # フォントがない場合はデフォルトフォントを使用(日本語が文字化けする可能性あり)
            font_title = ImageFont.load_default()
            font_name = ImageFont.load_default()

        # 描画するテキスト
        text_title = "WELCOME  TO  DG  COMMUNITY  !!"
        text_name = f"{member.display_name}"

        # テキストのサイズを取得して中央揃えの座標を計算 (Pillow 10.0.0以降の記法)
        bbox_title = draw.textbbox((0, 0), text_title, font=font_title)
        bbox_name = draw.textbbox((0, 0), text_name, font=font_name)
        
        title_w = bbox_title[2] - bbox_title[0]
        name_w = bbox_name[2] - bbox_name[0]

        title_x = (bg_w - title_w) // 2
        name_x = (bg_w - name_w) // 2

        # タイトルをさらに下に配置し、名前はアイコンの右側に表示
        text_y_start = bg_h // 2 + 220
        
        # 影(ドロップシャドウ)をつけると文字が読みやすくなります
        shadow_color = (0, 0, 0, 180)
        main_color = (255, 255, 255, 255) # 白色
        name_color = (255, 255, 255, 255) # 白色

        # タイトル描画 (影 -> 本体の順)
        draw.text((title_x + 3, text_y_start + 3), text_title, font=font_title, fill=shadow_color)
        draw.text((title_x, text_y_start), text_title, font=font_title, fill=main_color)

        # 名前描画 (アイコンの右隣りに配置)
        name_y = avatar_y + 120
        name_x = avatar_x + 330
        bbox_name = draw.textbbox((name_x, name_y), text_name, font=font_name)
        name_bg_x0 = bbox_name[0] - 20
        name_bg_y0 = bbox_name[1] - 10
        name_bg_x1 = bbox_name[2] + 20
        name_bg_y1 = bbox_name[3] + 10
        draw.rounded_rectangle((name_bg_x0, name_bg_y0, name_bg_x1, name_bg_y1), radius=12, fill=(0, 0, 0, 220))
        draw.text((name_x, name_y), text_name, font=font_name, fill=name_color)

        # 6. 生成した画像をメモリ上のバイトデータとして保存
        buffer = io.BytesIO()
        bg.save(buffer, format="PNG")
        buffer.seek(0)
        
        return discord.File(buffer, filename="welcome.png")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """メンバーが参加したときに発火するイベント"""
        config = load_config()
        channel_id = config.get("welcome_channel_id")
        
        if not channel_id:
            return # チャンネルが設定されていない場合は何もしない

        channel = self.bot.get_channel(channel_id)
        if not channel:
            return

        try:
            # 画像を生成して送信
            file = await self.generate_welcome_image(member)
            
            join_count = member.guild.member_count
            content = (
                f"> ## {member.mention} さんが参加しました！\n"
                f"> -# {join_count}人目の参加者です。"
            )
            
            await channel.send(content=content, file=file)
            
        except Exception as e:
            # 画像生成に失敗した場合はテキストだけで歓迎するフォールバック
            print(f"ウェルカム画像生成エラー: {e}")
            join_count = member.guild.member_count
            await channel.send(
                f"> ## {member.mention} さんが参加しました！\n\n"
                f"> -# {join_count}人目の参加者です。"
            )

    @app_commands.command(name="setup_welcome", description="【管理者】ウェルカムメッセージを送信するチャンネルを設定します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_welcome(self, interaction: discord.Interaction, channel: discord.TextChannel):
        """ウェルカムチャンネルの設定コマンド"""
        config = load_config()
        config["welcome_channel_id"] = channel.id
        save_config(config)
        
        await interaction.response.send_message(f"✅ ウェルカムチャンネルを {channel.mention} に設定しました。\n※必ず `data/welcome_bg.png` と `data/font.ttf` を配置してください。", ephemeral=True)

async def setup(bot):
    await bot.add_cog(WelcomeCog(bot))