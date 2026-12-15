import discord
from discord import app_commands
from discord.ext import commands, tasks
import aiosqlite
import os
import time
import re
from economy import settings
from economy.emojis import e as em

DB_PATH = "data/recruit_system.db"
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "recruit_system.db")

# 専用VCのカテゴリー（game_vc_category）と不具合報告先（bug_report_channel）は Web ダッシュボードの「BOTの設定」で変えられる

# ----------------- DB操作・UIヘルパー -----------------
async def get_recruit_data(msg_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM active_recruits WHERE msg_id = ?", (msg_id,)) as cursor:
            return await cursor.fetchone()

async def get_recruit_members(msg_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM recruit_members WHERE msg_id = ?", (msg_id,)) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]

def build_recruit_embed(data, members: list[int]):
    """ご指定のフォーマットに沿って1つのEmbed(Description)を構築します"""
    # 辞書型にも対応させるための処理
    data_dict = dict(data) if not isinstance(data, dict) else data
    
    color = discord.Color.green() if data_dict['status'] == 0 else discord.Color.red()
    status_text = "〖募集中〗" if data_dict['status'] == 0 else "〖募集終了〗"
    
    desc = f"# {status_text} {data_dict['game_name']}\n\n"
    
    # タグの表示（存在する場合）
    if data_dict.get('tags'):
        tags_formatted = " ".join([f"`{t}`" for t in data_dict['tags'].split(",") if t.strip()])
        if tags_formatted:
            desc += f"- **タグ** : {tags_formatted}\n"
            
    desc += f"- **募集内容** : {data_dict['content']}\n"
    desc += f"- **募集人数** : @{data_dict['max_capacity']}\n"
    
    # 募集時間を「あと〇分」表記に変更 (59秒を追加して実質的な切り上げ処理とし、0分でのズレを解消)
    if data_dict['status'] == 0 and data_dict.get('expire_at'):
        remaining_minutes = max(0, int((data_dict['expire_at'] - time.time() + 59) / 60))
        desc += f"- **募集時間** : あと `{remaining_minutes}` 分\n"
    elif data_dict.get('expire_at'):
        desc += f"- **募集時間** : 終了\n"
        
    desc += f"- **VC** : {data_dict['vc_url']}\n\n"
    
    desc += f"- **参加者 ({len(members)}人)**\n"
    for user_id in members:
        desc += f"<@{user_id}> \n"
        
    desc += "\n-# 下のボタンから参加・辞退ができます"
    
    embed = discord.Embed(description=desc, color=color)
    embed.set_author(name=data_dict['author_name'], icon_url=data_dict['author_icon'])
    return embed

# ----------------- 募集用のUI -----------------
class ExtendModal(discord.ui.Modal, title="募集時間の延長"):
    extend_min = discord.ui.TextInput(label="延長時間 (分)", placeholder="例: 30", default="30", max_length=10)
    
    def __init__(self, cog, msg_id):
        super().__init__()
        self.cog = cog
        self.msg_id = msg_id
        
    async def on_submit(self, interaction: discord.Interaction):
        try:
            ext_val = int(self.extend_min.value)
            if ext_val <= 0:
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(f"{em('cross')}正しい数値を入力してください。", ephemeral=True)
            
        data = await get_recruit_data(self.msg_id)
        if not data or data['status'] != 0:
            return await interaction.response.send_message(f"{em('cross')}募集は既に終了しているか見つかりません。", ephemeral=True)
        
        # 延長後の時間を計算
        new_expire = int(max(time.time(), data['expire_at'])) + (ext_val * 60)
        
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE active_recruits SET expire_at = ? WHERE msg_id = ?", (new_expire, self.msg_id))
            await db.commit()
        
        # 情報を再取得してEmbedを更新
        data = await get_recruit_data(self.msg_id)
        members = await get_recruit_members(self.msg_id)
        embed = build_recruit_embed(data, members)
        
        await interaction.response.edit_message(embed=embed)
        await interaction.followup.send(f"{em('check')}募集時間を `{ext_val}` 分延長しました。", ephemeral=True)

class RecruitActionView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="参加する", style=discord.ButtonStyle.primary, custom_id="recruit_act:join")
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        msg_id = interaction.message.id
        data = await get_recruit_data(msg_id)
        if not data or data['status'] != 0:
            return await interaction.response.send_message(f"{em('cross')}この募集はすでに終了しているか、見つかりません。", ephemeral=True)
            
        members = await get_recruit_members(msg_id)
        if interaction.user.id in members:
            return await interaction.response.send_message(f"{em('cross')}すでに参加しています！", ephemeral=True)
            
        if len(members) >= data['max_capacity'] + 1: # 募集主を含むので+1
            return await interaction.response.send_message(f"{em('cross')}満員です！", ephemeral=True)
            
        await interaction.response.defer()
        
        # VCの取得と権限付与＆通知
        vc = interaction.guild.get_channel(data['vc_id'])
        if vc:
            if data['is_dedicated']:
                await vc.set_permissions(interaction.user, connect=True)
            try:
                # 募集チャンネルではなく、VCのテキストチャットにのみメンションを送信
                await vc.send(f"{interaction.user.mention} さんが募集に参加しました！")
            except Exception as e:
                pass
                
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("INSERT INTO recruit_members (msg_id, user_id) VALUES (?, ?)", (msg_id, interaction.user.id))
            await db.commit()
            
        members.append(interaction.user.id)
        embed = build_recruit_embed(data, members)
        await interaction.message.edit(embed=embed)

        # 満員になったら自動で締切る
        if len(members) >= data['max_capacity'] + 1:
            await self.cog.close_recruit(interaction.message, data, members, reason="満員")

    @discord.ui.button(label="辞退する", style=discord.ButtonStyle.secondary, custom_id="recruit_act:leave")
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        msg_id = interaction.message.id
        data = await get_recruit_data(msg_id)
        if not data or data['status'] != 0:
            return await interaction.response.send_message(f"{em('cross')}この募集は終了しています。", ephemeral=True)
            
        if interaction.user.id == data['author_id']:
            return await interaction.response.send_message(f"{em('cross')}募集主は辞退できません。「募集〆切」を押してください。", ephemeral=True)
            
        members = await get_recruit_members(msg_id)
        if interaction.user.id not in members:
            return await interaction.response.send_message(f"{em('cross')}参加していません。", ephemeral=True)
            
        await interaction.response.defer()
        
        # 専用VCの権限剥奪
        if data['is_dedicated']:
            vc = interaction.guild.get_channel(data['vc_id'])
            if vc:
                await vc.set_permissions(interaction.user, overwrite=None)
                
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("DELETE FROM recruit_members WHERE msg_id = ? AND user_id = ?", (msg_id, interaction.user.id))
            await db.commit()
            
        members.remove(interaction.user.id)
        embed = build_recruit_embed(data, members)
        await interaction.message.edit(embed=embed)
        # 通知は出さない

    @discord.ui.button(label="延長", style=discord.ButtonStyle.secondary, custom_id="recruit_act:extend")
    async def extend_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        msg_id = interaction.message.id
        data = await get_recruit_data(msg_id)
        if not data or data['status'] != 0:
            return await interaction.response.send_message(f"{em('cross')}この募集は終了しています。", ephemeral=True)
            
        if interaction.user.id != data['author_id'] and not interaction.permissions.administrator:
            return await interaction.response.send_message(f"{em('cross')}募集主のみ延長可能です。", ephemeral=True)
            
        await interaction.response.send_modal(ExtendModal(self.cog, msg_id))

    @discord.ui.button(label="募集〆切", style=discord.ButtonStyle.danger, custom_id="recruit_act:close")
    async def close_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        msg_id = interaction.message.id
        data = await get_recruit_data(msg_id)
        if not data or data['status'] != 0:
            return await interaction.response.send_message(f"{em('cross')}すでに終了しています。", ephemeral=True)
            
        if interaction.user.id != data['author_id'] and not interaction.permissions.administrator:
            return await interaction.response.send_message(f"{em('cross')}募集主のみ〆切可能です。", ephemeral=True)
            
        await interaction.response.defer()
        members = await get_recruit_members(msg_id)
        await self.cog.close_recruit(interaction.message, data, members, reason="手動操作")
        # 通知は出さない

class BugReportModal(discord.ui.Modal, title="不具合報告"):
    content = discord.ui.TextInput(label="報告内容", style=discord.TextStyle.paragraph, placeholder="不具合の詳細を入力してください", required=True)
    async def on_submit(self, interaction: discord.Interaction):
        ch = await settings.channel(interaction.guild, "bug_report_channel")
        if ch:
            await ch.send(f"{em('alert')}**【不具合報告】** by {interaction.user.mention}\n{self.content.value}")
        await interaction.response.send_message(f"{em('check')}運営に報告を送信しました。ありがとうございます！", ephemeral=True)

class RecruitModal(discord.ui.Modal):
    def __init__(self, vc_type: str, cog):
        super().__init__(title="ゲーム募集の作成")
        self.vc_type = vc_type
        self.cog = cog

        self.game_name = discord.ui.TextInput(label="プレイするゲーム", placeholder="例: VALORANT", max_length=50)
        self.tags_input = discord.ui.TextInput(label="タグ (最大5つ・空白区切り)", placeholder="例: FPS エンジョイ PC", required=False, max_length=50)
        self.content = discord.ui.TextInput(label="募集内容・条件", style=discord.TextStyle.paragraph, placeholder="例: 気軽にスイフト", max_length=200)
        self.capacity = discord.ui.TextInput(label="募集人数 (数字のみ)", placeholder="例: 4", max_length=10)
        self.recruit_duration = discord.ui.TextInput(label="募集時間 (分)", placeholder="例: 60", default="60", required=False, max_length=10)
        
        self.add_item(self.game_name)
        self.add_item(self.tags_input)
        self.add_item(self.content)
        self.add_item(self.capacity)
        self.add_item(self.recruit_duration)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        
        match = re.search(r'\d+', self.capacity.value)
        max_capacity = int(match.group()) if match else 4

        # 募集時間のパース (デフォルト60分)
        duration_str = self.recruit_duration.value
        try:
            duration_minutes = int(duration_str)
            if duration_minutes <= 0:
                duration_minutes = 60
        except ValueError:
            duration_minutes = 60

        expire_at = int(time.time()) + (duration_minutes * 60)
        
        # 入力された空白区切りのタグをカンマ区切りに変換
        tags_list = self.tags_input.value.split()
        tags_str = ",".join(tags_list[:5]) # 最大5つまで

        vc = None
        is_dedicated = 0
        if self.vc_type == "current":
            vc = interaction.user.voice.channel
        else:
            category = await settings.channel(interaction.guild, "game_vc_category")
            if not category:
                return await interaction.followup.send(f"{em('cross')}専用VC作成用のカテゴリーが見つかりません。", ephemeral=True)
            
            overwrites = {
                interaction.guild.default_role: discord.PermissionOverwrite(connect=False, view_channel=True),
                interaction.user: discord.PermissionOverwrite(connect=True)
            }
            
            # カテゴリー内の「ゲーム募集 N」の数字を収集し、一番若い空き番号を取得
            existing_nums = set()
            for ch in category.voice_channels:
                match = re.search(r'ゲーム募集\s+(\d+)', ch.name)
                if match:
                    existing_nums.add(int(match.group(1)))
            
            vc_count = 1
            while vc_count in existing_nums:
                vc_count += 1
            
            vc = await interaction.guild.create_voice_channel(
                name=f"ゲーム募集 {vc_count}",
                category=category,
                overwrites=overwrites
            )
            is_dedicated = 1
            
        vc_url = f"https://discord.com/channels/{interaction.guild.id}/{vc.id}"

        data = {
            'status': 0,
            'game_name': self.game_name.value,
            'content': self.content.value,
            'max_capacity': max_capacity,
            'comment': "", # 項目を削ったため空に
            'vc_url': vc_url,
            'author_name': interaction.user.display_name,
            'author_icon': interaction.user.display_avatar.url,
            'tags': tags_str,
            'expire_at': expire_at
        }
        
        members = [interaction.user.id]
        embed = build_recruit_embed(data, members)
        
        msg = await interaction.channel.send(embed=embed, view=RecruitActionView(self.cog))

        # --- スレッド作成とWebhookによるメッセージ送信処理 ---
        try:
            thread = await msg.create_thread(name="💬チャット")  # スレッド名にはカスタム絵文字を使えない
            webhooks = await interaction.channel.webhooks()
            webhook = discord.utils.get(webhooks, name="RecruitChatBot")
            
            if not webhook:
                webhook = await interaction.channel.create_webhook(name="RecruitChatBot")
                
            wh_embed = discord.Embed(
                description=f"募集主は {interaction.user.mention} です。何かあればメンションして質問しよう！",
                color=0x2b2d31
            )
            
            await webhook.send(
                embed=wh_embed,
                username=interaction.user.display_name,
                avatar_url=interaction.user.display_avatar.url,
                thread=thread
            )
        except Exception as e:
            print(f"スレッド/Webhook処理エラー: {e}")
        # ----------------------------------------------------
        
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute('''
                INSERT INTO active_recruits (msg_id, channel_id, author_id, vc_id, is_dedicated, max_capacity, game_name, content, play_time, comment, vc_url, author_name, author_icon, created_at, status, tags, expire_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            ''', (msg.id, interaction.channel.id, interaction.user.id, vc.id, is_dedicated, max_capacity, data['game_name'], data['content'], "", data['comment'], vc_url, data['author_name'], data['author_icon'], int(time.time()), data['tags'], data['expire_at']))
            
            await db.execute("INSERT INTO recruit_members (msg_id, user_id) VALUES (?, ?)", (msg.id, interaction.user.id))
            await db.commit()

        await interaction.followup.send(f"{em('check')}募集を作成しました！", ephemeral=True)
        await self.cog.refresh_panel(interaction.channel)

class VCSelectView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=60)
        self.cog = cog
        
        self.btn_current = discord.ui.Button(label="現在のVCを利用", style=discord.ButtonStyle.primary, row=1)
        self.btn_current.callback = self.current_vc
        self.add_item(self.btn_current)
        
        self.btn_dedicated = discord.ui.Button(label="専用VCを作成", style=discord.ButtonStyle.success, row=1)
        self.btn_dedicated.callback = self.dedicated_vc
        self.add_item(self.btn_dedicated)
        
    async def current_vc(self, interaction: discord.Interaction):
        if not interaction.user.voice or not interaction.user.voice.channel:
            return await interaction.response.send_message(f"{em('cross')}現在VCに接続していません。先にVCに入ってからやり直してください。", ephemeral=True)
        await interaction.response.send_modal(RecruitModal("current", self.cog))
        
    async def dedicated_vc(self, interaction: discord.Interaction):
        await interaction.response.send_modal(RecruitModal("dedicated", self.cog))

class RecruitPanelView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    # 絵文字なし、ラベルのみのボタン
    @discord.ui.button(label="部屋を作成", style=discord.ButtonStyle.success, custom_id="recruit_panel:start")
    async def start_recruit(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("利用するVCを選択してください：", view=VCSelectView(self.cog), ephemeral=True)

    @discord.ui.button(label="不具合報告", style=discord.ButtonStyle.secondary, custom_id="recruit_panel:bug")
    async def bug_report(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BugReportModal())

# ----------------- 本体処理 -----------------
class RecruitmentSystem(commands.Cog, name="RecruitmentSystem"):
    def __init__(self, bot):
        self.bot = bot
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        
    async def cog_load(self):
        await self.init_db()
        self.bot.add_view(RecruitPanelView(self))
        self.bot.add_view(RecruitActionView(self))
        self.auto_monitor_loop.start()
        
    async def cog_unload(self):
        self.auto_monitor_loop.cancel()

    async def init_db(self):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute('''
                CREATE TABLE IF NOT EXISTS recruit_channels (
                    channel_id INTEGER PRIMARY KEY,
                    panel_msg_id INTEGER
                )
            ''')
            await db.execute('''
                CREATE TABLE IF NOT EXISTS active_recruits (
                    msg_id INTEGER PRIMARY KEY,
                    channel_id INTEGER,
                    author_id INTEGER,
                    vc_id INTEGER,
                    is_dedicated INTEGER,
                    max_capacity INTEGER,
                    game_name TEXT,
                    content TEXT,
                    play_time TEXT,
                    comment TEXT,
                    vc_url TEXT,
                    author_name TEXT,
                    author_icon TEXT,
                    created_at INTEGER,
                    status INTEGER
                )
            ''')
            
            # --- DBマイグレーション（カラム追加処理） ---
            async with db.execute("PRAGMA table_info(active_recruits)") as cursor:
                columns = [col[1] for col in await cursor.fetchall()]
                
            if "tags" not in columns:
                await db.execute("ALTER TABLE active_recruits ADD COLUMN tags TEXT DEFAULT ''")
            if "expire_at" not in columns:
                await db.execute("ALTER TABLE active_recruits ADD COLUMN expire_at INTEGER DEFAULT 0")
            
            await db.execute('''
                CREATE TABLE IF NOT EXISTS recruit_members (
                    msg_id INTEGER,
                    user_id INTEGER,
                    PRIMARY KEY (msg_id, user_id)
                )
            ''')
            await db.commit()

    async def refresh_panel(self, channel: discord.TextChannel):
        """パネルを最新化（一番下に移動）"""
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT panel_msg_id FROM recruit_channels WHERE channel_id = ?", (channel.id,)) as cursor:
                row = await cursor.fetchone()
                
        if not row: return
        
        try:
            old_msg = await channel.fetch_message(row[0])
            await old_msg.delete()
        except:
            pass

        embed = discord.Embed(
            description=f"# {em('gamepad')}総合ゲーム募集パネル\n部屋を作成するか募集中の部屋に参加してゲーム仲間を見つけよう！", 
            color=0xffffff # 白に変更
        )
        try:
            new_msg = await channel.send(embed=embed, view=RecruitPanelView(self), silent=True)
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute("UPDATE recruit_channels SET panel_msg_id = ? WHERE channel_id = ?", (new_msg.id, channel.id))
                await db.commit()
        except:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot: return
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT panel_msg_id FROM recruit_channels WHERE channel_id = ?", (message.channel.id,)) as cursor:
                row = await cursor.fetchone()
        if row:
            await self.refresh_panel(message.channel)

    async def close_recruit(self, message: discord.Message, data: dict, members: list, reason: str = ""):
        """募集を締め切る処理"""
        # DBのステータス更新
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE active_recruits SET status = 1 WHERE msg_id = ?", (message.id,))
            await db.commit()
            
        data_dict = dict(data)
        data_dict['status'] = 1
        embed = build_recruit_embed(data_dict, members)
        
        # ボタンの無効化
        view = RecruitActionView(self)
        for child in view.children:
            child.disabled = True
            
        try:
            await message.edit(embed=embed, view=view)
            # 終了通知チャットも出さない
        except: pass

    @tasks.loop(minutes=1)
    async def auto_monitor_loop(self):
        """募集時間の自動締切・更新 ＆ 専用VCの自動削除監視ループ"""
        now = int(time.time())
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            
            # 1. 進行中(status=0)の募集を取得し、時間経過判定 ＆ 残り時間の表示更新
            async with db.execute("SELECT * FROM active_recruits WHERE status = 0") as cursor:
                active_recruits = await cursor.fetchall()
                
            for data in active_recruits:
                channel = self.bot.get_channel(data['channel_id'])
                if channel:
                    try:
                        msg = await channel.fetch_message(data['msg_id'])
                        members = await get_recruit_members(data['msg_id'])
                        
                        expire_at = data['expire_at']
                        # 締切判定
                        if (expire_at > 0 and now >= expire_at) or (expire_at == 0 and now - data['created_at'] >= 3600):
                            await self.close_recruit(msg, dict(data), members, reason="時間超過")
                        else:
                            # 締切でない場合は残り時間を再計算してメッセージを更新
                            updated_embed = build_recruit_embed(dict(data), members)
                            await msg.edit(embed=updated_embed)
                    except: 
                        pass
                    
            # 2. 締め切り済みの専用VCで、人がいなくなったら削除 (status: 1->終了, 2->VC削除済)
            async with db.execute("SELECT msg_id, vc_id FROM active_recruits WHERE status = 1 AND is_dedicated = 1") as cursor:
                closed_dedicated = await cursor.fetchall()
                
            for row in closed_dedicated:
                vc = self.bot.get_channel(row['vc_id'])
                if vc:
                    if len(vc.members) == 0:
                        try:
                            await vc.delete(reason="募集終了に伴う自動削除")
                        except: pass
                        await db.execute("UPDATE active_recruits SET status = 2 WHERE msg_id = ?", (row['msg_id'],))
                        await db.commit()
                else:
                    await db.execute("UPDATE active_recruits SET status = 2 WHERE msg_id = ?", (row['msg_id'],))
                    await db.commit()

    @auto_monitor_loop.before_loop
    async def before_monitor(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="setup_recruit", description="【管理者】このチャンネルにゲーム募集パネルを設置します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_recruit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(
            description=f"# {em('gamepad')}総合ゲーム募集パネル\n部屋を作成するか募集中の部屋に参加してゲーム仲間を見つけよう！", 
            color=0xffffff # 白に変更
        )
        msg = await interaction.channel.send(embed=embed, view=RecruitPanelView(self))
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("INSERT OR REPLACE INTO recruit_channels (channel_id, panel_msg_id) VALUES (?, ?)", (interaction.channel.id, msg.id))
            await db.commit()
        await interaction.followup.send(f"{em('check')}募集パネルを設置しました。")

async def setup(bot):
    await bot.add_cog(RecruitmentSystem(bot))