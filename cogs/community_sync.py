"""VCT FAN サイトへ、コミュニティのスナップショット（レベル・FP・実績・予想の成績）を約10分ごとに送る。

設定は .env の VCTFAN_SYNC_SECRET（サイトの COMMUNITY_SYNC_SECRET と同じ値）と VCTFAN_GUILD_ID（送るサーバー）。
どちらかが未設定なら何もしない。送り先は VCTFAN_URL（未設定なら https://vct-sigma.vercel.app）。
送れなくてもログに1行出すだけで、BOT本体には影響させない。
"""
import os

import aiohttp
from discord.ext import commands, tasks

from vctfan import client as vctfan_client
from vctfan import community

INTERVAL_MINUTES = 10


class CommunitySyncCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.secret = os.getenv("VCTFAN_SYNC_SECRET", "").strip()
        self.guild_id = os.getenv("VCTFAN_GUILD_ID", "").strip()
        self.session = None
        self.last_ok = None  # 前回うまく送れたか（成功が続くあいだはログを出さない）

    async def cog_load(self):
        if not self.secret or not self.guild_id.isdigit():
            print("[Community] VCTFAN_SYNC_SECRET / VCTFAN_GUILD_ID が未設定のため、サイトへの送信はしません")
            return
        self.session = aiohttp.ClientSession()
        self.sync_loop.start()

    async def cog_unload(self):
        self.sync_loop.cancel()
        if self.session:
            await self.session.close()

    @tasks.loop(minutes=INTERVAL_MINUTES)
    async def sync_loop(self):
        try:
            await self.sync_once()
        except Exception as err:  # 予想外のエラーでもループは止めない
            print(f"[Community] 送信中にエラー: {err!r}")

    @sync_loop.before_loop
    async def before_sync(self):
        await self.bot.wait_until_ready()

    async def sync_once(self):
        guild = self.bot.get_guild(int(self.guild_id))
        if not guild:
            print(f"[Community] VCTFAN_GUILD_ID のサーバー（{self.guild_id}）にBOTがいません")
            return
        body = await community.collect(guild)
        if not body:
            return
        ok, note = await community.send(self.session, vctfan_client.BASE_URL, self.secret, body, vctfan_client.USER_AGENT)
        if not ok or self.last_ok is not True:
            print(f"[Community] {note}")
        self.last_ok = ok


async def setup(bot):
    await bot.add_cog(CommunitySyncCog(bot))
