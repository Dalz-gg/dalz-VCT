import discord
from discord import app_commands
from discord.ext import commands, tasks
import aiohttp
import aiosqlite
import asyncio
from bs4 import BeautifulSoup
from typing import Literal, List, Dict, Optional
import urllib.parse
import traceback
import re
from datetime import datetime, timedelta
from economy.emojis import e as em, set_emojis

# パネル用リージョン（必須選択肢）
PANEL_REGION = Literal["Pacific", "Americas", "EMEA", "China", "Masters", "Champions"]
REGION_CHOICES = Literal["All", "Pacific", "Americas", "EMEA", "China", "Global"]

# リージョンごとのカラー＆絵文字定義
REGION_INFO = {
    "pacific": {"color": 0x1FA0FE, "emoji": "<:pacific:1538872902718332959>"},
    "china": {"color": 0xF54667, "emoji": "<:China:1538873781102055434>"},
    "americas": {"color": 0xE76024, "emoji": "<:Americas:1538872945886236692>"},
    "emea": {"color": 0x74D22F, "emoji": "<:EMEA:1538872926839767060>"},
    "masters": {"color": 0x8A2BE2, "emoji": "<:Masters:1538875719583535135>"},
    "champions": {"color": 0xFFD700, "emoji": "<:Champions:1538875747907805224>"}
}

# 公式パートナーチーム完全略称辞書
TEAM_ABBR_DICT = {
    # Pacific
    "kiwoom drx": "KRX", "drx": "KRX", "gen.g": "GEN", "gen.g esports": "GEN",
    "t1": "T1", "nongshim redforce": "NS", "paper rex": "PRX", "team secret": "TS",
    "talon esports": "TLN", "rex regum qeon": "RRQ", "global esports": "GE",
    "bleed": "BLD", "bleed esports": "BLD", "detonation focusme": "DFM",
    "zeta division": "ZETA", "sin prisa gaming": "SPG",
    # Americas
    "sentinels": "SEN", "loud": "LOUD", "nrg": "NRG", "nrg esports": "NRG",
    "cloud9": "C9", "evil geniuses": "EG", "100 thieves": "100T",
    "leviatan": "LEV", "leviatán": "LEV", "furia": "FUR", "mibr": "MIBR",
    "kru esports": "KRÜ", "krü esports": "KRÜ", "g2": "G2", "g2 esports": "G2",
    "2game esports": "2G",
    # EMEA
    "fnatic": "FNC", "team liquid": "TL", "natus vincere": "NAVI", "karmine corp": "KC",
    "team vitality": "VIT", "team heretics": "TH", "bbl esports": "BBL",
    "fut esports": "FUT", "giantx": "GX", "gentle mates": "M8", "apeks": "APK",
    # China
    "edward gaming": "EDG", "funplus phoenix": "FPX", "bilibili gaming": "BLG",
    "trace esports": "TE", "titan esports club": "TEC", "nova esports": "NOVA",
    "jd gaming": "JDG", "dragon ranger gaming": "DRG", "all gamers": "AG",
    "tyloo": "TYL", "wolves esports": "WOL", "xlgg": "XLGG"
}

def get_region_design(tournament_name: str) -> dict:
    name_lower = str(tournament_name).lower()
    if "champions" in name_lower: return REGION_INFO["champions"]
    if "masters" in name_lower: return REGION_INFO["masters"]
    if "pacific" in name_lower: return REGION_INFO["pacific"]
    if "china" in name_lower: return REGION_INFO["china"]
    if "americas" in name_lower: return REGION_INFO["americas"]
    if "emea" in name_lower: return REGION_INFO["emea"]
    return {"color": 0xFF4655, "emoji": f"{em('trophy')}"}

def get_team_abbr(name: str) -> str:
    if not name or name == "TBD": return "TBD"
    name_lower = name.lower()
    if name_lower in TEAM_ABBR_DICT:
        return TEAM_ABBR_DICT[name_lower]
    
    words = name.split()
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return name[:3].upper()

# ★ 永続化（Persistent）対応のViewに変更 ★
class VCTPanelView(discord.ui.View):
    def __init__(self, cog: "VCTCog"):
        super().__init__(timeout=None) # タイムアウトを無効化
        set_emojis(self, btn_refresh="refresh", btn_results="chart")
        self.cog = cog

    # パネルごとに異なるリージョンをDBから逆引きする
    async def get_region(self, interaction: discord.Interaction) -> str:
        msg_id = interaction.message.id
        panels = await self.cog.get_all_panels()
        for c_id, m_id, region in panels:
            if m_id == msg_id:
                return region
        return "All"

    @discord.ui.button(label="手動更新", style=discord.ButtonStyle.primary, custom_id="vct_btn_refresh")
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        region = await self.get_region(interaction)
        embed = await self.cog.generate_live_panel_embed(region)
        await interaction.message.edit(embed=embed, view=self)
        await interaction.followup.send("ライブパネルを更新しました！", ephemeral=True)

    @discord.ui.button(label="リザルト確認", style=discord.ButtonStyle.secondary, custom_id="vct_btn_results")
    async def btn_results(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        region = await self.get_region(interaction)
        matches = await self.cog.fetch_and_filter_data("results", region)
        if not matches:
            await interaction.followup.send("結果が見つかりませんでした。", ephemeral=True)
            return
        
        top_matches = matches[:2]
        tasks = [self.cog.fetch_match_details(m["url"]) for m in top_matches]
        details_list = await asyncio.gather(*tasks, return_exceptions=True)

        embeds = []
        for match, detail in zip(top_matches, details_list):
            if isinstance(detail, Exception): detail = {}
            embeds.append(self.cog.create_match_embed(match, detail))
            
        await interaction.followup.send(content=f"**{region}** の直近の結果です：", embeds=embeds, ephemeral=True)


class VCTCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db_path = "vct.db"
        self.last_match_url = None
        self.bot.loop.create_task(self.init_db())

    async def cog_load(self):
        # ★ Bot起動時にViewを登録することで、以前のパネルのボタンも永続的に反応するようにする
        self.bot.add_view(VCTPanelView(self))
        self.live_panel_updater.start()
        self.auto_result_notifier.start()

    async def cog_unload(self):
        self.live_panel_updater.cancel()
        self.auto_result_notifier.cancel()

    async def init_db(self):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS vct_panels_v2 (
                    channel_id INTEGER,
                    message_id INTEGER PRIMARY KEY,
                    region TEXT
                )
            """)
            await db.commit()

    async def save_panel(self, channel_id: int, message_id: int, region: str):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("INSERT OR REPLACE INTO vct_panels_v2 (channel_id, message_id, region) VALUES (?, ?, ?)", 
                             (channel_id, message_id, region))
            await db.commit()

    async def remove_panel(self, message_id: int):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM vct_panels_v2 WHERE message_id = ?", (message_id,))
            await db.commit()

    async def get_all_panels(self) -> List[tuple]:
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT channel_id, message_id, region FROM vct_panels_v2") as cursor:
                return await cursor.fetchall()

    # ===============================
    # スクレイピング処理
    # ===============================
    def parse_vlr_html(self, html: str, target_type: str) -> List[Dict]:
        soup = BeautifulSoup(html, "html.parser")
        match_items = soup.select("a.match-item")
        matches = []
        for item in match_items:
            try:
                match_url = item.get("href", "")
                teams = item.select(".match-item-vs-team-name")
                if len(teams) < 2: continue
                
                t1_name = teams[0].get_text(strip=True) if teams[0] else "TBD"
                t2_name = teams[1].get_text(strip=True) if teams[1] else "TBD"
                
                scores = item.select(".match-item-vs-team-score")
                t1_score = scores[0].get_text(strip=True) if len(scores) >= 2 and scores[0].get_text(strip=True).isdigit() else "0"
                t2_score = scores[1].get_text(strip=True) if len(scores) >= 2 and scores[1].get_text(strip=True).isdigit() else "0"
                
                event_elem = item.select_one(".match-item-event")
                series_elem = item.select_one(".match-item-event-series")
                
                match_event = series_elem.get_text(strip=True) if series_elem else ""
                tournament = event_elem.get_text(separator=" ", strip=True).replace(match_event, "").strip() if event_elem else "VCT"
                
                time_elem = item.select_one(".match-item-time")
                eta_elem = item.select_one(".match-item-eta")
                time_text = time_elem.get_text(strip=True) if time_elem else ""
                eta_text = eta_elem.get_text(strip=True) if eta_elem else ""
                
                is_live = "LIVE" in time_text.upper() or "LIVE" in eta_text.upper() or "mod-live" in item.get("class", [])

                if target_type == "live" and not is_live: continue
                if target_type == "upcoming" and is_live: continue

                unix_ts = None
                if eta_text and not is_live:
                    days = hours = mins = 0
                    d_match = re.search(r'(\d+)d', eta_text)
                    h_match = re.search(r'(\d+)h', eta_text)
                    m_match = re.search(r'(\d+)m', eta_text)
                    if d_match: days = int(d_match.group(1))
                    if h_match: hours = int(h_match.group(1))
                    if m_match: mins = int(m_match.group(1))
                    
                    delta = timedelta(days=days, hours=hours, minutes=mins)
                    if delta.total_seconds() > 0:
                        unix_ts = int((datetime.now() + delta).timestamp())

                matches.append({
                    "url": match_url,
                    "team1": t1_name,
                    "team2": t2_name,
                    "score1": t1_score,
                    "score2": t2_score,
                    "tournament": tournament,
                    "match_event": match_event,
                    "time": time_text.replace("LIVE", "").strip() or "LIVE",
                    "unix_ts": unix_ts
                })
            except Exception:
                continue
        return matches

    def parse_match_details_html(self, html: str) -> Dict:
        """試合詳細ページから マップスコア、チームURL を抽出（MVPは削除済）"""
        soup = BeautifulSoup(html, "html.parser")
        details = {"maps": [], "t1_url": "", "t2_url": ""}
        
        try:
            team_links = soup.select(".match-header-link")
            if len(team_links) >= 2:
                details["t1_url"] = team_links[0].get("href", "")
                details["t2_url"] = team_links[1].get("href", "")
        except Exception: pass

        try:
            games = soup.select(".vm-stats-game")
            for game in games:
                if game.get("data-game-id") == "all": continue
                map_elem = game.select_one(".map div span")
                if not map_elem: continue
                map_name = map_elem.get_text(strip=True).replace("PICK", "").strip()
                s_elems = game.select(".score")
                if len(s_elems) >= 2:
                    s1 = s_elems[0].get_text(strip=True)
                    s2 = s_elems[1].get_text(strip=True)
                    if s1.isdigit() or s2.isdigit():
                        details["maps"].append({"map": map_name, "score1": s1, "score2": s2})
        except Exception: pass
        
        return details

    def parse_active_events(self, html: str, region: str) -> List[Dict]:
        soup = BeautifulSoup(html, "html.parser")
        events = []
        try:
            ongoing = soup.select_one("#events-ongoing")
            if not ongoing: return events
            
            for item in ongoing.select(".event-item"):
                title = item.select_one(".event-item-title").get_text(strip=True)
                link = "https://www.vlr.gg" + item.get("href", "")
                if region != "All":
                    if region == "Global" and not any(x in title.lower() for x in ["masters", "champions", "lock"]):
                        continue
                    elif region != "Global" and region.lower() not in title.lower():
                        continue
                events.append({"title": title, "url": link})
        except Exception: pass
        return events

    async def fetch_scraped_data(self, endpoint_type: str) -> List[Dict]:
        url = "https://www.vlr.gg/matches/results" if endpoint_type == "results" else "https://www.vlr.gg/matches"
        headers = {"User-Agent": "Mozilla/5.0"}
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, headers=headers, timeout=15) as response:
                    if response.status == 200:
                        html = await response.text()
                        return await asyncio.to_thread(self.parse_vlr_html, html, endpoint_type)
            except Exception: pass
        return []

    async def fetch_match_details(self, match_url: str) -> Dict:
        if not match_url: return {}
        full_url = f"https://www.vlr.gg{match_url}"
        headers = {"User-Agent": "Mozilla/5.0"}
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(full_url, headers=headers, timeout=10) as response:
                    if response.status == 200:
                        html = await response.text()
                        return await asyncio.to_thread(self.parse_match_details_html, html)
            except Exception: pass
        return {}

    def filter_matches(self, matches: List[Dict], region: str) -> List[Dict]:
        if region == "All": return matches
        filtered = []
        for match in matches:
            t_name = match.get("tournament", "").lower()
            if region in ["Global", "Masters", "Champions"]:
                if any(x in t_name for x in ["masters", "champions", "lock"]):
                    filtered.append(match)
            elif region.lower() in t_name:
                filtered.append(match)
        return filtered

    async def fetch_and_filter_data(self, endpoint: str, region: str) -> List[Dict]:
        matches = await self.fetch_scraped_data(endpoint)
        return self.filter_matches(matches, region)


    # ===============================
    # パネル＆Embed生成関連
    # ===============================
    def format_match_summary(self, match: Dict, details: Dict) -> str:
        """パネル用の試合結果（マップスコア込み）フォーマット"""
        t1_abbr = get_team_abbr(match.get("team1"))
        t2_abbr = get_team_abbr(match.get("team2"))
        
        t1_name = match.get("team1", "TBD")
        t2_name = match.get("team2", "TBD")
        
        t1_url = details.get("t1_url")
        t2_url = details.get("t2_url")
        t1_link = f"[{t1_name}](https://www.vlr.gg{t1_url})" if t1_url else f"**{t1_name}**"
        t2_link = f"[{t2_name}](https://www.vlr.gg{t2_url})" if t2_url else f"**{t2_name}**"

        score1 = match.get("score1", "0")
        score2 = match.get("score2", "0")
        
        res = f"## {t1_link} `{score1}-{score2}` {t2_link}\n"
        
        maps = details.get("maps", [])
        if maps:
            for i, m in enumerate(maps):
                prefix = "┣" if i < len(maps) - 1 else "┖"
                res += f"{prefix}{m.get('map', 'Unknown')} **{t1_abbr}** `{m.get('score1', '0')}-{m.get('score2', '0')}` **{t2_abbr}**\n"
                
        match_full_url = f"https://www.vlr.gg{match.get('url', '')}"
        res += f"\n-# [{em('link')}試合詳細を見る]({match_full_url})\n"
        return res

    async def generate_live_panel_embed(self, region: str) -> discord.Embed:
        """ライブパネル用のEmbedを動的生成（進行中がない場合は直近結果を表示）"""
        design = get_region_design(region)
        embed = discord.Embed(title=f"{design['emoji']} VCT {region} ライブパネル", color=design["color"])
        
        desc = "*(パネルは1分ごとに自動更新されます)*\n\n"
        
        # 1. 進行中または直近の試合を取得・詳細展開
        live_matches = await self.fetch_and_filter_data("live", region)
        
        if live_matches:
            desc += f"**{em('dot_red')}現在進行中の試合**\n"
            for m in live_matches:
                details = await self.fetch_match_details(m["url"])
                desc += self.format_match_summary(m, details) + "\n"
        else:
            recent_matches = await self.fetch_and_filter_data("results", region)
            if recent_matches:
                desc += f"**{em('flag')}直近の試合結果**\n"
                recent_match = recent_matches[0] # 直近の1試合のみ表示
                details = await self.fetch_match_details(recent_match["url"])
                desc += self.format_match_summary(recent_match, details) + "\n"
            else:
                desc += f"**{em('flag')}直近の試合結果**\n-# データがありません\n\n"

        # 2. 次の予定を取得
        desc += f"**{em('next')}次の予定**\n"
        upcoming_matches = await self.fetch_and_filter_data("upcoming", region)
        if upcoming_matches:
            for m in upcoming_matches[:2]: # 2試合分のみ
                ts_str = f"<t:{m['unix_ts']}:R>" if m.get("unix_ts") else f"{em('clock')}{m.get('time', 'TBA')}"
                t1 = f"**{m.get('team1', 'TBD')}**"
                t2 = f"**{m.get('team2', 'TBD')}**"
                desc += f"-# {ts_str} - {t1} vs {t2}\n"
        else:
            desc += "-# 予定されている試合はありません。\n"
            
        embed.description = desc
        return embed

    def create_match_embed(self, match: Dict, details: Dict = None) -> discord.Embed:
        """通常コマンド用のEmbed生成"""
        if details is None:
            details = {}

        tournament = match.get("tournament", "VCT")
        design = get_region_design(tournament)
        embed = discord.Embed(color=design["color"])
        
        t1_name = match.get("team1", "TBD")
        t2_name = match.get("team2", "TBD")
        t1_abbr = get_team_abbr(t1_name)
        t2_abbr = get_team_abbr(t2_name)

        t1_url = details.get("t1_url")
        t2_url = details.get("t2_url")
        t1_link = f"[{t1_name}](https://www.vlr.gg{t1_url})" if t1_url else f"**{t1_name}**"
        t2_link = f"[{t2_name}](https://www.vlr.gg{t2_url})" if t2_url else f"**{t2_name}**"

        match_event = match.get("match_event", "")
        event_str = f"{match_event} " if match_event else ""
        desc = f"-# {design['emoji']} {event_str}{tournament}\n"
        
        score1 = match.get("score1", "0")
        score2 = match.get("score2", "0")
        time_text = str(match.get("time", "TBA"))

        if score1 == "0" and score2 == "0" and "LIVE" not in time_text:
            desc += f"## {t1_link} vs {t2_link}\n"
            desc += f"{em('clock')}開始予定: {time_text}\n"
        else:
            desc += f"## {t1_link} `{score1}-{score2}` {t2_link}\n"
            maps = details.get("maps", [])
            if maps:
                for i, m in enumerate(maps):
                    prefix = "┣" if i < len(maps) - 1 else "┖"
                    desc += f"{prefix}{m.get('map', 'Unknown')} **{t1_abbr}** `{m.get('score1', '0')}-{m.get('score2', '0')}` **{t2_abbr}**\n"

        match_url = match.get("url", "")
        if match_url:
            match_full_url = f"https://www.vlr.gg{match_url}"
            desc += f"\n### 詳細リンク\n[VLR.ggで試合詳細を見る]({match_full_url})"
        
        embed.description = desc
        return embed

    # ===============================
    # タスクとコマンド
    # ===============================
    async def update_all_live_panels(self):
        try:
            panels = await self.get_all_panels()
            if not panels: return
            
            # リージョンごとのEmbedキャッシュ（API負荷軽減）
            unique_regions = set(region for _, _, region in panels)
            embeds_cache = {}
            for r in unique_regions:
                embeds_cache[r] = await self.generate_live_panel_embed(r)
            
            for channel_id, message_id, region in panels:
                channel = self.bot.get_channel(channel_id)
                if not channel: continue

                try:
                    msg = await channel.fetch_message(message_id)
                    # 永続View (VCTPanelView) を再アタッチして更新
                    await msg.edit(embed=embeds_cache[region], view=VCTPanelView(self))
                except discord.NotFound:
                    await self.remove_panel(message_id)
                except Exception: pass
        except Exception as e:
            print(f"[Panel Updater Error] {e}")

    @tasks.loop(minutes=1)
    async def live_panel_updater(self):
        await self.update_all_live_panels()

    @live_panel_updater.before_loop
    async def before_live_panel(self):
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=5)
    async def auto_result_notifier(self):
        try:
            target_channel_id = 123456789012345678 # ★必要に応じて変更してください
            channel = self.bot.get_channel(target_channel_id)
            if not channel: return

            matches = await self.fetch_scraped_data("results")
            if not matches: return

            latest = matches[0]
            match_url = latest.get("url")
            if not match_url: return
            
            if not self.last_match_url:
                self.last_match_url = match_url
                return

            if match_url != self.last_match_url:
                self.last_match_url = match_url
                details = await self.fetch_match_details(match_url)
                embed = self.create_match_embed(latest, details)
                await channel.send(embed=embed)
        except Exception as e:
            print(f"[Auto Notifier Error] {e}")


    # ===============================
    # スラッシュコマンド
    # ===============================
    vct = app_commands.Group(name="vct", description="VCT関連のコマンド")

    @vct.command(name="results", description="直近の試合結果を表示します")
    @app_commands.describe(region="リージョンを選択してください")
    async def slash_vct_results(self, interaction: discord.Interaction, region: REGION_CHOICES = "All"):
        await interaction.response.defer()
        try:
            matches = await self.fetch_and_filter_data("results", region)
            
            if not matches:
                await interaction.followup.send(f"[{region}] の試合結果が見つかりませんでした。")
                return

            top_matches = matches[:4]
            tasks = [self.fetch_match_details(m["url"]) for m in top_matches]
            details_list = await asyncio.gather(*tasks, return_exceptions=True)

            embeds = []
            for match, detail in zip(top_matches, details_list):
                if isinstance(detail, Exception): detail = {} 
                embeds.append(self.create_match_embed(match, detail))
                
            await interaction.followup.send(content=f"**{region}** の直近の結果です：", embeds=embeds)
        except Exception as e:
            traceback.print_exc()
            await interaction.followup.send(f"{em('cross')}データの処理中にエラーが発生しました。一部のデータが取得できませんでした。\n詳細: `{e}`")

    @vct.command(name="schedule", description="今後の試合スケジュールを表示します")
    @app_commands.describe(region="リージョンを選択してください")
    async def slash_vct_schedule(self, interaction: discord.Interaction, region: REGION_CHOICES = "All"):
        await interaction.response.defer()
        try:
            matches = await self.fetch_and_filter_data("upcoming", region)
            
            if not matches:
                await interaction.followup.send(f"[{region}] の予定されている試合が見つかりませんでした。")
                return

            top_matches = matches[:4]
            embeds = [self.create_match_embed(m, {}) for m in top_matches]
            await interaction.followup.send(content=f"**{region}** の今後の予定です：", embeds=embeds)
        except Exception as e:
            await interaction.followup.send(f"{em('cross')}エラーが発生しました: `{e}`")

    @vct.command(name="panel", description="指定したリージョンのライブスコアパネルを設置します")
    @app_commands.describe(region="表示するリージョンを必ず選択してください")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def slash_vct_panel(self, interaction: discord.Interaction, region: PANEL_REGION):
        # ユーザーには「成功したこと」だけを非公開で伝え、ログを残さない
        await interaction.response.send_message("ライブパネルを設置しました！", ephemeral=True)
        try:
            # 即座にデータを入れた状態でEmbedを生成
            embed = await self.generate_live_panel_embed(region)
            
            # View(ボタン)にregionを含めず、後からDBで逆引きできるようにして送信
            msg = await interaction.channel.send(embed=embed, view=VCTPanelView(self))
            await self.save_panel(interaction.channel_id, msg.id, region)
        except Exception as e:
            await interaction.followup.send(f"{em('cross')}エラーが発生しました: `{e}`", ephemeral=True)

    @vct.command(name="bracket", description="現在のトーナメント表（ブラケット）を画像で表示します")
    @app_commands.describe(
        region="対象リージョン（URL省略時に自動検索用）", 
        url="VLR.ggのブラケットページのURL（省略時は自動検索）"
    )
    async def slash_vct_bracket(self, interaction: discord.Interaction, region: REGION_CHOICES = "All", url: str = None):
        await interaction.response.defer()
        try:
            target_url = url
            if not target_url:
                headers = {"User-Agent": "Mozilla/5.0"}
                async with aiohttp.ClientSession() as session:
                    async with session.get("https://www.vlr.gg/events", headers=headers) as response:
                        if response.status == 200:
                            html = await response.text()
                            events = await asyncio.to_thread(self.parse_active_events, html, region)
                            if events:
                                target_url = events[0]["url"]
                
                if not target_url:
                    await interaction.followup.send("進行中の大会が見つかりませんでした。VLR.ggのURLを直接指定してください。")
                    return

            safe_url = urllib.parse.quote(target_url, safe=':/')
            image_url = f"https://image.thum.io/get/width/1200/crop/1000/noanimate/{safe_url}"
            
            design = get_region_design(region) if region != "All" else {"color": 0x2ecc71, "emoji": f"{em('trophy')}"}
            embed = discord.Embed(
                title=f"{design['emoji']} {region} トーナメントブラケット", 
                description=f"[VLR.ggで実際のブラケットページを見る]({target_url})", 
                color=design["color"]
            )
            embed.set_image(url=image_url)
            embed.set_footer(text="Powered by thum.io & VLR.gg")
            
            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"{em('cross')}エラーが発生しました: `{e}`")

async def setup(bot: commands.Bot):
    await bot.add_cog(VCTCog(bot))