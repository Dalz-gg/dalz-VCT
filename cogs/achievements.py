import datetime
import time

import discord
from discord import app_commands
from discord.ext import commands

from economy import achievements as ach_mod
from economy import features
from economy import config, settings
from economy.achievement_render import CategorySummary, Entry, render_board, render_list, render_unlock, run
from economy.achievements import ACHIEVEMENT_MAP, ACHIEVEMENTS, CATEGORIES, CATEGORY_MAP, EPIC, HUGE, MANUAL_ACHIEVEMENTS, SMALL
from economy.db import EconomyDB
from economy.emojis import e, pe
from economy.profile import resolve_equipment
from economy.sticky import sticky_panel

PAGE_SIZE = 6
JST = datetime.timezone(datetime.timedelta(hours=9))
FILTERS = {"all": "すべて表示", "locked": "未達成のみ", "done": "達成済みのみ"}


async def build_entries(member: discord.Member) -> list:
    metrics = await ach_mod.collect_metrics(member)
    unlocked = await EconomyDB.get_unlocked(member.guild.id, member.id)
    counts, total = await EconomyDB.achievement_rates(member.guild.id)
    entries = []
    for a in ACHIEVEMENTS:
        current, goal = ach_mod.progress_of(a, metrics, unlocked)
        entries.append(Entry(a, current, goal, unlocked.get(a.id), counts.get(a.id, 0) / total if total else 0,
                             label=ach_mod.progress_label(a, metrics, unlocked)))
    return entries


def near_entries(entries: list) -> list:
    """未達成の自動クエストを、達成に近い順に（順位で決まるランキング実績は除く）"""
    candidates = [e for e in entries if not e.done and e.ach.auto and not e.ach.secret and not e.ach.is_rank]
    return sorted(candidates, key=lambda e: (-e.ratio, e.goal))


# ==========================================
# 🗺️ クエストボード View
# ==========================================
class SectionSelect(discord.ui.Select):
    def __init__(self, view: "QuestBoardView"):
        options = [
            discord.SelectOption(label="クエストボード", value="overview", emoji=pe("board"), description="全体の進み具合", default=view.section == "overview"),
            discord.SelectOption(label="あと少しのクエスト", value="near", emoji=pe("flame"), description="達成に近い順に表示", default=view.section == "near"),
        ]
        for cat in CATEGORIES:
            items = [x for x in view.entries if x.ach.category == cat.key]
            done = sum(x.done for x in items)
            options.append(discord.SelectOption(
                label=cat.name, value=cat.key, emoji=pe(f"cat_{cat.key}") or cat.emoji, default=view.section == cat.key,
                description=f"{done} / {len(items)} 達成" + ("　COMPLETE!" if done == len(items) else "")
            ))
        super().__init__(placeholder="見たいクエストを選ぶ", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        self.view.section = self.values[0]
        self.view.page = 0
        await self.view.update(interaction)


class QuestBoardView(discord.ui.View):
    def __init__(self, viewer: discord.Member, target: discord.Member, entries: list):
        super().__init__(timeout=600)
        self.viewer = viewer
        self.target = target
        self.entries = entries
        self.section = "overview"
        self.filter = "all"
        self.page = 0
        self.message = None
        self.rebuild()

    # --- 表示内容 ---
    def section_entries(self) -> list:
        if self.section == "near":
            return near_entries(self.entries)
        items = [e for e in self.entries if e.ach.category == self.section]
        if self.filter == "locked":
            items = [e for e in items if not e.done]
        elif self.filter == "done":
            items = [e for e in items if e.done]
        return items

    def page_count(self) -> int:
        return max(1, -(-len(self.section_entries()) // PAGE_SIZE))

    async def render(self):
        stats = await EconomyDB.get_member(self.target.guild.id, self.target.id)
        if self.section == "overview":
            equipment = await resolve_equipment(self.target.guild.id, stats)
            cats = [CategorySummary(c.key, sum(e.done for e in self.entries if e.ach.category == c.key),
                                    sum(1 for e in self.entries if e.ach.category == c.key)) for c in CATEGORIES]
            avatar = await self.target.display_avatar.replace(format="png", size=128).read()
            done = sum(e.done for e in self.entries)
            image = await run(render_board, self.target.display_name, avatar, equipment["accent"], cats,
                              near_entries(self.entries)[:3], done, len(self.entries))
            content = f"{e('board')}**{self.target.display_name}** のクエストボード　メニューからカテゴリーを選ぶと詳しく見られます"
        else:
            items = self.section_entries()
            page_items = items[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
            page_text = f"{self.page + 1} / {self.page_count()} ページ"
            if self.section == "near":
                title, icon, color = "あと少しのクエスト", "flame", "#FF7A45"
                subtitle = f"達成に近い順  ・  {page_text}"
            else:
                cat = CATEGORY_MAP[self.section]
                all_items = [e for e in self.entries if e.ach.category == cat.key]
                title, icon, color = cat.name, cat.icon, cat.color
                subtitle = f"達成 {sum(e.done for e in all_items)} / {len(all_items)}  ・  {FILTERS[self.filter]}  ・  {page_text}"
            image = await run(render_list, title, subtitle, icon, color, page_items)
            content = f"{e('list')}**{self.target.display_name}** のクエスト"
        return content, discord.File(image, filename="quests.png")

    # --- ボタンの組み立て ---
    def rebuild(self):
        self.clear_items()
        self.add_item(SectionSelect(self))
        in_category = self.section not in ("overview", "near")
        for key, label, icon in (("all", "すべて", "list"), ("locked", "未達成", "lock"), ("done", "達成済み", "check")):
            btn = discord.ui.Button(
                label=label, emoji=pe(icon), row=1, disabled=not in_category,
                style=discord.ButtonStyle.primary if (in_category and self.filter == key) else discord.ButtonStyle.secondary,
            )
            btn.callback = self._make_filter(key)
            self.add_item(btn)

        pages = self.page_count() if self.section != "overview" else 1
        prev_btn = discord.ui.Button(emoji=pe("prev") or "◀️", style=discord.ButtonStyle.secondary, row=2, disabled=self.page <= 0)
        page_btn = discord.ui.Button(label=f"{self.page + 1} / {pages}", style=discord.ButtonStyle.secondary, row=2, disabled=True)
        next_btn = discord.ui.Button(emoji=pe("next") or "▶️", style=discord.ButtonStyle.secondary, row=2, disabled=self.page >= pages - 1)
        home_btn = discord.ui.Button(label="ボード", emoji=pe("board"), style=discord.ButtonStyle.success, row=2, disabled=self.section == "overview")
        refresh_btn = discord.ui.Button(label="更新", emoji=pe("refresh"), style=discord.ButtonStyle.secondary, row=2)
        prev_btn.callback, next_btn.callback = self.on_prev, self.on_next
        home_btn.callback, refresh_btn.callback = self.on_home, self.on_refresh
        for b in (prev_btn, page_btn, next_btn, home_btn, refresh_btn):
            self.add_item(b)

    def _make_filter(self, key):
        async def callback(interaction: discord.Interaction):
            self.filter = key
            self.page = 0
            await self.update(interaction)
        return callback

    async def update(self, interaction: discord.Interaction, reload: bool = False):
        await interaction.response.defer()
        if reload:
            cog = interaction.client.get_cog("AchievementCog")
            if cog:
                await cog.check(self.target, interaction.channel, force=True)
            self.entries = await build_entries(self.target)
        self.page = min(self.page, self.page_count() - 1)
        self.rebuild()
        content, file = await self.render()
        await interaction.edit_original_response(content=content, attachments=[file], view=self)

    async def on_prev(self, interaction):
        self.page -= 1
        await self.update(interaction)

    async def on_next(self, interaction):
        self.page += 1
        await self.update(interaction)

    async def on_home(self, interaction):
        self.section, self.page = "overview", 0
        await self.update(interaction)

    async def on_refresh(self, interaction):
        await self.update(interaction, reload=True)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.viewer.id:
            await interaction.response.send_message(f"{e('lock')}自分のクエストは `/achievement` で見られます！", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


# ==========================================
# ✅ 運営の承認ボタン（再起動後も有効）
# ==========================================
class AchievementApproveButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ach_approve:(?P<uid>\d+):(?P<ach>\w+)(?::(?P<cid>\d+))?"):
    def __init__(self, user_id: int, ach_id: str, channel_id: int = 0):
        super().__init__(discord.ui.Button(
            label="承認して実績解除", emoji=pe("trophy"), style=discord.ButtonStyle.success,
            custom_id=f"ach_approve:{user_id}:{ach_id}:{channel_id}"
        ))
        self.user_id, self.ach_id, self.channel_id = user_id, ach_id, channel_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["uid"]), match["ach"], int(match["cid"] or 0))

    async def callback(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message(f"{e('cross')}運営のみ操作できます。", ephemeral=True)
        member = interaction.guild.get_member(self.user_id)
        ach = ACHIEVEMENT_MAP.get(self.ach_id)
        if not member or not ach:
            return await interaction.response.send_message(f"{e('cross')}メンバーまたは実績が見つかりません。", ephemeral=True)
        done = discord.ui.View()
        done.add_item(discord.ui.Button(label=f"承認済み（{interaction.user.display_name}）", style=discord.ButtonStyle.secondary, disabled=True))
        await interaction.response.edit_message(content=f"{e('check')}{member.mention} の **{ach.name}** を承認しました！", view=done)
        cog = interaction.client.get_cog("AchievementCog")
        if cog:
            channel = interaction.guild.get_channel_or_thread(self.channel_id) or interaction.channel
            await cog.grant_and_announce(member, ach, channel)


# ==========================================
# 🏆 Achievement Cog
# ==========================================
# ==========================================
# 実績の案内パネル（FP の案内パネルと同じ作り）
# ==========================================
class AchievementPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.board_button.emoji = pe("trophy")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "achievements")

    @discord.ui.button(label="自分の達成状況を見る", style=discord.ButtonStyle.secondary, custom_id="achievement_panel:board")
    async def board_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = interaction.client.get_cog("AchievementCog")
        if not interaction.guild or not cog:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await cog.check(interaction.user, None, force=True)
        view = QuestBoardView(interaction.user, interaction.user, await build_entries(interaction.user))
        content, file = await view.render()
        view.message = await interaction.followup.send(content=content, file=file, view=view, ephemeral=True, wait=True)


def achievement_panel_embed() -> discord.Embed:
    p = config.POINT_EMOJI
    secret = sum(a.secret for a in ACHIEVEMENTS)
    titles = sum(1 for a in ACHIEVEMENTS if a.reward_title)
    kinds = " ・ ".join(f"{c.emoji} {c.name}" for c in CATEGORIES)
    return discord.Embed(
        description=(
            f"## {e('trophy')}実績（クエスト）\n"
            f"サーバーでの活動に応じて **実績** が解除されます。全部で **{len(ACHIEVEMENTS)}個**。\n"
            "`/achievement` でクエストボード（達成状況とあと少しの実績）を見られます。\n\n"
            "### 実績の種類\n"
            f"{kinds}\n\n"
            f"### {e('gift')}解除の報酬\n"
            f"- **FP と XP** がもらえます（{SMALL[0]:,}〜{EPIC[0]:,} {p}、難しい実績ほど多い）\n"
            f"- **称号** がもらえる実績もあります（{titles}個）。プロフィールカードに付けられます\n\n"
            "### ちょっと特別な実績\n"
            f"- **シークレット**（{secret}個）… 条件は秘密。ヒントだけ見えます\n"
            f"- **運営の承認**（{len(MANUAL_ACHIEVEMENTS)}個）… イベントへの参加や画像の投稿を、運営が確認して解除します\n\n"
            f"-# 特大の報酬（{HUGE[0]:,} {p} 以上）がもらえる実績もあります。いろいろ挑戦してみよう！"
        ),
        color=discord.Color.default()
    )


@sticky_panel("achievement_panel", "実績の案内パネル")
async def build_achievement_panel(bot, channel):
    return {"embed": achievement_panel_embed(), "view": AchievementPanelView()}


class AchievementCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.last_check = {}

    # --- 判定と通知 ---
    async def check(self, member, channel=None, force=False):
        if not isinstance(member, discord.Member) or member.bot:
            return []
        if not await features.is_on(member.guild.id, "achievements"):
            return []
        key = (member.guild.id, member.id)
        now = time.monotonic()
        if not force and now - self.last_check.get(key, 0) < config.ACHIEVEMENT_CHECK_COOLDOWN:
            return []
        self.last_check[key] = now
        try:
            unlocks = await ach_mod.check_and_unlock(member)
        except Exception as err:
            print(f"[Achievement] check error: {err}")
            return []
        if unlocks:
            await self.announce(member, unlocks, channel)
        return unlocks

    async def grant_and_announce(self, member, ach, channel=None):
        result = await ach_mod.grant(member, ach)
        if result:
            await self.announce(member, [result], channel)
            await self.check(member, channel, force=True)  # 報酬で他の実績が達成されることもある
        return result

    async def announce(self, member: discord.Member, unlocks: list, channel=None):
        """解除通知。1件につき1メッセージ・画像1枚で、解除した順に送る"""
        settings = await EconomyDB.get_settings(member.guild.id)
        mode = settings["achievement_mode"]
        if mode == "channel":
            channel = member.guild.get_channel(settings["achievement_channel_id"]) or channel
        if mode != "off" and channel:
            for u in unlocks:
                image = await run(render_unlock, u, member.display_name)
                try:
                    await channel.send(
                        f"{e('trophy')}{member.mention} が実績 **{u.achievement.name}** を解除しました！",
                        file=discord.File(image, filename=f"unlock_{u.achievement.id}.png"), silent=True
                    )
                except discord.HTTPException as err:
                    print(f"[Achievement] announce error: {err}")
                    break
        card = self.bot.get_cog("CardCog")
        for u in unlocks:
            if u.level_up and card:
                await card.notify_level_up(member.guild, u.level_up, channel)

    @commands.Cog.listener()
    async def on_economy_activity(self, member, channel=None, force=False):
        await self.check(member, channel, force)

    # --- シークレット・画像投稿の承認 ---
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not await features.is_on(message.guild.id, "achievements"):
            return
        hour = datetime.datetime.now(JST).hour
        secret = "night_owl" if 3 <= hour < 5 else "early_bird" if 5 <= hour < 7 else None
        if secret and secret not in await EconomyDB.get_unlocked(message.guild.id, message.author.id):
            await self.grant_and_announce(message.author, ACHIEVEMENT_MAP[secret], message.channel)

        keys = await settings.keys_for_channel(message.guild.id, message.channel.id, list(config.IMAGE_ACHIEVEMENT_CHANNELS))
        ach_id = config.IMAGE_ACHIEVEMENT_CHANNELS[keys[0]] if keys else None
        if ach_id and any(att.content_type and att.content_type.startswith("image/") for att in message.attachments):
            if ach_id in await EconomyDB.get_unlocked(message.guild.id, message.author.id):
                return
            review = await settings.channel(message.guild, "achievement_review_channel")
            if review:
                ach = ACHIEVEMENT_MAP[ach_id]
                embed = discord.Embed(
                    title=f"{e('bell')}実績承認リクエスト: {ach.name}",
                    description=f"{message.author.mention} が {message.channel.mention} に画像を投稿しました。\n"
                                f"条件: {ach.desc}\n[投稿へ移動]({message.jump_url})",
                    color=0x3498db
                )
                embed.set_image(url=message.attachments[0].url)
                view = discord.ui.View(timeout=None)
                view.add_item(AchievementApproveButton(message.author.id, ach_id, message.channel.id))
                await review.send(embed=embed, view=view)

    # --- コマンド ---
    @app_commands.command(name="achievement", description="クエストボード（実績の達成状況）を表示します")
    @app_commands.describe(member="確認したいメンバー（空欄で自分）")
    async def achievement_cmd(self, interaction: discord.Interaction, member: discord.Member = None):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        target = member or interaction.user
        await interaction.response.defer()
        await self.check(target, interaction.channel, force=True)
        view = QuestBoardView(interaction.user, target, await build_entries(target))
        content, file = await view.render()
        view.message = await interaction.followup.send(content=content, file=file, view=view, wait=True)



async def setup(bot):
    await bot.add_cog(AchievementCog(bot))
    bot.add_dynamic_items(AchievementApproveButton)
    bot.add_view(AchievementPanelView())
