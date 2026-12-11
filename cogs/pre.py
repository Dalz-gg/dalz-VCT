import discord
from discord import app_commands
from discord.ext import commands, tasks
import json
import os
import math
import datetime

from economy import config
from economy.db import EconomyDB
from economy.emojis import e as em

# --- 設定 ---
DATA_DIR = "data"
PREDICTION_DATA_PATH = os.path.join(DATA_DIR, "prediction_data.json")
POINT_EMOJI = config.POINT_EMOJI

# --- JSON操作ユーティリティ（予想の設定管理用） ---
def load_json(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            try: return json.load(f)
            except: return {}
    return {}

def save_json(path, data):
    if not os.path.exists(DATA_DIR): os.makedirs(DATA_DIR)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

# ===============================
# UIコンポーネント (Modal / View)
# ===============================
class BetModal(discord.ui.Modal):
    def __init__(self, cog, option_idx, option_name):
        super().__init__(title=f"「{option_name}」にベット")
        self.cog = cog
        self.option_idx = option_idx
        self.amount = discord.ui.TextInput(
            label="賭けるポイント量 (10以上)",
            placeholder="例: 100",
            min_length=1,
            max_length=8,
        )
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            amt = int(self.amount.value)
            await self.cog.place_bet(interaction, self.option_idx, amt)
        except ValueError:
            await interaction.response.send_message("数字を半角で入力してください。", ephemeral=True)

class PredictionView(discord.ui.View):
    def __init__(self, cog, opt1, opt2):
        super().__init__(timeout=None)
        self.cog = cog
        self.add_item(discord.ui.Button(label=opt1, style=discord.ButtonStyle.danger, custom_id="pred_opt1"))
        self.add_item(discord.ui.Button(label=opt2, style=discord.ButtonStyle.primary, custom_id="pred_opt2"))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        gid = str(interaction.guild.id)
        data = self.cog.pred_data.get(gid, {})
        p = data.get("current")

        if not p or p["status"] != "open":
            await interaction.response.send_message("この予想は既に締め切られています。", ephemeral=True)
            return False

        cid = interaction.data.get("custom_id")
        if cid == "pred_opt1":
            await interaction.response.send_modal(BetModal(self.cog, "1", p["opt1"]))
        elif cid == "pred_opt2":
            await interaction.response.send_modal(BetModal(self.cog, "2", p["opt2"]))
        return False

# ===============================
# Prediction Cog
# ===============================
class Prediction(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.pred_data = load_json(PREDICTION_DATA_PATH)
        self.check_expiry.start()

    def cog_unload(self):
        self.check_expiry.cancel()

    def save_all_data(self):
        save_json(PREDICTION_DATA_PATH, self.pred_data)

    async def update_embed(self, guild_id: str):
        gid = str(guild_id)
        p = self.pred_data.get(gid, {}).get("current")
        if not p: return

        bets = p["bets"]
        total1 = sum(b["amount"] for b in bets.values() if b["opt"] == "1")
        total2 = sum(b["amount"] for b in bets.values() if b["opt"] == "2")
        total_pool = total1 + total2

        odds1 = f"{total_pool / total1:.2f}x" if total1 > 0 else "---"
        odds2 = f"{total_pool / total2:.2f}x" if total2 > 0 else "---"

        length = 14
        if total_pool == 0:
            bar1 = bar2 = "░" * length
            p1 = p2 = 0
        else:
            p1 = round((total1 / total_pool) * 100)
            p2 = 100 - p1
            fill1 = round(length * (p1 / 100))
            fill2 = round(length * (p2 / 100))
            bar1 = "█" * fill1 + "░" * (length - fill1)
            bar2 = "█" * fill2 + "░" * (length - fill2)

        status_text = "【受付中】" if p["status"] == "open" else "【集計中...】"
        color = 0x9b59b6 if p["status"] == "open" else 0x7f8c8d

        embed = discord.Embed(title=f"{em('predict')}予想 {status_text}", description=f"### {p['title']}", color=color)
        embed.add_field(name=f"{em('dot_red')}{p['opt1']} ({p1}%)", value=f"`{bar1}`\nオッズ: **{odds1}**\n合計: {POINT_EMOJI} {total1}", inline=True)
        embed.add_field(name=f"{em('dot_blue')}{p['opt2']} ({p2}%)", value=f"`{bar2}`\nオッズ: **{odds2}**\n合計: {POINT_EMOJI} {total2}", inline=True)
        
        now = datetime.datetime.now()
        scheduled_dt = datetime.datetime.fromisoformat(p["scheduled_time"])
        remaining_delta = scheduled_dt - now
        remaining_minutes = max(0, int(remaining_delta.total_seconds() / 60))
        footer = f"参加: {len(bets)}人 | 総額: {total_pool}"
        if p["status"] == "open":
            scheduled_display = p["scheduled_time"].replace('T', ' ')
            footer += f" | 開始: {scheduled_display} | 残り {remaining_minutes}分"
        embed.set_footer(text=footer)

        try:
            channel = self.bot.get_channel(p["channel_id"])
            msg = await channel.fetch_message(p["message_id"])
            view = PredictionView(self, p["opt1"], p["opt2"]) if p["status"] == "open" else None
            await msg.edit(embed=embed, view=view)
        except: pass

    @tasks.loop(minutes=1)
    async def check_expiry(self):
        now = datetime.datetime.now()
        for gid, data in self.pred_data.items():
            p = data.get("current")
            if p and p["status"] == "open":
                scheduled_dt = datetime.datetime.fromisoformat(p["scheduled_time"])
                if now >= scheduled_dt:
                    p["status"] = "waiting"
                    self.save_all_data()
                    await self.update_embed(gid)
                else:
                    await self.update_embed(gid)

    @app_commands.command(name="prediction_role", description="予想開始時にメンションするロールを設定します")
    @app_commands.describe(role="メンションするロール")
    @app_commands.default_permissions(administrator=True)
    async def prediction_role(self, interaction: discord.Interaction, role: discord.Role):
        gid = str(interaction.guild.id)
        if gid not in self.pred_data: self.pred_data[gid] = {}
        self.pred_data[gid]["mention_role"] = role.id
        self.save_all_data()
        await interaction.response.send_message(f"{em('check')}以降の予想開始時に {role.mention} をメンションします。", ephemeral=True)

    @app_commands.command(name="prediction_start", description="新しい予想を開始します")
    @app_commands.describe(title="予想の内容", opt1="選択肢1 (赤)", opt2="選択肢2 (青)", start_date="開始日付 (YYYY-MM-DD)", start_hour="開始時刻 (時: 0-23)", start_minute="開始時刻 (分: 0-59)")
    @app_commands.default_permissions(administrator=True)
    async def prediction_start(self, interaction: discord.Interaction, title: str, opt1: str, opt2: str, start_date: str, start_hour: int, start_minute: int):
        gid = str(interaction.guild.id)
        if gid not in self.pred_data: self.pred_data[gid] = {}
        if self.pred_data[gid].get("current"):
            return await interaction.response.send_message(f"{em('cross')}現在進行中の予想があります。", ephemeral=True)

        try:
            scheduled = datetime.datetime.strptime(f"{start_date} {start_hour:02d}:{start_minute:02d}", "%Y-%m-%d %H:%M")
        except ValueError:
            return await interaction.response.send_message(f"{em('cross')}日付と時刻の形式が正しくありません。日付は YYYY-MM-DD、時刻は 0-23:0-59 で指定してください。", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        role_id = self.pred_data[gid].get("mention_role")
        content = f"<@&{role_id}>" if role_id else None
        embed = discord.Embed(title=f"{em('predict')}予想準備中...", color=0x9b59b6)
        msg = await interaction.channel.send(content=content, embed=embed)

        self.pred_data[gid]["current"] = {
            "title": title, "opt1": opt1, "opt2": opt2,
            "status": "open", "bets": {},
            "scheduled_time": scheduled.isoformat(),
            "channel_id": msg.channel.id, "message_id": msg.id
        }
        self.save_all_data()
        await self.update_embed(gid)
        await interaction.followup.send(f"予想を開始しました。開始予定: {start_date} {start_hour:02d}:{start_minute:02d}")

    async def place_bet(self, interaction, opt_idx, amount):
        gid, uid = str(interaction.guild.id), str(interaction.user.id)
        p = self.pred_data[gid]["current"]

        if amount < 10:
            return await interaction.response.send_message(f"{em('cross')}10ポイント以上から可能です。", ephemeral=True)
        if uid in p["bets"]:
            return await interaction.response.send_message(f"{em('cross')}既にベット済みです。", ephemeral=True)

        if not await EconomyDB.spend_dp(gid, uid, amount, "prediction_bet"):
            stats = await EconomyDB.get_member(gid, uid)
            if not stats["wallet"]:
                return await interaction.response.send_message(f"{em('cross')}財布を作成していないためベットできません。", ephemeral=True)
            return await interaction.response.send_message(f"{em('cross')}DP不足（所持: {POINT_EMOJI} {stats['dp']}）", ephemeral=True)

        p["bets"][uid] = {"opt": opt_idx, "amount": amount}
        self.save_all_data()

        target_name = p["opt1"] if opt_idx == "1" else p["opt2"]
        await interaction.response.send_message(f"{em('check')}「{target_name}」に {POINT_EMOJI} {amount} をベット！", ephemeral=True)
        self.bot.dispatch("economy_activity", interaction.user, interaction.channel, True)
        await self.update_embed(gid)

    @app_commands.command(name="prediction_resolve", description="結果を確定させます")
    @app_commands.describe(winner="勝利した方の選択肢")
    @app_commands.choices(winner=[
        app_commands.Choice(name="選択肢1 (赤)", value="1"),
        app_commands.Choice(name="選択肢2 (青)", value="2")
    ])
    @app_commands.default_permissions(administrator=True)
    async def prediction_resolve(self, interaction: discord.Interaction, winner: str):
        gid = str(interaction.guild.id)
        p = self.pred_data.get(gid, {}).get("current")
        if not p: return await interaction.response.send_message("進行中の予想がありません。", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        bets = p["bets"]
        win_name = p["opt1"] if winner == "1" else p["opt2"]
        total_pool = sum(b["amount"] for b in bets.values())
        win_pool = sum(b["amount"] for b in bets.values() if b["opt"] == winner)

        for uid, bet in bets.items():
            payout = 0
            if bet["opt"] == winner:
                share = bet["amount"] / win_pool
                payout = math.floor(share * total_pool)
                await EconomyDB.adjust_dp(gid, uid, payout, "prediction_payout")
                winner_member = interaction.guild.get_member(int(uid))
                if winner_member:
                    self.bot.dispatch("economy_activity", winner_member, self.bot.get_channel(p["channel_id"]), True)

            try:
                user = await self.bot.fetch_user(int(uid))
                status = f"{em('trophy')}的中！" if payout > 0 else f"{em('cross')}ハズレ"
                emb = discord.Embed(title=f"{em('predict')}予想結果のお知らせ", color=0xf1c40f if payout > 0 else 0x95a5a6)
                emb.add_field(name="お題", value=p["title"], inline=False)
                emb.add_field(name="結果", value=f"勝利: **{win_name}**", inline=True)
                emb.add_field(name="判定", value=status, inline=True)
                emb.add_field(name="獲得", value=f"{POINT_EMOJI} {payout}", inline=True)
                await user.send(embed=emb)
            except: pass

        try:
            channel = self.bot.get_channel(p["channel_id"])
            msg = await channel.fetch_message(p["message_id"])
            final_emb = msg.embeds[0]
            final_emb.title = f"{em('trophy')}予想終了 - 勝者: {win_name}"
            final_emb.color = 0xf1c40f
            await msg.edit(embed=final_emb, view=None)
        except: pass

        self.pred_data[gid]["current"] = None
        self.save_all_data()
        await interaction.followup.send(f"{em('check')}結果を「{win_name}」として確定しました。")

    @app_commands.command(name="prediction_cancel", description="予想を中止し全額返還します")
    @app_commands.default_permissions(administrator=True)
    async def prediction_cancel(self, interaction: discord.Interaction):
        gid = str(interaction.guild.id)
        p = self.pred_data.get(gid, {}).get("current")
        if not p: return await interaction.response.send_message("進行中の予想がありません。", ephemeral=True)

        for uid, bet in p["bets"].items():
            await EconomyDB.adjust_dp(gid, uid, bet["amount"], "prediction_refund")
        
        try:
            channel = self.bot.get_channel(p["channel_id"])
            msg = await channel.fetch_message(p["message_id"])
            await msg.delete()
        except: pass

        self.pred_data[gid]["current"] = None
        self.save_all_data()
        await interaction.response.send_message(f"{em('alert')}中止して返還しました。", ephemeral=True)

async def setup(bot):
    await bot.add_cog(Prediction(bot))