"""Webダッシュボードの起動・停止（設定は .env の DASHBOARD_URL / DISCORD_CLIENT_SECRET / DASHBOARD_PORT）"""
import os

from discord.ext import commands

from web.server import Dashboard


class DashboardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.dashboard = None

    async def cog_load(self):
        url = os.getenv("DASHBOARD_URL", "").strip()
        secret = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
        if not url or not secret:
            print("[Dashboard] DASHBOARD_URL と DISCORD_CLIENT_SECRET が未設定のため、Webダッシュボードは起動しません")
            return
        self.dashboard = Dashboard(self.bot, url, secret, int(os.getenv("DASHBOARD_PORT", "8080")))
        try:
            await self.dashboard.start()
        except OSError as err:  # ポートが使われているなど。BOT本体は止めない
            print(f"[Dashboard] 起動できませんでした: {err}")
            self.dashboard = None

    async def cog_unload(self):
        if self.dashboard:
            await self.dashboard.stop()


async def setup(bot):
    await bot.add_cog(DashboardCog(bot))
