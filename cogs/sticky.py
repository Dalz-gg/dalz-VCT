"""ピン止め: パネルを常にチャンネルの一番下に置く（新しいメッセージが来たら前のを消し、通知なしで送り直す）"""
import asyncio

import discord
from discord.ext import commands

from economy.db import EconomyDB
from economy.sticky import PANELS

STICKY_DELAY = 3  # 連続で発言があっても、この秒数ごとに1回だけ送り直す


class StickyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.panels = {}   # チャンネルID → {"guild_id", "kind", "message_id"}
        self.locks = {}
        self.pending = {}

    async def cog_load(self):
        self.panels = {row["channel_id"]: row for row in await EconomyDB.get_sticky_panels()}

    # --- 設置・解除 ---
    async def pin(self, channel: discord.abc.Messageable, kind: str) -> discord.Message:
        """パネルをピン止めする（すでにあれば一番下に送り直す）。送れなければ例外"""
        old = self.panels.get(channel.id)
        if old and old["kind"] != kind:
            await self._delete(channel, old["message_id"])
            old = None
        self.panels[channel.id] = {"channel_id": channel.id, "guild_id": channel.guild.id, "kind": kind,
                                   "message_id": old["message_id"] if old else None}
        try:
            return await self._repost(channel, check_latest=False)
        except discord.HTTPException:
            if not old:
                self.panels.pop(channel.id, None)
            raise

    async def unpin(self, channel_id: int) -> bool:
        panel = self.panels.pop(channel_id, None)
        if not panel:
            return False
        await EconomyDB.delete_sticky_panel(channel_id)
        channel = self.bot.get_channel(channel_id)
        if channel:
            await self._delete(channel, panel["message_id"])
        return True

    async def unpin_kind(self, guild_id: int, kind: str, keep: int = None):
        """そのサーバーの同じ種類のパネルを解除（keep のチャンネルは残す）"""
        for channel_id, panel in list(self.panels.items()):
            if str(panel["guild_id"]) == str(guild_id) and panel["kind"] == kind and channel_id != keep:
                await self.unpin(channel_id)

    def panels_in(self, guild_id: int):
        return [(cid, PANELS.get(p["kind"], (p["kind"],))[0]) for cid, p in self.panels.items() if str(p["guild_id"]) == str(guild_id)]

    # --- 送り直し ---
    async def _delete(self, channel, message_id):
        if not message_id:
            return
        try:
            await channel.get_partial_message(message_id).delete()
        except discord.HTTPException:
            pass

    async def _repost(self, channel, check_latest=True):
        async with self.locks.setdefault(channel.id, asyncio.Lock()):
            panel = self.panels.get(channel.id)
            if not panel or panel["kind"] not in PANELS:
                return None
            if check_latest:
                latest = [m async for m in channel.history(limit=1)]
                if latest and latest[0].id == panel["message_id"]:
                    return None  # すでに一番下にある
            _, build = PANELS[panel["kind"]]
            message = await channel.send(**await build(self.bot, channel), silent=True)
            await self._delete(channel, panel["message_id"])
            panel["message_id"] = message.id
            await EconomyDB.save_sticky_panel(channel.id, panel["guild_id"], panel["kind"], message.id)
            return message

    def _schedule(self, channel):
        if channel.id in self.pending:
            return
        self.pending[channel.id] = asyncio.create_task(self._delayed_repost(channel))

    async def _delayed_repost(self, channel):
        try:
            await asyncio.sleep(STICKY_DELAY)
            await self._repost(channel)
        except discord.HTTPException as e:
            print(f"[Sticky] repost failed in {channel.id}: {e}")
        finally:
            self.pending.pop(channel.id, None)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        panel = self.panels.get(message.channel.id)
        if panel and message.id != panel["message_id"]:
            self._schedule(message.channel)

    @commands.Cog.listener()
    async def on_ready(self):
        # 停止中に流れたメッセージがあれば、パネルを一番下に戻す
        for channel_id in list(self.panels):
            channel = self.bot.get_channel(channel_id)
            if channel:
                self._schedule(channel)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if self.panels.pop(channel.id, None):
            await EconomyDB.delete_sticky_panel(channel.id)


async def setup(bot):
    await bot.add_cog(StickyCog(bot))
