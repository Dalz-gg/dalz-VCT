import discord
from discord import app_commands
from discord.ext import commands, tasks
import json
import os
import asyncio
import time
import traceback
import re
import aiosqlite
from economy import settings
from economy.emojis import e as em, set_emojis

# 保存場所・パスの設定
CONFIG_PATH = "data/valo_full_config.json"
ACTIVE_RECRUITS_PATH = "data/valo_full_active.json" # 募集データ保存用（永続化対応）

# ランクシステム用パス
DB_PATH = "data/valorant_system.db"
EMOJI_CONFIG_PATH = "data/rank_emojis.json"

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
    parts = rank_name.strip().split(" ")
    tier_eng = parts[0]
    num = parts[1] if len(parts) > 1 else ""
    tier_jp = TRANS_JP.get(tier_eng, tier_eng)
    return f"{tier_jp}{num}"

class ValoFullRecruit(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.active_recruitments = {} # {message_id: data}
        self.panel_move_lock = asyncio.Lock()
        
        config_data = self.load_json(CONFIG_PATH)
        self.panel_message_id = config_data.get("message_id")
        self.panel_channel_id = config_data.get("channel_id")

    async def cog_load(self):
        # 永続化データの読み込みとViewの再登録
        self.load_active_recruits()
        self.bot.add_view(ValoFullStartView(self))
        self.bot.add_view(ValoFullControlView(self))
        self.check_loop.start()

    async def cog_unload(self):
        self.check_loop.cancel()

    def load_json(self, path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                try: return json.load(f)
                except: return {}
        return {}

    def save_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    def load_active_recruits(self):
        data = self.load_json(ACTIVE_RECRUITS_PATH)
        self.active_recruitments = {}
        for k, v in data.items():
            self.active_recruitments[int(k)] = v

    def save_active_recruits(self):
        self.save_json(ACTIVE_RECRUITS_PATH, self.active_recruitments)

    # --- 前回のDBとJSONからランク絵文字を取得する処理 ---
    async def get_user_rank_emoji(self, user_id: int) -> str:
        try:
            user_rank = None
            # データベースから last_rank を取得
            if os.path.exists(DB_PATH):
                async with aiosqlite.connect(DB_PATH) as db:
                    async with db.execute(
                        "SELECT last_rank FROM riot_users WHERE user_id = ? OR user_id = ?", 
                        (user_id, str(user_id))
                    ) as cursor:
                        row = await cursor.fetchone()
                        if row:
                            user_rank = row[0]

            if not user_rank:
                return ""

            # JSONファイルから絵文字を取得
            emojis = self.load_json(EMOJI_CONFIG_PATH)
            jp_name = translate_rank(user_rank)
            base_jp = re.sub(r'\s*\d+$', '', jp_name) # 数字抜き
            
            emoji_str = (emojis.get(user_rank) or 
                         emojis.get(jp_name) or 
                         emojis.get(base_jp) or 
                         "")
            
            return emoji_str
        except Exception as e:
            print(f"ランク絵文字取得エラー: {e}")
            return ""
    # ----------------------------------------------------

    async def build_description(self, data):
        participants = data["participants"]
        expire_at = data.get("expire_at", time.time() + 3600)
        vc_link = data["vc_link"]

        # 残り時間を計算 (59秒を追加して切り上げ処理)
        remaining_minutes = max(0, int((expire_at - time.time() + 59) / 60))
        
        lines = [
            f"# [ {len(participants)} / 5 ] フルパ\n", 
            f"- **募集時間** : あと `{remaining_minutes}` 分",
            f"- **VC** : {vc_link}\n", 
            "**【参加者】**"
        ]
        
        for i in range(5):
            if i < len(participants):
                uid = participants[i]
                # ユーザーのランク絵文字を取得して付与
                rank_emoji = await self.get_user_rank_emoji(uid)
                emoji_str = f" {rank_emoji}" if rank_emoji else ""
                lines.append(f"- <@{uid}>{emoji_str}")
            else:
                lines.append("- 空き")
                
        return "\n".join(lines)

    @tasks.loop(minutes=1)
    async def check_loop(self):
        now = time.time()
        changed = False
        
        for msg_id, data in list(self.active_recruitments.items()):
            if data.get("closed"):
                if msg_id in self.active_recruitments:
                    del self.active_recruitments[msg_id]
                    changed = True
                continue

            # 期限切れチェック
            if now >= data["expire_at"]:
                await self.close_recruitment(msg_id, "時間超過")
                changed = True
            else:
                # 残り時間の表示を更新
                channel = self.bot.get_channel(data["post_channel_id"])
                if channel:
                    try:
                        msg = await channel.fetch_message(msg_id)
                        embed = msg.embeds[0]
                        embed.description = await self.build_description(data)
                        await msg.edit(embed=embed)
                    except: pass
                    
        # データに削除等の変更があれば保存
        if changed:
            self.save_active_recruits()

    @check_loop.before_loop
    async def before_check_loop(self):
        await self.bot.wait_until_ready()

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
                    print(f"Valoフルパパネル削除エラー: {e}")

            rank_link = await settings.channel_link(channel.guild, "rank_register_channel")
            embed = discord.Embed(
                description=f"# {em('bolt')}フルパ募集\nVCに接続した状態でボタンを押してフルパ募集を開始しよう！"
                + (f"\n{rank_link} からランク登録しておきましょう。" if rank_link else ""), 
                color=0xff4654
            )
            
            try:
                new_msg = await channel.send(embed=embed, view=ValoFullStartView(self), silent=True)
                self.panel_message_id = new_msg.id
                self.save_json(CONFIG_PATH, {"message_id": self.panel_message_id, "channel_id": channel.id})
            except Exception as e:
                print(f"Valoフルパパネル送信エラー: {e}")

    async def close_recruitment(self, msg_id, reason, interaction=None, final_embed=None):
        data = self.active_recruitments.get(msg_id)
        if not data or data.get("closed"): return
        
        data["closed"] = True
        self.save_active_recruits() # 状態を保存
        
        try:
            channel = self.bot.get_channel(data["post_channel_id"])
            if not channel: return
            msg = await channel.fetch_message(msg_id)
            target_embed = final_embed if final_embed else msg.embeds[0]
            
            new_embed = discord.Embed(
                title="~~" + (target_embed.title or "") + "~~", 
                description="~~" + (target_embed.description or "") + "~~", 
                color=discord.Color.dark_gray()
            )

            # ボタンを無効化して更新
            view = ValoFullControlView(self)
            for child in view.children:
                child.disabled = True

            if interaction and not interaction.response.is_done():
                await interaction.response.edit_message(embed=new_embed, view=view)
            else:
                await msg.edit(embed=new_embed, view=view)
        except: pass

    @app_commands.command(name="setup_valo_full", description="【管理者】ワンクリック版VALORANTフルパ募集パネルを設置します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_panel(self, interaction: discord.Interaction):
        await interaction.response.send_message("フルパ募集パネルを設置します...", ephemeral=True)
        self.panel_channel_id = interaction.channel_id
        await self.move_setup_panel(interaction.channel)
        await interaction.edit_original_response(content="設置完了しました！")

    @commands.Cog.listener()
    async def on_message(self, message):
        if not self.panel_channel_id or message.channel.id != self.panel_channel_id: 
            return
        if message.author.bot or message.content.startswith("/"): 
            return
        await self.move_setup_panel(message.channel)

    # --- 参加ボタンを押さずにVCに入った人を検知する処理 ---
    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot: return
        if before.channel == after.channel: return
        if not after.channel: return

        for msg_id, data in self.active_recruitments.items():
            if data.get("closed"): continue
            
            # 入室したVCが募集中のVCと一致した場合
            if data.get("vc_id") == after.channel.id:
                if member.id not in data["participants"]:
                    try:
                        view = VCJoinPromptView(self, msg_id, member.id)
                        # ボイスチャンネルに紐づくテキストチャットへ送信
                        await after.channel.send(
                            f"{member.mention} フルパ募集に参加しますか？", 
                            view=view,
                            delete_after=60 # 60秒で質問メッセージは自動消去
                        )
                    except Exception as e:
                        print(f"VC内プロンプト送信エラー: {e}")
                break


class VCJoinPromptView(discord.ui.View):
    def __init__(self, cog, msg_id, target_user_id):
        super().__init__(timeout=60) # プロンプトは一時的なので永続化しない
        self.cog = cog
        self.msg_id = msg_id
        self.target_user_id = target_user_id

    @discord.ui.button(label="参加する", style=discord.ButtonStyle.success)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.target_user_id:
            return await interaction.response.send_message(f"{em('cross')}このボタンは対象ユーザーのみ押せます。", ephemeral=True)
            
        data = self.cog.active_recruitments.get(self.msg_id)
        if not data or data.get("closed"):
            return await interaction.response.send_message(f"{em('cross')}この募集はすでに終了しています。", ephemeral=True)
            
        if interaction.user.id in data["participants"]:
            await interaction.message.delete()
            return await interaction.response.send_message(f"{em('check')}既に参加しています。", ephemeral=True)
            
        if len(data["participants"]) >= data["max_players"]:
            await interaction.message.delete()
            return await interaction.response.send_message(f"{em('cross')}満員です。", ephemeral=True)

        # 参加処理
        data["participants"].append(interaction.user.id)
        self.cog.save_active_recruits() # データ保存
        
        # 募集Embedの更新
        updated_embed = discord.Embed(title="VALORANT フルパ募集", color=0xff4654)
        updated_embed.description = await self.cog.build_description(data)
        
        try:
            channel = self.cog.bot.get_channel(data["post_channel_id"])
            if channel:
                msg = await channel.fetch_message(self.msg_id)
                if len(data["participants"]) >= data["max_players"]:
                    await self.cog.close_recruitment(self.msg_id, "満員", final_embed=updated_embed)
                else:
                    await msg.edit(embed=updated_embed)
        except: pass

        await interaction.response.send_message(f"{em('check')}募集に参加しました！", ephemeral=True)
        await interaction.message.delete()

    @discord.ui.button(label="参加しない", style=discord.ButtonStyle.secondary)
    async def decline_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.target_user_id:
            return await interaction.response.send_message(f"{em('cross')}このボタンは対象ユーザーのみ押せます。", ephemeral=True)
        await interaction.response.send_message("参加を見送りました。", ephemeral=True)
        await interaction.message.delete()


class ValoFullTimeModal(discord.ui.Modal, title="募集時間の設定"):
    duration = discord.ui.TextInput(label="募集時間 (分)", default="60", max_length=10)

    def __init__(self, cog, selected_users):
        super().__init__()
        self.cog = cog
        self.selected_users = selected_users # 初期参加者のIDリスト

    async def on_submit(self, interaction: discord.Interaction):
        # VCに入っているかの最終確認
        if not interaction.user.voice or not interaction.user.voice.channel:
            return await interaction.response.send_message(f"{em('cross')}現在VCに接続していません。先にVCに入ってからやり直してください。", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        
        try:
            duration_minutes = int(self.duration.value)
            if duration_minutes <= 0: duration_minutes = 60
        except ValueError:
            duration_minutes = 60

        guild = interaction.guild
        vc = interaction.user.voice.channel
        vc_id = vc.id
        vc_link = f"https://discord.com/channels/{guild.id}/{vc.id}"

        # 参加者の組み立て (重複排除)
        participants = [interaction.user.id]
        for uid in self.selected_users:
            if uid != interaction.user.id and uid not in participants:
                participants.append(uid)
                if len(participants) >= 5:
                    break

        expire_at = time.time() + (duration_minutes * 60)

        data = {
            "author_id": interaction.user.id, 
            "participants": participants, 
            "max_players": 5, 
            "vc_id": vc_id, 
            "created_at": time.time(), 
            "post_channel_id": interaction.channel_id, 
            "vc_link": vc_link,
            "expire_at": expire_at
        }

        embed = discord.Embed(title="VALORANT フルパ募集", color=0xff4654)
        embed.description = await self.cog.build_description(data)

        # メンションをつけて募集メッセージを送信
        fullparty_role_id = await settings.get_id(interaction.guild.id, "fullparty_role")
        msg = await interaction.channel.send(content=f"<@&{fullparty_role_id}>" if fullparty_role_id else None, embed=embed, view=ValoFullControlView(self.cog))
        
        # 保存
        self.cog.active_recruitments[msg.id] = data
        self.cog.save_active_recruits()
        
        await self.cog.move_setup_panel(interaction.channel)
        await interaction.followup.send(f"{em('check')}フルパ募集を開始しました！\n{vc_link}", ephemeral=True)


class ValoFullSetupView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=60) # 初期設定画面は永続化不要
        self.cog = cog
        self.selected_users = []

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="すでにいるメンバーを選択 (任意)", min_values=0, max_values=4)
    async def select_users(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        self.selected_users = [user.id for user in select.values]
        await interaction.response.defer()

    @discord.ui.button(label="時間設定へ進む", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ValoFullTimeModal(self.cog, self.selected_users))


class ValoFullStartView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None) # 永続化
        set_emojis(self, start="bolt")
        self.cog = cog

    @discord.ui.button(label="フルパを募集する", style=discord.ButtonStyle.success, custom_id="valo_full:start")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        # VCに接続しているかのチェック
        if not interaction.user.voice or not interaction.user.voice.channel:
            return await interaction.response.send_message(f"{em('cross')}現在VCに接続していません。先にVCに入ってからやり直してください。", ephemeral=True)

        # 進行中の募集がないかチェック
        for data in self.cog.active_recruitments.values():
            if data["author_id"] == interaction.user.id and not data.get("closed"):
                return await interaction.response.send_message(f"{em('alert')}すでに募集を作成しています。現在の募集を終了してから新しく作成してください。", ephemeral=True)

        await interaction.response.send_message(
            "初期メンバーを選択できます（スキップ可）。\n選択が完了したら「時間設定へ進む」を押してください。", 
            view=ValoFullSetupView(self.cog), 
            ephemeral=True
        )


class ValoFullControlView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None) # 永続化
        self.cog = cog

    @discord.ui.button(label="参加する", style=discord.ButtonStyle.primary, custom_id="valo_full:join")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = self.cog.active_recruitments.get(interaction.message.id)
        if not data or data.get("closed"):
            return await interaction.response.send_message(f"{em('cross')}この募集はすでに終了しています。", ephemeral=True)
            
        if interaction.user.id in data["participants"]: 
            return await interaction.response.send_message(f"{em('cross')}既に参加しています。", ephemeral=True)
        if len(data["participants"]) >= data["max_players"]: 
            return await interaction.response.send_message(f"{em('cross')}満員です。", ephemeral=True)

        data["participants"].append(interaction.user.id)
        self.cog.save_active_recruits() # データ保存
        
        try:
            if data["vc_link"]:
                await interaction.user.send(f"{em('check')}フルパ募集に参加しました！\n{data['vc_link']}")
        except: pass
        
        # Embedの更新
        updated_embed = discord.Embed(title="VALORANT フルパ募集", color=0xff4654)
        updated_embed.description = await self.cog.build_description(data)
        
        if len(data["participants"]) >= data["max_players"]: 
            await self.cog.close_recruitment(interaction.message.id, "満員", interaction=interaction, final_embed=updated_embed)
        else: 
            await interaction.response.edit_message(embed=updated_embed)

    @discord.ui.button(label="辞退する", style=discord.ButtonStyle.secondary, custom_id="valo_full:leave")
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = self.cog.active_recruitments.get(interaction.message.id)
        if not data or data.get("closed"):
            return await interaction.response.send_message(f"{em('cross')}この募集はすでに終了しています。", ephemeral=True)
            
        if interaction.user.id not in data["participants"]: 
            return await interaction.response.send_message(f"{em('cross')}参加していません。", ephemeral=True)
            
        if interaction.user.id == data["author_id"]:
            return await interaction.response.send_message(f"{em('cross')}募集主は辞退できません。「募集〆切」を押してください。", ephemeral=True)

        data["participants"].remove(interaction.user.id)
        self.cog.save_active_recruits() # データ保存
        
        # Embedの更新
        updated_embed = discord.Embed(title="VALORANT フルパ募集", color=0xff4654)
        updated_embed.description = await self.cog.build_description(data)
        await interaction.response.edit_message(embed=updated_embed)

    @discord.ui.button(label="募集〆切", style=discord.ButtonStyle.danger, custom_id="valo_full:cancel")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = self.cog.active_recruitments.get(interaction.message.id)
        if not data:
            return await interaction.response.send_message(f"{em('cross')}募集データが見つかりません。", ephemeral=True)
        if interaction.user.id != data["author_id"] and not interaction.user.guild_permissions.administrator: 
            return await interaction.response.send_message(f"{em('cross')}募集主のみ可能です。", ephemeral=True)
            
        await self.cog.close_recruitment(interaction.message.id, "手動〆切", interaction=interaction)

async def setup(bot):
    await bot.add_cog(ValoFullRecruit(bot))