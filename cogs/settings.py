"""/settings: BOTが使うチャンネル・ロール・カテゴリ・担当者をサーバーごとに設定する（運営用）"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from economy import settings as cfg
from economy.emojis import e

KIND_TITLE = {"channel": "チャンネル", "category": "カテゴリ", "role": "ロール", "user": "担当者"}


def _choices(kind: cfg.Kind) -> list[app_commands.Choice[str]]:
    return [app_commands.Choice(name=cfg.SETTINGS[k].label[:100], value=k) for k in cfg.keys_of(kind)]


def mention(kind: cfg.Kind, value: int) -> str:
    if kind == "role":
        return f"<@&{value}>"
    if kind == "user":
        return f"<@{value}>"
    return f"<#{value}>"


def exists(guild, kind: cfg.Kind, value: int) -> bool | None:
    """このサーバーで見つかるか。担当者はメンバー一覧が手元にないことがあるので判定しない（None）"""
    if kind == "role":
        return guild.get_role(value) is not None
    if kind == "user":
        return None
    ch = guild.get_channel(value)
    if ch is None:
        return False
    return isinstance(ch, discord.CategoryChannel) == (kind == "category")


def build_lines(guild, overrides: dict[str, int]) -> dict[str, list[str]]:
    """種類ごとの表示行。設定済みか初期値か、このサーバーで見つかるかを示す"""
    out: dict[str, list[str]] = {k: [] for k in KIND_TITLE}
    for key, s in cfg.SETTINGS.items():
        value = overrides.get(key, s.default)
        if value is None:
            out[s.kind].append(f"{e('dot_red')}{s.label}: 未設定")
            continue
        found = exists(guild, s.kind, value)
        mark = e("dot_red") if found is False else e("dot_green") if key in overrides else e("dot_blue")
        note = "" if key in overrides else "（初期値）"
        warn = " ← このサーバーで見つかりません" if found is False else ""
        out[s.kind].append(f"{mark}{s.label}: {mention(s.kind, value)}{note}{warn}")
    return out


def chunk(lines: list[str], limit: int = 1024) -> list[str]:
    """Embed のフィールド（1024文字まで）に収まるように分ける"""
    parts, cur = [], ""
    for line in lines:
        if cur and len(cur) + 1 + len(line) > limit:
            parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts


class SettingsCog(commands.Cog):
    settings = app_commands.Group(
        name="settings", description="[運営] BOTが使うチャンネル・ロールの設定",
        default_permissions=discord.Permissions(manage_guild=True), guild_only=True,
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _saved(self, interaction: discord.Interaction, key: str, value: int):
        s = cfg.SETTINGS[key]
        await cfg.set_id(interaction.guild.id, key, value)
        await interaction.response.send_message(
            f"{e('check')}**{s.label}** を {mention(s.kind, value)} に設定しました。",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
        )

    @settings.command(name="channel", description="チャンネルを設定")
    @app_commands.describe(item="設定する項目", channel="使うチャンネル")
    @app_commands.choices(item=_choices("channel"))
    async def set_channel(self, interaction: discord.Interaction, item: app_commands.Choice[str],
                          channel: discord.TextChannel | discord.VoiceChannel | discord.ForumChannel | discord.StageChannel):
        await self._saved(interaction, item.value, channel.id)

    @settings.command(name="category", description="カテゴリを設定（VCを作る場所）")
    @app_commands.describe(item="設定する項目", category="使うカテゴリ")
    @app_commands.choices(item=_choices("category"))
    async def set_category(self, interaction: discord.Interaction, item: app_commands.Choice[str],
                           category: discord.CategoryChannel):
        await self._saved(interaction, item.value, category.id)

    @settings.command(name="role", description="ロールを設定")
    @app_commands.describe(item="設定する項目", role="使うロール")
    @app_commands.choices(item=_choices("role"))
    async def set_role(self, interaction: discord.Interaction, item: app_commands.Choice[str], role: discord.Role):
        await self._saved(interaction, item.value, role.id)

    @settings.command(name="user", description="担当者を設定")
    @app_commands.describe(item="設定する項目", user="担当するメンバー")
    @app_commands.choices(item=_choices("user"))
    async def set_user(self, interaction: discord.Interaction, item: app_commands.Choice[str], user: discord.Member):
        await self._saved(interaction, item.value, user.id)

    @settings.command(name="reset", description="設定を消して初期値に戻す")
    @app_commands.describe(item="初期値に戻す項目")
    async def reset(self, interaction: discord.Interaction, item: str):
        s = cfg.SETTINGS.get(item)
        if s is None:
            return await interaction.response.send_message(f"{e('cross')}その項目はありません。", ephemeral=True)
        await cfg.set_id(interaction.guild.id, item, None)
        now = mention(s.kind, s.default) if s.default else "未設定"
        await interaction.response.send_message(
            f"{e('reset')}**{s.label}** を初期値（{now}）に戻しました。",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
        )

    @reset.autocomplete("item")
    async def reset_item(self, interaction: discord.Interaction, current: str):
        q = current.lower()
        hits = [k for k, s in cfg.SETTINGS.items() if q in k.lower() or q in s.label.lower()]
        return [app_commands.Choice(name=cfg.SETTINGS[k].label[:100], value=k) for k in hits[:25]]

    @settings.command(name="show", description="いまの設定を一覧で表示")
    async def show(self, interaction: discord.Interaction):
        lines = build_lines(interaction.guild, await cfg.overrides(interaction.guild.id))
        embed = discord.Embed(
            title=f"{e('gear')}BOTの設定",
            description=f"{e('dot_green')}設定済み　{e('dot_blue')}初期値　{e('dot_red')}未設定・見つからない\n"
                        "変更は `/settings channel` `/settings role` などで。",
            color=0xFF4655,
        )
        for kind, title in KIND_TITLE.items():
            for i, part in enumerate(chunk(lines[kind])):
                embed.add_field(name=title if i == 0 else f"{title}（続き）", value=part, inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot: commands.Bot):
    await bot.add_cog(SettingsCog(bot))
