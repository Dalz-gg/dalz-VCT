import discord
from discord import app_commands
from discord.ext import commands, tasks
import json
import os
import asyncio
import datetime
import traceback
import re
import aiosqlite
from economy import settings
from economy.emojis import e as em, pe, set_emojis

# 保存場所の変更に対応
DB_PATH = "data/valorant_system.db"
MENTION_CONFIG_PATH = "data/mention_config.json"
PANEL_CONFIG_PATH = "data/panel_config.json"
RECRUIT_HISTORY_PATH = "data/recruit_history.json"
EMOJI_CONFIG_PATH = "data/rank_emojis.json"

# VALORANT専用VCを作成するカテゴリーは Web ダッシュボードの「BOTの設定」で変えられる

# 英語のランク名を日本語に変換する辞書
TRANS_JP = {
    "Iron": "アイアン",
    "Bronze": "ブロンズ",
    "Silver": "シルバー",
    "Gold": "ゴールド",
    "Platinum": "プラチナ",
    "Diamond": "ダイヤモンド",
    "Ascendant": "アセンダント",
    "Immortal": "イモータル",
    "Radiant": "レディアント",
    "Unranked": "アンランク"
}

def translate_rank(rank_name):
    if not rank_name:
        return ""
    # "Silver 2" -> ["Silver", "2"]
    parts = rank_name.strip().split(" ")
    tier_eng = parts[0]
    num = parts[1] if len(parts) > 1 else ""
    tier_jp = TRANS_JP.get(tier_eng, tier_eng)
    return f"{tier_jp}{num}"

def get_rank_file_path(rank_name):
    """ランク名から画像ファイルのパスを取得する共通関数"""
    if not rank_name:
        return None
    jp_name = translate_rank(rank_name)
    base_jp = re.sub(r'\s*\d+$', '', jp_name)
    
    search_names = [
        jp_name, 
        base_jp,
        rank_name, 
        rank_name.replace(" ", "")
    ]
    search_names = list(dict.fromkeys(search_names))
    
    for n in search_names:
        p = f"data/rank/{n}.png"
        if os.path.exists(p):
            return p
    return None

class RankRecruit(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.active_recruitments = {} # {message_id: data}
        self.panel_move_lock = asyncio.Lock()
        
        self.mention_config = self.load_json(MENTION_CONFIG_PATH)
        self.recruit_history = self.load_json(RECRUIT_HISTORY_PATH)
        panel_data = self.load_json(PANEL_CONFIG_PATH)
        self.panel_message_id = panel_data.get("message_id")
        self.panel_channel_id = panel_data.get("channel_id")
        
        self.check_loop.start()

    def load_json(self, path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                try: return json.load(f)
                except: return {}
        return {}

    def save_json(self, path, data):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    @tasks.loop(minutes=1)
    async def check_loop(self):
        now = datetime.datetime.now()
        for msg_id, data in list(self.active_recruitments.items()):
            if not data.get("closed") and now - data["created_at"] > datetime.timedelta(hours=1):
                await self.close_recruitment(msg_id, "期限切れ")

            if data.get("closed"):
                if data.get("is_temp_vc"):
                    vc = self.bot.get_channel(data["vc_id"])
                    if vc:
                        if len(vc.members) == 0:
                            try:
                                await vc.delete()
                                del self.active_recruitments[msg_id]
                            except: pass
                else:
                    if msg_id in self.active_recruitments:
                        del self.active_recruitments[msg_id]

    # 変更箇所: 特定のカテゴリー内で "VALORANT" の番号のみをカウントする
    async def get_next_vc_number(self, guild, category=None):
        existing_numbers = set()
        channels = category.voice_channels if category else guild.voice_channels
        for channel in channels:
            match = re.search(r"^VALORANT (\d+)$", channel.name)
            if match: existing_numbers.add(int(match.group(1)))
        num = 1
        while num in existing_numbers: num += 1
        return num

    async def move_setup_panel(self, channel):
        if not self.panel_channel_id or channel.id != self.panel_channel_id: 
            return
            
        async with self.panel_move_lock:
            if self.panel_message_id:
                try:
                    old_msg = await channel.fetch_message(self.panel_message_id)
                    await old_msg.delete()
                except discord.NotFound:
                    pass
                except Exception as e:
                    print(f"パネル削除エラー: {e}")

            embed = discord.Embed(title=None, description=f"# {em('crosshair')}ランク募集\n部屋を作成するか募集中の部屋に参加してランクに挑もう", color=0xff4654)
            
            file1 = None
            if os.path.exists("data/valo.png"):
                file1 = discord.File("data/valo.png", filename="thumb.png")
                embed.set_thumbnail(url="attachment://thumb.png")

            try:
                kwargs = {"embed": embed, "view": StartView(self), "silent": True}
                if file1:
                    kwargs["file"] = file1
                    
                new_msg = await channel.send(**kwargs)
                self.panel_message_id = new_msg.id
                self.save_json(PANEL_CONFIG_PATH, {"message_id": self.panel_message_id, "channel_id": channel.id})
            except Exception as e:
                print(f"パネル送信エラー: {e}")

    async def close_recruitment(self, msg_id, reason, interaction=None, final_embed=None):
        data = self.active_recruitments.get(msg_id)
        if not data or data.get("closed"): return
        data["closed"] = True
        try:
            channel = self.bot.get_channel(data["post_channel_id"])
            if not channel: return
            msg = await channel.fetch_message(msg_id)
            target_embed = final_embed if final_embed else msg.embeds[0]
            
            t_content = target_embed.title if target_embed.title else ""
            d_content = target_embed.description if target_embed.description else ""
            new_title = f"~~{t_content}~~" if t_content else None
            new_desc = f"~~{d_content}~~" if d_content else None
            
            new_embed = discord.Embed(title=new_title, description=new_desc, color=discord.Color.dark_gray())
            
            # 募集主のランク画像を毎回アタッチし直すことで確実なリンクを保証する
            author_rank = data["user_ranks"].get(data["author_id"]) if data and "user_ranks" in data else None
            file_path = get_rank_file_path(author_rank)
            file_objs = [discord.File(file_path, filename="rank.png")] if file_path else []

            if file_path:
                new_embed.set_thumbnail(url="attachment://rank.png")

            if interaction and not interaction.response.is_done():
                await interaction.response.edit_message(embed=new_embed, attachments=file_objs, view=None)
            else:
                await msg.edit(embed=new_embed, attachments=file_objs, view=None)
        except: pass

    @app_commands.command(name="setup_rank_recruit", description="【管理者】ランク募集パネルを設置します")
    @app_commands.default_permissions(administrator=True)
    async def setup_panel(self, interaction: discord.Interaction):
        await interaction.response.send_message("設置を開始します...", ephemeral=True)
        self.panel_channel_id = interaction.channel_id
        await self.move_setup_panel(interaction.channel)
        await interaction.edit_original_response(content="設置完了しました！")

    @app_commands.command(name="setup_mention_roles", description="【管理者】メンション用ロールを設定します（最大10個）")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_mentions(self, interaction: discord.Interaction, name1: str, role1: discord.Role, name2: str=None, role2: discord.Role=None, name3: str=None, role3: discord.Role=None, name4: str=None, role4: discord.Role=None, name5: str=None, role5: discord.Role=None, name6: str=None, role6: discord.Role=None, name7: str=None, role7: discord.Role=None, name8: str=None, role8: discord.Role=None, name9: str=None, role9: discord.Role=None, name10: str=None, role10: discord.Role=None):
        config = {name1: role1.id}
        args = [(name2, role2), (name3, role3), (name4, role4), (name5, role5), (name6, role6), (name7, role7), (name8, role8), (name9, role9), (name10, role10)]
        for name, role in args:
            if name and role: config[name] = role.id
        self.mention_config = config
        self.save_json(MENTION_CONFIG_PATH, config)
        await interaction.response.send_message(f"{em('check')}{len(config)}個のロール設定を保存しました。", ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message):
        if not self.panel_channel_id or message.channel.id != self.panel_channel_id: 
            return
        if message.author.bot or message.content.startswith("/"): 
            return
        await self.move_setup_panel(message.channel)

def get_rank_emoji(cog, rank_name):
    if not rank_name:
        return "❓"
    emojis = cog.load_json(EMOJI_CONFIG_PATH)
    
    # 英語名を日本語に変換 (例: "Silver 2" -> "シルバー2")
    jp_name = translate_rank(rank_name)
    base_jp = re.sub(r'\s*\d+$', '', jp_name) # 数字抜き ("シルバー")
    
    emoji_str = (emojis.get(rank_name) or 
                 emojis.get(jp_name) or 
                 emojis.get(base_jp) or 
                 "")
                 
    if not emoji_str:
        print(f"⚠️ [絵文字設定エラー] ランク '{rank_name}' (変換後: '{jp_name}') の絵文字が見つかりません。")
        
    return emoji_str if emoji_str else f"({rank_name})"

class StartView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        set_emojis(self, start="door")
        self.cog = cog
        self.add_item(discord.ui.Button(label="Twitch", url="https://www.twitch.tv/dalz_01_" , emoji=pe("stream")))

    @discord.ui.button(label="部屋を作成する", style=discord.ButtonStyle.success, custom_id="rank_rec:btn")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        for data in self.cog.active_recruitments.values():
            if data["author_id"] == interaction.user.id and not data.get("closed"):
                return await interaction.response.send_message(f"{em('alert')}すでに募集中です。現在の募集を終了してから新しく作成してください。", ephemeral=True)

        user_rank = None
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                async with db.execute(
                    "SELECT last_rank FROM riot_users WHERE user_id = ? OR user_id = ?", 
                    (interaction.user.id, str(interaction.user.id))
                ) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        user_rank = row[0]
        except Exception as e:
            print(f"⚠️ [DBエラー] {e}")
        
        if not user_rank:
            link = await settings.channel_link(interaction.guild, "rank_register_channel")
            where = f"先に {link} から" if link else "先に"
            return await interaction.response.send_message(f"{em('cross')}ランクデータが見つかりません。{where}ランクを設定（更新）してください。", ephemeral=True)
        
        history = self.cog.recruit_history.get(str(interaction.user.id))
        
        if history:
            embed = discord.Embed(title="前回の募集内容", color=0x4169e1)
            role_mentions = [f"<@&{rid}>" for rid in history.get('role_ids', [])]
            roles_text = " ".join(role_mentions) if role_mentions else "なし"
            
            vc_modes = {"new": "専用VC作成", "current": "現在のVCを使用", "ingame": "ゲーム内VC"}
            vc_text = vc_modes.get(history.get("vc_mode"), "不明")
            res_text = f"{history.get('res_count', 0)}名"
            
            scheduled = history.get("scheduled_time") or "なし"
            summary_text = (
                f"**編成** : {history['formation']}\n"
                f"**VC設定** : {vc_text}\n"
                f"**予約人数** : {res_text}\n"
                f"**開始時間** : {scheduled}\n"
                f"**タイトル** : {history['title'] or 'なし'}\n"
                f"**通知ロール** : {roles_text}"
            )
            
            embed.description = summary_text
            view = HistorySelectionView(self.cog, user_rank, history)
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        else:
            view = VCSelectionView(self.cog, user_rank)
            await interaction.response.send_message("使用するボイスチャンネル（VC）を選択してください", view=view, ephemeral=True)

class HistorySelectionView(discord.ui.View):
    def __init__(self, cog, user_rank, history):
        super().__init__(timeout=60)
        set_emojis(self, reuse="check", new_one="edit")
        self.cog, self.user_rank, self.history = cog, user_rank, history

    @discord.ui.button(label="この内容で募集", style=discord.ButtonStyle.success)
    async def reuse(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        
        await create_recruitment(
            cog=self.cog,
            interaction=interaction,
            max_p=self.history["max_p"],
            form=self.history["formation"],
            user_rank=self.user_rank,
            title=self.history["title"],
            role_ids=self.history["role_ids"],
            parent_interaction=interaction,
            vc_mode=self.history.get("vc_mode", "new"),
            res_count=self.history.get("res_count", 0),
            scheduled_time=self.history.get("scheduled_time")
        )

    @discord.ui.button(label="新しく作成", style=discord.ButtonStyle.secondary)
    async def new_one(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = VCSelectionView(self.cog, self.user_rank)
        await interaction.response.edit_message(content="使用するボイスチャンネル（VC）を選択してください", embed=None, view=view)

class VCSelectionView(discord.ui.View):
    def __init__(self, cog, user_rank):
        super().__init__(timeout=60)
        set_emojis(self, new_vc="plus", current_vc="speaker", ingame_vc="gamepad")
        self.cog, self.user_rank = cog, user_rank

    @discord.ui.button(label="部屋を作成（専用VC）", style=discord.ButtonStyle.secondary)
    async def new_vc(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = FormationView(self.cog, self.user_rank, "new")
        await interaction.response.edit_message(content="編成を選択してください", view=view)

    @discord.ui.button(label="現在のVCを使用", style=discord.ButtonStyle.secondary)
    async def current_vc(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.voice:
            return await interaction.response.send_message(f"{em('cross')}VCに参加した状態で選択してください。", ephemeral=True)
        view = FormationView(self.cog, self.user_rank, "current")
        await interaction.response.edit_message(content="編成を選択してください", view=view)

    @discord.ui.button(label="ゲーム内VC", style=discord.ButtonStyle.secondary)
    async def ingame_vc(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = FormationView(self.cog, self.user_rank, "ingame")
        await interaction.response.edit_message(content="編成を選択してください", view=view)

class MentionRoleSelect(discord.ui.Select):
    def __init__(self, cog):
        options = []
        for name, role_id in cog.mention_config.items():
            options.append(discord.SelectOption(label=name, value=str(role_id)))
        if not options: options.append(discord.SelectOption(label="設定なし", value="none"))
        super().__init__(placeholder="通知するロールを選択（複数可・スキップ可）", min_values=0, max_values=len(options), options=options)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()

class MentionRoleView(discord.ui.View):
    def __init__(self, cog, max_p, form, user_rank, parent_interaction, vc_mode, res_count):
        super().__init__(timeout=60)
        self.cog, self.max_p, self.form, self.user_rank, self.parent_interaction, self.vc_mode, self.res_count = cog, max_p, form, user_rank, parent_interaction, vc_mode, res_count
        self.select = MentionRoleSelect(cog)
        self.add_item(self.select)

    @discord.ui.button(label="決定して次へ", style=discord.ButtonStyle.primary)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        selected_role_ids = [val for val in self.select.values if val != "none"]
        modal = DetailModal(self.cog, self.max_p, self.form, self.user_rank, self.parent_interaction, selected_role_ids, self.vc_mode, self.res_count)
        await interaction.response.send_modal(modal)

class FormationView(discord.ui.View):
    def __init__(self, cog, user_rank, vc_mode):
        super().__init__(timeout=60)
        self.cog, self.user_rank, self.vc_mode = cog, user_rank, vc_mode

    async def proceed(self, interaction, max_p, form):
        if max_p in [3, 5]:
            modal = ReservationModal(self.cog, max_p, form, self.user_rank, interaction, self.vc_mode)
            await interaction.response.send_modal(modal)
        else:
            view = MentionRoleView(self.cog, max_p, form, self.user_rank, interaction, self.vc_mode, 0)
            await interaction.response.edit_message(content=f"**{form}** を選択中：通知するロールを選んでください", view=view)

    @discord.ui.button(label="デュオ (2人)", style=discord.ButtonStyle.success)
    async def duo(self, i, b): await self.proceed(i, 2, "デュオ")
    @discord.ui.button(label="トリオ (3人)", style=discord.ButtonStyle.success)
    async def trio(self, i, b): await self.proceed(i, 3, "トリオ")
    @discord.ui.button(label="フルパ (5人)", style=discord.ButtonStyle.success)
    async def full(self, i, b): await self.proceed(i, 5, "フルパ")

class ReservationModal(discord.ui.Modal, title="予約メンバーの入力"):
    res_in = discord.ui.TextInput(label="すでにいるメンバー数（自分を除く）", placeholder="いない場合は0。トリオ最大1、フルパ最大3", default="0", min_length=1, max_length=1)
    def __init__(self, cog, max_p, form, user_rank, parent_interaction, vc_mode):
        super().__init__()
        self.cog, self.max_p, self.form, self.user_rank, self.parent_interaction, self.vc_mode = cog, max_p, form, user_rank, parent_interaction, vc_mode

    async def on_submit(self, interaction: discord.Interaction):
        try:
            res_count = int(self.res_in.value)
            if self.max_p == 3 and res_count > 1:
                return await interaction.response.send_message(f"{em('cross')}トリオの場合、自分以外の予約人数は最大1名までです。", ephemeral=True)
            if self.max_p == 5 and res_count > 3:
                return await interaction.response.send_message(f"{em('cross')}フルパの場合、自分以外の予約人数は最大3名までです。", ephemeral=True)
            if res_count < 0:
                return await interaction.response.send_message(f"{em('cross')}正しい人数を入力してください。", ephemeral=True)
        except ValueError:
            return await interaction.response.send_message(f"{em('cross')}数値を入力してください。", ephemeral=True)
            
        view = MentionRoleView(self.cog, self.max_p, self.form, self.user_rank, interaction, self.vc_mode, res_count)
        await interaction.response.send_message(f"**{self.form} (予約:{res_count}名)** を選択中：通知するロールを選んでください", view=view, ephemeral=True)

async def create_recruitment(cog, interaction, max_p, form, user_rank, title, role_ids, parent_interaction, vc_mode, res_count, scheduled_time=None):
    guild = interaction.guild
    vc_link = ""
    vc_id = None
    is_temp_vc = False

    # 変更箇所: カテゴリの取得とVALORANT専用の連番VCの作成
    if vc_mode == "new":
        category = await settings.channel(guild, "valo_vc_category")
        vc_num = await cog.get_next_vc_number(guild, category)
        vc = await guild.create_voice_channel(
            name=f"VALORANT {vc_num}", 
            category=category,
            overwrites={
                guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=False), 
                interaction.user: discord.PermissionOverwrite(view_channel=True, connect=True), 
                guild.me: discord.PermissionOverwrite(view_channel=True, connect=True)
            }
        )
        vc_id = vc.id
        vc_link = f"https://discord.com/channels/{guild.id}/{vc.id}"
        is_temp_vc = True
        try:
            await vc.send(f"{interaction.user.mention} 募集を開始しました！")
        except: pass
    elif vc_mode == "current":
        if interaction.user.voice:
            vc = interaction.user.voice.channel
            vc_id = vc.id
            vc_link = f"https://discord.com/channels/{guild.id}/{vc.id}"
    elif vc_mode == "ingame":
        vc_link = "（ゲーム内VCを使用）"

    # --- 画像パス検索 ---
    file_path = get_rank_file_path(user_rank)
    if not file_path:
        print(f"⚠️ [画像エラー] ランク '{user_rank}' の画像が見つかりませんでした。")
    # ------------------

    cog.recruit_history[str(interaction.user.id)] = {
        "formation": form, 
        "max_p": max_p, 
        "title": title, 
        "role_ids": role_ids,
        "vc_mode": vc_mode,
        "res_count": res_count,
        "scheduled_time": scheduled_time
    }
    cog.save_json(RECRUIT_HISTORY_PATH, cog.recruit_history)

    participants = [interaction.user.id]
    for _ in range(res_count):
        participants.append("reserved")

    rank_emoji = get_rank_emoji(cog, user_rank)
    p_lines = [f"- {interaction.user.mention} {rank_emoji}"]
    for _ in range(res_count):
        p_lines.append("- 予約済")

    embed = discord.Embed(title=title, color=0x4169e1)
    link_disp = f"\n\n{vc_link}" if vc_mode != "ingame" else ""
    schedule_disp = f"\n**開始時間** : {scheduled_time}" if scheduled_time else ""
    embed.description = f"# [ {len(participants)} / {max_p} ] {form}\n\n" + schedule_disp + "\n\n**【参加者】**\n" + "\n".join(p_lines) + link_disp
    
    if file_path:
        embed.set_thumbnail(url="attachment://rank.png")
        
    mention_str = " ".join([f"<@&{rid}>" for rid in role_ids]) if role_ids else ""

    msg = None
    try:
        file_obj = discord.File(file_path, filename="rank.png") if file_path else None
        msg = await interaction.channel.send(
            content=mention_str if mention_str else None,
            embed=embed,
            file=file_obj,
            view=ControlView(cog)
        )
    except Exception as e:
        print(f"⚠️ [募集投稿エラー] {e}")
        traceback.print_exc()
        
    if not msg:
        try:
            await parent_interaction.followup.send(f"{em('cross')}募集内容の投稿に失敗しました。Botのメッセージ送信権限などを確認してください。", ephemeral=True)
        except:
            pass
        return

    cog.active_recruitments[msg.id] = {
        "author_id": interaction.user.id, 
        "participants": participants, 
        "max_players": max_p, 
        "formation_name": form, 
        "vc_id": vc_id, 
        "created_at": datetime.datetime.now(), 
        "post_channel_id": interaction.channel_id, 
        "user_ranks": {interaction.user.id: user_rank}, 
        "vc_link": vc_link if vc_mode != "ingame" else "",
        "scheduled_time": scheduled_time,
        "is_temp_vc": is_temp_vc
    }
    
    await cog.move_setup_panel(interaction.channel)
    
    try: await parent_interaction.delete_original_response()
    except: pass
    
    confirm_msg = f"{em('check')}募集を開始しました！" + (f"\n{vc_link}" if vc_mode != "ingame" else "")
    try: await interaction.user.send(confirm_msg)
    except: pass

class DetailModal(discord.ui.Modal, title="募集タイトルの入力"):
    title_in = discord.ui.TextInput(label="タイトル", placeholder="記入なしでもOK", required=False)
    time_in = discord.ui.TextInput(label="開始時間", placeholder="例: 18:30 または 2026-04-17 18:30（任意）", required=False, max_length=32)
    def __init__(self, cog, max_players, formation_name, user_rank, parent_interaction, role_ids, vc_mode, res_count):
        super().__init__()
        self.cog, self.max_p, self.form, self.rank, self.parent_interaction, self.role_ids, self.vc_mode, self.res_count = cog, max_players, formation_name, user_rank, parent_interaction, role_ids, vc_mode, res_count

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        scheduled_time = self.time_in.value.strip()
        if scheduled_time:
            parsed = None
            for fmt in ("%Y-%m-%d %H:%M", "%H:%M"):
                try:
                    parsed = datetime.datetime.strptime(scheduled_time, fmt).strftime(fmt)
                    break
                except ValueError:
                    continue
            if not parsed:
                return await interaction.followup.send(f"{em('cross')}開始時間は `HH:MM` または `YYYY-MM-DD HH:MM` の形式で指定してください。", ephemeral=True)
            scheduled_time = parsed
        else:
            scheduled_time = None
        await create_recruitment(
            cog=self.cog,
            interaction=interaction,
            max_p=self.max_p,
            form=self.form,
            user_rank=self.rank,
            title=self.title_in.value or None,
            role_ids=self.role_ids,
            parent_interaction=self.parent_interaction,
            vc_mode=self.vc_mode,
            res_count=self.res_count,
            scheduled_time=scheduled_time
        )

class ControlView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="参加する", style=discord.ButtonStyle.success, custom_id="rank_rec:join")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = self.cog.active_recruitments.get(interaction.message.id)
        if not data or data.get("closed"):
            return await interaction.response.send_message(f"{em('cross')}この募集はすでに終了しているか、Botの再起動によりデータがリセットされました。", ephemeral=True)
            
        if interaction.user.id in data["participants"]: return await interaction.response.send_message("既に参加しています。", ephemeral=True)
        if len(data["participants"]) >= data["max_players"]: return await interaction.response.send_message("満員です。", ephemeral=True)
        
        user_rank = None
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                async with db.execute(
                    "SELECT last_rank FROM riot_users WHERE user_id = ? OR user_id = ?", 
                    (interaction.user.id, str(interaction.user.id))
                ) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        user_rank = row[0]
        except Exception as e:
            print(f"⚠️ [DBエラー] {e}")
        
        if not user_rank:
            link = await settings.channel_link(interaction.guild, "rank_register_channel")
            where = f"先に {link} から" if link else "先に"
            return await interaction.response.send_message(f"{em('cross')}ランクデータが見つかりません。{where}ランクを設定（更新）してください。", ephemeral=True)

        data["participants"].append(interaction.user.id)
        data["user_ranks"][interaction.user.id] = user_rank
        
        if data["vc_id"]:
            vc = self.cog.bot.get_channel(data["vc_id"])
            if vc:
                await vc.set_permissions(interaction.user, view_channel=True, connect=True)
                await vc.send(f"{interaction.user.mention} さんが参加しました！")
        
        try:
            if data["vc_link"]:
                await interaction.user.send(f"{em('check')}参加しました！\n{data['vc_link']}")
        except: pass
        
        old_embed = interaction.message.embeds[0]
        p_lines = []
        for uid in data["participants"]:
            if uid == "reserved":
                p_lines.append("- 予約済")
            else:
                p_lines.append(f"- <@{uid}> {get_rank_emoji(self.cog, data['user_ranks'].get(uid))}")
        
        p_list = "\n".join(p_lines)
        updated_embed = discord.Embed(title=old_embed.title, color=old_embed.color)
        schedule_disp = f"\n**開始時間** : {data.get('scheduled_time')}" if data.get('scheduled_time') else ""
        link_disp = f"\n\n{data['vc_link']}" if data['vc_link'] else ""
        updated_embed.description = f"# [ {len(data['participants'])} / {data['max_players']} ] {data['formation_name']}\n\n" + schedule_disp + "\n\n**【参加者】**\n" + p_list + link_disp
        
        # 募集主のランク画像を毎回確実にアタッチし直す
        author_rank = data["user_ranks"].get(data["author_id"]) if data else None
        file_path = get_rank_file_path(author_rank)
        file_objs = [discord.File(file_path, filename="rank.png")] if file_path else []

        if file_path:
            updated_embed.set_thumbnail(url="attachment://rank.png")
        
        if len(data["participants"]) >= data["max_players"]: 
            await self.cog.close_recruitment(interaction.message.id, "満員", interaction=interaction, final_embed=updated_embed)
        else: 
            # 修正箇所: 常にファイルオブジェクトを再添付してサムネを維持しつつメッセージを更新
            await interaction.response.edit_message(embed=updated_embed, attachments=file_objs)

    @discord.ui.button(label="取り消す", style=discord.ButtonStyle.danger, custom_id="rank_rec:cancel")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = self.cog.active_recruitments.get(interaction.message.id)
        if not data:
            return await interaction.response.send_message(f"{em('cross')}募集データが見つかりません（Botの再起動によりデータがリセットされた可能性があります）。", ephemeral=True)
        if interaction.user.id != data["author_id"]: 
            return await interaction.response.send_message("募集主のみ可能です。", ephemeral=True)
        await self.cog.close_recruitment(interaction.message.id, "取り消し", interaction=interaction)

async def setup(bot):
    cog = RankRecruit(bot)
    await bot.add_cog(cog)
    bot.add_view(StartView(cog))
    bot.add_view(ControlView(cog))