"""荒らし対策。設定は Web ダッシュボードの「荒らし対策」（economy/antispam.py）。

メッセージ: 連投・同じ内容の連投・大量メンション・@everyone・招待リンク・リンク・NGワード・絵文字・改行
参加: 作ったばかりのアカウント・参加の急増（レイド）
対処: メッセージを消す／注意／タイムアウト／キック／BAN。くり返す人にはさらに重い対処（escalation）。
サーバー管理・メッセージ管理の権限がある人、BOT、対象外のロール・チャンネルは見ない。
"""
from __future__ import annotations

import datetime
import time

import discord
from discord.ext import commands

from economy import antispam as guard

LOG_COLOR = 0xFF4655
INVITE_TTL = 3600


class AntiSpamCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.tracker = guard.Tracker()
        self.invites: dict[str, tuple[int | None, float]] = {}  # 招待コード → (サーバーID, 確かめた時刻)
        self.deleted: set[int] = set()
        self.clock = time.monotonic

    # ==========================================
    # 対象かどうか
    # ==========================================
    @staticmethod
    def exempt(settings: dict, member, channel) -> bool:
        if getattr(member, "bot", False) or not hasattr(member, "roles"):  # サーバーを抜けた人（User）は見ない
            return True
        perms = channel.permissions_for(member)
        if perms.administrator or perms.manage_messages or perms.manage_guild:
            return True
        if any(str(r.id) in settings["exempt_roles"] for r in member.roles):
            return True
        ids = {str(channel.id), str(getattr(channel, "parent_id", None) or "")}
        category = getattr(channel, "category_id", None)
        if category:
            ids.add(str(category))
        return bool(ids & set(settings["exempt_channels"]))

    async def own_invites(self, guild, codes: list[str]) -> set[str]:
        """このサーバーの招待コード（Discord に問い合わせて、1時間おぼえておく）"""
        own, now = set(), self.clock()
        vanity = getattr(guild, "vanity_url_code", None)
        for code in codes[:5]:
            if vanity and code.lower() == vanity.lower():
                own.add(code)
                continue
            cached = self.invites.get(code)
            if cached and now - cached[1] < INVITE_TTL:
                gid = cached[0]
            else:
                try:
                    invite = await self.bot.fetch_invite(code, with_counts=False)
                    gid = invite.guild.id if invite.guild else None
                except discord.HTTPException:
                    gid = None
                self.invites[code] = (gid, now)
                if len(self.invites) > 2000:
                    self.invites.clear()
            if gid == guild.id:
                own.add(code)
        return own

    # ==========================================
    # メッセージ
    # ==========================================
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await self.inspect(message, edited=False)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.content != after.content:
            await self.inspect(after, edited=True)

    async def inspect(self, message, edited: bool):
        guild = message.guild
        if guild is None or message.webhook_id or message.author.bot:
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        settings = await guard.get(guild.id)
        if not settings["enabled"] or self.exempt(settings, message.author, message.channel):
            return
        member, text = message.author, message.content or ""
        codes = guard.invite_codes(text)
        own = await self.own_invites(guild, codes) if codes and settings["rules"]["invites"]["on"] else set()
        mentions = len(set(message.raw_mentions)) + len(set(message.raw_role_mentions))
        can_everyone = message.channel.permissions_for(member).mention_everyone
        found = [(v, [message]) for v in guard.check_content(settings, text, mentions, can_everyone, lambda c: c in own)]
        if not edited:
            sent = guard.Sent(self.clock(), message.channel.id, message.id, guard.content_key(text, len(message.attachments)))
            for v, related in self.tracker.add_message(guild.id, member.id, sent, settings):
                found.append((v, related))
        if not found:
            return
        violation = guard.strongest(settings, [v for v, _ in found])
        targets = {}  # 消すメッセージ: ID → (チャンネルID)
        for v, related in found:
            if settings["rules"][v.rule]["delete"]:
                for s in related:
                    if isinstance(s, guard.Sent):
                        targets[s.message_id] = s.channel_id
                    else:
                        targets[s.id] = s.channel.id
        deleted = await self.delete_messages(guild, targets)
        now = self.clock()
        if self.tracker.is_quiet(guild.id, member.id, violation.rule, now):
            return  # 少し前に対処したばかり。消すだけにする
        self.tracker.hush(guild.id, member.id, violation.rule, now)
        rule = settings["rules"][violation.rule]
        action, minutes, label = rule["action"], rule["minutes"], guard.rule_label(violation.rule)
        detail = violation.detail
        if self.tracker.strike(guild.id, member.id, now, settings):
            esc = settings["escalation"]
            if guard.SEVERITY[esc["action"]] >= guard.SEVERITY[action]:
                action, minutes = esc["action"], esc["minutes"]
                detail += f"（{esc['hours']}時間に{esc['count']}回の違反）"
                label = f"{label} → {guard.rule_label('escalation')}"
        result = await self.punish(member, action, minutes, f"荒らし対策: {label}", message.channel, settings)
        if deleted:
            result = f"メッセージを{deleted}件削除・{result}" if action != "none" else f"メッセージを{deleted}件削除"
        await self.report(guild, member, violation.rule, label, detail, result, message.channel, excerpt=text)

    async def delete_messages(self, guild, targets: dict[int, int]) -> int:
        by_channel: dict[int, list[int]] = {}
        for mid, cid in targets.items():
            if mid not in self.deleted:
                by_channel.setdefault(cid, []).append(mid)
        count = 0
        for cid, ids in by_channel.items():
            channel = guild.get_channel_or_thread(cid)
            if channel is None:
                continue
            try:
                if len(ids) > 1:
                    await channel.delete_messages([discord.Object(i) for i in ids[:100]])
                else:
                    await channel.get_partial_message(ids[0]).delete()
                count += len(ids)
            except discord.NotFound:
                count += len(ids)
            except discord.HTTPException:
                for i in ids:  # まとめて消せなかったら1件ずつ
                    try:
                        await channel.get_partial_message(i).delete()
                        count += 1
                    except discord.HTTPException:
                        pass
            self.deleted.update(ids)
        if len(self.deleted) > 5000:
            self.deleted.clear()
        return count

    # ==========================================
    # 参加
    # ==========================================
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        guild = member.guild
        settings = await guard.get(guild.id)
        if not settings["enabled"]:
            return
        now = self.clock()
        detected, targets = self.tracker.add_join(guild.id, member.id, now, settings)
        raid = settings["rules"]["raid"]
        if detected:
            await self.report(guild, None, "raid", guard.rule_label("raid"),
                              f"{raid['seconds']}秒に{len(targets)}人が参加。これから{raid['lock_minutes']}分間は警戒します",
                              guard.describe_action(raid["action"], raid["minutes"]) + "（警戒中に入った人全員）", None)
        new = settings["rules"]["new_account"]
        age_days = (discord.utils.utcnow() - member.created_at).total_seconds() / 86400
        young = new["on"] and age_days < new["days"]
        jobs = {}  # 対象の人 → (ルール, 対処, 分)
        for uid in targets:
            jobs[uid] = ("raid", raid["action"], raid["minutes"])
        if young and (member.id not in jobs or guard.SEVERITY[new["action"]] > guard.SEVERITY[jobs[member.id][1]]):
            jobs[member.id] = ("new_account", new["action"], new["minutes"])
        for uid, (rule, action, minutes) in jobs.items():
            target = member if uid == member.id else guild.get_member(uid)
            if target is None:
                continue
            label = guard.rule_label(rule)
            detail = f"アカウント作成から{age_days:.1f}日" if rule == "new_account" else "警戒中の参加"
            if rule == "raid" and action == "notify" and detected:
                continue  # 記録だけのときは、検知のお知らせにまとめる（警戒中に後から入った人は1人ずつ残す）
            result = await self.punish(target, action, minutes, f"荒らし対策: {label}", None, settings)
            await self.report(guild, target, rule, label, detail, result, None)

    # ==========================================
    # 対処・記録
    # ==========================================
    async def punish(self, member, action: str, minutes: int, reason: str, channel, settings) -> str:
        """対処して、したことの説明を返す（できなかったときはその理由）"""
        text = guard.describe_action(action, minutes)
        if action in ("none", "notify"):
            return text
        if settings["dm_notice"] and action in ("timeout", "kick", "ban"):
            await self.dm(member, action, minutes, reason)
        try:
            if action == "warn":
                if channel is not None:
                    await channel.send(f"{member.mention} {reason.removeprefix('荒らし対策: ')}にあたるため、メッセージを消しました。くり返すとタイムアウトなどになります。",
                                       delete_after=10, allowed_mentions=discord.AllowedMentions(users=[member], everyone=False, roles=False))
            elif action == "timeout":
                await member.timeout(datetime.timedelta(minutes=minutes), reason=reason)
            elif action == "kick":
                await member.kick(reason=reason)
            elif action == "ban":
                await member.guild.ban(member, reason=reason, delete_message_seconds=3600)
        except discord.Forbidden:
            return f"{text}（BOTの権限が足りず、できませんでした）"
        except discord.HTTPException as err:
            return f"{text}（失敗: {err.status}）"
        return text

    async def dm(self, member, action, minutes, reason):
        what = guard.describe_action(action, minutes)
        try:
            await member.send(embed=discord.Embed(
                description=f"### {member.guild.name} からのお知らせ\n{reason.removeprefix('荒らし対策: ')}にあたる行動が見つかったため、**{what}** になりました。\n"
                            "心当たりが無いときは、サーバーの運営に問い合わせてください。",
                color=LOG_COLOR))
        except discord.HTTPException:
            pass

    async def report(self, guild, member, rule, label, detail, result, channel, excerpt: str = ""):
        name = f"{member.display_name}" if member else ""
        await guard.add_event(guild.id, member.id if member else 0, rule, result, detail,
                              channel.id if channel else None, name)
        settings = await guard.get(guild.id)
        log = guild.get_channel(int(settings["log_channel"])) if settings["log_channel"] else None
        if not isinstance(log, discord.TextChannel):
            return
        lines = [f"### 荒らし対策: {label}"]
        if member:
            lines.append(f"**対象** {member.mention}（{discord.utils.escape_markdown(str(member))} / `{member.id}`）")
        if channel:
            lines.append(f"**場所** {channel.mention}")
        lines.append(f"**内容** {detail}")
        lines.append(f"**対処** {result}")
        if excerpt:
            short = discord.utils.escape_mentions(discord.utils.escape_markdown(excerpt.replace("\n", " ")))
            lines.append("> " + (short[:200] + ("…" if len(short) > 200 else "")))
        embed = discord.Embed(description="\n".join(lines), color=LOG_COLOR, timestamp=discord.utils.utcnow())
        try:
            await log.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(AntiSpamCog(bot))
