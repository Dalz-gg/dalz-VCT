"""Apex Legends のアカウント連携・ランクロールの自動付与・サーバー内ランキング・オンライン状況、
シーズン・サーバー状況・プレデターのボーダー・ランク分布（全体の情報。データは economy/apex_info.py、画像は economy/apex_charts.py）。

- 連携: パネルの「連携・変更」か /apex link。機種を選んで、プレイヤー名を入れる（自己申告）
- ランクロール: ダッシュボードの「BOT設定 → Apexランクロール」で決めたロールを、ランクに合わせて付け替える
- 情報は少しずつ順番に取り直す（オンラインだった人は 10 分、ほかは 60 分ごと。API の回数制限のため）
- ランキング・オンライン状況は、このサーバーで連携しているメンバーだけを出す
データと API は economy/apex_link.py。機能の ON/OFF のキーは "apex"。
"""
import asyncio
import datetime
import io
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import apex_charts as AC
from economy import apex_info as AI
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
SERVER_DOT = {"UP": "🟢", "SLOW": "🟡", "DOWN": "🔴", "OVERLOADED": "🔴", "UNKNOWN": "⚫"}
UID_GUIDE = (
    "### UID（番号）の調べ方\n"
    "1. 下の「UID を調べる」を押して、apexlegendsstatus.com を開く\n"
    "2. 機種を選んで、自分のプレイヤー名で検索する\n"
    "3. 自分のページが開いたら、ページの **アドレス（URL）** をコピーする\n"
    "-# 例: apexlegendsstatus.com/profile/uid/PC/1000123456789\n"
    "4. 「連携・変更」→ 機種を選ぶ → コピーしたアドレスを **そのまま貼る**（最後の数字だけでもOK）"
)


def guide_embed(note: str = "") -> discord.Embed:
    return discord.Embed(description=(f"{note}\n\n" if note else "") + UID_GUIDE, color=COLOR)


def site_button() -> discord.ui.Button:
    return discord.ui.Button(label="UID を調べる（apexlegendsstatus.com）", url=AX.SITE_URL, emoji="🔎")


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


# ------------------------------------------------------------ 全体の情報
def _jst_date(ts: int | None) -> datetime.date | None:
    return datetime.datetime.fromtimestamp(ts, AI.JST).date() if ts else None


def progress_bar(ratio: float, width: int = 16) -> str:
    filled = round(ratio * width)
    return "█" * filled + "░" * (width - filled)


def season_embed(season: dict, now: float) -> discord.Embed:
    lines = [f"## {e('calendar')}シーズン{season['number']}「{season['title']}」"]
    if season["tagline"]:
        lines.append(f"-# {season['tagline']}")
    lines += ["", f"### ランク: スプリット {season['split']}", f"**シーズン開始** <t:{season['start']}:D>"]
    if season["split_at"]:
        when = f"<t:{season['split_at']}:D>" + (f"（<t:{season['split_at']}:R>）" if season["split_at"] > now else "")
        lines.append(f"**スプリット2開始** {when}")
    if season["ranked_end"]:
        lines.append(f"**ランク終了** <t:{season['ranked_end']}:f>（<t:{season['ranked_end']}:R>）")
    lines.append(f"**シーズン終了** <t:{season['end']}:f>（<t:{season['end']}:R>）")
    ratio = AI.season_progress(season, now)
    lines += ["", f"`{progress_bar(ratio)}` {round(ratio * 100)}%（シーズンの進み具合）"]
    if season["url"]:
        lines.append(f"-# [公式サイトで見る]({season['url']})")
    lines.append("-# データ: Jumpmaster（api.jumpmaster.xyz）")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def servers_embed(servers: dict) -> discord.Embed:
    problems = AI.server_problems(servers)
    lines = [f"## {e('globe')}Apex のサーバー状況"]
    if problems:
        lines.append(f"{e('alert')}**正常でないところがあります**")
        lines += [f"- {p}" for p in problems]
    else:
        lines.append("今のところ、問題は見つかっていません。")
    for label, regions in servers["services"]:
        lines += ["", f"### {label}", "　".join(f"{SERVER_DOT[st]}{name}" for name, st, _ in regions)]
    if servers["platforms"]:
        lines += ["", "### 機種のネットワーク", "　".join(f"{SERVER_DOT[st]}{name}" for name, st in servers["platforms"])]
    lines += ["", "-# 🟢正常　🟡遅い　🔴停止・混雑　⚫不明 ・ 約3分ごとに更新",
              f"-# {AI.CREDIT}"]
    return discord.Embed(description="\n".join(lines), color=COLOR)


def predator_embed(current: dict | None, history: dict | None, season: dict | None) -> discord.Embed:
    lines = [f"## {e('trophy')}プレデターのボーダー"]
    head = f"シーズン{season['number']} スプリット{season['split']} ・ " if season else ""
    lines.append(f"-# {head}バトルロイヤルのランク ・ 機種ごとの上位750人に入るのに必要な RP")
    lines.append("")
    series = (history or {}).get("series", {})
    for code in AI.PLATFORM_ORDER:
        values = [v for v in series.get(code, []) if v is not None]
        now_rp = (current or {}).get(code, {}).get("rp") or (values[-1] if values else None)
        if not now_rp:
            continue
        diff = ""
        if current and code in current:
            base = values[-1] if values else None   # 記録のいちばん新しい日（前日）との差
        else:
            base = values[-2] if len(values) >= 2 else None
        if base is not None and now_rp != base:
            diff = f"（24時間で {'+' if now_rp > base else ''}{now_rp - base:,}）"
        masters = (current or {}).get(code, {}).get("masters")
        extra = f" ・ マスター以上 {masters:,}人" if masters else ""
        lines.append(f"**{AI.PLATFORM_NAMES[code]}**　**{now_rp:,} RP**{diff}{extra}")
    updated = [p["updated"] for p in (current or {}).values() if p.get("updated")]
    if updated:
        lines.append(f"-# 更新 <t:{max(updated)}:R>")
    elif history:
        lines.append("-# 今の値を取れなかったため、前日までの記録を出しています")
    lines.append(f"-# グラフは日ごとの記録 ・ {AI.CREDIT}")
    embed = discord.Embed(description="\n".join(lines), color=COLOR)
    return embed


def distribution_embed(dist: dict, mine: dict | None = None) -> discord.Embed:
    season = f"シーズン{dist['season'][0]} スプリット{dist['season'][1]} ・ " if dist.get("season") else ""
    lines = [f"## {e('chart')}ランク分布（バトルロイヤル）",
             f"-# {season}apexlegendsstatus.com に記録がある {dist['players']:,}人", ""]
    for t in reversed(dist["tiers"]):
        ja = AX.RANK_JA.get(t["rank"], t["rank"])
        top = AI.top_percent(dist, t["rank"])
        upper = f"　（{ja}以上で上位 {top}%）" if t["rank"] not in ("Apex Predator", "Rookie") else ""
        lines.append(f"**{ja}**　{t['pct']:.1f}%　{t['count']:,}人{upper}")
    if mine and mine.get("rank_name") in AI.RANKS:
        lines += ["", f"あなた（{AX.rank_label(mine)}）は **上位 {AI.top_percent(dist, mine['rank_name'])}%** です"]
    if dist.get("updated"):
        lines.append(f"-# 更新 <t:{dist['updated']}:R>")
    lines.append(f"-# {AI.CREDIT}")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def panel_embed() -> discord.Embed:
    platforms = " ・ ".join(AX.PLATFORMS.values())
    return discord.Embed(description=(
        f"## {e('crosshair')}Apex Legends 連携\n"
        "Apex のアカウントを連携すると、**ランクロール** が自動で付き、**サーバー内ランキング** と **オンライン状況** に載ります。\n\n"
        "連携には Apex の **UID（番号）** を使います。最初の 1 回だけ調べれば、あとは全部自動です。\n\n"
        f"{UID_GUIDE}\n\n"
        f"-# 対応機種: {platforms}\n"
        "-# ランク・レベル・オンライン状況は、少しずつ自動で更新されます\n"
        "-# 下の段のボタンで、シーズン・サーバー状況・プレデターのボーダー・ランク分布も見られます（連携しなくても使えます）"
    ), color=COLOR)


# ==========================================
# 連携の入力（機種を選ぶ → 名前を入れる）
# ==========================================
class NameModal(discord.ui.Modal, title="Apex の連携"):
    name = discord.ui.TextInput(label="プロフィールのアドレス（URL）または UID", max_length=200, min_length=1,
                                placeholder="apexlegendsstatus.com/profile/uid/PC/1000…（数字だけでもOK）")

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
            if err.code in ("search_busy", "not_found"):  # 調べ方とサイトのボタンを出す
                view = discord.ui.View()
                view.add_item(site_button())
                return await interaction.followup.send(embed=guide_embed(f"{e('cross')}{err.message}"), view=view, ephemeral=True)
            return await interaction.followup.send(f"{e('cross')}{err.message}", ephemeral=True)
        await interaction.followup.send(f"{e('check')}Apex アカウントを連携しました！", embed=stats_embed(interaction.user, link, time.time()), ephemeral=True)


class PlatformSelect(discord.ui.Select):
    def __init__(self, cog: "ApexLinkCog", current: dict | None):
        options = [discord.SelectOption(label=label, value=key, default=bool(current and current["platform"] == key))
                   for key, label in AX.PLATFORMS.items()]
        super().__init__(placeholder="機種を選ぶ", options=options)
        self.cog, self.current = cog, current

    async def callback(self, interaction: discord.Interaction):
        current_name = self.current.get("uid") if self.current else None
        await interaction.response.send_modal(NameModal(self.cog, self.values[0], current_name))


class LinkStartView(discord.ui.View):
    def __init__(self, cog: "ApexLinkCog", current: dict | None):
        super().__init__(timeout=300)
        self.add_item(PlatformSelect(cog, current))
        self.add_item(site_button())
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
        self.season_btn.emoji = pe("calendar")
        self.servers_btn.emoji = pe("globe")
        self.predator_btn.emoji = pe("trophy")
        self.dist_btn.emoji = pe("chart")
        self.add_item(site_button())  # UID を調べるサイト（リンクのボタンなので、再起動しても使える）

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

    @discord.ui.button(label="シーズン", style=discord.ButtonStyle.secondary, custom_id="apex_panel:season", row=1)
    async def season_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_season(interaction, ephemeral=True)

    @discord.ui.button(label="サーバー状況", style=discord.ButtonStyle.secondary, custom_id="apex_panel:servers", row=1)
    async def servers_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_servers(interaction, ephemeral=True)

    @discord.ui.button(label="プレデター", style=discord.ButtonStyle.secondary, custom_id="apex_panel:predator", row=1)
    async def predator_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_predator(interaction, ephemeral=True)

    @discord.ui.button(label="ランク分布", style=discord.ButtonStyle.secondary, custom_id="apex_panel:distribution", row=1)
    async def dist_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_distribution(interaction, ephemeral=True)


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
    apex = app_commands.Group(name="apex", description="Apex Legends の連携・戦績・ランキング・シーズン・サーバー状況・プレデター・ランク分布", guild_only=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api = AX.ApexAPI()
        self.manual_refresh: dict[int, float] = {}  # サーバー → 最後に「更新」を押した時刻
        self.info = AI.ApexInfo()
        self.images: dict[str, tuple[float, bytes]] = {}  # 画像（データを取った時刻が同じなら使い回す）

    async def cog_load(self):
        removed = await AX.delete_pending()  # 以前の「確認中」の受付（名前では見つからなかったもの）を片付ける
        if removed:
            print(f"[ApexLink] 確認中のままだった連携 {removed} 件を片付けました（UID で連携し直してもらう）")
        self.refresher.start()

    async def cog_unload(self):
        self.refresher.cancel()
        await self.api.close()
        await self.info.close()

    # ------------------------------------------------------------ 連携・ロール（ダッシュボードからも使う）
    async def link(self, user, text: str, platform: str) -> dict:
        """連携する。text はプロフィールのアドレス（URL）・UID・プレイヤー名のどれか（URL なら機種も URL のものを使う）"""
        uid, url_platform = AX.parse_uid_input(text)
        platform = url_platform or platform
        data = await self.api.player(uid or text, platform)
        now = time.time()
        await AX.save_link(user.id, data.get("name") or text, platform, data, now)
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
        if current:
            note = (f"{e('link')}いまの連携: **{current['player']}**（{AX.PLATFORMS.get(current['platform'], current['platform'])}）\n"
                    "変える場合は、下で **機種** を選んでください。")
        else:
            note = f"{e('link')}下で **機種** を選ぶと、UID（番号）を入れる欄が開きます。"
        await interaction.response.send_message(embed=guide_embed(note), view=LinkStartView(self, current), ephemeral=True)

    async def send_stats(self, interaction: discord.Interaction, member, ephemeral: bool):
        link = await AX.get_link(member.id)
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

    # ------------------------------------------------------------ 全体の情報（シーズン・サーバー・プレデター・ランク分布）
    async def _image(self, name: str, render, *args) -> discord.File:
        stamp = self.info.cache.get(name, (0, None))[0]
        hit = self.images.get(name)
        if not hit or hit[0] != stamp:
            hit = (stamp, await asyncio.to_thread(render, *args))
            self.images[name] = hit
        return discord.File(io.BytesIO(hit[1]), filename=f"apex_{name}.png")

    async def _info_reply(self, interaction: discord.Interaction, ephemeral: bool, build):
        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
        try:
            embed, file = await build()
        except AI.InfoError as err:
            return await interaction.followup.send(f"{e('cross')}{err}", ephemeral=True)
        if file:
            embed.set_image(url=f"attachment://{file.filename}")
            await interaction.followup.send(embed=embed, file=file, ephemeral=ephemeral)
        else:
            await interaction.followup.send(embed=embed, ephemeral=ephemeral)

    async def send_season(self, interaction: discord.Interaction, ephemeral: bool):
        async def build():
            return season_embed(await self.info.season(), time.time()), None
        await self._info_reply(interaction, ephemeral, build)

    async def send_servers(self, interaction: discord.Interaction, ephemeral: bool):
        async def build():
            return servers_embed(await self.info.servers()), None
        await self._info_reply(interaction, ephemeral, build)

    async def send_predator(self, interaction: discord.Interaction, ephemeral: bool):
        async def build():
            season = current = history = None
            try:
                season = await self.info.season()
            except AI.InfoError:
                pass
            try:
                current = await self.info.predator()
            except AI.InfoError as err:
                print(f"[ApexInfo] プレデターの今の値を取れませんでした: {err}")
            try:
                history = await self.info.history()
            except AI.InfoError as err:
                if current is None:
                    raise
                print(f"[ApexInfo] プレデターの記録を取れませんでした: {err}")
            if current is None and history is None:
                raise AI.InfoError("プレデターのボーダーを取れませんでした。少し時間をおいて試してください。")
            file = None
            if history:
                start = _jst_date(season["start"]) if season else None
                part = AI.history_since(history, start)
                split_at = _jst_date(season["split_at"]) if season else None
                file = await self._image("history", AC.render_predator, part["dates"], part["series"], split_at)
            return predator_embed(current, history, season), file
        await self._info_reply(interaction, ephemeral, build)

    async def send_distribution(self, interaction: discord.Interaction, ephemeral: bool):
        async def build():
            dist = await self.info.distribution()
            link = await AX.get_link(interaction.user.id)
            mine = link["data"] if AX.is_linked(link) else None
            file = await self._image("distribution", AC.render_distribution, dist["tiers"])
            return distribution_embed(dist, mine), file
        await self._info_reply(interaction, ephemeral, build)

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

    @apex.command(name="season", description="今の Apex のシーズン・スプリットと、終わる日を表示します")
    async def cmd_season(self, interaction: discord.Interaction):
        await self.send_season(interaction, ephemeral=False)

    @apex.command(name="server", description="Apex のサーバー状況（地域ごと）を表示します")
    async def cmd_server(self, interaction: discord.Interaction):
        await self.send_servers(interaction, ephemeral=False)

    @apex.command(name="predator", description="プレデターのボーダー RP（機種ごと）とその推移を表示します")
    async def cmd_predator(self, interaction: discord.Interaction):
        await self.send_predator(interaction, ephemeral=False)

    @apex.command(name="ranks", description="Apex のランク分布（どのランクに何%いるか）を表示します")
    async def cmd_ranks(self, interaction: discord.Interaction):
        await self.send_distribution(interaction, ephemeral=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(ApexLinkCog(bot))
    bot.add_view(ApexPanelView())
