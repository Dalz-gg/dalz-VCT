"""Twitch の配信通知（設定はダッシュボードの「Twitch通知」。データと API は economy/twitch_notify.py）。

数分ごとに登録した配信者が配信中かを調べ、始まったら決めたチャンネルに通知を送る。
終わったら、その通知を「配信終了」（配信時間つき）に書き換える。コマンドは作らない。
"""
from __future__ import annotations

import time
from pathlib import Path

import discord
from discord.ext import commands, tasks

from economy import features
from economy import twitch_notify as TN
from economy.emojis import e, pe

POLL_MINUTES = 2
COLOR = 0x9146FF
ENDED_COLOR = 0x3A3B40
USER_TTL = 6 * 3600
IMAGES = Path(__file__).resolve().parent.parent / "data" / "images"
STATUS_IMAGE = {True: "twitch_online.png", False: "twitch_offline.png"}  # ヘッダーの左の丸い画像（赤: ONLINE / 灰: OFFLINE）


def status_file(live: bool) -> discord.File | None:
    """ヘッダーの画像を添付ファイルにする（無ければ None。画像なしのヘッダーになる）"""
    path = IMAGES / STATUS_IMAGE[live]
    return discord.File(path, filename=STATUS_IMAGE[live]) if path.is_file() else None


def watch_view(login: str, live: bool) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="配信を見る" if live else "チャンネルを見る", style=discord.ButtonStyle.link,
                                    url=f"https://www.twitch.tv/{login}", emoji=pe("stream")))
    return view


def _name(stream: dict | None, user: dict | None, login: str) -> str:
    return (stream or {}).get("user_name") or (user or {}).get("display_name") or login


def _link_text(text: str) -> str:
    return discord.utils.escape_markdown(text).replace("[", "\\[").replace("]", "\\]")[:200]


def _body(name: str, login: str, title: str | None, game: str | None, people: str | None) -> list[str]:
    """配信者名 → 1 行あけて タイトル（リンク）→ 1 行あけて カテゴリーと視聴者（改行だけ）"""
    lines = [f"## {e('stream')}{discord.utils.escape_markdown(name)}"]
    if title:
        lines += ["", f"**[{_link_text(title)}](https://www.twitch.tv/{login})**"]
    info = []
    if game:
        info.append(f"{e('gamepad')}カテゴリー：**{discord.utils.escape_markdown(game)}**")
    if people:
        info.append(people)
    if info:
        lines += [""] + info
    return lines


def _header(embed: discord.Embed, login: str, live: bool):
    file = status_file(live)
    embed.set_author(name="ONLINE" if live else "OFFLINE", url=f"https://www.twitch.tv/{login}",
                     icon_url=f"attachment://{file.filename}" if file else None)
    return file


def live_embed(login: str, stream: dict, user: dict | None, now: float, test: bool = False) -> tuple[discord.Embed, discord.File | None]:
    started = TN.parse_time(stream.get("started_at")) or now
    viewers = stream.get("viewer_count")
    lines = _body(_name(stream, user, login), login, (stream.get("title") or "").strip(), stream.get("game_name"),
                  f"{e('users')}視聴者：**{int(viewers):,}人**" if viewers is not None else None)
    if test:
        lines += ["", "-# ダッシュボードからのテスト送信です"]
    embed = discord.Embed(description="\n".join(lines), color=COLOR)
    file = _header(embed, login, True)
    embed.set_footer(text=f"配信時間：{TN.duration_text(now - started)}")
    if user and user.get("profile_image_url"):
        embed.set_thumbnail(url=user["profile_image_url"])
    image = TN.preview_url(stream, now)
    if image:
        embed.set_image(url=image)
    return embed, file


def ended_embed(login: str, state: dict, user: dict | None, ended_at: float) -> tuple[discord.Embed, discord.File | None]:
    name = (user or {}).get("display_name") or login
    lines = _body(name, login, state.get("title"), state.get("game"),
                  f"{e('users')}最大視聴者：**{int(state['peak']):,}人**" if state.get("peak") else None)
    embed = discord.Embed(description="\n".join(lines), color=ENDED_COLOR)
    file = _header(embed, login, False)
    if state.get("started_at"):
        embed.set_footer(text=f"配信時間：{TN.duration_text(ended_at - state['started_at'])}")
    if user and user.get("profile_image_url"):
        embed.set_thumbnail(url=user["profile_image_url"])
    return embed, file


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
                await self._edit(guild, state, *ended_embed(login, state, user, ended), view=watch_view(login, False))
                await TN.put_state(guild.id, login, ended_at=ended, missed=0)
            elif action == "update":
                viewers = stream.get("viewer_count")
                values = {"seen_at": now, "missed": 0, "viewers": viewers, "peak": max(state.get("peak") or 0, viewers or 0)}
                # 視聴者数とフッターの配信時間を新しくするため、毎回書き換える
                await self._edit(guild, state, *live_embed(login, stream, users.get(login), now), view=watch_view(login, True))
                values.update(title=stream.get("title"), game=stream.get("game_name"))
                await TN.put_state(guild.id, login, **values)
            elif action == "resume":
                edited = await self._edit(guild, state, *live_embed(login, stream, users.get(login), now),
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
            embed, file = live_embed(login, stream, user, now)
            msg = await channel.send(content=content, embed=embed, view=watch_view(login, True), allowed_mentions=allowed,
                                     **({"file": file} if file else {}))
        except discord.HTTPException as err:
            print(f"[Twitch] {guild.id}: 通知を送れませんでした: {err}")
            return
        await TN.put_state(guild.id, login, stream_id=stream["id"], channel_id=str(channel.id), message_id=str(msg.id),
                           started_at=TN.parse_time(stream.get("started_at")) or now, ended_at=None, seen_at=now,
                           missed=0, title=stream.get("title"), game=stream.get("game_name"),
                           viewers=stream.get("viewer_count"), peak=stream.get("viewer_count") or 0)

    async def _edit(self, guild, state, embed, file, **kwargs) -> bool:
        """通知を書き換える（ヘッダーの画像は毎回付け直す。前の形の通知にも画像が付くように）"""
        channel = guild.get_channel_or_thread(int(state["channel_id"])) if state.get("channel_id") else None
        if channel is None or not state.get("message_id"):
            return False
        try:
            await channel.get_partial_message(int(state["message_id"])).edit(embed=embed, attachments=[file] if file else [], **kwargs)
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
        embed, file = live_embed(login, stream, user, now, test=True)
        await channel.send(content=content, embed=embed, view=watch_view(login, True), allowed_mentions=allowed,
                           **({"file": file} if file else {}))
        return channel


async def setup(bot):
    await bot.add_cog(TwitchNotifyCog(bot))
