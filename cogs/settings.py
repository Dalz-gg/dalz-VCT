"""/settings: BOTが使うチャンネル・ロール・カテゴリ・担当者をサーバーごとに設定する（運営用）"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from economy import settings as cfg
from economy.emojis import e, pe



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


def build_page(guild, overrides: dict[str, int], keys: list[str]) -> str:
    """1ページ分の行（設定済みは緑、未設定・消えたチャンネルなどは赤）"""
    lines = []
    for key in keys:
        s = cfg.SETTINGS[key]
        value = overrides.get(key)
        if value is None:
            lines.append(f"{e('dot_red')}**{s.label}**\n-# 未設定")
        else:
            mark = e("dot_red") if exists(guild, s.kind, value) is False else e("dot_green")
            lines.append(f"{mark}**{s.label}**\n-# {mention(s.kind, value)}")
    return "\n".join(lines)


def page_embed(guild, overrides: dict[str, int], page: int) -> discord.Embed:
    title, keys = cfg.PAGES[page]
    done = sum(1 for k in keys if k in overrides)
    embed = discord.Embed(title=f"{e('gear')}BOTの設定: {title}", description=build_page(guild, overrides, keys), color=0xFF4655)
    embed.set_footer(text=f"{page + 1} / {len(cfg.PAGES)} ページ　設定済み {done} / {len(keys)}")
    return embed


class SettingsPager(discord.ui.View):
    def __init__(self, owner_id: int, guild, overrides: dict[str, int]):
        super().__init__(timeout=600)
        self.owner_id, self.guild, self.overrides, self.page = owner_id, guild, overrides, 0
        self.prev_button.emoji = pe("prev")
        self.next_button.emoji = pe("next")
        self.select.options = [discord.SelectOption(label=title, value=str(i), default=i == 0) for i, (title, _) in enumerate(cfg.PAGES)]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    async def show(self, interaction: discord.Interaction, page: int):
        self.page = page % len(cfg.PAGES)
        for option in self.select.options:
            option.default = option.value == str(self.page)
        await interaction.response.edit_message(embed=page_embed(self.guild, self.overrides, self.page), view=self)

    @discord.ui.select(placeholder="ページを選ぶ", row=0)
    async def select(self, interaction: discord.Interaction, select: discord.ui.Select):
        await self.show(interaction, int(select.values[0]))

    @discord.ui.button(label="前へ", style=discord.ButtonStyle.secondary, row=1)
    async def prev_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.show(interaction, self.page - 1)

    @discord.ui.button(label="次へ", style=discord.ButtonStyle.secondary, row=1)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.show(interaction, self.page + 1)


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

    @settings.command(name="reset", description="設定を消して未設定に戻す")
    @app_commands.describe(item="未設定に戻す項目")
    async def reset(self, interaction: discord.Interaction, item: str):
        s = cfg.SETTINGS.get(item)
        if s is None:
            return await interaction.response.send_message(f"{e('cross')}その項目はありません。", ephemeral=True)
        await cfg.set_id(interaction.guild.id, item, None)
        await interaction.response.send_message(
            f"{e('reset')}**{s.label}** の設定を消しました（未設定）。",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
        )

    @reset.autocomplete("item")
    async def reset_item(self, interaction: discord.Interaction, current: str):
        q = current.lower()
        hits = [k for k, s in cfg.SETTINGS.items() if q in k.lower() or q in s.label.lower()]
        return [app_commands.Choice(name=cfg.SETTINGS[k].label[:100], value=k) for k in hits[:25]]

    @settings.command(name="show", description="いまの設定を一覧で表示")
    async def show(self, interaction: discord.Interaction):
        overrides = await cfg.overrides(interaction.guild.id)
        view = SettingsPager(interaction.user.id, interaction.guild, overrides)
        await interaction.response.send_message(embed=page_embed(interaction.guild, overrides, 0), view=view,
                                                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot: commands.Bot):
    await bot.add_cog(SettingsCog(bot))
