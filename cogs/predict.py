"""試合ごとの予想。

- VCT FAN（非公式ファンサイト）の公開 API で、開始が近づいた試合（両チーム決定・開始時刻決定）の予想を
  Web ダッシュボードの「BOTの設定」の「予想の投稿先」(prediction_channel) に1試合ずつ自動で投稿する。未設定のサーバーでは何もしない
- 試合開始の時刻（または API で試合が始まった・終わった時点）で締め切り、結果が出たら自動で精算する
- チームを選ぶだけでも参加でき、FPも賭けた人どうしで分け合う（計算は economy/predictions.py）
- 運営は /predict_admin create で試合に関係ない2択の予想も作れる（結果は /predict_admin settle で確定）
"""
import datetime
import time
import unicodedata

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from economy import config, features, predictions as P, reply, settings
from economy.db import EconomyDB
from economy.emojis import e, pe
from vctfan import client

RED = 0xFF4655
PT = config.POINT_EMOJI
JST = datetime.timezone(datetime.timedelta(hours=9))

FETCH_COUNT = 40          # API から取る試合数（これから / 結果 それぞれ）
REFRESH_SECONDS = 10      # 予想が入ったメッセージをまとめて更新する間隔（編集しすぎないように）
RETRY_AFTER = 30 * 60     # 投稿に失敗した試合を次に試すまでの秒数
STALE_AFTER = 24 * 3600   # 締切からこれだけ経っても結果が出ない予想は、一覧で運営に知らせる
STATUS_LABELS = {"open": "受付中", "closed": "結果待ち", "settled": "結果確定", "cancelled": "中止"}


# ==========================================
# 表示（純粋な関数）
# ==========================================
def jump_url(pred: dict) -> str | None:
    if not pred.get("message_id"):
        return None
    return f"https://discord.com/channels/{pred['guild_id']}/{pred['channel_id']}/{pred['message_id']}"


def option_name(pred: dict, side: int) -> str:
    return pred[f"option{side}"]


def _bar(ratio: float, length: int = 12) -> str:
    filled = round(ratio * length)
    return "█" * filled + "░" * (length - filled)


def _where(pred: dict) -> str:
    meta = pred.get("meta") or {}
    round_ = " ".join(x for x in (meta.get("stage"), meta.get("round")) if x)
    parts = [meta.get("tournament"), round_, f"Bo{meta['best_of']}" if meta.get("best_of") else None]
    return "・".join(p for p in parts if p)


def _option_field(pred: dict, side: int, t: dict) -> tuple[str, str]:
    count = t[1]["count"] + t[2]["count"]
    pool = t[1]["dp"] + t[2]["dp"]
    pct1 = round(t[1]["count"] * 100 / count) if count else 0
    pct = pct1 if side == 1 else (100 - pct1 if count else 0)
    mine = t[side]
    odds = f"{pool / mine['dp']:.2f}倍" if mine["dp"] else "---"
    mark = e("dot_red") if side == 1 else e("dot_blue")
    won = f" {e('trophy')}" if pred.get("winner") == side else ""
    name = f"{mark}{option_name(pred, side)}{won}"
    value = f"`{_bar(pct / 100)}` **{pct}%**\n{mine['count']}人 ・ {PT} {mine['dp']:,}\n倍率 {odds}"
    return name, value


def _status_text(pred: dict, t: dict) -> str:
    status = pred["status"]
    if status == "open":
        return ("チームを選ぶだけでも参加できます（的中数・連続的中の記録になります）。\n"
                f"FPも賭けると、外れた側に賭けられたFPを当たった側で賭け金に応じて分け合います（{P.MIN_BET} FP から）。")
    if status == "closed":
        return f"{e('lock')}受付は締め切りました。結果が出たら自動で精算します。"
    if status == "cancelled":
        return f"{e('alert')}この予想は中止になりました。賭けたFPは全額返しました。"
    winner = pred["winner"]
    count = t[1]["count"] + t[2]["count"]
    correct = t[winner]["count"]
    text = f"{e('trophy')}勝者: **{option_name(pred, winner)}**\n{e('check')}的中 {correct} / {count}人"
    if count:
        text += f"（{round(correct * 100 / count)}%）"
    pool = t[1]["dp"] + t[2]["dp"]
    if pool and (t[1]["dp"] == 0 or t[2]["dp"] == 0):
        text += f"\n{e('points')}FPの賭けが片側だけだったので、賭けたFPはそのまま返しました。"
    elif pool:
        text += f"\n{e('points')}{PT} {pool:,} を当たった人で分け合いました。"
    return text


def prediction_embed(pred: dict, t: dict) -> discord.Embed:
    """予想のメッセージの埋め込み。t は predictions.tally の結果"""
    status = pred["status"]
    icon = {"open": "predict", "closed": "lock", "settled": "trophy", "cancelled": "cross"}[status]
    kind = "試合予想" if pred["kind"] == "match" else "予想"
    embed = discord.Embed(title=f"{e(icon)}{kind}【{STATUS_LABELS[status]}】", url=pred.get("url") or None, color=RED)
    lines = [f"### {pred['title']}"]
    where = _where(pred)
    if where:
        lines.append(f"-# {where}")
    ts = pred["closes_at"]
    label = "試合開始" if pred["kind"] == "match" else "締切"
    lines.append(f"{e('clock')}{label} <t:{ts}:F>（<t:{ts}:R>）")
    if pred.get("url"):
        lines.append(f"[{e('link')}VCT FAN の試合ページ]({pred['url']})")
    lines.append("")
    lines.append(_status_text(pred, t))
    embed.description = "\n".join(lines)
    for side in (1, 2):
        name, value = _option_field(pred, side, t)
        embed.add_field(name=name, value=value, inline=True)
    count = t[1]["count"] + t[2]["count"]
    pool = t[1]["dp"] + t[2]["dp"]
    embed.set_footer(text=f"参加 {count}人 ・ 賭け {pool:,} FP ・ 予想ID {pred['id']}")
    return embed


def prediction_view(pred: dict) -> discord.ui.View | None:
    """受付中だけボタンを付ける"""
    if pred["status"] != "open":
        return None
    view = discord.ui.View(timeout=None)
    for action in ("1", "2", "bet", "me"):
        view.add_item(PredictButton(pred["id"], action, pred))
    return view


def result_text(s: P.Settlement) -> str:
    """精算・中止のあとにチャンネルへ流す短いお知らせ"""
    pred = s.prediction
    if s.winner is None:
        text = f"{e('alert')}予想「**{pred['title']}**」は中止になりました。"
        return text + (f"賭けられた {PT} {s.pool:,} は全額返しました。" if s.pool else "")
    text = f"{e('trophy')}予想「**{pred['title']}**」の結果: **{option_name(pred, s.winner)}** の勝ち！ 的中 {s.correct} / {s.picks}人"
    if s.pool and s.refunded:
        text += f"\n-# FPの賭けが片側だけだったので、賭けたFPはそのまま返しました。"
    elif s.pool:
        text += f"\n-# {PT} {s.pool:,} を当たった人で分け合いました。"
    return text


def parse_amount(text: str) -> int | None:
    text = unicodedata.normalize("NFKC", text or "").replace(",", "").strip()
    return int(text) if text.isdigit() else None


# ==========================================
# ボタン・入力フォーム
# ==========================================
class PredictButton(discord.ui.DynamicItem[discord.ui.Button], template=r"predict:(?P<pid>\d+):(?P<action>1|2|bet|me)"):
    """予想のメッセージのボタン（custom_id に予想IDが入っているので、BOTを再起動しても反応する）"""

    def __init__(self, pid: int, action: str, pred: dict | None = None):
        if action in ("1", "2"):
            label = option_name(pred, int(action))[:80] if pred else f"選択肢{action}"
            button = discord.ui.Button(label=label, emoji=pe("dot_red" if action == "1" else "dot_blue"),
                                       style=discord.ButtonStyle.danger if action == "1" else discord.ButtonStyle.primary)
        elif action == "bet":
            button = discord.ui.Button(label="FPを賭ける", emoji=pe("points"), style=discord.ButtonStyle.secondary)
        else:
            button = discord.ui.Button(label="自分の予想", emoji=pe("list"), style=discord.ButtonStyle.secondary)
        button.custom_id = f"predict:{pid}:{action}"
        super().__init__(button)
        self.pid, self.action = pid, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["pid"]), match["action"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return not await features.deny(interaction, "predict")

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("PredictCog")
        if cog is None or not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}BOTの準備ができていません。", ephemeral=True)
        if self.action in ("1", "2"):
            await cog.on_pick(interaction, self.pid, int(self.action))
        elif self.action == "bet":
            await cog.on_bet_button(interaction, self.pid)
        else:
            await cog.on_me_button(interaction, self.pid)


class BetModal(discord.ui.Modal):
    def __init__(self, cog: "PredictCog", pred: dict, choice: int, balance: int, bet: int):
        super().__init__(title=f"{option_name(pred, choice)} にFPを賭ける"[:45])
        self.cog, self.pid, self.choice = cog, pred["id"], choice
        label = f"賭けるFP（{P.MIN_BET}以上・所持 {balance:,}）"
        if bet:
            label = f"追加で賭けるFP（今 {bet:,}・所持 {balance:,}）"
        self.amount = discord.ui.TextInput(label=label[:45], placeholder="例: 100", min_length=1, max_length=9)
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.on_bet_submit(interaction, self.pid, self.choice, self.amount.value)


# ==========================================
# Cog
# ==========================================
def is_manager(user) -> bool:
    return isinstance(user, discord.Member) and user.guild_permissions.manage_guild


class PredictCog(commands.Cog):
    predict = app_commands.Group(name="predict", description="試合の予想（的中率・連続的中・FP）", guild_only=True)
    predict_admin = app_commands.Group(name="predict_admin", description="【管理者】予想の作成・確定・中止", guild_only=True,
                                       default_permissions=discord.Permissions(administrator=True))

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self.dirty: set[int] = set()             # 表示の更新待ちの予想ID
        self.failed: dict[tuple[int, int], float] = {}  # (サーバー, 試合ID) → 投稿に失敗した時刻

    async def cog_load(self):
        self.session = aiohttp.ClientSession(trust_env=True)  # HTTPS_PROXY などの環境変数があれば従う
        self.tick.start()
        self.refresh_loop.start()

    async def cog_unload(self):
        self.tick.cancel()
        self.refresh_loop.cancel()
        if self.session:
            await self.session.close()

    # ------------------------------------------------------------ メッセージ
    async def refresh(self, pid: int):
        pred = await P.get(pid)
        if not pred or not pred.get("message_id"):
            return
        channel = self.bot.get_channel(pred["channel_id"])
        if channel is None:
            return
        try:
            await channel.get_partial_message(pred["message_id"]).edit(
                embed=prediction_embed(pred, await P.tally(pid)), view=prediction_view(pred))
        except discord.NotFound:
            pass  # メッセージが消されていても予想そのものは続ける（/predict_admin settle・cancel で片付けられる）
        except discord.HTTPException as err:
            print(f"[Predict] メッセージを更新できませんでした (#{pid}): {err}")

    async def post(self, channel, pred: dict) -> discord.Message:
        msg = await channel.send(embed=prediction_embed(pred, await P.tally(pred["id"])), view=prediction_view(pred),
                                 allowed_mentions=discord.AllowedMentions.none())
        await P.set_message(pred["id"], channel.id, msg.id)
        return msg

    async def announce(self, s: P.Settlement):
        pred = await P.get(s.prediction["id"])
        channel = self.bot.get_channel(pred["channel_id"]) if pred and pred.get("channel_id") else None
        if channel is None:
            return
        ref = discord.MessageReference(message_id=pred["message_id"], channel_id=channel.id, fail_if_not_exists=False)
        try:
            await channel.send(result_text(s), reference=ref, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as err:
            print(f"[Predict] 結果を投稿できませんでした (#{pred['id']}): {err}")

    # ------------------------------------------------------------ 状態の切り替え
    async def close_one(self, pid: int):
        if await P.close(pid):
            await self.refresh(pid)

    async def settle_one(self, pid: int, winner: int) -> P.Settlement | None:
        s = await P.settle(pid, winner)
        if s:
            await self.refresh(pid)
            await self.announce(s)
            self.check_achievements(s)
        return s

    async def cancel_one(self, pid: int) -> P.Settlement | None:
        s = await P.cancel(pid)
        if s:
            await self.refresh(pid)
            await self.announce(s)
        return s

    def check_achievements(self, s: P.Settlement):
        """参加した人の実績（初的中・連続的中など）を確認する"""
        guild = self.bot.get_guild(int(s.prediction["guild_id"]))
        if guild is None:
            return
        channel = self.bot.get_channel(s.prediction["channel_id"]) if s.prediction.get("channel_id") else None
        for uid in s.user_ids:
            member = guild.get_member(int(uid))
            if member:
                self.bot.dispatch("economy_activity", member, channel, True)

    async def open_match(self, guild: discord.Guild, channel, m: dict, created_by=None) -> tuple[dict | None, str]:
        """VCT FAN の試合の予想を作って投稿する → (予想, 失敗の理由)"""
        pid = await P.create(guild.id, kind="match", created_by=created_by, **P.match_fields(m))
        if pid is None:
            return await P.get_by_match(guild.id, m["id"]), "exists"
        pred = await P.get(pid)
        try:
            await self.post(channel, pred)
        except discord.HTTPException as err:
            await P.delete_unposted(pid)
            self.failed[(guild.id, int(m["id"]))] = time.time()
            print(f"[Predict] 予想を投稿できませんでした ({guild.id} / 試合 {m['id']}): {err}")
            return None, f"投稿できませんでした（{err.text or err.status}）。BOTの権限を確認してください。"
        return await P.get(pid), ""

    # ------------------------------------------------------------ 1分ごと: 締切・精算・自動作成
    @tasks.loop(minutes=1)
    async def tick(self):
        now = time.time()
        active = await P.list_active()
        channels = await self.prediction_channels()
        data = None
        if channels or any(p["kind"] == "match" for p in active):
            data = await client.fetch_matches(self.session, upcoming=FETCH_COUNT, results=FETCH_COUNT)
        matches = {}
        for key in ("live", "upcoming", "results"):
            for m in (data or {}).get(key) or []:
                matches[m.get("id")] = m

        for pred in active:
            m = matches.get(pred["match_id"]) if pred["kind"] == "match" else None
            await self.follow_start_time(pred, m, now)
            if P.should_close(pred, m, now):
                await self.close_one(pred["id"])
            winner = P.match_winner(m) if m else None
            if winner:
                await self.settle_one(pred["id"], winner)

        if data:
            await self.auto_open(channels, data.get("upcoming") or [], now)

    @tick.before_loop
    async def _before_tick(self):
        await self.bot.wait_until_ready()

    @tick.error
    async def _tick_error(self, err):
        print(f"[Predict] 定期処理でエラー: {err!r}")

    async def follow_start_time(self, pred: dict, m: dict | None, now: float):
        """試合の開始時刻が変わったら締切も合わせる（受付中・まだ始まっていない試合だけ）"""
        if pred["status"] != "open" or not m or not P.match_ready(m):
            return
        start = P.parse_time(m.get("start"))
        if start and start != pred["closes_at"] and start > now and await P.set_closes_at(pred["id"], start):
            pred["closes_at"] = start
            self.dirty.add(pred["id"])

    async def prediction_channels(self) -> dict[int, discord.abc.Messageable]:
        """予想の投稿先が設定されているサーバー → チャンネル"""
        out = {}
        for guild in self.bot.guilds:
            if not await features.is_on(guild.id, "predict"):
                continue
            channel = await settings.channel(guild, "prediction_channel")
            if isinstance(channel, (discord.TextChannel, discord.Thread)):
                out[guild.id] = channel
        return out

    async def auto_open(self, channels: dict, upcoming: list[dict], now: float):
        targets = sorted((m for m in upcoming if P.should_open(m, now)), key=lambda m: P.parse_time(m.get("start")))
        if not targets:
            return
        for guild_id, channel in channels.items():
            done = await P.match_ids(guild_id)
            for m in targets:
                if int(m["id"]) in done or now - self.failed.get((guild_id, int(m["id"])), 0) < RETRY_AFTER:
                    continue
                await self.open_match(channel.guild, channel, m)

    @tasks.loop(seconds=REFRESH_SECONDS)
    async def refresh_loop(self):
        pids, self.dirty = self.dirty, set()
        for pid in pids:
            await self.refresh(pid)

    @refresh_loop.before_loop
    async def _before_refresh(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------ ボタン
    async def on_pick(self, interaction: discord.Interaction, pid: int, choice: int):
        res = await P.pick(interaction.guild_id, pid, interaction.user.id, choice)
        pred = await P.get(pid)
        if not res.ok:
            if res.reason == "closed" and pred and pred["status"] == "open":
                await self.close_one(pid)  # 締切の時刻を過ぎていたら、定期処理を待たずに締め切る
            msg = {
                "not_found": f"{e('cross')}この予想は見つかりません。",
                "closed": f"{e('lock')}この予想は締め切られています。",
                "same": f"{e('check')}すでに **{option_name(pred, choice)}** を予想しています。"
                        f"\n-# FPも賭けるときは「FPを賭ける」から。",
                "locked": f"{e('lock')}FPを賭けたあとはチームを変えられません"
                          f"（**{option_name(pred, res.choice)}** に {PT} {res.bet:,} を賭けています）。",
            }[res.reason]
            return await interaction.response.send_message(msg, ephemeral=True)

        name = option_name(pred, choice)
        if res.previous:
            msg = f"{e('refresh')}予想を **{option_name(pred, res.previous)}** → **{name}** に変えました。"
        else:
            msg = f"{e('check')}**{name}** を予想しました。"
        msg += "\n-# FPも賭けるときは「FPを賭ける」から。締切までは選び直せます（FPを賭けたあとは変えられません）。"
        await interaction.response.send_message(msg, ephemeral=True)
        self.dirty.add(pid)
        if res.previous is None:
            self.bot.dispatch("economy_activity", interaction.user, interaction.channel, True)  # 実績「はじめての予想」

    async def on_bet_button(self, interaction: discord.Interaction, pid: int):
        pred = await P.get(pid)
        if not pred or pred["guild_id"] != str(interaction.guild_id):
            return await interaction.response.send_message(f"{e('cross')}この予想は見つかりません。", ephemeral=True)
        if pred["status"] != "open" or time.time() >= pred["closes_at"]:
            return await interaction.response.send_message(f"{e('lock')}この予想は締め切られています。", ephemeral=True)
        mine = await P.get_pick(pid, interaction.user.id)
        if not mine:
            return await interaction.response.send_message(f"{e('alert')}先にチームのボタンで予想を選んでください。", ephemeral=True)
        member = await EconomyDB.get_member(interaction.guild_id, interaction.user.id)
        await interaction.response.send_modal(BetModal(self, pred, mine["choice"], member["dp"], mine["bet"]))

    async def on_bet_submit(self, interaction: discord.Interaction, pid: int, choice: int, value: str):
        amount = parse_amount(value)
        if amount is None:
            return await interaction.response.send_message(f"{e('cross')}数字で入力してください。", ephemeral=True)
        res = await P.add_bet(interaction.guild_id, pid, interaction.user.id, choice, amount)
        if not res.ok:
            msg = {
                "not_found": f"{e('cross')}この予想は見つかりません。",
                "closed": f"{e('lock')}この予想は締め切られています。",
                "no_pick": f"{e('alert')}先にチームのボタンで予想を選んでください。",
                "changed": f"{e('alert')}予想したチームが変わっています。もう一度「FPを賭ける」から賭けてください。",
                "min_bet": f"{e('cross')}{P.MIN_BET} FP 以上から賭けられます。",
                "short": f"{e('cross')}FPが足りません（所持: {PT} {res.balance:,}）。",
            }[res.reason]
            return await interaction.response.send_message(msg, ephemeral=True)
        pred = await P.get(pid)
        await interaction.response.send_message(
            f"{e('points')}**{option_name(pred, choice)}** に {PT} {amount:,} を賭けました"
            f"（この予想に合計 {PT} {res.bet:,}・残り {PT} {res.balance:,}）。\n-# FPを賭けたあとはチームを変えられません。",
            ephemeral=True)
        self.dirty.add(pid)

    async def on_me_button(self, interaction: discord.Interaction, pid: int):
        pred = await P.get(pid)
        mine = await P.get_pick(pid, interaction.user.id)
        if not pred or not mine:
            return await interaction.response.send_message(f"{e('list')}この予想にはまだ参加していません。", ephemeral=True)
        text = f"{e('list')}あなたの予想: **{option_name(pred, mine['choice'])}**"
        if mine["bet"]:
            t = await P.tally(pid)
            mine_side, other = t[mine["choice"]]["dp"], t[3 - mine["choice"]]["dp"]
            text += f"（{PT} {mine['bet']:,} を賭けています）"
            if other and mine_side:
                text += f"\n-# 今の倍率なら、当たると約 {PT} {mine['bet'] + mine['bet'] * other // mine_side:,} が戻ります。"
            else:
                text += "\n-# まだ相手側に賭けがありません。相手がいないまま終わると賭けたFPはそのまま返ります。"
        else:
            text += "（FPは賭けていません）"
        await interaction.response.send_message(text, ephemeral=True)

    # ------------------------------------------------------------ コマンド（メンバー）
    @predict.command(name="list", description="受付中・結果待ちの予想を表示します")
    async def cmd_list(self, interaction: discord.Interaction):
        active = await P.list_active(interaction.guild_id)
        if not active:
            return await interaction.response.send_message(f"{e('predict')}いま受付中の予想はありません。", ephemeral=True)
        now = time.time()
        lines = []
        for pred in active[:20]:
            link = jump_url(pred)
            title = f"[{pred['title']}]({link})" if link else pred["title"]
            dot = e("dot_green") if pred["status"] == "open" else e("dot_red")
            line = f"{dot}**{title}** ・ {STATUS_LABELS[pred['status']]}（<t:{pred['closes_at']}:R>）・ID {pred['id']}"
            if pred["status"] == "closed" and now - pred["closes_at"] > STALE_AFTER:
                line += f"\n-# {e('alert')}結果が取れていません。運営は /predict_admin settle か /predict_admin cancel で片付けられます。"
            lines.append(line)
        embed = discord.Embed(title=f"{e('predict')}予想の一覧", description="\n".join(lines), color=RED)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @predict.command(name="me", description="予想の成績（的中率・連続的中・FP収支）を表示します")
    @app_commands.describe(member="確認したいメンバー（空欄で自分）")
    async def cmd_me(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        s = await P.user_stats(interaction.guild_id, target.id)
        # フィールドに分けると窮屈になるので、本文1つに見出し・大きな数字・小さな補足でまとめる
        lines = [f"## {e('chart')}{target.display_name} の予想成績"]
        if s["total"]:
            note = [f"{s['total']:,} 回中 {s['correct']:,} 回的中"]
            if s["total"] >= P.MIN_PICKS_FOR_ACCURACY:
                ranked = [uid for uid, _ in P.rank(await P.prediction_stats(interaction.guild_id), "accuracy")
                          if interaction.guild.get_member(int(uid))]
                if str(target.id) in ranked:
                    note.append(f"的中率ランキング **{ranked.index(str(target.id)) + 1} 位**")
            lines += [f"# {P.accuracy(s) * 100:.1f}%", f"-# 的中率 ・ {' ・ '.join(note)}", ""]
            sign = "+" if s["profit"] > 0 else ""
            lines += [
                f"{e('flame')}連続的中　**{s['current_streak']}** 回（最長 **{s['best_streak']}** 回）",
                f"{e('points')}FP収支　**{sign}{s['profit']:,}** FP",
            ]
        else:
            lines += ["# ---", "-# まだ予想していません。`/predict list` から受付中の予想に参加できます。"]

        active = await P.user_active_picks(interaction.guild_id, target.id)
        if active:
            lines += ["", "### 結果待ちの予想"]
            for pred in active[:10]:
                link = jump_url(pred)
                title = f"[{pred['title']}]({link})" if link else pred["title"]
                bet = f"（{PT} {pred['bet']:,}）" if pred["bet"] else ""
                lines.append(f"{e('dot_blue')}{title} → **{option_name(pred, pred['choice'])}**{bet}")
        lines += ["", f"-# 的中率ランキングは {P.MIN_PICKS_FOR_ACCURACY} 回以上予想した人が対象です"]
        embed = discord.Embed(description="\n".join(lines)[:4096], color=RED)
        embed.set_thumbnail(url=target.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    @predict.command(name="ranking", description="予想のランキング（的中率・的中数・連続的中・FP収支）を表示します")
    @app_commands.describe(view="ランキングの項目")
    @app_commands.choices(view=[app_commands.Choice(name=label, value=key) for key, (label, _, _) in P.RANKING_VIEWS.items()])
    async def cmd_ranking(self, interaction: discord.Interaction, view: app_commands.Choice[str] = None):
        key = view.value if view else "accuracy"
        label = P.RANKING_VIEWS[key][0]
        rows = [(uid, s) for uid, s in P.rank(await P.prediction_stats(interaction.guild_id), key)
                if interaction.guild.get_member(int(uid))][:10]
        if not rows:
            note = f"（{P.MIN_PICKS_FOR_ACCURACY} 回以上予想した人が対象）" if key == "accuracy" else ""
            return await reply.error(interaction, f"{e('chart')}まだランキングに載る人がいません{note}。")
        await interaction.response.defer()
        lines = []
        for i, (uid, s) in enumerate(rows, 1):
            if key == "accuracy":
                val = f"{P.accuracy(s) * 100:.1f}%（{s['correct']}/{s['total']}）"
            elif key == "correct":
                val = f"{s['correct']:,} 回（{P.accuracy(s) * 100:.0f}%）"
            elif key == "streak":
                val = f"{s['current_streak']} 連続（最長 {s['best_streak']}）"
            elif key == "best_streak":
                val = f"{s['best_streak']} 連続"
            else:
                val = f"{'+' if s['profit'] > 0 else ''}{s['profit']:,} {PT}"
            medal = (e(f"medal{i}").strip() if i <= 3 else "") or f"`#{i}`"
            lines.append(f"{medal} <@{uid}> : **{val}**")
        embed = discord.Embed(title=f"{e('trophy')}予想ランキング: {label}", description="\n\n".join(lines), color=RED)
        if key == "accuracy":
            embed.set_footer(text=f"{P.MIN_PICKS_FOR_ACCURACY} 回以上予想した人が対象")
        await interaction.followup.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    # ------------------------------------------------------------ コマンド（運営）
    async def deny(self, interaction: discord.Interaction) -> bool:
        """運営（サーバー管理の権限）でなければ断る。断ったら True"""
        if is_manager(interaction.user):
            return False
        await interaction.response.send_message(f"{e('cross')}このコマンドは運営（サーバー管理の権限）のみ使用できます。", ephemeral=True)
        return True

    async def target_channel(self, interaction: discord.Interaction, channel=None):
        configured = await settings.channel(interaction.guild, "prediction_channel")
        if not isinstance(configured, (discord.TextChannel, discord.Thread)):
            configured = None  # フォーラムなどには投稿できない
        return channel or configured or interaction.channel

    async def active_autocomplete(self, interaction: discord.Interaction, current: str):
        out = []
        for pred in await P.list_active(interaction.guild_id):
            name = f"#{pred['id']} {pred['title']}（{STATUS_LABELS[pred['status']]}）"
            if current.lower() in name.lower():
                out.append(app_commands.Choice(name=name[:100], value=pred["id"]))
        return out[:25]

    async def winner_autocomplete(self, interaction: discord.Interaction, current: str):
        pid = getattr(interaction.namespace, "prediction", None)
        pred = await P.get(pid) if isinstance(pid, int) else None
        if not pred or pred["guild_id"] != str(interaction.guild_id):
            return [app_commands.Choice(name="選択肢1（赤）", value=1), app_commands.Choice(name="選択肢2（青）", value=2)]
        return [app_commands.Choice(name=f"{option_name(pred, side)}"[:100], value=side) for side in (1, 2)]

    @predict_admin.command(name="create", description="【管理者】試合に関係ない2択の予想を作ります（結果は /predict_admin settle で確定）")
    @app_commands.describe(title="予想のお題", option1="選択肢1（赤）", option2="選択肢2（青）",
                           hour="締切の時（日本時間 0-23）", minute="締切の分（0-59）", date="締切の日付 YYYY-MM-DD（空欄で今日）",
                           channel="投稿先（空欄で予想の投稿先、未設定ならこのチャンネル）")
    async def cmd_create(self, interaction: discord.Interaction, title: app_commands.Range[str, 1, 200],
                         option1: app_commands.Range[str, 1, 80], option2: app_commands.Range[str, 1, 80],
                         hour: app_commands.Range[int, 0, 23], minute: app_commands.Range[int, 0, 59] = 0,
                         date: str = None, channel: discord.TextChannel = None):
        if await self.deny(interaction):
            return
        try:
            day = datetime.date.fromisoformat(date) if date else datetime.datetime.now(JST).date()
        except ValueError:
            return await interaction.response.send_message(f"{e('cross')}日付は YYYY-MM-DD の形で入力してください。", ephemeral=True)
        closes = datetime.datetime(day.year, day.month, day.day, hour, minute, tzinfo=JST)
        if closes.timestamp() <= time.time():
            return await interaction.response.send_message(f"{e('cross')}締切がすでに過ぎています。未来の日時を指定してください。", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        target = await self.target_channel(interaction, channel)
        pid = await P.create(interaction.guild_id, title=title, option1=option1, option2=option2,
                             closes_at=int(closes.timestamp()), created_by=interaction.user.id)
        try:
            msg = await self.post(target, await P.get(pid))
        except discord.HTTPException as err:
            await P.delete_unposted(pid)
            return await interaction.followup.send(f"{e('cross')}投稿できませんでした（{err.text or err.status}）。BOTの権限を確認してください。", ephemeral=True)
        await EconomyDB.log_admin(interaction.guild_id, interaction.user.id, None, "予想", f"#{pid}「{title}」を作成")
        await interaction.followup.send(f"{e('check')}予想を作りました（ID {pid}）: {msg.jump_url}", ephemeral=True)

    @predict_admin.command(name="open", description="【管理者】VCT FAN の試合の予想を今すぐ作ります（自動で作られる前に出したいとき）")
    @app_commands.describe(match_id="VCT FAN の試合ID（試合ページのURLの最後の数字）", channel="投稿先（空欄で予想の投稿先、未設定ならこのチャンネル）")
    async def cmd_open(self, interaction: discord.Interaction, match_id: int, channel: discord.TextChannel = None):
        if await self.deny(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        data = await client.fetch_matches(self.session, upcoming=FETCH_COUNT, results=1)
        if data is None:
            return await interaction.followup.send(f"{e('cross')}VCT FAN に接続できませんでした。", ephemeral=True)
        m = next((x for x in data.get("upcoming") or [] if x.get("id") == match_id), None)
        if m is None:
            return await interaction.followup.send(f"{e('cross')}これからの試合に ID {match_id} が見つかりません（始まった試合は予想を作れません）。", ephemeral=True)
        if not P.match_ready(m) or P.parse_time(m.get("start")) <= time.time():
            return await interaction.followup.send(f"{e('cross')}まだ対戦チームか開始時刻が決まっていないため、予想を作れません。", ephemeral=True)
        pred, error = await self.open_match(interaction.guild, await self.target_channel(interaction, channel), m, interaction.user.id)
        if error == "exists":
            link = jump_url(pred) if pred else None
            return await interaction.followup.send(f"{e('alert')}この試合の予想はすでにあります" + (f": {link}" if link else "。"), ephemeral=True)
        if error:
            return await interaction.followup.send(f"{e('cross')}{error}", ephemeral=True)
        await EconomyDB.log_admin(interaction.guild_id, interaction.user.id, None, "予想", f"#{pred['id']}「{pred['title']}」を作成（VCT FAN 試合 {match_id}）")
        await interaction.followup.send(f"{e('check')}予想を作りました（ID {pred['id']}）: {jump_url(pred)}", ephemeral=True)

    @predict_admin.command(name="settle", description="【管理者】予想の結果を確定して払い戻します")
    @app_commands.describe(prediction="結果を確定する予想", winner="勝った側")
    @app_commands.autocomplete(prediction=active_autocomplete, winner=winner_autocomplete)
    async def cmd_settle(self, interaction: discord.Interaction, prediction: int, winner: int):
        if await self.deny(interaction):
            return
        pred = await P.get(prediction)
        if not pred or pred["guild_id"] != str(interaction.guild_id):
            return await interaction.response.send_message(f"{e('cross')}予想が見つかりません。", ephemeral=True)
        if winner not in (1, 2):
            return await interaction.response.send_message(f"{e('cross')}勝った側は候補から選んでください。", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        s = await self.settle_one(prediction, winner)
        if not s:
            return await interaction.followup.send(f"{e('alert')}この予想はすでに精算・中止されています。", ephemeral=True)
        name = option_name(pred, winner)
        await EconomyDB.log_admin(interaction.guild_id, interaction.user.id, None, "予想", f"#{prediction}「{pred['title']}」の結果を「{name}」で確定")
        await interaction.followup.send(f"{e('check')}結果を **{name}** で確定しました（的中 {s.correct} / {s.picks}人）。", ephemeral=True)

    @predict_admin.command(name="cancel", description="【管理者】予想を中止し、賭けられたFPを全額返します")
    @app_commands.describe(prediction="中止する予想")
    @app_commands.autocomplete(prediction=active_autocomplete)
    async def cmd_cancel(self, interaction: discord.Interaction, prediction: int):
        if await self.deny(interaction):
            return
        pred = await P.get(prediction)
        if not pred or pred["guild_id"] != str(interaction.guild_id):
            return await interaction.response.send_message(f"{e('cross')}予想が見つかりません。", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        s = await self.cancel_one(prediction)
        if not s:
            return await interaction.followup.send(f"{e('alert')}この予想はすでに精算・中止されています。", ephemeral=True)
        await EconomyDB.log_admin(interaction.guild_id, interaction.user.id, None, "予想", f"#{prediction}「{pred['title']}」を中止（{s.pool:,} FP を返金）")
        await interaction.followup.send(f"{e('check')}中止して、{PT} {s.pool:,} を返しました。", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(PredictCog(bot))
    bot.add_dynamic_items(PredictButton)
