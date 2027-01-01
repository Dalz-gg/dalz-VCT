"""Twitch の配信通知（設定はダッシュボードの「Twitch通知」。データと API は economy/twitch_notify.py）。

数分ごとに登録した配信者が配信中かを調べ、始まったら決めたチャンネルに通知を送る。
終わったら、その通知を「配信終了」（配信時間つき）に書き換える。コマンドは作らない。
"""
from __future__ import annotations

import time

import discord
from discord.ext import commands, tasks

from economy import features
from economy import twitch_notify as TN
from economy.emojis import e, pe

POLL_MINUTES = 2
COLOR = 0x9146FF
ENDED_COLOR = 0x3A3B40
USER_TTL = 6 * 3600


def watch_view(login: str, live: bool) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="配信を見る" if live else "チャンネルを見る", style=discord.ButtonStyle.link,
                                    url=f"https://www.twitch.tv/{login}", emoji=pe("stream")))
    return view


def _name(stream: dict | None, user: dict | None, login: str) -> str:
    return (stream or {}).get("user_name") or (user or {}).get("display_name") or login


def live_embed(login: str, stream: dict, user: dict | None, now: float, test: bool = False) -> discord.Embed:
    name = _name(stream, user, login)
    started = int(TN.parse_time(stream.get("started_at")) or now)
    lines = [f"## {e('stream')}{discord.utils.escape_markdown(name)} が配信中"]
    title = (stream.get("title") or "").strip()
    if title:
        lines.append(f"### [{discord.utils.escape_markdown(title)[:200]}](https://www.twitch.tv/{login})")
    if stream.get("game_name"):
        lines.append(f"{e('gamepad')}{discord.utils.escape_markdown(stream['game_name'])}")
    if stream.get("viewer_count") is not None:
        lines.append(f"{e('users')}視聴者 **{int(stream['viewer_count']):,}人**")
    lines += ["", f"-# <t:{started}:R>から配信中 ・ 視聴者数は{POLL_MINUTES}分ごとに更新"]
    if test:
        lines.append("-# ダッシュボードからのテスト送信です")
    embed = discord.Embed(description="\n".join(lines), color=COLOR, url=f"https://www.twitch.tv/{login}")
    if user and user.get("profile_image_url"):
        embed.set_thumbnail(url=user["profile_image_url"])
    image = TN.preview_url(stream, now)
    if image:
        embed.set_image(url=image)
    return embed


def ended_embed(login: str, state: dict, user: dict | None, ended_at: float) -> discord.Embed:
    name = (user or {}).get("display_name") or login
    lines = [f"## {e('stream')}{discord.utils.escape_markdown(name)} の配信は終了しました"]
    if state.get("title"):
        lines.append(f"### {discord.utils.escape_markdown(state['title'])[:200]}")
    if state.get("game"):
        lines.append(f"{e('gamepad')}{discord.utils.escape_markdown(state['game'])}")
    if state.get("peak"):
        lines.append(f"{e('users')}最大視聴者 **{int(state['peak']):,}人**")
    sub = []
    if state.get("started_at"):
        sub.append(f"配信時間 {TN.duration_text(ended_at - state['started_at'])}")
    sub.append(f"<t:{int(ended_at)}:f> に終了")
    lines += ["", "-# " + " ・ ".join(sub)]
    embed = discord.Embed(description="\n".join(lines), color=ENDED_COLOR)
    if user and user.get("profile_image_url"):
        embed.set_thumbnail(url=user["profile_image_url"])
    return embed


def notify_content(settings: dict, name: str, ping: bool = True) -> tuple[str | None, discord.AllowedMentions]:
    text = TN.render_message(settings.get("message") or "", name)
    role = settings.get("role")
    if role:
        text = f"<@&{role}> {text}".strip()
    allowed = discord.AllowedMentions(everyone=False, users=False,
                                      roles=[discord.Object(int(role))] if role and ping else False)
    return text or None, allowed


class TwitchNotifyCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api = TN.TwitchAPI()
        self.user_cache: dict[str, tuple[float, dict]] = {}
        self.last_error: str | None = None

    async def cog_load(self):
        self.poll.start()

    async def cog_unload(self):
        self.poll.cancel()
        await self.api.close()

    async def users_for(self, logins: list[str]) -> dict[str, dict]:
        now = time.time()
        need = [l for l in logins if l not in self.user_cache or now - self.user_cache[l][0] > USER_TTL]
        if need:
            try:
                found = await self.api.users(need)
            except TN.TwitchError:
                found = {}
            for login, user in found.items():
                self.user_cache[login] = (now, user)
        return {l: self.user_cache[l][1] for l in logins if l in self.user_cache}

    async def active_guilds(self) -> list[tuple[discord.Guild, dict]]:
        out = []
        for gid, settings in (await TN.all_settings()).items():
            guild = self.bot.get_guild(int(gid))
            if not guild or not settings["enabled"] or not settings["channel"] or not settings["streamers"]:
                continue
            if not await features.is_on(guild.id, "twitch_notify"):
                continue
            out.append((guild, settings))
        return out

    @tasks.loop(minutes=POLL_MINUTES)
    async def poll(self):
        if not self.api.enabled:
            return
        guilds = await self.active_guilds()
        logins = sorted({l for _, s in guilds for l in s["streamers"]})
        if not logins:
            return
        try:
            streams = await self.api.streams(logins)
        except TN.TwitchError as err:
            if str(err) != self.last_error:
                print(f"[Twitch] {err}")
            self.last_error = str(err)
            return
        self.last_error = None
        users = await self.users_for(sorted(streams)) if streams else {}
        for guild, settings in guilds:
            try:
                await self.check_guild(guild, settings, streams, users, time.time())
            except Exception as err:  # 1 つのサーバーの失敗で、ほかを止めない
                print(f"[Twitch] {guild.id}: {err!r}")

    @poll.before_loop
    async def before_poll(self):
        await self.bot.wait_until_ready()

    async def check_guild(self, guild: discord.Guild, settings: dict, streams: dict, users: dict, now: float):
        channel = guild.get_channel(int(settings["channel"]))
        states = await TN.states(guild.id)
        for login in settings["streamers"]:
            stream, state = streams.get(login), states.get(login)
            action = TN.decide(state, stream, now)
            if action == "none":
                continue
            if action == "miss":
                await TN.put_state(guild.id, login, missed=(state.get("missed") or 0) + 1)
            elif action == "end":
                ended = state.get("seen_at") or now
                user = (await self.users_for([login])).get(login)
                await self._edit(guild, state, embed=ended_embed(login, state, user, ended), view=watch_view(login, False))
                await TN.put_state(guild.id, login, ended_at=ended, missed=0)
            elif action == "update":
                viewers = stream.get("viewer_count")
                values = {"seen_at": now, "missed": 0, "viewers": viewers, "peak": max(state.get("peak") or 0, viewers or 0)}
                if (stream.get("title"), stream.get("game_name"), viewers) != (state.get("title"), state.get("game"), state.get("viewers")):
                    await self._edit(guild, state, embed=live_embed(login, stream, users.get(login), now), view=watch_view(login, True))
                    values.update(title=stream.get("title"), game=stream.get("game_name"))
                await TN.put_state(guild.id, login, **values)
            elif action == "resume":
                edited = await self._edit(guild, state, embed=live_embed(login, stream, users.get(login), now),
                                          view=watch_view(login, True))
                if edited:
                    await TN.put_state(guild.id, login, stream_id=stream["id"], ended_at=None, missed=0, seen_at=now,
                                       title=stream.get("title"), game=stream.get("game_name"),
                                       viewers=stream.get("viewer_count"),
                                       peak=max(state.get("peak") or 0, stream.get("viewer_count") or 0))
                else:
                    await self._start(guild, channel, settings, login, stream, users.get(login), now)
            elif action == "start":
                await self._start(guild, channel, settings, login, stream, users.get(login), now)

    async def _start(self, guild, channel, settings, login, stream, user, now):
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            return
        content, allowed = notify_content(settings, _name(stream, user, login))
        try:
            msg = await channel.send(content=content, embed=live_embed(login, stream, user, now),
                                     view=watch_view(login, True), allowed_mentions=allowed)
        except discord.HTTPException as err:
            print(f"[Twitch] {guild.id}: 通知を送れませんでした: {err}")
            return
        await TN.put_state(guild.id, login, stream_id=stream["id"], channel_id=str(channel.id), message_id=str(msg.id),
                           started_at=TN.parse_time(stream.get("started_at")) or now, ended_at=None, seen_at=now,
                           missed=0, title=stream.get("title"), game=stream.get("game_name"),
                           viewers=stream.get("viewer_count"), peak=stream.get("viewer_count") or 0)

    async def _edit(self, guild, state, **kwargs) -> bool:
        channel = guild.get_channel_or_thread(int(state["channel_id"])) if state.get("channel_id") else None
        if channel is None or not state.get("message_id"):
            return False
        try:
            await channel.get_partial_message(int(state["message_id"])).edit(**kwargs)
            return True
        except discord.HTTPException:
            return False

    async def send_test(self, guild: discord.Guild, settings: dict) -> discord.abc.Messageable:
        """ダッシュボードの「試しに送る」: 1 人目の配信者で、通知の見本を送る（ロールのメンションは鳴らさない）"""
        channel = guild.get_channel(int(settings["channel"])) if settings.get("channel") else None
        if not isinstance(channel, discord.TextChannel):
            raise TN.TwitchError("先に通知を送るチャンネルを選んで保存してください。")
        if not settings["streamers"]:
            raise TN.TwitchError("先に配信者を登録して保存してください。")
        login = settings["streamers"][0]
        now = time.time()
        user = (await self.api.users([login])).get(login)
        if not user:
            raise TN.TwitchError(f"Twitch に「{login}」というユーザーが見つかりません。")
        stream = (await self.api.streams([login])).get(login) or {
            "id": "test", "user_name": user.get("display_name"), "title": "（ここに配信のタイトルが入ります）",
            "game_name": "VALORANT", "started_at": None, "thumbnail_url": ""}
        content, allowed = notify_content(settings, _name(stream, user, login), ping=False)
        await channel.send(content=content, embed=live_embed(login, stream, user, now, test=True),
                           view=watch_view(login, True), allowed_mentions=allowed)
        return channel


async def setup(bot):
    await bot.add_cog(TwitchNotifyCog(bot))
