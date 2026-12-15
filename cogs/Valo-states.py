import discord
from discord import app_commands
from discord.ext import commands
import aiohttp
import aiosqlite
import asyncio
import os
from economy import features, reply, settings
from economy.emojis import e as em, pe, set_emojis

# --- 設定 ---
DB_PATH = "data/valorant_system.db"
API_KEY = os.getenv("HENRIK_API_KEY", "")  # .env に書く

# ランクロールは Web ダッシュボードの「BOTの設定」で変えられる（economy/settings.py の RANK_KEYS）

# --- アカウント連携用モーダル ---
class RiotLinkModal(discord.ui.Modal, title="Riotアカウント連携"):
    riot_id = discord.ui.TextInput(
        label="Riot ID (名前#タグ)",
        placeholder="例: Name#1234",
        min_length=3,
        max_length=30,
        required=True
    )

    def __init__(self, cog):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction):
        if "#" not in self.riot_id.value:
            return await interaction.response.send_message(f"{em('cross')}`名前#タグ` の形式で入力してください。", ephemeral=True)
        
        name, tag = self.riot_id.value.split("#", 1)
        
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS riot_users (
                    user_id INTEGER PRIMARY KEY,
                    name TEXT,
                    tag TEXT,
                    last_rank TEXT
                )
            """)
            # 【修正】REPLACEでランクが消えないよう、名前とタグだけを更新・挿入する
            await db.execute(
                """
                INSERT INTO riot_users (user_id, name, tag) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET name = excluded.name, tag = excluded.tag
                """,
                (interaction.user.id, name, tag)
            )
            await db.commit()
        
        await interaction.response.send_message(f"{em('check')}`{name}#{tag}` を登録しました！\nパネルのボタンから戦績やランクを確認できます。", ephemeral=True)
# --- モード選択用のプルダウンメニュー ---
class ModeSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="すべてのモード", value="all", emoji=pe("globe")),
            discord.SelectOption(label="コンペティティブ", value="competitive", emoji=pe("trophy")),
            discord.SelectOption(label="アンレート", value="unrated", emoji=pe("gamepad")),
            discord.SelectOption(label="スイフトプレイ", value="swiftplay", emoji=pe("bolt")),
            discord.SelectOption(label="デスマッチ", value="deathmatch", emoji=pe("crosshair"))
        ]
        super().__init__(placeholder="表示するモードを切り替える", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        self.view.mode = self.values[0] if self.values[0] != "all" else None
        self.view.current_page = 0
        await self.view.fetch_matches()
        self.view.update_buttons()
        await interaction.edit_original_response(embed=self.view.generate_embed(), view=self.view)

# --- ステータス表示用のView (20試合・4ページ対応) ---
class ValoStatusView(discord.ui.View):
    def __init__(self, target_user, name, tag, mode=None):
        super().__init__(timeout=120)
        set_emojis(self, prev_btn="prev", next_btn="next")
        self.target_user = target_user
        self.name = name
        self.tag = tag
        self.mode = mode
        self.current_page = 0
        self.matches_data = []
        self.mmr_changes = {}
        self.add_item(ModeSelect())

    async def fetch_matches(self):
        matches_url = f"https://api.henrikdev.xyz/valorant/v3/matches/ap/{self.name}/{self.tag}?size=20"
        if self.mode:
            matches_url += f"&mode={self.mode}"
        
        mmr_url = f"https://api.henrikdev.xyz/valorant/v1/mmr-history/ap/{self.name}/{self.tag}"
        headers = {"Authorization": API_KEY}
        
        async with aiohttp.ClientSession() as session:
            results = await asyncio.gather(
                session.get(matches_url, headers=headers),
                session.get(mmr_url, headers=headers),
                return_exceptions=True
            )
            res_m, res_mmr = results
            
            if not isinstance(res_m, Exception) and res_m.status == 200:
                self.matches_data = (await res_m.json()).get("data", [])
            else:
                self.matches_data = []

            self.mmr_changes = {}
            if not isinstance(res_mmr, Exception) and res_mmr.status == 200:
                mmr_data = await res_mmr.json()
                for item in mmr_data.get("data", []):
                    m_id = item.get("match_id")
                    if m_id:
                        self.mmr_changes[m_id] = item.get("mmr_change_to_last_game", 0)

    def generate_embed(self):
        # 表示中のモードは `` で囲むので、絵文字はその外に出す
        mode_icon, mode_name = {"competitive": ("trophy", "コンペティティブ"), "unrated": ("gamepad", "アンレート"),
                                "swiftplay": ("bolt", "スイフトプレイ"), "deathmatch": ("crosshair", "デスマッチ")}.get(self.mode, ("globe", "すべてのモード"))
        mode_label = f"{em(mode_icon)}`{mode_name}`"
        desc = f"## {em('chart')}{self.name}#{self.tag} の戦績\n**表示中:** {mode_label}\n\n"

        if not self.matches_data:
            desc += "```\n対象の試合データが見つかりませんでした。\n```"
            return discord.Embed(description=desc, color=discord.Color.blue())

        start = self.current_page * 5
        page_matches = self.matches_data[start : start + 5]

        mode_tags = {"Competitive": "〈ランク〉", "Unrated": "〈アンレ〉", "Swiftplay": "〈スイフト〉", "Deathmatch": "〈デスマ〉", "Spike Rush": "〈スパラ〉", "Team Deathmatch": "〈チーデス〉"}

        for i, match in enumerate(page_matches, 1):
            meta = match.get("metadata", {})
            players = match.get("players", {}).get("all_players", [])
            me = next((p for p in players if p.get("name").lower() == self.name.lower() and p.get("tag").lower() == self.tag.lower()), None)
            
            if me:
                m_id = meta.get("matchid")
                agent = me.get("character", "Unknown")
                st = me.get("stats", {})
                k, d, a = st.get("kills", 0), st.get("deaths", 0), st.get("assists", 0)
                rounds = meta.get("rounds_played", 1)
                acs = round(st.get("score", 0) / rounds) if rounds > 0 else 0
                g_mode = meta.get("mode", "Unknown")
                map_n = meta.get("map", "Unknown")
                
                tag = f" {mode_tags.get(g_mode, f'〈{g_mode}〉')}" if not self.mode else ""
                rr_txt = ""
                if g_mode == "Competitive" and m_id in self.mmr_changes:
                    c = self.mmr_changes[m_id]
                    rr_txt = f" [{'+' if c > 0 else ''}{c}]"

                if g_mode == "Deathmatch":
                    desc += f"__**{start + i}.{em('crosshair')}デスマッチ | {map_n}**__\n"
                else:
                    team = me.get("team", "").lower()
                    t_info = match.get("teams", {}).get(team, {})
                    win = f"{em('dot_green')}勝利" if t_info.get("has_won") else f"{em('dot_red')}敗北"
                    score = f"[{t_info.get('rounds_won', 0)}-{t_info.get('rounds_lost', 0)}]"
                    desc += f"__**{start + i}.{win}** **`{score}`** **| {map_n}{tag}{rr_txt}**__\n"
                
                desc += f"-# └**`{agent}`** | **`{k}/{d}/{a}`** | ACS : **`{acs}`**\n\n"

        max_pg = (len(self.matches_data) - 1) // 5 if self.matches_data else 0
        desc += f"-# {em('list')}ページ {self.current_page + 1} / {max_pg + 1}"
        embed = discord.Embed(description=desc, color=discord.Color.blue())
        embed.set_thumbnail(url=self.target_user.display_avatar.url)
        return embed

    @discord.ui.button(label="前の5件", style=discord.ButtonStyle.secondary, row=1)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    @discord.ui.button(label="次の5件", style=discord.ButtonStyle.secondary, row=1)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    def update_buttons(self):
        max_pg = (len(self.matches_data) - 1) // 5 if self.matches_data else 0
        self.prev_btn.disabled = (self.current_page <= 0)
        self.next_btn.disabled = (self.current_page >= max_pg)

# --- 総合ポータルパネル ---
class ValoPortalView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        set_emojis(self, btn_link="link", btn_status="chart", btn_rank="trophy")
        self.cog = cog

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "valorant")

    @discord.ui.button(label="ID登録・変更", style=discord.ButtonStyle.secondary, custom_id="portal:link")
    async def btn_link(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RiotLinkModal(self.cog))

    @discord.ui.button(label="戦績履歴", style=discord.ButtonStyle.primary, custom_id="portal:status")
    async def btn_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.handle_valo_status(interaction, user=interaction.user, ephemeral=True)

    @discord.ui.button(label="ランク詳細", style=discord.ButtonStyle.success, custom_id="portal:rank")
    async def btn_rank(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.handle_valo_rank(interaction, user=interaction.user, ephemeral=True)

# --- コマンド Cog ---
class ValoStats(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_riot_id(self, user_id):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("CREATE TABLE IF NOT EXISTS riot_users (user_id INTEGER PRIMARY KEY, name TEXT, tag TEXT, last_rank TEXT)")
            async with db.execute("SELECT name, tag FROM riot_users WHERE user_id = ?", (user_id,)) as cursor:
                return await cursor.fetchone()

    @app_commands.command(name="send_valo_portal", description="【管理者】VALORANT総合ポータルを設置します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def send_portal(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title=f"**{em('shield')}VALORANT 総合ポータル**",
            description="各種戦績やランクをワンタップで確認できます！\n\n※最初に「ID登録・変更」を行ってください。",
            color=0xFF4654
        )
        await interaction.channel.send(embed=embed, view=ValoPortalView(self))
        await interaction.response.send_message(f"{em('check')}ポータルを設置しました。", ephemeral=True)

    @staticmethod
    def no_id_text(interaction, user) -> str:
        if user.id != interaction.user.id:
            return f"{em('cross')}{user.display_name} さんはVALORANTのIDを登録していません。"
        return f"{em('cross')}VALORANTのIDが登録されていません。VALORANTポータルの「ID登録・変更」から先に登録してください。"

    async def handle_valo_status(self, interaction, mode=None, user=None, ephemeral=True):
        info = await self.get_riot_id(user.id)
        if not info:
            return await reply.error(interaction, self.no_id_text(interaction, user))
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=ephemeral)
        view = ValoStatusView(user, info[0], info[1], mode)
        await view.fetch_matches()
        view.update_buttons()
        await interaction.followup.send(embed=view.generate_embed(), view=view, ephemeral=ephemeral)

    async def handle_valo_rank(self, interaction, user=None, ephemeral=True):
        info = await self.get_riot_id(user.id)
        if not info:
            return await reply.error(interaction, self.no_id_text(interaction, user))
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=ephemeral)
            
        name, tag = info
        headers = {"Authorization": API_KEY}
        
        async with aiohttp.ClientSession() as session:
            res_mmr = await session.get(f"https://api.henrikdev.xyz/valorant/v1/mmr/ap/{name}/{tag}", headers=headers)
            res_hist = await session.get(f"https://api.henrikdev.xyz/valorant/v1/mmr-history/ap/{name}/{tag}", headers=headers)
            res_match = await session.get(f"https://api.henrikdev.xyz/valorant/v3/matches/ap/{name}/{tag}?size=20", headers=headers)
            
            if res_mmr.status != 200:
                return await reply.error(interaction, f"{em('cross')}ランクを取得できませんでした。少し時間をおいて試してください。")
                
            mmr_data = (await res_mmr.json()).get("data", {})
            rank_full = mmr_data.get("currenttierpatched", "Unranked")
            rr = mmr_data.get("ranking_in_tier", 0)

            # --- 【追加】取得したランクをデータベースに自動保存する ---
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE riot_users SET last_rank = ? WHERE user_id = ?",
                    (rank_full, user.id)
                )
                await db.commit()            # ----------------------------------------------------

            rank_parts = rank_full.split(" ")
            tier_eng = rank_parts[0] # 例: "Platinum"
            num = rank_parts[1] if len(rank_parts) > 1 else ""
            
            # --- ロール付与ロジック ---
            if interaction.guild:
                member = interaction.guild.get_member(user.id)
                if member:
                    try:
                        role_to_add = None
                        roles_to_remove = []
                        
                        for tier, key in settings.RANK_KEYS.items():
                            role = await settings.role(interaction.guild, key)
                            if role:
                                if tier == tier_eng:
                                    role_to_add = role
                                else:
                                    roles_to_remove.append(role)
                        
                        if roles_to_remove:
                            await member.remove_roles(*roles_to_remove)
                        if role_to_add:
                            await member.add_roles(role_to_add)
                    except Exception as e:
                        print(f"ロール付与エラー: {e}")

            trans_jp = {"Iron": "アイアン", "Bronze": "ブロンズ", "Silver": "シルバー", "Gold": "ゴールド", "Platinum": "プラチナ", "Diamond": "ダイヤモンド", "Ascendant": "アセンダント", "Immortal": "イモータル", "Radiant": "レディアント", "Unranked": "アンランク"}
            jp_tier = trans_jp.get(tier_eng, "アンランク")
            filepath = f"data/rank/{jp_tier}{num}.png"

            filled = int((rr / 100) * 15)
            bar = "█" * filled + "░" * (15 - filled)
            desc = f"## {em('trophy')}{rank_full} ─ {rr} RR\n**`{bar}`**\n\n"

            match_list = (await res_match.json()).get("data", [])
            comp = next((m for m in match_list if m.get("metadata", {}).get("mode") == "Competitive"), None)

            if comp:
                meta = comp.get("metadata", {})
                m_id = meta.get("matchid")
                players = comp.get("players", {}).get("all_players", [])
                me = next((p for p in players if p.get("name").lower() == name.lower()), None)
                
                hist_data = (await res_hist.json()).get("data", [])
                h_entry = next((h for h in hist_data if h.get("match_id") == m_id), None)
                diff = h_entry.get("mmr_change_to_last_game", 0) if h_entry else 0
                
                win = "勝利" if comp["teams"][me["team"].lower()]["has_won"] else "敗北"
                score = f"[{comp['teams'][me['team'].lower()]['rounds_won']}-{comp['teams'][me['team'].lower()]['rounds_lost']}]"
                
                desc += f"### {em('prev')}直前のコンペティティブ\n"
                desc += f"__**{em('dot_green') if win == '勝利' else em('dot_red')}{win}** **`{score}`** **| {meta.get('map')} [{'+' if diff > 0 else ''}{diff}]**__\n"
                desc += f"-# └**`{me['character']}`** | **`{me['stats']['kills']}/{me['stats']['deaths']}/{me['stats']['assists']}`** | ACS : **`{round(me['stats']['score']/meta['rounds_played'])}`**"
            else:
                desc += f"### {em('prev')}直前のコンペティティブ\n直近20試合に履歴が見つかりませんでした。"

        embed = discord.Embed(title=f"VALORANT ランク情報 : {name}#{tag}", description=desc, color=0xFFAA00)
        
        if os.path.exists(filepath):
            file = discord.File(filepath, filename="rank_icon.png")
            embed.set_thumbnail(url="attachment://rank_icon.png")
            await interaction.followup.send(embed=embed, file=file, ephemeral=ephemeral)
        else:
            embed.set_thumbnail(url=user.display_avatar.url)
            await interaction.followup.send(embed=embed, ephemeral=ephemeral)

    @app_commands.command(name="valo-status", description="直近の試合履歴を表示します")
    async def valo_status(self, interaction, user: discord.Member = None):
        await self.handle_valo_status(interaction, user=user or interaction.user, ephemeral=False)

    @app_commands.command(name="valo-rank", description="ランク情報の表示")
    async def valo_rank(self, interaction, user: discord.Member = None):
        await self.handle_valo_rank(interaction, user=user or interaction.user, ephemeral=False)

async def setup(bot):
    cog = ValoStats(bot)
    await bot.add_cog(cog)
    bot.add_view(ValoPortalView(cog))