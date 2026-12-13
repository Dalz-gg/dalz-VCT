"""VCT: 試合結果・日程・ライブパネル・自動のお知らせ（ニュース / 試合開始 / 試合結果）。

データは VCT FAN（非公式ファンサイト）の公開 API とニュースフィードから取る（vctfan/）。
以前は VLR.gg を直接読んでいたが、VLR.gg の規約で自動取得が禁止されているためやめた。
"""
import os
import shutil
import time
from typing import Literal

import aiohttp
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import config, reply
from economy.emojis import e as em, set_emojis
from vctfan import client, render

DB_PATH = os.path.join(config.DATA_DIR, "vct.db")  # data/ はコンテナの外に置かれるので作り直しても消えない
OLD_DB_PATH = "vct.db"                              # 以前の置き場所（あれば最初の起動で移す）

Region = Literal["All", "Japan", "Pacific", "Americas", "EMEA", "China", "International"]
NotifyKind = Literal["news", "start", "result"]
NOTIFY_LABELS = {"news": "ニュース", "start": "試合開始", "result": "試合結果"}

RESULT_WINDOW = 12 * 3600  # 見ていなかった試合の結果は、開始から12時間以内のものだけお知らせする
NEWS_WINDOW = 2 * 86400    # ニュースは公開から2日以内のものだけ


class VCTPanelView(discord.ui.View):
    """ライブパネルのボタン（BOTを再起動しても反応するよう custom_id は固定）"""

    def __init__(self, cog: "VCTCog"):
        super().__init__(timeout=None)
        set_emojis(self, btn_refresh="refresh", btn_results="chart")
        self.cog = cog

    @discord.ui.button(label="今すぐ更新", style=discord.ButtonStyle.primary, custom_id="vct_btn_refresh")
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        region = await self.cog.panel_region(interaction.message.id)
        data = await self.cog.matches(force=True)
        await interaction.message.edit(embed=render.panel_embed(data, region), view=self)
        await interaction.followup.send("ライブパネルを更新しました。", ephemeral=True)

    @discord.ui.button(label="最近の結果", style=discord.ButtonStyle.secondary, custom_id="vct_btn_results")
    async def btn_results(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        region = await self.cog.panel_region(interaction.message.id)
        data = await self.cog.matches()
        if data is None:
            return await interaction.followup.send(f"{em('cross')}VCT FAN に接続できませんでした。", ephemeral=True)
        ms = render.by_region(data.get("results") or [], region)
        await interaction.followup.send(embeds=render.list_embeds(ms, "最近の結果", 3), ephemeral=True)


class VCTCog(commands.Cog):
    vct = app_commands.Group(name="vct", description="VCT の試合結果・日程・お知らせ")

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self._cache: tuple[float, dict | None] = (0.0, None)

    # ------------------------------------------------------------ 起動・終了
    async def cog_load(self):
        await self.init_db()
        self.session = aiohttp.ClientSession(trust_env=True)  # HTTPS_PROXY などの環境変数があれば従う
        self.bot.add_view(VCTPanelView(self))
        self.match_loop.start()
        self.news_loop.start()

    async def cog_unload(self):
        self.match_loop.cancel()
        self.news_loop.cancel()
        if self.session:
            await self.session.close()

    async def init_db(self):
        os.makedirs(config.DATA_DIR, exist_ok=True)
        if not os.path.exists(DB_PATH) and os.path.exists(OLD_DB_PATH):
            shutil.copyfile(OLD_DB_PATH, DB_PATH)  # 設置済みのパネルを引き継ぐ
        async with aiosqlite.connect(DB_PATH) as db:
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS vct_panels_v2 (channel_id INTEGER, message_id INTEGER PRIMARY KEY, region TEXT);
                CREATE TABLE IF NOT EXISTS vct_notify (
                    guild_id INTEGER NOT NULL, kind TEXT NOT NULL, channel_id INTEGER NOT NULL, role_id INTEGER,
                    PRIMARY KEY (guild_id, kind)
                );
                -- お知らせ済みの記録（match:<id> → 最後に見た状態、news:<id> → 1）
                CREATE TABLE IF NOT EXISTS vct_seen (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            await db.commit()

    # ------------------------------------------------------------ データ
    async def matches(self, force: bool = False) -> dict | None:
        """試合データ（30秒はキャッシュ。サイト側も30秒キャッシュなので、それ以上速くしても変わらない）"""
        at, data = self._cache
        if not force and data is not None and time.monotonic() - at < 30:
            return data
        data = await client.fetch_matches(self.session, upcoming=10, results=20)
        if data is not None:
            self._cache = (time.monotonic(), data)
        return data

    async def panel_region(self, message_id: int) -> str:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT region FROM vct_panels_v2 WHERE message_id = ?", (message_id,)) as cur:
                row = await cur.fetchone()
        region = row[0] if row else "All"
        return region if region in render.REGIONS else "All"  # 以前の Masters / Champions は All として扱う

    async def _seen(self, prefix: str) -> dict[str, str]:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT key, value FROM vct_seen WHERE key LIKE ?", (prefix + "%",)) as cur:
                return {k: v for k, v in await cur.fetchall()}

    async def _mark(self, rows: list[tuple[str, str]]):
        if not rows:
            return
        async with aiosqlite.connect(DB_PATH) as db:
            await db.executemany("INSERT OR REPLACE INTO vct_seen (key, value) VALUES (?, ?)", rows)
            await db.commit()

    async def _targets(self, kind: str) -> list[tuple[int, int, int | None]]:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT guild_id, channel_id, role_id FROM vct_notify WHERE kind = ?", (kind,)) as cur:
                return list(await cur.fetchall())

    async def _send(self, kind: str, embed: discord.Embed):
        for _guild_id, channel_id, role_id in await self._targets(kind):
            channel = self.bot.get_channel(channel_id)
            if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                continue
            try:
                await self._deliver(channel, role_id, embed)
            except discord.HTTPException as err:
                print(f"[VCT] お知らせを送れませんでした ({kind} → {channel_id}): {err}")

    @staticmethod
    async def _deliver(channel, role_id: int | None, embed: discord.Embed):
        await channel.send(
            content=f"<@&{role_id}>" if role_id else None, embed=embed,
            allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False),
        )

    # ------------------------------------------------------------ お知らせの設定（/vct notify とダッシュボードで共通）
    async def notify_settings(self, guild_id: int) -> dict[str, tuple[int, int | None]]:
        """種類 → (チャンネルID, メンションするロールID)。設定していない種類は入らない"""
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT kind, channel_id, role_id FROM vct_notify WHERE guild_id = ?", (guild_id,)) as cur:
                return {k: (c, r) for k, c, r in await cur.fetchall()}

    async def set_notify_target(self, guild_id: int, kind: str, channel_id: int | None, role_id: int | None = None):
        """お知らせの投稿先を決める。channel_id が None なら止める"""
        async with aiosqlite.connect(DB_PATH) as db:
            if channel_id is None:
                await db.execute("DELETE FROM vct_notify WHERE guild_id = ? AND kind = ?", (guild_id, kind))
            else:
                await db.execute("INSERT OR REPLACE INTO vct_notify (guild_id, kind, channel_id, role_id) VALUES (?, ?, ?, ?)",
                                 (guild_id, kind, channel_id, role_id))
            await db.commit()

    async def send_latest_news(self, channel, role_id: int | None = None) -> str | None:
        """いちばん新しいニュースを1件だけ送る（設定の確認用）。送った記事のタイトルを返す。取れなければ None"""
        items = await client.fetch_news(self.session)
        if not items:
            return None
        n = items[0]
        image = await client.fetch_og_image(self.session, n["url"]) if n.get("url") else None
        await self._deliver(channel, role_id, render.news_embed(n, image))
        return n.get("title") or "ニュース"

    # ------------------------------------------------------------ 1分ごと: パネル更新・試合開始/結果のお知らせ
    @tasks.loop(minutes=1)
    async def match_loop(self):
        data = await self.matches(force=True)
        if data is None:
            return
        await self.update_panels(data)
        await self.announce_matches(data)

    @match_loop.before_loop
    async def _before_match(self):
        await self.bot.wait_until_ready()

    async def update_panels(self, data: dict):
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT channel_id, message_id, region FROM vct_panels_v2") as cur:
                panels = list(await cur.fetchall())
        for channel_id, message_id, region in panels:
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                continue
            region = region if region in render.REGIONS else "All"
            try:
                msg = channel.get_partial_message(message_id)
                await msg.edit(embed=render.panel_embed(data, region), view=VCTPanelView(self))
            except discord.NotFound:
                async with aiosqlite.connect(DB_PATH) as db:
                    await db.execute("DELETE FROM vct_panels_v2 WHERE message_id = ?", (message_id,))
                    await db.commit()
            except discord.HTTPException as err:
                print(f"[VCT] パネルを更新できませんでした ({message_id}): {err}")

    async def announce_matches(self, data: dict):
        seen = await self._seen("match:")
        first_run = not seen  # 初回は今の状態を覚えるだけ（過去の試合をまとめて流さない）
        now = time.time()
        marks = []
        for m in (data.get("live") or []) + (data.get("results") or []):
            key, status = f"match:{m['id']}", m.get("status")
            before = seen.get(key)
            if before == status:
                continue
            marks.append((key, status))
            if first_run:
                continue
            if status == "live" and before in (None, "upcoming"):
                await self._send("start", render.match_embed(m, "start"))
            elif status == "finished":
                start = render.unix(m.get("start")) or 0
                if before == "live" or (before in (None, "upcoming") and now - start < RESULT_WINDOW):
                    await self._send("result", render.match_embed(m, "result"))
        for m in data.get("upcoming") or []:
            key = f"match:{m['id']}"
            if key not in seen:
                marks.append((key, "upcoming"))
        await self._mark(marks)

    # ------------------------------------------------------------ 5分ごと: ニュースのお知らせ
    @tasks.loop(minutes=5)
    async def news_loop(self):
        items = await client.fetch_news(self.session)
        if not items:
            return
        seen = await self._seen("news:")
        first_run = not seen
        now = time.time()
        fresh = [n for n in items if f"news:{n['id']}" not in seen]
        if not first_run and await self._targets("news"):
            for n in reversed(fresh[:5]):  # 古い順に流す。1回に5件まで
                published = render.unix(n.get("published")) or now
                if now - published > NEWS_WINDOW:
                    continue
                image = await client.fetch_og_image(self.session, n["url"]) if n.get("url") else None
                await self._send("news", render.news_embed(n, image))
        await self._mark([(f"news:{n['id']}", "1") for n in fresh])

    @news_loop.before_loop
    async def _before_news(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------ コマンド
    @vct.command(name="results", description="最近の試合結果を表示します")
    @app_commands.describe(region="地域（大会の地域で絞り込み）")
    async def slash_results(self, interaction: discord.Interaction, region: Region = "All"):
        await interaction.response.defer()
        data = await self.matches()
        if data is None:
            return await reply.error(interaction, f"{em('cross')}VCT FAN に接続できませんでした。少し時間をおいて試してください。")
        ms = render.by_region(data.get("results") or [], region)
        await interaction.followup.send(embeds=render.list_embeds(ms, "最近の結果"))

    @vct.command(name="schedule", description="配信中とこれからの試合を表示します")
    @app_commands.describe(region="地域（大会の地域で絞り込み）")
    async def slash_schedule(self, interaction: discord.Interaction, region: Region = "All"):
        await interaction.response.defer()
        data = await self.matches()
        if data is None:
            return await reply.error(interaction, f"{em('cross')}VCT FAN に接続できませんでした。少し時間をおいて試してください。")
        ms = render.by_region((data.get("live") or []) + (data.get("upcoming") or []), region)
        await interaction.followup.send(embeds=render.list_embeds(ms, "これからの試合"))

    @vct.command(name="bracket", description="開催中の大会と、トーナメント表のページを表示します")
    @app_commands.describe(region="地域（大会の地域で絞り込み）")
    async def slash_bracket(self, interaction: discord.Interaction, region: Region = "All"):
        await interaction.response.defer()
        await interaction.followup.send(embed=render.events_embed(await self.matches(), region))

    @vct.command(name="panel", description="1分ごとに更新されるライブパネルをこのチャンネルに置きます")
    @app_commands.describe(region="表示する地域")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.checks.has_permissions(manage_channels=True)
    async def slash_panel(self, interaction: discord.Interaction, region: Region = "All"):
        await interaction.response.send_message("ライブパネルを設置しました。", ephemeral=True)
        msg = await interaction.channel.send(embed=render.panel_embed(await self.matches(), region), view=VCTPanelView(self))
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("INSERT OR REPLACE INTO vct_panels_v2 (channel_id, message_id, region) VALUES (?, ?, ?)",
                             (interaction.channel_id, msg.id, region))
            await db.commit()

    @vct.command(name="notify", description="ニュース・試合開始・試合結果を自動で投稿するチャンネルを設定します")
    @app_commands.describe(kind="お知らせの種類", channel="投稿先（省略するとこのチャンネル）", role="一緒にメンションするロール（任意）")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def slash_notify(self, interaction: discord.Interaction, kind: NotifyKind,
                           channel: discord.TextChannel | None = None, role: discord.Role | None = None):
        target = channel or interaction.channel
        await self.set_notify_target(interaction.guild_id, kind, target.id, role.id if role else None)
        mention = f"（{role.mention} をメンション）" if role else ""
        await interaction.response.send_message(
            f"{em('check')}{NOTIFY_LABELS[kind]}のお知らせを {target.mention} に投稿します{mention}。", ephemeral=True)

    @vct.command(name="notify_off", description="自動のお知らせを止めます")
    @app_commands.describe(kind="止めるお知らせの種類")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def slash_notify_off(self, interaction: discord.Interaction, kind: NotifyKind):
        await self.set_notify_target(interaction.guild_id, kind, None)
        await interaction.response.send_message(f"{NOTIFY_LABELS[kind]}のお知らせを止めました。", ephemeral=True)

    @vct.command(name="notify_list", description="自動のお知らせの設定を表示します")
    @app_commands.default_permissions(manage_guild=True)
    async def slash_notify_list(self, interaction: discord.Interaction):
        rows = await self.notify_settings(interaction.guild_id)
        lines = []
        for kind, label in NOTIFY_LABELS.items():
            if kind in rows:
                c, r = rows[kind]
                lines.append(f"**{label}**: <#{c}>" + (f"（<@&{r}>）" if r else ""))
            else:
                lines.append(f"**{label}**: 未設定")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(VCTCog(bot))
