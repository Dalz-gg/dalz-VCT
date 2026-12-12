import time
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import config, member_actions, reply
from economy.db import EconomyDB, LevelUp, get_level_progress, calculate_level_from_xp
from economy.emojis import e, pe
from economy.profile import build_profile_card
from economy.sticky import sticky_panel

P = config.POINT_EMOJI


def progress_bar(ratio: float, length: int = 10) -> str:
    filled = max(0, min(length, round(length * ratio)))
    return "█" * filled + "░" * (length - filled)


def format_vc_time(seconds) -> str:
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours}時間{minutes}分"


# ==========================================
# 📝 UI
# ==========================================
class FpPanelView(discord.ui.View):
    """FP の案内パネル。custom_id は昔の財布パネルのものをそのまま使う（設置済みのパネルのボタンも動く）"""
    def __init__(self):
        super().__init__(timeout=None)
        self.check_balance_button.emoji = pe("list")

    @discord.ui.button(label="残高を確認する", style=discord.ButtonStyle.secondary, custom_id="wallet_balance_button")
    async def check_balance_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return await reply.error(interaction, f"{e('cross')}サーバー内でのみ使用できます。")
        stats = await EconomyDB.get_member(interaction.guild.id, interaction.user.id)
        await interaction.response.send_message(f"{e('points')}現在の残高: **{stats['dp']:,} {P}**", ephemeral=True)


class LegacyWalletView(discord.ui.View):
    """財布の廃止前に設置されたパネルの「財布を作成する」ボタン用（新しいパネルには出さない）"""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="財布を作成する", style=discord.ButtonStyle.success, custom_id="wallet_create_button")
    async def create_wallet_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return await reply.error(interaction, f"{e('cross')}サーバー内でのみ使用できます。")
        stats = await EconomyDB.get_member(interaction.guild.id, interaction.user.id)
        await interaction.response.send_message(
            f"{e('check')}財布の作成は不要になりました。FPは最初から貯まります。\n現在の残高: **{stats['dp']:,} {P}**", ephemeral=True)


def fp_panel_embed() -> discord.Embed:
    return discord.Embed(
        description=(
            f"## {e('points')}FAN Point（FP）\n"
            "サーバーでの活動で **FAN Point (FP)** が貯まります。\n"
            "`/shop` でプロフィールカードの **背景・フォント・称号・テーマカラー** を購入できます。\n\n"
            "### FPの貯め方\n"
            f"- はじめに **{config.START_BONUS:,} {P}** を受け取れます\n"
            "- `/daily` のデイリー報酬（連続ログインでボーナス）\n"
            "- レベルアップ報酬\n"
            "- チャットやVCでの活動\n"
            "- 予想やイベントの報酬\n\n"
            f"### {e('alert')}注意\n"
            "リアルマネーとは一切関係がありません。この通貨はサーバー内でのみ有効です。また、リアルマネーとのトレードは禁止されています。"
        ),
        color=discord.Color.default()
    )


# 種類名 wallet_panel は設置済みのパネルとの互換のため変えない
@sticky_panel("wallet_panel", "FPの案内パネル")
async def build_fp_panel(bot, channel):
    return {"embed": fp_panel_embed(), "view": FpPanelView()}


# ==========================================
# 💳 Card Cog
# ==========================================
class CardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.vc_minute = 0

    async def cog_load(self):
        self.vc_tracker.start()

    async def cog_unload(self):
        self.vc_tracker.cancel()

    dp_group = app_commands.Group(name="fp", description="管理者用: FP管理コマンド", default_permissions=discord.Permissions(administrator=True))
    xp_group = app_commands.Group(name="xp", description="管理者用: XP管理コマンド", default_permissions=discord.Permissions(administrator=True))

    async def _reply_error(self, interaction: discord.Interaction, message: str = None):
        message = message or f"{e('cross')}エラーが発生しました。"
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    # --- レベルアップ通知 ---
    async def notify_level_up(self, guild: discord.Guild, level_up: LevelUp, fallback_channel=None):
        self.bot.dispatch("profile_updated", guild, level_up.user_id)  # 自己紹介カードのレベル表示を更新
        settings = await EconomyDB.get_settings(guild.id)
        if settings["levelup_mode"] == "off":
            return
        channel = fallback_channel
        if settings["levelup_mode"] == "channel":
            channel = guild.get_channel(settings["levelup_channel_id"]) or fallback_channel
        if not channel:
            return
        reward = f"\n> {e('gift')}レベルアップ報酬 **+{level_up.dp_reward:,} {P}**" if level_up.dp_reward else ""
        embed = discord.Embed(
            description=f"## {e('levelup')}LEVEL UP!\n<@{level_up.user_id}> が **Lv.{level_up.new_level}** になりました！{reward}",
            color=0xFF4655
        )
        try:
            await channel.send(embed=embed, silent=True)
        except discord.HTTPException:
            pass

    # --- 活動記録 ---
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        level_up = await EconomyDB.record_message(message.guild.id, message.author.id, time.time())
        if level_up:
            await self.notify_level_up(message.guild, level_up, message.channel)
        # 実績の判定は AchievementCog が行う（cogs/achievements.py）
        self.bot.dispatch("economy_activity", message.author, message.channel, False)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or not payload.member or payload.member.bot:
            return
        level_up = await EconomyDB.record_reaction(payload.guild_id, payload.user_id, time.time())
        guild = self.bot.get_guild(payload.guild_id)
        channel = guild.get_channel_or_thread(payload.channel_id)
        if level_up:
            await self.notify_level_up(guild, level_up, channel)
        self.bot.dispatch("economy_activity", payload.member, channel, False)

    @tasks.loop(minutes=1)
    async def vc_tracker(self):
        """1分ごとにVC参加者へ時間・XP・FPを加算（再起動しても取りこぼさない）"""
        self.vc_minute += 1
        for guild in self.bot.guilds:
            for vc in guild.voice_channels + guild.stage_channels:
                if vc == guild.afk_channel:
                    continue
                humans = [m for m in vc.members if not m.bot]
                if len(humans) < config.VC_MIN_HUMANS:
                    continue
                active = [m for m in humans if not (m.voice and (m.voice.self_deaf or m.voice.deaf))]
                if not active:
                    continue
                try:
                    level_ups = await EconomyDB.record_vc_minute(guild.id, [m.id for m in active], self.vc_minute)
                except Exception as err:
                    print(f"[VC tracker] {err}")
                    continue
                for lu in level_ups:
                    await self.notify_level_up(guild, lu, vc)
                if self.vc_minute % 5 == 0:  # VC時間の実績は5分ごとに判定
                    for m in active:
                        self.bot.dispatch("economy_activity", m, vc, False)

    @vc_tracker.before_loop
    async def before_vc_tracker(self):
        await self.bot.wait_until_ready()

    # --- プロフィール ---
    @app_commands.command(name="profile", description="プロフィールカードを表示します")
    @app_commands.describe(member="表示したいメンバー（空欄なら自分）")
    async def profile_cmd(self, interaction: discord.Interaction, member: discord.Member = None):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        await interaction.response.defer()
        try:
            image = await build_profile_card(member or interaction.user)
            await interaction.followup.send(file=discord.File(image, filename="profile.png"))
        except Exception as err:
            import traceback
            traceback.print_exc()
            await self._reply_error(interaction, f"{e('cross')}カードの生成に失敗しました: {err}")

    @app_commands.command(name="card", description="プロフィールカードを表示します（/profile と同じ）")
    @app_commands.describe(member="表示したいメンバー（空欄なら自分）")
    async def card_alias(self, interaction: discord.Interaction, member: discord.Member = None):
        await self.profile_cmd.callback(self, interaction, member)

    @app_commands.command(name="profile_bio", description="プロフィールカードに表示する一言を設定します")
    @app_commands.describe(text="一言（60文字まで・空欄で削除）")
    async def profile_bio(self, interaction: discord.Interaction, text: app_commands.Range[str, 0, 60] = None):
        if not interaction.guild:
            return await reply.error(interaction, f"{e('cross')}サーバー内でのみ使用できます。")
        bio = member_actions.normalize_bio(text)
        await member_actions.set_bio(self.bot, interaction.user, bio, interaction.channel)
        await interaction.response.send_message(f"{e('check')}一言を更新しました。" if bio else f"{e('check')}一言を削除しました。", ephemeral=True)

    # --- デイリー ---
    @app_commands.command(name="daily", description="デイリー報酬（XP・FP）を受け取ります")
    async def daily(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        # 実績の判定・自己紹介カードの更新は member_actions がまとめて行う（ファンサイトから受け取ったときと同じ）
        result = await member_actions.claim_daily(self.bot, interaction.user, interaction.channel)
        if not result.claimed:
            wait = member_actions.wait_text(result.wait_seconds)
            return await interaction.response.send_message(f"{e('alert')}まだ受け取れません。あと **{wait}** で受け取れます。", ephemeral=True)

        stats = await EconomyDB.get_member(interaction.guild.id, interaction.user.id)
        level, xp_in_level, needed, progress = get_level_progress(stats["xp"])
        lines = [f"## {config.XP_EMOJI} デイリー報酬を受け取りました！", f"- **XP** : +{result.xp}"]
        lines.append(f"- **FP** : +{result.dp:,} {P}")
        lines.append(f"- **連続ログイン** : {e('flame')}{result.streak}日目")
        lines.append(f"- **Level {level}** : {progress_bar(progress)} {int(progress * 100)}% ({xp_in_level}/{needed})")
        if result.level_up and result.level_up.dp_reward:
            lines.append(f"- {e('levelup')}**Lv.{result.level_up.new_level} にアップ！** 報酬 +{result.level_up.dp_reward:,} {P}")
        embed = discord.Embed(description="\n".join(lines), color=0xFF4655)
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    # --- ランキング ---
    @app_commands.command(name="ranking", description="サーバー内でのランキングを表示します")
    @app_commands.describe(category="ランキングの項目を選択してください")
    @app_commands.choices(category=[
        app_commands.Choice(name="レベル", value="xp"),
        app_commands.Choice(name="FP", value="dp"),
        app_commands.Choice(name="メッセージ数", value="messages"),
        app_commands.Choice(name="リアクション数", value="reactions"),
        app_commands.Choice(name="VC合計時間", value="vc_seconds"),
    ])
    async def ranking_cmd(self, interaction: discord.Interaction, category: app_commands.Choice[str]):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        col = category.value
        rows = await EconomyDB.get_top(interaction.guild.id, col, limit=50)
        rows = [r for r in rows if interaction.guild.get_member(int(r["user_id"]))][:10]
        if not rows:
            return await reply.error(interaction, f"{e('chart')}ランキングの対象となるメンバーがいません。")
        await interaction.response.defer()

        lines = []
        for i, row in enumerate(rows, 1):
            val = row["value"]
            if col == "xp":
                val_str = f"Lv.{calculate_level_from_xp(val)} ({val:,} XP)"
            elif col == "dp":
                val_str = f"{val:,} {P}"
            elif col == "vc_seconds":
                val_str = format_vc_time(val)
            else:
                val_str = f"{val:,} 回"
            medal = (e(f"medal{i}").strip() if i <= 3 else "") or f"`#{i}`"
            lines.append(f"{medal} <@{row['user_id']}> : **{val_str}**")
        embed = discord.Embed(title=f"{e('trophy')}ランキング: {category.name}", description="\n\n".join(lines), color=discord.Color.gold())
        await interaction.followup.send(embed=embed)

    # --- レベルアップ通知設定 ---
    @app_commands.command(name="levelup_notify", description="[管理者] レベルアップ通知の送り先を設定します")
    @app_commands.describe(mode="通知の送り先", channel="mode が「指定チャンネル」のときの送信先")
    @app_commands.default_permissions(administrator=True)
    async def levelup_notify(self, interaction: discord.Interaction,
                             mode: Literal["発言したチャンネル", "指定チャンネル", "通知しない"],
                             channel: discord.TextChannel = None):
        mode_value = {"発言したチャンネル": "same", "指定チャンネル": "channel", "通知しない": "off"}[mode]
        if mode_value == "channel" and not channel:
            return await interaction.response.send_message(f"{e('cross')}送信先のチャンネルを指定してください。", ephemeral=True)
        await EconomyDB.set_levelup_mode(interaction.guild_id, mode_value, channel.id if channel else None)
        where = channel.mention if mode_value == "channel" else mode
        await interaction.response.send_message(f"{e('check')}レベルアップ通知: {where}", ephemeral=True)

    # --- FP / XP 管理 ---
    async def _resolve_targets(self, interaction, member, role):
        if member is None and role is None:
            await interaction.response.send_message(f"{e('cross')}メンバーまたはロールのいずれかを指定してください。", ephemeral=True)
            return None
        if member and role:
            await interaction.response.send_message(f"{e('cross')}メンバーとロールを同時に指定することはできません。", ephemeral=True)
            return None
        targets = [member] if member else [m for m in role.members if not m.bot]
        if not targets:
            await interaction.response.send_message(f"{e('cross')}対象メンバーが見つかりません。", ephemeral=True)
            return None
        return targets

    async def _process_dp(self, interaction, amount, mode, member, role):
        if amount < 0:
            return await interaction.response.send_message(f"{e('cross')}負の値は指定できません。", ephemeral=True)
        targets = await self._resolve_targets(interaction, member, role)
        if not targets:
            return
        await interaction.response.defer()
        await EconomyDB.set_dp_bulk(interaction.guild.id, [t.id for t in targets], amount, mode, reason=f"admin:{interaction.user.id}")
        action = {"add": "付与", "remove": "没収", "set": "設定"}[mode]
        await EconomyDB.log_admin(interaction.guild.id, interaction.user.id, member.id if member else None, "FP",
                                  f"{amount:,} FP を{action}（{'ロール ' + role.name if role else member.display_name}・{len(targets)}人）")
        embed = discord.Embed(
            title=f"{e('points')}FP 操作完了",
            description=f"{(member or role).mention} の FPを**{action}**しました。",
            color=discord.Color.green()
        )
        embed.add_field(name="指定数", value=f"{amount:,} {P}", inline=True)
        embed.add_field(name="対象人数", value=f"{len(targets)} 人", inline=True)
        await interaction.followup.send(embed=embed)

    @dp_group.command(name="add", description="指定したメンバーまたはロールにFPを付与します")
    @app_commands.describe(amount="付与する量", member="対象のメンバー", role="対象のロール")
    async def dp_add(self, interaction: discord.Interaction, amount: int, member: discord.Member = None, role: discord.Role = None):
        await self._process_dp(interaction, amount, "add", member, role)

    @dp_group.command(name="remove", description="指定したメンバーまたはロールからFPを没収します")
    @app_commands.describe(amount="没収する量", member="対象のメンバー", role="対象のロール")
    async def dp_remove(self, interaction: discord.Interaction, amount: int, member: discord.Member = None, role: discord.Role = None):
        await self._process_dp(interaction, amount, "remove", member, role)

    @dp_group.command(name="set", description="指定したメンバーまたはロールのFPを指定値に上書きします")
    @app_commands.describe(amount="設定する値", member="対象のメンバー", role="対象のロール")
    async def dp_set(self, interaction: discord.Interaction, amount: int, member: discord.Member = None, role: discord.Role = None):
        await self._process_dp(interaction, amount, "set", member, role)

    async def _process_xp(self, interaction, amount, member, role):
        if amount == 0:
            return await interaction.response.send_message(f"{e('cross')}0以外を指定してください。", ephemeral=True)
        targets = await self._resolve_targets(interaction, member, role)
        if not targets:
            return
        await interaction.response.defer()
        for t in targets:
            lu = await EconomyDB.grant_xp(interaction.guild.id, t.id, amount, reason=f"admin:{interaction.user.id}")
            if lu:
                await self.notify_level_up(interaction.guild, lu, interaction.channel)
        verb = "付与" if amount > 0 else "没収"
        await EconomyDB.log_admin(interaction.guild.id, interaction.user.id, member.id if member else None, "XP",
                                  f"{abs(amount):,} XP を{verb}（{'ロール ' + role.name if role else member.display_name}・{len(targets)}人）")
        await interaction.followup.send(f"{e('check')}{(member or role).mention} の XP を **{abs(amount):,}** {verb}しました。（{len(targets)}人）")

    @xp_group.command(name="add", description="指定したメンバーまたはロールにXPを付与します")
    @app_commands.describe(amount="付与する量", member="対象のメンバー", role="対象のロール")
    async def xp_add(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1], member: discord.Member = None, role: discord.Role = None):
        await self._process_xp(interaction, amount, member, role)

    @xp_group.command(name="remove", description="指定したメンバーまたはロールからXPを没収します")
    @app_commands.describe(amount="没収する量", member="対象のメンバー", role="対象のロール")
    async def xp_remove(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1], member: discord.Member = None, role: discord.Role = None):
        await self._process_xp(interaction, -amount, member, role)


async def setup(bot):
    await bot.add_cog(CardCog(bot))
    bot.add_view(FpPanelView())
    bot.add_view(LegacyWalletView())
