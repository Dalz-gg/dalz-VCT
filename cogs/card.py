import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import activity, config, features, member_actions, reply
from economy.db import EconomyDB, LevelUp, get_base_xp_for_level, get_level_progress, calculate_level_from_xp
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

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "economy")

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

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "economy")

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
            f"- `/daily` のデイリー報酬（毎朝{config.DAILY_RESET_HOUR}時に更新・連続ログインでボーナス）\n"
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
# レベルの案内パネル（FP の案内パネルと同じ作り）
# ==========================================
def level_gauge(ratio: float, width: int = 12) -> str:
    filled = round(max(0.0, min(1.0, ratio)) * width)
    return "█" * filled + "░" * (width - filled)


class LevelPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.check_level_button.emoji = pe("levelup")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "economy")

    @discord.ui.button(label="自分のレベルを見る", style=discord.ButtonStyle.secondary, custom_id="level_panel:check")
    async def check_level_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return await reply.error(interaction, f"{e('cross')}サーバー内でのみ使用できます。")
        stats = await EconomyDB.get_member(interaction.guild.id, interaction.user.id)
        level, xp_in, needed, progress = get_level_progress(stats["xp"])
        await interaction.response.send_message(embed=discord.Embed(description=(
            f"### {e('levelup')}Lv.{level}\n"
            f"`{level_gauge(progress)}` **{round(progress * 100)}%**\n"
            f"次のレベルまで **あと {needed - xp_in:,} XP**（累計 {stats['xp']:,} XP）\n"
            "-# `/profile` でプロフィールカード、`/ranking` でサーバー内の順位を見られます"
        ), color=discord.Color.default()), ephemeral=True)


def level_panel_embed() -> discord.Embed:
    lv = lambda n: f"Lv.{n} = **{get_base_xp_for_level(n):,}**"
    reward = lambda n: config.LEVEL_UP_DP_BASE + n * config.LEVEL_UP_DP_PER_LEVEL
    daily_min, daily_max = config.DAILY_XP_RANGE
    return discord.Embed(
        description=(
            f"## {e('levelup')}レベル（XP）\n"
            "チャット・リアクション・VCでの活動で **XP** が貯まり、レベルが上がります。\n"
            "`/profile` でプロフィールカード、`/ranking` でサーバー内の順位を見られます。\n\n"
            "### XPの貯め方\n"
            f"- メッセージを送る **+{config.XP_PER_MESSAGE} XP**（{config.MESSAGE_XP_COOLDOWN}秒に1回まで）\n"
            f"- リアクションを付ける **+{config.XP_PER_REACTION} XP**（{config.REACTION_XP_COOLDOWN}秒に1回まで）\n"
            f"- VCにいる **1分ごとに +{config.XP_PER_VC_MINUTE} XP**（スピーカーをオフにしている間は除く）\n"
            f"- `/daily` のデイリー報酬 **+{daily_min}〜{daily_max} XP**（毎朝{config.DAILY_RESET_HOUR}時に更新）\n"
            "- 実績の報酬\n\n"
            "### レベルの目安（累計XP）\n"
            f"{lv(2)} ・ {lv(5)} ・ {lv(10)} ・ {lv(20)}\n"
            "-# 上のレベルほど、次のレベルまでに必要なXPが増えます\n\n"
            f"### {e('gift')}レベルアップ報酬\n"
            f"レベルが上がるたびに **FP** がもらえます（Lv.2 で {reward(2):,} {P}、Lv.10 で {reward(10):,} {P}。上がるほど増えます）"
        ),
        color=discord.Color.default()
    )


@sticky_panel("level_panel", "レベルの案内パネル")
async def build_level_panel(bot, channel):
    return {"embed": level_panel_embed(), "view": LevelPanelView()}


# ==========================================
# 💳 Card Cog
# ==========================================
class CardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.vc_minute = 0
        self.vc_clock = activity.VoiceClock()  # VC にいた時間を、サーバーごと・人ごとに秒で数える

    async def cog_load(self):
        self.vc_tracker.start()

    async def cog_unload(self):
        self.vc_tracker.cancel()
        now = time.time()  # 再読み込みのときは、そこまでの時間を記録してから止める
        for gid in list(self.vc_clock.since):
            credits = self.vc_clock.stop(gid, now)
            if credits:
                try:
                    await EconomyDB.record_vc_seconds(gid, credits)
                except Exception as err:
                    print(f"[VC tracker] {err}")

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
        if message.author.bot or not message.guild or not await features.is_on(message.guild.id, "economy"):
            return
        level_up = await EconomyDB.record_message(message.guild.id, message.author.id, time.time())
        try:
            await EconomyDB.record_emojis(message.guild.id, message.author.id, activity.emojis_in_text(message.content), "messages")
        except Exception as err:
            print(f"[emoji] {err}")
        if level_up:
            await self.notify_level_up(message.guild, level_up, message.channel)
        # 実績の判定は AchievementCog が行う（cogs/achievements.py）
        self.bot.dispatch("economy_activity", message.author, message.channel, False)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or not payload.member or payload.member.bot:
            return
        if not await features.is_on(payload.guild_id, "economy"):
            return
        level_up = await EconomyDB.record_reaction(payload.guild_id, payload.user_id, time.time())
        emoji = activity.reaction_emoji(payload.emoji.id, payload.emoji.name, payload.emoji.animated)
        if emoji:
            try:
                await EconomyDB.record_emojis(payload.guild_id, payload.user_id, [emoji], "reactions")
            except Exception as err:
                print(f"[emoji] {err}")
        guild = self.bot.get_guild(payload.guild_id)
        channel = guild.get_channel_or_thread(payload.channel_id)
        if level_up:
            await self.notify_level_up(guild, level_up, channel)
        self.bot.dispatch("economy_activity", payload.member, channel, False)

    # --- VC の時間 ---
    @staticmethod
    def vc_counting(guild: discord.Guild) -> dict[int, discord.abc.GuildChannel]:
        """今 VC で時間を数える人 {user_id: チャンネル}。AFK チャンネルとスピーカーミュート中の人は数えない"""
        counting = {}
        for vc in guild.voice_channels + guild.stage_channels:
            if vc == guild.afk_channel:
                continue
            humans = [m for m in vc.members if not m.bot]
            if len(humans) < config.VC_MIN_HUMANS:
                continue
            for m in humans:
                if not (m.voice and (m.voice.self_deaf or m.voice.deaf)):
                    counting[m.id] = vc
        return counting

    async def vc_sync(self, guild: discord.Guild, flush: bool):
        """入った・出た・ミュートを変えたときと、1分ごとの見回りで呼ぶ。数えた秒数を記録して XP・FP を付ける"""
        now = time.time()
        if not await features.is_on(guild.id, "economy"):
            self.vc_clock.stop(guild.id, now)  # OFF の間は数えない
            return {}
        counting = self.vc_counting(guild)
        credits = self.vc_clock.update(guild.id, counting, now, flush)
        if credits:
            level_ups = await EconomyDB.record_vc_seconds(guild.id, credits)
            for lu in level_ups:
                await self.notify_level_up(guild, lu, counting.get(int(lu.user_id)))
        return counting

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
        if member.bot:
            return
        try:
            await self.vc_sync(member.guild, flush=False)
        except Exception as err:
            print(f"[VC tracker] {member.guild.id}: {err}")

    @tasks.loop(minutes=1)
    async def vc_tracker(self):
        """1分ごとに、VC にいる人の時間・XP・FP をサーバーごとに記録する（入退室の瞬間はイベントで記録）"""
        self.vc_minute += 1
        for guild in list(self.bot.guilds):
            try:  # 1つのサーバーで失敗しても、ほかのサーバーと次の見回りは止めない
                counting = await self.vc_sync(guild, flush=True)
                if self.vc_minute % 5 == 0:  # VC時間の実績は5分ごとに判定
                    for uid, vc in counting.items():
                        m = guild.get_member(uid)
                        if m:
                            self.bot.dispatch("economy_activity", m, vc, False)
            except Exception as err:
                print(f"[VC tracker] {guild.id}: {err}")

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


async def setup(bot):
    await bot.add_cog(CardCog(bot))
    bot.add_view(FpPanelView())
    bot.add_view(LevelPanelView())
    bot.add_view(LegacyWalletView())
