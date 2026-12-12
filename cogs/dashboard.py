"""Webダッシュボードの起動・停止（設定は .env の DASHBOARD_URL / DISCORD_CLIENT_SECRET / DASHBOARD_PORT）。
ファンサイト用API（/api/site/v1、.env の SITE_API_SECRET）も同じサーバーで動く"""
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
        port = int(os.getenv("DASHBOARD_PORT", "8080"))
        site_only = False
        if not url or not secret:
            if len(os.getenv("SITE_API_SECRET", "").strip()) < 16:
                print("[Dashboard] DASHBOARD_URL と DISCORD_CLIENT_SECRET が未設定のため、Webダッシュボードは起動しません")
                return
            # ファンサイト用APIだけ使う場合も、同じサーバーを起動する（ダッシュボードのログインは使えない）
            url, site_only = url or f"http://localhost:{port}", True
        self.dashboard = Dashboard(self.bot, url, secret, port)
        if site_only:
            print("[Dashboard] DASHBOARD_URL / DISCORD_CLIENT_SECRET が未設定のため、ファンサイト用APIだけ使えます")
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
