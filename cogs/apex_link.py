"""Apex Legends のアカウント連携・ランクロールの自動付与・サーバー内ランキング・オンライン状況。

- 連携: パネルの「連携・変更」か /apex link。機種を選んで、プレイヤー名を入れる（自己申告）
- ランクロール: ダッシュボードの「BOT設定 → Apexランクロール」で決めたロールを、ランクに合わせて付け替える
- 情報は少しずつ順番に取り直す（オンラインだった人は 10 分、ほかは 60 分ごと。API の回数制限のため）
- ランキング・オンライン状況は、このサーバーで連携しているメンバーだけを出す
データと API は economy/apex_link.py。機能の ON/OFF のキーは "apex"。
"""
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import apex_link as AX
from economy import features, settings
from economy.emojis import e, pe
from economy.sticky import sticky_panel

COLOR = 0xDA292A          # Apex の赤
REFRESH_TICK = 20         # 秒ごとに 1 人ずつ取り直す
MANUAL_REFRESH_COOLDOWN = 60
MANUAL_REFRESH_MAX = 5
RANKING_SIZE = 15
STATUS_DOT = {"playing": "🟢", "lobby": "🟡", "offline": "⚫"}
PENDING_TEXT = ("🕒 **{name}** で受け付けました。\n"
                "いま Apex 側の名前検索が混んでいて、すぐには見つけられませんでした。"
                f"BOT が数分おきに自動で探し直し、見つかったら **DM でお知らせ** して、ランクロールも自動で付けます（最大{AX.PENDING_DAYS}日）。\n"
                "-# このまま待つだけで大丈夫です。名前を間違えていたときは、もう一度「連携・変更」から入れ直してください。")


def stats_embed(member: discord.abc.User, link: dict, now: float) -> discord.Embed:
    d = link["data"]
    st = AX.status(d)
    lines = [
        f"## {e('crosshair')}{d.get('name') or link['player']}",
        f"-# {AX.PLATFORMS.get(link['platform'], link['platform'])} ・ {member.mention} の Apex アカウント",
        "",
        f"### {AX.rank_label(d)}　{d.get('rank_score', 0):,} RP",
        f"レベル **{d.get('level', 0):,}**" + (f" ・ よく使うレジェンド **{d['legend']}**" if d.get("legend") else ""),
        f"{STATUS_DOT[st]} {AX.STATUS_JA[st]}" + (f"（{d['state_text']}）" if d.get("state_text") and st != "offline" else ""),
        f"-# {AX.ago(link.get('fetched_at'), now)}の情報",
    ]
    embed = discord.Embed(description="\n".join(lines), color=COLOR)
    if d.get("rank_img"):
        embed.set_thumbnail(url=d["rank_img"])
    return embed


def ranking_embed(guild: discord.Guild, rows: list[dict], by: str) -> discord.Embed:
    title = "レベル" if by == "level" else "ランクポイント（RP）"
    lines = [f"## {e('trophy')}Apex ランキング: {title}", f"-# このサーバーで Apex を連携している {len(rows)}人", ""]
    if not rows:
        lines.append("まだ誰も連携していません。Apex 連携パネルの「連携・変更」から登録できます。")
    for i, r in enumerate(AX.sort_ranking(rows, by)[:RANKING_SIZE], 1):
        d = r["data"]
        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"`#{i}`")
        value = f"Lv.{d.get('level', 0):,}" if by == "level" else f"{d.get('rank_score', 0):,} RP"
        lines.append(f"{medal} <@{r['user_id']}> **{value}** ・ {AX.rank_label(d)}")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def online_embed(rows: list[dict], now: float) -> discord.Embed:
    groups = {"playing": [], "lobby": [], "offline": []}
    for r in rows:
        groups[AX.status(r["data"])].append(r)
    lines = [f"## {e('users')}Apex のオンライン状況", "-# 連携している人の、最後に取った情報です（オンラインの人は約10分ごとに更新）", ""]
    for key in ("playing", "lobby"):
        items = sorted(groups[key], key=lambda r: -(r.get("fetched_at") or 0))
        lines.append(f"### {STATUS_DOT[key]} {AX.STATUS_JA[key]}（{len(items)}人）")
        if not items:
            lines.append("-# いません")
        for r in items[:20]:
            d = r["data"]
            extra = f" ・ {d['legend']}" if d.get("legend") else ""
            lines.append(f"<@{r['user_id']}> {AX.rank_label(d)}{extra}（{AX.ago(r.get('fetched_at'), now)}）")
        lines.append("")
    lines.append(f"{STATUS_DOT['offline']} オフライン {len(groups['offline'])}人")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def panel_embed() -> discord.Embed:
    platforms = " ・ ".join(AX.PLATFORMS.values())
    return discord.Embed(description=(
        f"## {e('crosshair')}Apex Legends 連携\n"
        "Apex のアカウントを連携すると、**ランクロール** が自動で付き、**サーバー内ランキング** と **オンライン状況** に載ります。\n\n"
        "### 連携のしかた\n"
        "1. 「連携・変更」を押して、機種を選ぶ\n"
        "2. Apex のプレイヤー名を入れる（PC は Steam ではなく **EA アカウントの名前**）\n"
        "-# 名前で見つからないときは、apexlegendsstatus.com で自分を検索して出てくる番号（UID）を入れても連携できます\n\n"
        f"-# 対応機種: {platforms}\n"
        "-# ランク・レベル・オンライン状況は、少しずつ自動で更新されます"
    ), color=COLOR)


# ==========================================
# 連携の入力（機種を選ぶ → 名前を入れる）
# ==========================================
class NameModal(discord.ui.Modal, title="Apex のプレイヤー名"):
    name = discord.ui.TextInput(label="プレイヤー名 または UID（数字）", max_length=40, min_length=1,
                                placeholder="PC は EA アカウントの名前（Steam の名前ではない）")

    def __init__(self, cog: "ApexLinkCog", platform: str, current: str | None):
        super().__init__()
        self.cog, self.platform = cog, platform
        if current:
            self.name.default = current

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            link = await self.cog.link(interaction.user, self.name.value.strip(), self.platform)
        except AX.ApexError as err:
            return await interaction.followup.send(f"{e('cross')}{err.message}", ephemeral=True)
        if AX.is_pending(link):
            return await interaction.followup.send(PENDING_TEXT.format(name=link["player"]), ephemeral=True)
        await interaction.followup.send(f"{e('check')}Apex アカウントを連携しました！", embed=stats_embed(interaction.user, link, time.time()), ephemeral=True)


class PlatformSelect(discord.ui.Select):
    def __init__(self, cog: "ApexLinkCog", current: dict | None):
        options = [discord.SelectOption(label=label, value=key, default=bool(current and current["platform"] == key))
                   for key, label in AX.PLATFORMS.items()]
        super().__init__(placeholder="機種を選ぶ", options=options)
        self.cog, self.current = cog, current

    async def callback(self, interaction: discord.Interaction):
        current_name = self.current["player"] if self.current else None
        await interaction.response.send_modal(NameModal(self.cog, self.values[0], current_name))


class LinkStartView(discord.ui.View):
    def __init__(self, cog: "ApexLinkCog", current: dict | None):
        super().__init__(timeout=300)
        self.add_item(PlatformSelect(cog, current))
        if current:
            unlink = discord.ui.Button(label="連携を解除", style=discord.ButtonStyle.danger, emoji=pe("trash"))

            async def on_unlink(interaction: discord.Interaction):
                await cog.unlink(interaction.user)
                await interaction.response.edit_message(content=f"{e('check')}Apex の連携を解除しました。", view=None, embed=None)
            unlink.callback = on_unlink
            self.add_item(unlink)


# ==========================================
# 連携パネル（チャンネルの一番下に固定できる。ダッシュボードの「BOT設定」から置く）
# ==========================================
class ApexPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.link_btn.emoji = pe("link")
        self.stats_btn.emoji = pe("crosshair")
        self.ranking_btn.emoji = pe("trophy")
        self.online_btn.emoji = pe("users")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "apex")

    def cog(self, interaction) -> "ApexLinkCog":
        return interaction.client.get_cog("ApexLinkCog")

    @discord.ui.button(label="連携・変更", style=discord.ButtonStyle.danger, custom_id="apex_panel:link")
    async def link_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).open_link(interaction)

    @discord.ui.button(label="自分の戦績", style=discord.ButtonStyle.secondary, custom_id="apex_panel:stats")
    async def stats_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_stats(interaction, interaction.user, ephemeral=True)

    @discord.ui.button(label="ランキング", style=discord.ButtonStyle.secondary, custom_id="apex_panel:ranking")
    async def ranking_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_ranking(interaction, "rp", ephemeral=True)

    @discord.ui.button(label="オンライン", style=discord.ButtonStyle.secondary, custom_id="apex_panel:online")
    async def online_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_online(interaction, ephemeral=True)


@sticky_panel("apex_panel", "Apex 連携パネル")
async def build_panel(bot, channel):
    return {"embed": panel_embed(), "view": ApexPanelView()}


class OnlineRefreshView(discord.ui.View):
    def __init__(self, cog: "ApexLinkCog", ephemeral: bool):
        super().__init__(timeout=600)
        self.cog, self.ephemeral = cog, ephemeral
        self.refresh_btn.emoji = pe("refresh")

    @discord.ui.button(label="今の状況に更新", style=discord.ButtonStyle.secondary)
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        note = await self.cog.refresh_guild(interaction.guild)
        rows = await self.cog.guild_rows(interaction.guild)
        await interaction.edit_original_response(embed=online_embed(rows, time.time()), view=self)
        if note:
            await interaction.followup.send(note, ephemeral=True)


# ==========================================
# Cog
# ==========================================
class ApexLinkCog(commands.Cog):
    apex = app_commands.Group(name="apex", description="Apex Legends のアカウント連携・戦績・ランキング・オンライン状況", guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api = AX.ApexAPI()
        self.manual_refresh: dict[int, float] = {}  # サーバー → 最後に「更新」を押した時刻

    async def cog_load(self):
        self.refresher.start()

    async def cog_unload(self):
        self.refresher.cancel()
        await self.api.close()

    # ------------------------------------------------------------ 連携・ロール（ダッシュボードからも使う）
    async def link(self, user, player: str, platform: str) -> dict:
        """連携する。名前検索が混んでいて見つからなければ「確認中」で受け付ける（BOT があとで自動で探し直す）"""
        try:
            data = await self.api.player(player, platform)
        except AX.ApexError as err:
            if err.code != "search_busy":
                raise
            await AX.save_pending(user.id, player, platform, time.time())
            return await AX.get_link(user.id)
        now = time.time()
        await AX.save_link(user.id, data.get("name") or player, platform, data, now)
        await self.sync_roles(user.id, data)
        return await AX.get_link(user.id)

    async def unlink(self, user) -> bool:
        removed = await AX.delete_link(user.id)
        await self.sync_roles(user.id, None)
        return removed

    async def sync_roles(self, user_id, data: dict | None):
        """BOT がいて Apex が ON のサーバーすべてで、ランクロールを付け替える（data=None なら外す）"""
        for guild in self.bot.guilds:
            member = guild.get_member(int(user_id))
            if member and await features.is_on(guild.id, "apex"):
                await self.apply_rank_role(guild, member, data)

    async def apply_rank_role(self, guild: discord.Guild, member: discord.Member, data: dict | None):
        ids = await settings.overrides(guild.id)
        roles = {name: guild.get_role(ids[key]) for name, key in settings.APEX_RANK_KEYS.items() if ids.get(key)}
        roles = {k: r for k, r in roles.items() if r}
        if not roles:
            return
        target = roles.get(data.get("rank_name")) if data else None
        have = set(member.roles)
        remove = [r for r in roles.values() if r in have and r != target]
        try:
            if remove:
                await member.remove_roles(*remove, reason="Apex のランクに合わせて付け替え")
            if target and target not in have:
                await member.add_roles(target, reason="Apex のランクに合わせて付け替え")
        except discord.HTTPException as err:
            print(f"[ApexLink] ロールを付け替えられませんでした（サーバー {guild.id}）: {err}")

    async def guild_rows(self, guild: discord.Guild) -> list[dict]:
        rows = await AX.links_for(m.id for m in guild.members if not m.bot)
        return [r for r in rows if AX.is_linked(r)]

    async def refresh_one(self, row: dict) -> bool:
        now = time.time()
        if AX.is_pending(row):
            return await self.retry_pending(row, now)
        try:
            data = await self.api.player(row.get("uid") or row["player"], row["platform"])  # 番号があれば番号で（名前が変わっても追える）
        except AX.ApexError as err:
            if err.code in ("rate_limited", "disabled", "bad_key", "network"):
                raise
            await AX.touch(row["user_id"], now)  # 見つからないなど: しばらく取り直さない
            return False
        await AX.update_data(row["user_id"], data, now)
        await self.sync_roles(row["user_id"], data)
        return True

    async def retry_pending(self, row: dict, now: float) -> bool:
        """「確認中」の人を探し直す。見つかったら連携してロールを付け、DM で知らせる"""
        since = row["data"].get("since", now)
        if now - since > AX.PENDING_DAYS * 86400:
            await AX.delete_link(row["user_id"])
            await self.dm(row["user_id"], f"Apex の連携（{row['player']}）は、{AX.PENDING_DAYS}日探しても見つかりませんでした。"
                                          "名前（PC は EA アカウントの名前）を確かめて、もう一度「連携・変更」から入れ直してください。")
            return False
        try:
            data = await self.api.player(row["player"], row["platform"])
        except AX.ApexError as err:
            if err.code in ("rate_limited", "disabled", "bad_key", "network"):
                raise
            await AX.touch(row["user_id"], now)  # まだ見つからない: 数分後にまた探す
            return False
        try:
            await AX.update_data(row["user_id"], data, now)
        except AX.ApexError as err:  # ほかの人が同じアカウントを連携していた
            await AX.delete_link(row["user_id"])
            await self.dm(row["user_id"], f"Apex の連携（{row['player']}）ができませんでした: {err.message}")
            return False
        await self.sync_roles(row["user_id"], data)
        await self.dm(row["user_id"], f"✅ Apex の連携ができました！ **{data.get('name') or row['player']}**（{AX.rank_label(data)}）\n"
                                      "ランクロールが付き、サーバー内ランキングとオンライン状況に載ります。")
        return True

    async def dm(self, user_id, text: str):
        try:
            user = self.bot.get_user(int(user_id)) or await self.bot.fetch_user(int(user_id))
            await user.send(text)
        except (discord.HTTPException, AttributeError):
            pass  # DM を受け取らない設定の人もいる

    async def refresh_guild(self, guild: discord.Guild) -> str:
        """「更新」ボタン: このサーバーの古い情報を、少しだけ取り直す"""
        now = time.time()
        if now - self.manual_refresh.get(guild.id, 0) < MANUAL_REFRESH_COOLDOWN:
            return f"{e('clock')}更新は1分に1回までです。少し待ってから押してください。"
        self.manual_refresh[guild.id] = now
        rows = sorted(await self.guild_rows(guild), key=lambda r: r.get("fetched_at") or 0)
        for row in [r for r in rows if now - (r.get("fetched_at") or 0) > 120][:MANUAL_REFRESH_MAX]:
            try:
                await self.refresh_one(row)
            except AX.ApexError as err:
                return f"{e('alert')}{err.message}"
        return ""

    # ------------------------------------------------------------ 少しずつ自動で取り直す
    @tasks.loop(seconds=REFRESH_TICK)
    async def refresher(self):
        if not self.api.enabled:
            return
        members = set()
        for guild in self.bot.guilds:
            if await features.is_on(guild.id, "apex"):
                members.update(m.id for m in guild.members if not m.bot)
        now = time.time()
        due = [r for r in await AX.all_links() if int(r["user_id"]) in members and AX.needs_refresh(r, now)]
        if not due:
            return
        row = min(due, key=lambda r: r.get("fetched_at") or 0)
        try:
            await self.refresh_one(row)
        except AX.ApexError:
            pass  # 回数制限などは、次の回に任せる

    @refresher.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    @refresher.error
    async def _error(self, err):
        print(f"[ApexLink] 自動更新でエラー: {err!r}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot or not await features.is_on(member.guild.id, "apex"):
            return
        link = await AX.get_link(member.id)
        if AX.is_linked(link):
            await self.apply_rank_role(member.guild, member, link["data"])

    # ------------------------------------------------------------ 画面
    async def open_link(self, interaction: discord.Interaction):
        current = await AX.get_link(interaction.user.id)
        if AX.is_pending(current):
            text = (f"🕒 **{current['player']}**（{AX.PLATFORMS.get(current['platform'], current['platform'])}）で確認中です。"
                    "BOT が自動で探し直しています。入れ直す場合は機種を選んでください。")
            return await interaction.response.send_message(text, view=LinkStartView(self, current), ephemeral=True)
        text = (f"{e('link')}いまの連携: **{current['player']}**（{AX.PLATFORMS.get(current['platform'], current['platform'])}）\n変える場合は機種を選んでください。"
                if current else f"{e('link')}Apex の **機種** を選んでください。次にプレイヤー名を入れます。")
        await interaction.response.send_message(text, view=LinkStartView(self, current), ephemeral=True)

    async def send_stats(self, interaction: discord.Interaction, member, ephemeral: bool):
        link = await AX.get_link(member.id)
        if AX.is_pending(link):
            who = "あなた" if member.id == interaction.user.id else f"{member.display_name} さん"
            return await interaction.response.send_message(
                f"🕒 {who}の Apex の連携（{link['player']}）は確認中です。BOT が自動で探し直しています。", ephemeral=True)
        if not AX.is_linked(link):
            who = "あなたは" if member.id == interaction.user.id else f"{member.display_name} さんは"
            return await interaction.response.send_message(
                f"{e('alert')}{who}まだ Apex を連携していません。Apex 連携パネルの「連携・変更」か `/apex link` から登録できます。", ephemeral=True)
        await interaction.response.send_message(embed=stats_embed(member, link, time.time()), ephemeral=ephemeral)

    async def send_ranking(self, interaction: discord.Interaction, by: str, ephemeral: bool):
        rows = await self.guild_rows(interaction.guild)
        await interaction.response.send_message(embed=ranking_embed(interaction.guild, rows, by), ephemeral=ephemeral)

    async def send_online(self, interaction: discord.Interaction, ephemeral: bool):
        rows = await self.guild_rows(interaction.guild)
        await interaction.response.send_message(embed=online_embed(rows, time.time()), view=OnlineRefreshView(self, ephemeral), ephemeral=ephemeral)

    # ------------------------------------------------------------ コマンド
    @apex.command(name="link", description="Apex のアカウントを連携します（変更・解除もここから）")
    async def cmd_link(self, interaction: discord.Interaction):
        await self.open_link(interaction)

    @apex.command(name="stats", description="Apex のランク・レベル・状況を表示します")
    @app_commands.describe(member="見たいメンバー（空欄で自分）")
    async def cmd_stats(self, interaction: discord.Interaction, member: discord.Member = None):
        await self.send_stats(interaction, member or interaction.user, ephemeral=False)

    @apex.command(name="ranking", description="このサーバーの Apex ランキングを表示します")
    @app_commands.describe(by="並べ方")
    @app_commands.choices(by=[app_commands.Choice(name="ランクポイント（RP）", value="rp"), app_commands.Choice(name="レベル", value="level")])
    async def cmd_ranking(self, interaction: discord.Interaction, by: app_commands.Choice[str] = None):
        await self.send_ranking(interaction, by.value if by else "rp", ephemeral=False)

    @apex.command(name="online", description="Apex を連携しているメンバーのオンライン状況を表示します")
    async def cmd_online(self, interaction: discord.Interaction):
        await self.send_online(interaction, ephemeral=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(ApexLinkCog(bot))
    bot.add_view(ApexPanelView())
