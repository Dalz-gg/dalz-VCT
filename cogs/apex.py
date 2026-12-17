import asyncio
import os
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from economy.emojis import e

MAP_API_URL = "https://api.apexlegendsstatus.com/maprotation"
CACHE_TTL_SECONDS = 60

# 自前の枠付き画像（URL）を使う場合はマップ名とURLを登録
CUSTOM_MAP_URLS = {
    # "World's Edge": "https://example.com/worlds_edge_framed.png",
    # "Storm Point": "https://example.com/storm_point_framed.png",
}

# ローカルの枠付き画像を使う場合はマップ名とパスを登録（URLより優先）
BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_MAP_IMAGES = {
    # "World's Edge": BASE_DIR / "images" / "worlds_edge.png",
    # "Storm Point": BASE_DIR / "images" / "storm_point.png",
}


def format_duration(total_minutes: int) -> str:
    hours, minutes = divmod(int(total_minutes), 60)
    if hours and minutes:
        return f"{hours} 時間 {minutes} 分"
    if hours:
        return f"{hours} 時間"
    return f"{minutes} 分"


# ==========================================
# 🗺️ Apex Map Cog
# ==========================================
class ApexMapCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api_key = os.environ.get("APEX_API_KEY")
        self.session: aiohttp.ClientSession | None = None
        self._cache: dict | None = None
        self._cache_time = 0.0
        self._lock = asyncio.Lock()

    async def cog_load(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))

    async def cog_unload(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def _reply_error(self, interaction: discord.Interaction, message: str = None):
        message = message or f"{e('cross')}エラーが発生しました。"
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    # --- API取得 ---
    async def fetch_map_rotation(self) -> dict:
        if not self.api_key:
            raise RuntimeError("環境変数 APEX_API_KEY が設定されていません。")

        async with self._lock:
            now = time.monotonic()
            if self._cache is not None and (now - self._cache_time) < CACHE_TTL_SECONDS:
                return self._cache

            if self.session is None or self.session.closed:
                raise RuntimeError("HTTPセッションが初期化されていません。")

            params = {"auth": self.api_key, "version": 2}
            async with self.session.get(MAP_API_URL, params=params) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                data = await resp.json()

            self._cache = data
            self._cache_time = time.monotonic()
            return data

    # --- マップ表示 ---
    @app_commands.command(name="map", description="現在のApexのマップローテーションを表示します")
    @app_commands.describe(mode="表示するモード（空欄ならカジュアル）")
    @app_commands.choices(mode=[
        app_commands.Choice(name="カジュアル", value="battle_royale"),
        app_commands.Choice(name="ランク", value="ranked"),
    ])
    async def map_cmd(self, interaction: discord.Interaction, mode: app_commands.Choice[str] = None):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)

        await interaction.response.defer()
        mode_key = mode.value if mode else "battle_royale"

        try:
            data = await self.fetch_map_rotation()
        except RuntimeError as err:
            return await self._reply_error(interaction, f"{e('cross')}マップ情報の取得に失敗しました（{err}）。")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return await self._reply_error(interaction, f"{e('cross')}APIへの接続またはデータ解析中にエラーが発生しました。")

        mode_data = data.get(mode_key)
        if not isinstance(mode_data, dict):
            return await self._reply_error(interaction, f"{e('cross')}レスポンスからマップ情報を読み取れませんでした。")

        current = mode_data.get("current") or {}
        next_map = mode_data.get("next") or {}

        try:
            current_name = str(current["map"])
            end_ts = int(current["end"])
            next_name = str(next_map["map"])
            next_duration = format_duration(int(next_map["DurationInMinutes"]))
        except (KeyError, TypeError, ValueError):
            return await self._reply_error(interaction, f"{e('cross')}APIレスポンスの形式が想定と異なります。")

        embed = discord.Embed(
            title=f"レジェンドたちは現在 {current_name} に降下中",
            description=(
                f"**{current_name}** は <t:{end_ts}:t>（<t:{end_ts}:R>）に終了します。\n"
                f"**次:** {next_name}（{next_duration}）"
            ),
            color=0x2B2D31
        )

        # 画像の優先順位: ローカルファイル -> カスタムURL -> APIの画像URL
        file_to_send = None
        local_path = LOCAL_MAP_IMAGES.get(current_name)
        if local_path is not None and local_path.is_file():
            attachment_name = f"map{local_path.suffix or '.png'}"
            file_to_send = discord.File(local_path, filename=attachment_name)
            embed.set_image(url=f"attachment://{attachment_name}")
        else:
            image_url = CUSTOM_MAP_URLS.get(current_name) or current.get("asset")
            if isinstance(image_url, str) and image_url:
                embed.set_image(url=image_url)

        if file_to_send:
            await interaction.followup.send(embed=embed, file=file_to_send)
        else:
            await interaction.followup.send(embed=embed)


async def setup(bot):
    await bot.add_cog(ApexMapCog(bot))