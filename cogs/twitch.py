import discord
from discord import app_commands
from discord.ext import commands
import aiohttp
import os

from economy import settings

# --- 設定 ---
# キーは .env に書く（.env.example を参照）
TWITCH_CLIENT_ID = os.getenv("TWITCH_CLIENT_ID", "")
TWITCH_ACCESS_TOKEN = os.getenv("TWITCH_ACCESS_TOKEN", "")  # channel:manage:broadcast スコープが必要
BROADCASTER_ID = "1166398028" # TwitchのユーザーID（数字）
# 編集を許可するロールは /settings role twitch_role で変えられる

class TwitchManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ========================================================
    # 追加: ボット再起動時にもボタン（View）を再読み込みして永続化する
    # ========================================================
    async def cog_load(self):
        self.bot.add_view(TwitchControlView(self))

    @app_commands.command(name="setup_twitch_panel", description="[管理者] Twitch配信用コントロールパネルを設置します")
    @app_commands.default_permissions(administrator=True)
    async def setup_twitch_panel(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="**Twitch 配信コントロールパネル**",
            description="下のボタンから配信情報を編集できます。\n\n・**タイトル**: 配信のタイトル\n・**カテゴリー**: プレイするゲーム",
            color=0x6441a5
        )
        await interaction.channel.send(embed=embed, view=TwitchControlView(self))
        await interaction.response.send_message("✅ Twitchパネルを設置しました。", ephemeral=True)

class TwitchControlView(discord.ui.View):
    def __init__(self, cog):
        # timeout=None で時間経過による無効化を防ぐ
        super().__init__(timeout=None)
        self.cog = cog

    # custom_id を指定することで、Discord側が再起動後も同じボタンだと認識できる
    @discord.ui.button(label="配信情報の編集", style=discord.ButtonStyle.primary, custom_id="twitch:edit_all")
    async def edit_all(self, interaction: discord.Interaction, button: discord.ui.Button):
        # ロールチェック
        if isinstance(interaction.user, discord.Member):
            allowed_role_id = await settings.get_id(interaction.guild.id, "twitch_role")
            if not any(role.id == allowed_role_id for role in interaction.user.roles):
                return await interaction.response.send_message("❌ 配信者ロールを持っていません。", ephemeral=True)
        else:
            return await interaction.response.send_message("❌ サーバー内で実行してください。", ephemeral=True)

        # ボタンが押されたら、まず現在のTwitchの配信情報を取得する
        headers = {
            "Client-Id": TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {TWITCH_ACCESS_TOKEN}"
        }
        url = f"https://api.twitch.tv/helix/channels?broadcaster_id={BROADCASTER_ID}"
        
        current_title = ""
        current_game = ""
        
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data.get("data"):
                        channel_info = data["data"][0]
                        current_title = channel_info.get("title", "")
                        current_game = channel_info.get("game_name", "")

        # 取得した情報をモーダル（フォーム）に渡して表示
        await interaction.response.send_modal(TwitchStreamModal(current_title, current_game))

# --- 統合版モーダル ---
class TwitchStreamModal(discord.ui.Modal, title="配信情報の編集"):
    def __init__(self, current_title: str, current_game: str):
        super().__init__()
        
        self.stream_title = discord.ui.TextInput(
            label="配信タイトル",
            default=current_title,
            max_length=140,
            required=True
        )
        self.category_name = discord.ui.TextInput(
            label="カテゴリー（ゲーム名）",
            default=current_game,
            required=True
        )
        
        self.add_item(self.stream_title)
        self.add_item(self.category_name)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        headers = {
            "Client-Id": TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {TWITCH_ACCESS_TOKEN}",
            "Content-Type": "application/json"
        }
        
        async with aiohttp.ClientSession() as session:
            # 1. カテゴリーを検索
            search_url = f"https://api.twitch.tv/helix/search/categories?query={self.category_name.value}"
            async with session.get(search_url, headers=headers) as search_resp:
                if search_resp.status != 200:
                    return await interaction.followup.send("❌ カテゴリーの検索APIとの通信に失敗しました。", ephemeral=True)
                
                search_data = await search_resp.json()
                games = search_data.get("data", [])
                
                if not games:
                    return await interaction.followup.send(f"❌ 「{self.category_name.value}」に一致するカテゴリーが見つかりませんでした。", ephemeral=True)
                
                # 完全一致する名前を最優先で探すロジック
                target_game = None
                for g in games:
                    if g["name"].lower() == self.category_name.value.lower():
                        target_game = g
                        break
                
                # 完全一致がなければ、検索結果の一番上を使用
                if not target_game:
                    target_game = games[0]
                    
                game_id = target_game["id"]
                game_name = target_game["name"]

            # 2. タイトルとカテゴリーをTwitchに反映
            update_url = f"https://api.twitch.tv/helix/channels?broadcaster_id={BROADCASTER_ID}"
            update_data = {
                "title": self.stream_title.value,
                "game_id": game_id
            }
            
            async with session.patch(update_url, headers=headers, json=update_data) as update_resp:
                if update_resp.status == 204:
                    await interaction.followup.send(
                        f"✅ 配信情報を更新しました！\n**タイトル**: {self.stream_title.value}\n**カテゴリー**: {game_name}", 
                        ephemeral=True
                    )
                else:
                    error_data = await update_resp.json()
                    await interaction.followup.send(f"❌ 配信情報の更新に失敗しました。\n詳細: {error_data}", ephemeral=True)

async def setup(bot):
    await bot.add_cog(TwitchManager(bot))