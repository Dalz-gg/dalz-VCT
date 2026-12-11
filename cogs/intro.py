"""自己紹介: フォームで入力 → デザインしたカードを自己紹介フォーラムに投稿。カスタマイズするとカードも更新"""
import asyncio
import re
from typing import Union

import discord
from discord import app_commands
from discord.ext import commands

from economy.db import INTRO_FIELDS, EconomyDB
from economy.emojis import e, pe, set_emojis
from economy.profile import build_intro_card
from economy.sticky import sticky_panel

REFRESH_DELAY = 5  # 着せ替えを続けて行ったときにまとめて1回だけ更新するための待ち時間（秒）
NO_MENTIONS = discord.AllowedMentions.none()
WEBHOOK_NAME = "自己紹介"
# スレッド名にはカスタム絵文字が表示できないので、チャットのアイコンは標準の絵文字
COMMENT_THREAD_NAME = "💬コメント・返信"


def can_manage(user) -> bool:
    return isinstance(user, discord.Member) and user.guild_permissions.manage_guild


def webhook_username(name: str) -> str:
    """Webhookの名前は80文字まで・「discord」「clyde」を含められない"""
    name = re.sub(r"(?i)discord|clyde", "", name).strip()[:80]
    return name or "メンバー"


# ==========================================
# 📝 入力フォーム
# ==========================================
class IntroModal(discord.ui.Modal, title="自己紹介を書く"):
    def __init__(self, cog, intro: dict = None):
        super().__init__()
        self.cog = cog
        intro = intro or {}
        # Discordのフォームは入力欄が5個までなので、遊べる時間とプレイスタイルは1欄にまとめている
        self.nickname = discord.ui.TextInput(label="名前", max_length=20, required=False,
                                             default=intro.get("nickname"), placeholder="例: だいち（空欄ならサーバーでの表示名）")
        self.personality = discord.ui.TextInput(label="性格を一言で", max_length=30, required=False,
                                                default=intro.get("personality"), placeholder="例: マイペースな負けず嫌い")
        self.games = discord.ui.TextInput(label="好きなゲーム", max_length=60, required=False,
                                          default=intro.get("games"), placeholder="例: VALORANT、APEX、マイクラ")
        self.playtime = discord.ui.TextInput(label="遊べる時間・プレイスタイル", max_length=60, required=False,
                                             default=intro.get("playtime"), placeholder="例: 平日21時〜 / エンジョイもガチも")
        self.about = discord.ui.TextInput(label="ひとこと", style=discord.TextStyle.paragraph, max_length=200,
                                          default=intro.get("about"), placeholder="はじめまして！…")
        for item in (self.nickname, self.personality, self.games, self.playtime, self.about):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        values = {k: getattr(self, k).value.strip() for k in INTRO_FIELDS}
        await EconomyDB.save_intro(interaction.guild_id, interaction.user.id, **values)
        link, error = await self.cog.publish(interaction.user)
        if error:
            return await interaction.followup.send(f"{e('alert')}内容は保存しましたが、投稿できませんでした: {error}", ephemeral=True)
        await interaction.followup.send(f"{e('check')}自己紹介カードを投稿しました！ → {link}", ephemeral=True)


async def open_form(interaction: discord.Interaction):
    cog = interaction.client.get_cog("IntroCog")
    if not interaction.guild or not cog:
        return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
    intro = await EconomyDB.get_intro(interaction.guild_id, interaction.user.id)
    await interaction.response.send_modal(IntroModal(cog, intro))


async def refresh_card(interaction: discord.Interaction, user_id: int):
    cog = interaction.client.get_cog("IntroCog")
    member = interaction.guild.get_member(user_id) if interaction.guild else None
    if not cog or not member:
        return await interaction.response.send_message(f"{e('cross')}メンバーが見つかりません。", ephemeral=True)
    if not await EconomyDB.get_intro(interaction.guild_id, user_id):
        return await interaction.response.send_message(f"{e('edit')}まだ自己紹介がありません。「自己紹介を書く」から投稿してください。", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    link, error = await cog.publish(member)
    msg = f"{e('alert')}更新できませんでした: {error}" if error else f"{e('refresh')}カードを最新の状態に更新しました！ → {link}"
    await interaction.followup.send(msg, ephemeral=True)


# ==========================================
# 入力パネル（テキストチャンネルではピン止め、フォーラムでは先頭に固定。再起動後も有効）
# ==========================================
class IntroPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.write.emoji = pe("edit")
        self.refresh.emoji = pe("refresh")

    @discord.ui.button(label="自己紹介を書く", style=discord.ButtonStyle.primary, custom_id="intro:write")
    async def write(self, interaction: discord.Interaction, button: discord.ui.Button):
        await open_form(interaction)

    @discord.ui.button(label="カードを更新", style=discord.ButtonStyle.secondary, custom_id="intro:refresh")
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await refresh_card(interaction, interaction.user.id)


def panel_embed() -> discord.Embed:
    return discord.Embed(
        description=f"## {e('intro')}自己紹介\n下のボタンからフォームに入力すると、あなたの自己紹介カードがこのチャンネルに投稿されます。",
        color=0xFFFFFF,
    )


@sticky_panel("intro_panel", "自己紹介パネル")
async def build_panel(bot, channel):
    return {"embed": panel_embed(), "view": IntroPanelView()}


# ==========================================
# 🔘 各自の投稿に付くボタン（本人と運営だけが使える）
# ==========================================
# 操作 → (ラベル, 絵文字, ボタンの色)
POST_ACTIONS = {
    "edit": ("編集", "edit", discord.ButtonStyle.secondary),
    "refresh": ("更新", "refresh", discord.ButtonStyle.secondary),
    "delete": ("削除", "trash", discord.ButtonStyle.danger),
}


class IntroPostButton(discord.ui.DynamicItem[discord.ui.Button], template=r"intro_post:(?P<action>edit|refresh|delete):(?P<uid>\d+)"):
    def __init__(self, action: str, user_id: int):
        label, icon, style = POST_ACTIONS[action]
        super().__init__(discord.ui.Button(label=label, emoji=pe(icon), style=style, custom_id=f"intro_post:{action}:{user_id}"))
        self.action, self.user_id = action, user_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        if self.action == "edit":
            if interaction.user.id != self.user_id:
                return await interaction.response.send_message(f"{e('cross')}本人だけが編集できます。", ephemeral=True)
            return await open_form(interaction)
        if interaction.user.id != self.user_id and not can_manage(interaction.user):
            verb = "削除" if self.action == "delete" else "更新"
            return await interaction.response.send_message(f"{e('cross')}本人と運営だけが{verb}できます。", ephemeral=True)
        if self.action == "delete":
            return await interaction.response.send_message(
                f"{e('alert')}自己紹介を削除しますか？カードとコメントのスレッドも消え、元に戻せません。",
                view=DeleteConfirmView(interaction.user.id, self.user_id), ephemeral=True)
        await refresh_card(interaction, self.user_id)


class DeleteConfirmView(discord.ui.View):
    def __init__(self, viewer_id: int, user_id: int):
        super().__init__(timeout=60)
        self.viewer_id, self.user_id = viewer_id, user_id
        set_emojis(self, confirm="trash", cancel="back")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.viewer_id

    @discord.ui.button(label="削除する", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        cog = interaction.client.get_cog("IntroCog")
        error = await cog.remove(interaction.guild, self.user_id) if cog else "BOTの準備ができていません。"
        msg = f"{e('alert')}削除できませんでした: {error}" if error else f"{e('trash')}自己紹介を削除しました。"
        await interaction.response.edit_message(content=msg, view=None)

    @discord.ui.button(label="キャンセル", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content=f"{e('back')}キャンセルしました。", view=None)


def post_view(user_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for action in POST_ACTIONS:
        view.add_item(IntroPostButton(action, user_id))
    return view


# ==========================================
# 🙋 Intro Cog
# ==========================================
class IntroCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.locks = {}     # 同じ人の投稿を同時に作らないためのロック
        self.pending = {}   # 自動更新の待ちタスク
        self.webhooks = {}  # チャンネルID → 投稿用のWebhook

    async def _webhook(self, channel, webhook_id=None) -> discord.Webhook:
        """本人の名前とアイコンで投稿するためのWebhook（フォーラムの投稿なら親のフォーラムのもの）。なければ作る"""
        parent = channel.parent if isinstance(channel, discord.Thread) else channel
        hook = self.webhooks.get(parent.id)
        if hook and (webhook_id is None or hook.id == webhook_id):
            return hook
        hooks = [h for h in await parent.webhooks() if h.token and (h.user and h.user.id == self.bot.user.id or h.id == webhook_id)]
        hook = next((h for h in hooks if h.id == webhook_id), None) or (hooks[0] if hooks else None)
        if not hook:
            hook = await parent.create_webhook(name=WEBHOOK_NAME)
        if webhook_id is None or hook.id == webhook_id:
            self.webhooks[parent.id] = hook
        return hook

    async def _comment_thread(self, message: discord.Message):
        """テキストチャンネルのカードにコメント用のスレッドを付ける（もうあれば何もしない）"""
        if message.guild.get_thread(message.id):
            return
        try:
            await message.create_thread(name=COMMENT_THREAD_NAME, auto_archive_duration=10080)
        except discord.HTTPException as err:  # すでにある・権限がない など。カードの投稿は続ける
            print(f"[Intro] comment thread: {err}")

    async def _find_post(self, guild: discord.Guild, intro: dict):
        """投稿済みカードの (チャンネル, メッセージ)。消されていたら (None, None)"""
        channel_id, message_id = intro["post_channel_id"], intro["post_message_id"]
        if not channel_id or not message_id:
            return None, None
        channel = guild.get_channel_or_thread(channel_id)
        try:
            if not channel:
                channel = await guild.fetch_channel(channel_id)
            if isinstance(channel, discord.Thread) and channel.archived:
                await channel.edit(archived=False)
            return channel, await channel.fetch_message(message_id)
        except (discord.NotFound, discord.Forbidden):
            return None, None

    async def publish(self, member: discord.Member, create=True):
        """自己紹介カードを投稿（すでにあれば差し替え）。(投稿へのリンク, エラー文) を返す"""
        key = (member.guild.id, member.id)
        async with self.locks.setdefault(key, asyncio.Lock()):
            intro = await EconomyDB.get_intro(member.guild.id, member.id)
            if not intro:
                return None, "自己紹介がまだありません。"
            settings = await EconomyDB.get_settings(member.guild.id)
            target = member.guild.get_channel(settings["intro_forum_id"] or 0)
            try:
                channel, message = await self._find_post(member.guild, intro)
            except discord.HTTPException as err:
                return None, f"Discordのエラー（{err.text or err.status}）"
            if not message and not create:
                return None, None
            if not message and not isinstance(target, (discord.ForumChannel, discord.TextChannel)):
                return None, "自己紹介チャンネルが設定されていません（運営が /intro_setup で設定します）。"

            image = await build_intro_card(member, intro)
            file = discord.File(image, filename="intro.png")
            name = member.display_name[:100]

            def content(in_forum, by_webhook=True):
                # Webhookなら本人の名前とアイコンで出るので、BOTの投稿（以前の形式）のときだけ名前を書く
                head = "" if by_webhook else f"{member.mention} の自己紹介です！\n"
                where = "この投稿に返信してあいさつしよう" if in_forum else "スレッドからコメント・返信できます"
                return f"{head}-# {e('chat')}{where}"
            try:
                if message:
                    in_forum = isinstance(channel, discord.Thread)
                    edit = dict(attachments=[file], view=post_view(member.id), allowed_mentions=NO_MENTIONS)
                    if message.webhook_id:
                        hook = await self._webhook(channel, message.webhook_id)
                        await hook.edit_message(message.id, content=content(in_forum), **edit, **({"thread": channel} if in_forum else {}))
                    else:
                        await message.edit(content=content(in_forum, by_webhook=False), **edit)
                    if in_forum and channel.name != name:
                        await channel.edit(name=name)
                    elif not in_forum:
                        await self._comment_thread(message)
                    return message.jump_url, None

                hook = await self._webhook(target)
                send = dict(username=webhook_username(member.display_name), avatar_url=member.display_avatar.url, file=file,
                            view=post_view(member.id), allowed_mentions=NO_MENTIONS, wait=True)
                if isinstance(target, discord.ForumChannel):
                    message = await hook.send(content(True), thread_name=name, **send)
                    channel = member.guild.get_channel_or_thread(message.channel.id) or message.channel  # この人の投稿
                else:
                    channel, message = target, await hook.send(content(False), **send)
                    await self._comment_thread(message)
            except discord.Forbidden:
                return None, "BOTに必要な権限がありません（Webhookの管理・スレッドの作成。フォーラムならスレッドの管理も）。"
            except discord.HTTPException as err:
                return None, f"Discordのエラー（{err.text or err.status}）。フォーラムで「タグ必須」が有効だと投稿できません。"

        await EconomyDB.set_intro_post(member.guild.id, member.id, channel.id, message.id)
        self.bot.dispatch("economy_activity", member, channel, True)  # 実績「はじめまして！」
        return message.jump_url, None

    async def remove(self, guild: discord.Guild, user_id: int):
        """自己紹介を削除（カード・コメントのスレッド・保存した内容）。エラー文を返す（成功なら None）"""
        async with self.locks.setdefault((guild.id, user_id), asyncio.Lock()):
            intro = await EconomyDB.get_intro(guild.id, user_id)
            if not intro:
                return None
            try:
                channel, message = await self._find_post(guild, intro)
                if isinstance(channel, discord.Thread):
                    await channel.delete()  # フォーラムは投稿（スレッド）ごと消す
                elif message:
                    thread = guild.get_thread(message.id)
                    if not thread:
                        try:
                            thread = await guild.fetch_channel(message.id)  # アーカイブ済みのコメントスレッド
                        except discord.NotFound:
                            thread = None
                    if thread:
                        await thread.delete()
                    if message.webhook_id:
                        await (await self._webhook(channel, message.webhook_id)).delete_message(message.id)
                    else:
                        await message.delete()
            except discord.Forbidden:
                return "BOTに削除の権限がありません（スレッドの管理・メッセージの管理）。"
            except discord.HTTPException as err:
                if err.status != 404:  # すでに消されていたなら、そのまま続ける
                    return f"Discordのエラー（{err.text or err.status}）"
            await EconomyDB.delete_intro(guild.id, user_id)
        return None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # コメント用スレッドを作ると出る「〇〇がスレッドを開始しました」のお知らせは消す
        if (message.type is discord.MessageType.thread_created and message.author.id == self.bot.user.id
                and message.content == COMMENT_THREAD_NAME):
            try:
                await message.delete()
            except discord.HTTPException:
                pass

    # --- カスタマイズ・レベルアップで自動更新 ---
    @commands.Cog.listener()
    async def on_profile_updated(self, guild: discord.Guild, user_id):
        key = (guild.id, int(user_id))
        if key in self.pending:
            self.pending[key].cancel()
        self.pending[key] = asyncio.create_task(self._delayed_refresh(guild, int(user_id)))

    async def _delayed_refresh(self, guild, user_id):
        try:
            await asyncio.sleep(REFRESH_DELAY)
        except asyncio.CancelledError:
            return
        self.pending.pop((guild.id, user_id), None)
        member = guild.get_member(user_id)
        if member:
            _, error = await self.publish(member, create=False)
            if error:
                print(f"[Intro] auto refresh failed for {user_id}: {error}")

    # --- コマンド ---
    @app_commands.command(name="intro", description="自己紹介を書いて（編集して）、自己紹介チャンネルにカードを投稿します")
    @app_commands.guild_only()
    async def intro(self, interaction: discord.Interaction):
        await open_form(interaction)

    @app_commands.command(name="intro_setup", description="[管理者] 自己紹介チャンネルを設定し、入力パネルを設置します")
    @app_commands.describe(channel="自己紹介カードを投稿するチャンネル（フォーラムまたはテキストチャンネル）")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def intro_setup(self, interaction: discord.Interaction, channel: Union[discord.ForumChannel, discord.TextChannel]):
        await interaction.response.defer(ephemeral=True)
        ok, message = await self.setup_channel(channel)
        await interaction.followup.send(f"{e('check' if ok else 'alert')}{message}", ephemeral=True)

    async def setup_channel(self, channel):
        """自己紹介チャンネルを設定してパネルを置く（Webダッシュボードからも使う）。(成功したか, 結果の文) を返す"""
        guild = channel.guild
        await EconomyDB.set_intro_forum(guild.id, channel.id)
        sticky = self.bot.get_cog("StickyCog")
        if sticky:  # 前に別のチャンネルへ置いたパネルは片付ける
            await sticky.unpin_kind(guild.id, "intro_panel", keep=channel.id)
        note = ""
        try:
            if isinstance(channel, discord.ForumChannel):
                # フォーラムは投稿ごとにスレッドが分かれるので、パネルの投稿を一番上に固定して返信できないようにする
                created = await channel.create_thread(name="自己紹介はこちらから", embed=panel_embed(), view=IntroPanelView())
                try:
                    await created.thread.edit(pinned=True, locked=True)
                except discord.HTTPException:
                    note = "（パネルを一番上に固定できませんでした。BOTに「スレッドの管理」権限が必要です）"
            elif sticky:
                await sticky.pin(channel, "intro_panel")  # 新しいメッセージが来るたびに一番下へ送り直す
            else:
                await channel.send(embed=panel_embed(), view=IntroPanelView())
        except discord.HTTPException as err:
            return False, (f"チャンネルは設定しましたが、パネルを投稿できませんでした（{err.text or err.status}）。"
                           "BOTの権限と、フォーラムなら「タグ必須」設定を確認してください。")
        how = "一番上に固定" if isinstance(channel, discord.ForumChannel) else "ピン止め"
        return True, f"自己紹介チャンネルを #{channel.name} に設定し、パネルを{how}しました。{note}"


async def setup(bot):
    await bot.add_cog(IntroCog(bot))
    bot.add_view(IntroPanelView())
    bot.add_dynamic_items(IntroPostButton)
