"""投票: 運営が作ると、ゲージで結果が見えるパネルが投稿される。メンバーはリストから選んで投票する。

- 作る: /poll create（入力フォーム）か、Web ダッシュボードの「投票」
- パネルのリスト・ボタンは custom_id（"poll:<ID>:..."）で見分けるので、BOTを再起動しても使える
- 票が入るたびに数秒まとめてパネルを書き直す（Discord の回数制限に当たらないように）
- 締め切りの時刻になったら自動で締め切り、パネルを最終結果にする
"""
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import features, polls as PL
from economy.emojis import e, pe

REFRESH_SECONDS = 3


def panel_embed(poll: dict, counts: dict, voters: int) -> discord.Embed:
    color = PL.COLOR_OPEN if poll["status"] == "open" else PL.COLOR_CLOSED
    return discord.Embed(description=PL.panel_text(poll, counts, voters), color=color)


def panel_view(poll: dict) -> discord.ui.View | None:
    if poll["status"] != "open":
        return None
    view = discord.ui.View(timeout=None)
    view.add_item(PollSelect(poll["id"], poll["options"], poll["max_choices"]))
    view.add_item(PollButton(poll["id"], "me"))
    view.add_item(PollButton(poll["id"], "clear"))
    return view


# ==========================================
# パネルのリスト・ボタン
# ==========================================
class PollSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"poll:(?P<pid>\d+):pick"):
    def __init__(self, pid: int, options: list[str] | None = None, max_choices: int = 1, select_options=None):
        if select_options is None:
            select_options = [discord.SelectOption(label=label[:100], value=str(i), emoji=PL.NUMBERS[i] if i < len(PL.NUMBERS) else None)
                              for i, label in enumerate(options or [])]
        placeholder = "選んで投票する" if max_choices <= 1 else f"選んで投票する（{max_choices}つまで）"
        super().__init__(discord.ui.Select(custom_id=f"poll:{pid}:pick", placeholder=placeholder, min_values=1,
                                           max_values=max(1, min(max_choices, len(select_options))), options=select_options))
        self.pid = pid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["pid"]), max_choices=item.max_values, select_options=item.options)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "poll")

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("PollCog")
        if cog:
            values = (interaction.data or {}).get("values") or []
            await cog.on_vote(interaction, self.pid, [int(v) for v in values if str(v).isdigit()])


BUTTONS = {"me": ("自分の投票", "list", discord.ButtonStyle.secondary), "clear": ("投票を取り消す", "reset", discord.ButtonStyle.secondary)}


class PollButton(discord.ui.DynamicItem[discord.ui.Button], template=r"poll:(?P<pid>\d+):(?P<action>me|clear)"):
    def __init__(self, pid: int, action: str):
        label, icon, style = BUTTONS[action]
        super().__init__(discord.ui.Button(label=label, emoji=pe(icon), style=style, custom_id=f"poll:{pid}:{action}"))
        self.pid, self.action = pid, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["pid"]), match["action"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "poll")

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("PollCog")
        if not cog:
            return
        if self.action == "me":
            await cog.on_me(interaction, self.pid)
        else:
            await cog.on_vote(interaction, self.pid, [])


# ==========================================
# 作成フォーム（/poll create）
# ==========================================
class PollModal(discord.ui.Modal, title="投票を作る"):
    poll_title = discord.ui.TextInput(label="タイトル", max_length=PL.TITLE_MAX, placeholder="例: 次のイベントで遊ぶゲームは？")
    description = discord.ui.TextInput(label="説明（任意）", style=discord.TextStyle.paragraph, max_length=PL.DESC_MAX, required=False)
    options = discord.ui.TextInput(label=f"選択肢（1行に1つ・{PL.MIN_OPTIONS}〜{PL.MAX_OPTIONS}個）", style=discord.TextStyle.paragraph,
                                   placeholder="VALORANT\nApex\nマイクラ", max_length=1000)
    hours = discord.ui.TextInput(label="締め切り（何時間後か・空欄なら手動で締め切る）", required=False, max_length=5, placeholder="例: 24")
    max_choices = discord.ui.TextInput(label="1人が選べる数（空欄なら1つ）", required=False, max_length=2, placeholder="1")

    def __init__(self, cog: "PollCog", channel, hide_results: bool):
        super().__init__()
        self.cog, self.channel, self.hide_results = cog, channel, hide_results

    async def on_submit(self, interaction: discord.Interaction):
        closes_at = None
        if self.hours.value.strip():
            try:
                hours = float(self.hours.value.strip())
            except ValueError:
                return await interaction.response.send_message(f"{e('cross')}締め切りは「24」のように時間の数で入力してください。", ephemeral=True)
            closes_at = int(time.time() + hours * 3600)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            poll = await self.cog.create(interaction.guild, self.channel, interaction.user, title=self.poll_title.value,
                                         description=self.description.value, options=PL.parse_options(self.options.value),
                                         max_choices=self.max_choices.value.strip() or 1, closes_at=closes_at,
                                         hide_results=self.hide_results)
        except PL.PollError as err:
            return await interaction.followup.send(f"{e('cross')}{err}", ephemeral=True)
        await interaction.followup.send(f"{e('check')}投票を投稿しました → {poll['url']}", ephemeral=True)


# ==========================================
# Cog
# ==========================================
class PollCog(commands.Cog):
    poll = app_commands.Group(name="poll", description="【管理者】投票の作成・締め切り", guild_only=True,
                              default_permissions=discord.Permissions(administrator=True))

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.dirty: set[int] = set()

    async def cog_load(self):
        self.refresh_loop.start()
        self.close_loop.start()

    async def cog_unload(self):
        self.refresh_loop.cancel()
        self.close_loop.cancel()

    # ------------------------------------------------------------ 作る・書き直す・締め切る（ダッシュボードからも使う）
    async def create(self, guild, channel, author, *, title, description, options, max_choices, closes_at, hide_results) -> dict:
        """投票を作ってパネルを投稿する。だめなら PollError"""
        data = PL.validate(title, description, options, max_choices, closes_at, time.time())
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            raise PL.PollError(f"BOTが #{channel.name} に投稿できません。チャンネルの権限で「メッセージを送信」と「埋め込みリンク」を許可してください。")
        pid = await PL.create(guild.id, **data, hide_results=hide_results, created_by=author.id if author else None)
        poll = await PL.get(pid)
        try:
            msg = await channel.send(embed=panel_embed(poll, {}, 0), view=panel_view(poll))
        except discord.HTTPException as err:
            await PL.delete(pid)
            raise PL.PollError(f"投稿できませんでした（{err.text or err.status}）。BOTの権限を確認してください。")
        await PL.set_message(pid, channel.id, msg.id)
        poll = await PL.get(pid)
        poll["url"] = msg.jump_url
        return poll

    def message_of(self, poll: dict):
        channel = self.bot.get_channel(poll["channel_id"]) if poll.get("channel_id") else None
        return channel.get_partial_message(poll["message_id"]) if channel and poll.get("message_id") else None

    async def refresh(self, pid: int):
        poll = await PL.get(pid)
        msg = self.message_of(poll) if poll else None
        if not msg:
            return
        counts, voters = await PL.counts(pid)
        try:
            await msg.edit(embed=panel_embed(poll, counts, voters), view=panel_view(poll))
        except discord.NotFound:
            pass
        except discord.HTTPException as err:
            print(f"[Poll] パネルを更新できませんでした ({pid}): {err}")

    async def close_one(self, pid: int) -> bool:
        if not await PL.close(pid):
            return False
        self.dirty.discard(pid)
        await self.refresh(pid)
        poll = await PL.get(pid)
        msg = self.message_of(poll)
        if msg:
            try:
                await msg.reply(f"{e('lock')}「{poll['title']}」の投票を締め切りました。結果は上のパネルを見てください。",
                                mention_author=False, silent=True)
            except discord.HTTPException:
                pass
        return True

    async def delete_one(self, pid: int):
        poll = await PL.get(pid)
        msg = self.message_of(poll) if poll else None
        if msg:
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
        self.dirty.discard(pid)
        await PL.delete(pid)

    # ------------------------------------------------------------ 定期処理
    @tasks.loop(seconds=REFRESH_SECONDS)
    async def refresh_loop(self):
        pids, self.dirty = self.dirty, set()
        for pid in pids:
            await self.refresh(pid)

    @tasks.loop(seconds=30)
    async def close_loop(self):
        for poll in await PL.list_expired(time.time()):
            await self.close_one(poll["id"])

    @refresh_loop.before_loop
    @close_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    @close_loop.error
    async def _close_error(self, err):
        print(f"[Poll] 締め切りの処理でエラー: {err!r}")

    # ------------------------------------------------------------ 投票
    async def on_vote(self, interaction: discord.Interaction, pid: int, choices: list[int]):
        try:
            poll = await PL.vote(pid, interaction.guild_id, interaction.user.id, choices, time.time())
        except PL.PollError as err:
            return await interaction.response.send_message(f"{e('cross')}{err}", ephemeral=True)
        self.dirty.add(pid)
        if not choices:
            return await interaction.response.send_message(f"{e('reset')}投票を取り消しました。", ephemeral=True)
        picked = "、".join(f"**{poll['options'][c]}**" for c in sorted(choices))
        note = "\n-# 結果は締め切り後にパネルに出ます。" if poll["hide_results"] else ""
        await interaction.response.send_message(f"{e('check')}{picked} に投票しました。選び直すと入れ替わります。{note}", ephemeral=True)

    async def on_me(self, interaction: discord.Interaction, pid: int):
        poll = await PL.get(pid)
        if not poll:
            return await interaction.response.send_message(f"{e('cross')}この投票は見つかりません。", ephemeral=True)
        mine = await PL.my_choices(pid, interaction.user.id)
        text = "、".join(f"**{poll['options'][c]}**" for c in mine if c < len(poll["options"])) if mine else "まだ投票していません。"
        await interaction.response.send_message(f"{e('list')}あなたの投票: {text}", ephemeral=True)

    # ------------------------------------------------------------ コマンド
    async def open_autocomplete(self, interaction: discord.Interaction, current: str):
        out = []
        for p in await PL.list_guild(interaction.guild_id):
            if p["status"] == "open" and current.lower() in p["title"].lower():
                out.append(app_commands.Choice(name=f"#{p['id']} {p['title']}"[:100], value=str(p["id"])))
        return out[:25]

    @poll.command(name="create", description="【管理者】投票を作って、このチャンネル（または指定したチャンネル）に投稿します")
    @app_commands.describe(channel="投稿するチャンネル（空欄ならこのチャンネル）", hide_results="締め切りまで結果を隠す")
    async def cmd_create(self, interaction: discord.Interaction, channel: discord.TextChannel = None, hide_results: bool = False):
        target = channel or interaction.channel
        if not isinstance(target, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(f"{e('cross')}テキストチャンネルを指定してください。", ephemeral=True)
        await interaction.response.send_modal(PollModal(self, target, hide_results))

    @poll.command(name="close", description="【管理者】受付中の投票を締め切ります")
    @app_commands.describe(poll="締め切る投票")
    @app_commands.autocomplete(poll=open_autocomplete)
    async def cmd_close(self, interaction: discord.Interaction, poll: str):
        target = await PL.get(int(poll)) if poll.isdigit() else None
        if not target or target["guild_id"] != str(interaction.guild_id):
            return await interaction.response.send_message(f"{e('cross')}候補から投票を選んでください。", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        done = await self.close_one(target["id"])
        await interaction.followup.send(f"{e('check')}「{target['title']}」を締め切りました。" if done else f"{e('alert')}すでに締め切られています。", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(PollCog(bot))
    bot.add_dynamic_items(PollSelect, PollButton)
