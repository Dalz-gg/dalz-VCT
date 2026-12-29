"""Apex Legends のアカウント連携・ランクロールの自動付与・サーバー内ランキング・オンライン状況、
シーズン・サーバー状況・プレデターのボーダー・ランク分布（全体の情報。チャンネルに固定する「Apex インフォボード」にもまとめる。ランダム（レジェンド・武器・マップ）のデータは economy/apex_random.py。データは economy/apex_info.py、画像は economy/apex_charts.py）。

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
from economy import apex_random as AR
from economy import features, settings
from economy.emojis import e, pe, set_emojis
from economy.sticky import sticky_panel

COLOR = 0xDA292A          # Apex の赤
REFRESH_TICK = 20         # 秒ごとに 1 人ずつ取り直す
MANUAL_REFRESH_COOLDOWN = 60
MANUAL_REFRESH_MAX = 5
RANKING_SIZE = 15
BOARD_REFRESH_MINUTES = 10  # 固定ボードの中身を書き換える間隔
# 色の印はすべて BOT のカスタム絵文字（economy/emoji_art.py）。Discord の標準の絵文字は使わない
STATUS_ICON = {"playing": "st_play", "lobby": "st_lobby", "offline": "st_off"}
SERVER_ICON = {"UP": "st_ok", "SLOW": "st_slow", "DOWN": "st_down", "OVERLOADED": "st_down", "UNKNOWN": "st_unknown"}
SERVER_WORST = ("DOWN", "OVERLOADED", "SLOW", "UNKNOWN", "UP")  # 悪い順
RANK_ICON = {"Rookie": "rank_rookie", "Bronze": "rank_bronze", "Silver": "rank_silver", "Gold": "rank_gold",
             "Platinum": "rank_platinum", "Diamond": "rank_diamond", "Master": "rank_master", "Apex Predator": "rank_predator"}
PLATFORM_ICON = {"PC": "plat_pc", "PS4": "plat_ps", "X1": "plat_xbox", "SWITCH": "plat_switch"}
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
    return discord.ui.Button(label="UID を調べる（apexlegendsstatus.com）", url=AX.SITE_URL, emoji=pe("eye"))


def rank_icon(rank_name: str | None) -> str:
    return e(RANK_ICON[rank_name]) if rank_name in RANK_ICON else ""


def stats_embed(member: discord.abc.User, link: dict, now: float) -> discord.Embed:
    d = link["data"]
    st = AX.status(d)
    state = AX.STATUS_JA[st] + (f"（{d['state_text']}）" if d.get("state_text") and st != "offline" else "")
    lines = [
        f"## {e('crosshair')}{d.get('name') or link['player']}",
        f"-# {e(PLATFORM_ICON.get(link['platform'], 'gamepad'))}{AX.PLATFORMS.get(link['platform'], link['platform'])} ・ {member.mention}",
        "",
        f"### {rank_icon(d.get('rank_name'))}{AX.rank_label(d)}",
        f"**{d.get('rank_score', 0):,} RP**",
        "",
        f"{e('levelup')}レベル **{d.get('level', 0):,}**",
    ]
    if d.get("legend"):
        lines.append(f"{e('users')}よく使うレジェンド **{d['legend']}**")
    lines += [f"{e(STATUS_ICON[st])}{state}", "", f"-# {AX.ago(link.get('fetched_at'), now)}の情報"]
    embed = discord.Embed(description="\n".join(lines), color=COLOR)
    if d.get("rank_img"):
        embed.set_thumbnail(url=d["rank_img"])
    return embed


def ranking_embed(guild: discord.Guild, rows: list[dict], by: str) -> discord.Embed:
    title = "レベル" if by == "level" else "ランクポイント"
    lines = [f"## {e('trophy')}Apex ランキング", f"-# {title}順 ・ このサーバーで連携している {len(rows)}人", ""]
    if not rows:
        lines.append("まだ誰も連携していません。Apex 連携ボードの「連携・変更」から登録できます。")
    for i, r in enumerate(AX.sort_ranking(rows, by)[:RANKING_SIZE], 1):
        d = r["data"]
        place = e(f"medal{i}") if i <= 3 else f"`{i:>2}`"
        value = f"Lv.{d.get('level', 0):,}" if by == "level" else f"{d.get('rank_score', 0):,} RP"
        lines.append(f"{place} <@{r['user_id']}>　**{value}**")
        lines.append(f"-# {rank_icon(d.get('rank_name'))}{AX.rank_label(d)}")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def online_embed(rows: list[dict], now: float) -> discord.Embed:
    groups = {"playing": [], "lobby": [], "offline": []}
    for r in rows:
        groups[AX.status(r["data"])].append(r)
    lines = [f"## {e('users')}Apex のオンライン状況", "-# 連携している人の、最後に取った情報（オンラインの人は約10分ごとに更新）"]
    for key in ("playing", "lobby"):
        items = sorted(groups[key], key=lambda r: -(r.get("fetched_at") or 0))
        lines += ["", f"### {e(STATUS_ICON[key])}{AX.STATUS_JA[key]}　{len(items)}人"]
        if not items:
            lines.append("-# いません")
        for r in items[:20]:
            d = r["data"]
            extra = f" ・ {d['legend']}" if d.get("legend") else ""
            lines.append(f"<@{r['user_id']}>")
            lines.append(f"-# {rank_icon(d.get('rank_name'))}{AX.rank_label(d)}{extra} ・ {AX.ago(r.get('fetched_at'), now)}")
    lines += ["", f"{e(STATUS_ICON['offline'])}オフライン　{len(groups['offline'])}人"]
    return discord.Embed(description="\n".join(lines), color=COLOR)


# ------------------------------------------------------------ 全体の情報
def _jst_date(ts: int | None) -> datetime.date | None:
    return datetime.datetime.fromtimestamp(ts, AI.JST).date() if ts else None


def days_left(ts: int, now: float) -> int:
    return max(0, int((ts - now) // 86400))


def season_embed(season: dict, now: float) -> discord.Embed:
    end = season["ranked_end"] or season["end"]
    lines = [f"## {e('calendar')}シーズン{season['number']}「{season['title']}」"]
    if season["tagline"]:
        lines.append(f"-# {season['tagline']}")
    lines += ["", f"**ランク スプリット {season['split']}** 開催中",
              f"ランク終了まで **あと {days_left(end, now)} 日**", "", "### 日程"]
    events = [("シーズン開始", season["start"], "D")]
    if season["split_at"]:
        events.append(("スプリット2開始", season["split_at"], "D"))
    if season["ranked_end"]:
        events.append(("ランク終了", season["ranked_end"], "f"))
    events.append(("シーズン終了", season["end"], "f"))
    for name, ts, style in events:
        done = ts <= now
        lines.append(f"{e('check' if done else 'clock')}**{name}**")
        lines.append(f"-# <t:{ts}:{style}>" + ("" if done else f" ・ <t:{ts}:R>"))
    lines.append("")
    if season["url"]:
        lines.append(f"-# [公式サイトで見る]({season['url']})")
    lines.append("-# データ: Jumpmaster（api.jumpmaster.xyz）")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def _worst(statuses) -> str:
    statuses = list(statuses) or ["UNKNOWN"]
    return min(statuses, key=lambda st: SERVER_WORST.index(st) if st in SERVER_WORST else 3)


def service_summary(regions: list) -> str:
    """サービス 1 つの説明（正常でない地域だけを書く）"""
    bad = [(name, st) for name, st, _ in regions if st != "UP"]
    if not bad:
        asia = next((ms for name, st, ms in regions if name == "アジア" and ms and ms > 0), None)
        return "すべての地域で正常" + (f" ・ アジア {asia}ms" if asia else "")
    text = "、".join(f"{name}が{AI.STATUS_JA.get(st, '不明')}" for name, st in bad[:4])
    return text + (" ほか" if len(bad) > 4 else "") + (" ・ ほかは正常" if len(bad) < len(regions) else "")


def servers_embed(servers: dict) -> discord.Embed:
    problems = AI.server_problems(servers)
    lines = [f"## {e('server')}Apex のサーバー状況"]
    if problems:
        lines.append(f"> {e('alert')}**正常でないところが {len(problems)} か所あります**")
    else:
        lines.append(f"> {e('st_ok')}**すべて正常に動いています**")
    lines += ["", "### サービス"]
    for label, regions in servers["services"]:
        lines.append(f"{e(SERVER_ICON[_worst(st for _, st, _ in regions)])}**{label}**")
        lines.append(f"-# {service_summary(regions)}")
    if servers["platforms"]:
        lines += ["", "### 機種のネットワーク"]
        for name, st in servers["platforms"]:
            lines.append(f"{e(SERVER_ICON[st])}**{name}**　{AI.STATUS_JA.get(st, '不明')}")
    lines += ["", f"-# {e('st_ok')}正常　{e('st_slow')}遅い　{e('st_down')}停止・混雑　{e('st_unknown')}不明",
              f"-# 約3分ごとに更新 ・ {AI.CREDIT}"]
    return discord.Embed(description="\n".join(lines), color=COLOR)


def predator_rows(current: dict | None, history: dict | None) -> list[dict]:
    """機種ごとの {code, rp, diff, masters}（今の値が無ければ記録の最後の日）"""
    series = (history or {}).get("series", {})
    rows = []
    for code in AI.PLATFORM_ORDER:
        values = [v for v in series.get(code, []) if v is not None]
        now_rp = (current or {}).get(code, {}).get("rp") or (values[-1] if values else None)
        if not now_rp:
            continue
        if current and code in current:
            base = values[-1] if values else None   # 記録のいちばん新しい日（前日）との差
        else:
            base = values[-2] if len(values) >= 2 else None
        rows.append({"code": code, "rp": now_rp, "diff": now_rp - base if base is not None else None,
                     "masters": (current or {}).get(code, {}).get("masters")})
    return rows


def predator_embed(current: dict | None, history: dict | None, season: dict | None) -> discord.Embed:
    lines = [f"## {e('rank_predator')}プレデターのボーダー"]
    head = f"シーズン{season['number']} スプリット{season['split']} ・ " if season else ""
    lines.append(f"-# {head}機種ごとに、上位750人に入るのに必要な RP")
    for row in predator_rows(current, history):
        sub = []
        if row["diff"]:
            sub.append(f"24時間で {'+' if row['diff'] > 0 else ''}{row['diff']:,}")
        if row["masters"]:
            sub.append(f"マスター以上 {row['masters']:,}人")
        lines += ["", f"{e(PLATFORM_ICON[row['code']])}**{AI.PLATFORM_NAMES[row['code']]}**　**{row['rp']:,} RP**"]
        if sub:
            lines.append("-# " + " ・ ".join(sub))
    lines.append("")
    updated = [p["updated"] for p in (current or {}).values() if p.get("updated")]
    if updated:
        lines.append(f"-# 更新 <t:{max(updated)}:R>")
    elif history:
        lines.append("-# 今の値を取れなかったため、前日までの記録を出しています")
    lines.append(f"-# グラフは日ごとの記録 ・ {AI.CREDIT}")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def distribution_embed(dist: dict, mine: dict | None = None) -> discord.Embed:
    season = f"シーズン{dist['season'][0]} スプリット{dist['season'][1]} ・ " if dist.get("season") else ""
    lines = [f"## {e('chart')}ランク分布",
             f"-# バトルロイヤル ・ {season}{dist['players']:,}人の記録"]
    if mine and mine.get("rank_name") in AI.RANKS:
        lines += ["", f"> {rank_icon(mine['rank_name'])}あなたは **{AX.rank_label(mine)}** ・ **上位 {AI.top_percent(dist, mine['rank_name'])}%**"]
    lines.append("")
    for t in reversed(dist["tiers"]):
        ja = AX.RANK_JA.get(t["rank"], t["rank"])
        lines.append(f"{rank_icon(t['rank'])}**{ja}**　**{t['pct']:.1f}%**")
        sub = f"{t['count']:,}人"
        if t["rank"] not in ("Apex Predator", "Rookie"):
            sub += f" ・ {ja}以上で上位 {AI.top_percent(dist, t['rank'])}%"
        lines.append(f"-# {sub}")
    lines.append("")
    if dist.get("updated"):
        lines.append(f"-# 更新 <t:{dist['updated']}:R>")
    lines.append(f"-# {AI.CREDIT}")
    return discord.Embed(description="\n".join(lines), color=COLOR)


def board_embed(season: dict | None, servers: dict | None, predator: list[dict] | None, now: float) -> discord.Embed:
    """Apex インフォボード（チャンネルに固定する、全体の情報のまとめ）"""
    lines = [f"## {e('crosshair')}APEX INFO", "-# 下のボタンを押すと、あなただけに詳しく表示されます", ""]
    if season:
        end = season["ranked_end"] or season["end"]
        lines.append(f"{e('calendar')}**シーズン{season['number']}「{season['title']}」**")
        lines.append(f"-# ランク スプリット {season['split']} ・ ランク終了まで あと {days_left(end, now)} 日")
    else:
        lines += [f"{e('calendar')}**シーズン**", "-# 今は取れませんでした"]
    lines.append("")
    if servers:
        problems = AI.server_problems(servers)
        if problems:
            worst = _worst([st for _, regions in servers["services"] for _, st, _ in regions] + [st for _, st in servers["platforms"]])
            lines.append(f"{e(SERVER_ICON[worst])}**サーバー**　正常でないところが {len(problems)} か所")
            lines += [f"-# {p}" for p in problems[:3]]
        else:
            lines.append(f"{e('st_ok')}**サーバー**　すべて正常")
    else:
        lines.append(f"{e('st_unknown')}**サーバー**　今は取れませんでした")
    lines.append("")
    lines.append(f"{e('rank_predator')}**プレデターのボーダー**")
    if predator:
        cells = [f"{e(PLATFORM_ICON[r['code']])}`{r['rp']:,}`" for r in predator]
        lines += ["　".join(cells[i:i + 2]) for i in range(0, len(cells), 2)]
    else:
        lines.append("-# 今は取れませんでした")
    lines += ["", f"-# {BOARD_REFRESH_MINUTES}分ごとに自動で更新 ・ 最終更新 <t:{int(now)}:R>", f"-# {AI.CREDIT}"]
    return discord.Embed(description="\n".join(lines), color=COLOR)


# ------------------------------------------------------------ ランダム
RANDOM_ICON = {"legend": "users", "weapon": "crosshair", "map": "map", "loadout": "dice"}
RANDOM_TITLE = {"legend": "レジェンド", "weapon": "武器", "map": "マップ", "loadout": "ロードアウト"}


def random_menu_embed() -> discord.Embed:
    return discord.Embed(description="\n".join([
        f"## {e('dice')}ランダム",
        "下のボタンで、ランダムに選ぶものを決めてください。",
        "",
        f"{e('users')}**レジェンド**",
        f"-# {len(AR.LEGENDS)}人から1人",
        f"{e('crosshair')}**武器**",
        f"-# {len(AR.WEAPONS)}種類から1つ",
        f"{e('map')}**マップ**",
        f"-# {len(AR.MAPS)}つから1つ",
        f"{e('dice')}**ロードアウト**",
        "-# レジェンド・武器2つ・マップをまとめて",
        "",
        "-# 何回でも押し直せます。結果は「みんなに見せる」でチャンネルに出せます",
    ]), color=COLOR)


def pick_embed(category: str, item: AR.Pick) -> discord.Embed:
    embed = discord.Embed(description="\n".join([
        f"### {e(RANDOM_ICON[category])}{RANDOM_TITLE[category]}",
        f"# {item.ja}",
        f"-# {item.kind} ・ {item.en}",
        f"-# {AR.CREDIT[category]}",
    ]), color=COLOR)
    embed.set_image(url=item.image)
    return embed


def loadout_embeds(load: dict) -> list[discord.Embed]:
    legend, (w1, w2), stage = load["legend"], load["weapons"], load["map"]
    head = discord.Embed(description="\n".join([
        f"## {e('dice')}ロードアウト",
        "",
        f"{e('users')}**{legend.ja}**",
        f"-# {legend.kind} ・ {legend.en}",
        f"{e('crosshair')}**{w1.ja}**",
        f"-# {w1.kind} ・ {w1.en}",
        f"{e('crosshair')}**{w2.ja}**",
        f"-# {w2.kind} ・ {w2.en}",
        f"{e('map')}**{stage.ja}**",
        f"-# {stage.en}",
        "",
        "-# 画像: EA（ea.com）・Apex Legends Wiki（apexlegends.fandom.com）",
    ]), color=COLOR)
    head.set_thumbnail(url=legend.image)
    images = []
    for item in (w1, w2, stage):
        em = discord.Embed(description=f"-# {item.ja}", color=COLOR)
        em.set_image(url=item.image)
        images.append(em)
    return [head, *images]


def random_result(category: str) -> list[discord.Embed]:
    if category == "loadout":
        return loadout_embeds(AR.loadout())
    return [pick_embed(category, AR.pick(category))]


def panel_embed() -> discord.Embed:
    platforms = " ・ ".join(AX.PLATFORMS.values())
    return discord.Embed(description=(
        f"## {e('crosshair')}Apex Legends 連携\n"
        "Apex のアカウントを連携すると、**ランクロール** が自動で付き、**サーバー内ランキング** と **オンライン状況** に載ります。\n\n"
        "連携には Apex の **UID（番号）** を使います。最初の 1 回だけ調べれば、あとは全部自動です。\n\n"
        f"{UID_GUIDE}\n\n"
        f"-# 対応機種: {platforms}\n"
        "-# ランク・レベル・オンライン状況は、少しずつ自動で更新されます"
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


@sticky_panel("apex_panel", "Apex 連携ボード")
async def build_panel(bot, channel):
    return {"embed": panel_embed(), "view": ApexPanelView()}


class RandomView(discord.ui.View):
    """ランダムのボード（押した人だけに見える）。押すたびに結果を書き換える"""

    def __init__(self, user_id: int):
        super().__init__(timeout=900)
        self.user_id = user_id
        self.result: list[discord.Embed] | None = None
        set_emojis(self, legend_btn="users", weapon_btn="crosshair", map_btn="map", loadout_btn="dice", share_btn="megaphone")
        self.share_btn.disabled = True

    async def roll(self, interaction: discord.Interaction, category: str):
        self.result = random_result(category)
        self.share_btn.disabled = False
        await interaction.response.edit_message(embeds=self.result, view=self)

    @discord.ui.button(label="レジェンド", style=discord.ButtonStyle.secondary)
    async def legend_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll(interaction, "legend")

    @discord.ui.button(label="武器", style=discord.ButtonStyle.secondary)
    async def weapon_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll(interaction, "weapon")

    @discord.ui.button(label="マップ", style=discord.ButtonStyle.secondary)
    async def map_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll(interaction, "map")

    @discord.ui.button(label="ロードアウト", style=discord.ButtonStyle.secondary)
    async def loadout_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll(interaction, "loadout")

    @discord.ui.button(label="みんなに見せる", style=discord.ButtonStyle.danger, row=1)
    async def share_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.result:
            return await interaction.response.send_message(f"{e('alert')}先に、選ぶものを押してください。", ephemeral=True)
        await interaction.response.send_message(f"{interaction.user.mention} のランダムの結果", embeds=self.result,
                                                allowed_mentions=discord.AllowedMentions.none())


class ApexBoardView(discord.ui.View):
    """Apex インフォボードのボタン（結果は押した人だけに出す）。4 つは以前の連携パネルと同じ custom_id"""

    def __init__(self):
        super().__init__(timeout=None)
        set_emojis(self, season_btn="calendar", dist_btn="chart", predator_btn="rank_predator", servers_btn="server", random_btn="dice")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "apex")

    def cog(self, interaction) -> "ApexLinkCog":
        return interaction.client.get_cog("ApexLinkCog")

    @discord.ui.button(label="シーズン", style=discord.ButtonStyle.secondary, custom_id="apex_panel:season")
    async def season_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_season(interaction, ephemeral=True)

    @discord.ui.button(label="ランク分布", style=discord.ButtonStyle.secondary, custom_id="apex_panel:distribution")
    async def dist_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_distribution(interaction, ephemeral=True)

    @discord.ui.button(label="プレデター", style=discord.ButtonStyle.secondary, custom_id="apex_panel:predator")
    async def predator_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_predator(interaction, ephemeral=True)

    @discord.ui.button(label="サーバー", style=discord.ButtonStyle.secondary, custom_id="apex_panel:servers")
    async def servers_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).send_servers(interaction, ephemeral=True)

    @discord.ui.button(label="ランダム", style=discord.ButtonStyle.danger, custom_id="apex_board:random")
    async def random_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog(interaction).open_random(interaction)


@sticky_panel("apex_board", "Apex インフォボード")
async def build_board(bot, channel):
    cog = bot.get_cog("ApexLinkCog")
    embed = await cog.board() if cog else board_embed(None, None, None, time.time())
    return {"embed": embed, "view": ApexBoardView()}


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
    apex = app_commands.Group(name="apex", description="Apex Legends の連携・戦績・ランキング・シーズン・サーバー状況・プレデター・ランク分布・ランダム", guild_only=True)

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
        self.board_updater.start()

    async def cog_unload(self):
        self.refresher.cancel()
        self.board_updater.cancel()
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
                f"{e('alert')}{who}まだ Apex を連携していません。Apex 連携ボードの「連携・変更」か `/apex link` から登録できます。", ephemeral=True)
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
            season = await self.info.season()
            return season_embed(season, time.time()), await self._image("season", AC.render_season, season, time.time())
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

    async def open_random(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=random_menu_embed(), view=RandomView(interaction.user.id), ephemeral=True)

    # ------------------------------------------------------------ Apex インフォボード（固定）
    async def _quiet(self, load, seconds: float = 8):
        try:
            return await asyncio.wait_for(load(), seconds)
        except (AI.InfoError, asyncio.TimeoutError):
            return None

    async def board(self) -> discord.Embed:
        season = await self._quiet(self.info.season)
        servers = await self._quiet(self.info.servers) if self.info.key else None
        current = await self._quiet(self.info.predator) if self.info.key else None
        history = await self._quiet(self.info.history) if not current else None
        rows = predator_rows(current, history) if (current or history) else None
        return board_embed(season, servers, rows, time.time())

    @tasks.loop(minutes=BOARD_REFRESH_MINUTES)
    async def board_updater(self):
        sticky = self.bot.get_cog("StickyCog")
        boards = [p for p in (sticky.panels.values() if sticky else []) if p["kind"] == "apex_board" and p.get("message_id")]
        if not boards:
            return
        embed = await self.board()
        for panel in boards:
            channel = self.bot.get_channel(panel["channel_id"])
            if not channel or not await features.is_on(channel.guild.id, "apex"):
                continue
            try:
                await channel.get_partial_message(panel["message_id"]).edit(embed=embed, view=ApexBoardView())  # ボタンの並びも新しくする
            except discord.HTTPException:
                pass  # 送り直しの途中で消えたなど。次の回に任せる

    @board_updater.before_loop
    async def _before_board(self):
        await self.bot.wait_until_ready()

    @board_updater.error
    async def _board_error(self, err):
        print(f"[ApexLink] ボードの更新でエラー: {err!r}")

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

    @apex.command(name="random", description="Apex のレジェンド・武器・マップをランダムに選びます")
    async def cmd_random(self, interaction: discord.Interaction):
        await self.open_random(interaction)

    @apex.command(name="ranks", description="Apex のランク分布（どのランクに何%いるか）を表示します")
    async def cmd_ranks(self, interaction: discord.Interaction):
        await self.send_distribution(interaction, ephemeral=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(ApexLinkCog(bot))
    bot.add_view(ApexPanelView())
    bot.add_view(ApexBoardView())
