"""Apex Legends のランク募集パネル。"""
import asyncio
import json

import discord
from discord import app_commands, ui
from discord.ext import commands

from economy import db as edb
from economy import features
from economy.db import EconomyDB

MAX_PLAYERS = 3
FEATURE_KEY = "apex_recruitment"


def recruitment_state(member_count: int, closed: bool = False) -> str:
    if closed:
        return "closed"
    if member_count >= MAX_PLAYERS:
        return "full"
    return "open"


def join_error(member_ids: list[str], user_id: str, state: str) -> str | None:
    if state == "closed":
        return "募集は終了しています。"
    if user_id in member_ids:
        return "すでに参加しています。"
    if state == "full":
        return "募集は満員です。"
    return None


def make_embed(data: dict) -> discord.Embed:
    members = data["members"]
    state = recruitment_state(len(members), data["status"] == "closed")
    if state == "closed":
        status_text = "募集終了"
        color = discord.Color.dark_grey()
    elif state == "full":
        status_text = "満員"
        color = discord.Color.orange()
    else:
        status_text = "募集中"
        color = discord.Color.blurple()

    roster = "\n".join(
        f"{index}. <@{user_id}>" for index, user_id in enumerate(members, start=1)
    )
    description = (
        "Apex Legends **ランク募集**\n"
        f"**募集主：** <@{data['host_id']}>\n"
        f"**参加状況：** {len(members)}/{MAX_PLAYERS}人 〔{status_text}〕\n\n"
        f"{roster}\n\n"
        "参加する場合は「参加」、取り消す場合は「参加を取り消す」を押してください。\n"
        "募集主は「募集を終了」で募集を閉じられます。"
    )
    return discord.Embed(title="APEX RANKED // PLAYER RECRUITMENT", description=description, color=color)


async def ensure_table():
    conn = await EconomyDB._connect()
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS apex_recruitments (
                message_id TEXT PRIMARY KEY,
                guild_id TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                host_id TEXT NOT NULL,
                members_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await conn.commit()
    finally:
        await conn.close()


async def get_recruitment(message_id: int) -> dict | None:
    conn = await EconomyDB._connect()
    try:
        async with conn.execute(
            "SELECT * FROM apex_recruitments WHERE message_id = ?",
            (str(message_id),),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        data = dict(row)
        data["members"] = json.loads(data.pop("members_json"))
        return data
    finally:
        await conn.close()


async def save_recruitment(data: dict):
    conn = await EconomyDB._connect()
    try:
        await conn.execute(
            """
            INSERT INTO apex_recruitments
                (message_id, guild_id, channel_id, host_id, members_json, status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(data["message_id"]),
                str(data["guild_id"]),
                str(data["channel_id"]),
                str(data["host_id"]),
                json.dumps(data["members"]),
                data["status"],
            ),
        )
        await conn.commit()
    finally:
        await conn.close()


async def update_recruitment(data: dict):
    conn = await EconomyDB._connect()
    try:
        await conn.execute(
            """
            UPDATE apex_recruitments
            SET members_json = ?, status = ?
            WHERE message_id = ?
            """,
            (json.dumps(data["members"]), data["status"], str(data["message_id"])),
        )
        await conn.commit()
    finally:
        await conn.close()


class ApexRecruitmentView(ui.View):
    def __init__(self, cog, state: str = "open"):
        super().__init__(timeout=None)
        self.cog = cog
        if state == "closed":
            for item in self.children:
                item.disabled = True
        elif state == "full":
            self.join_button.disabled = True

    async def _load(self, interaction: discord.Interaction):
        if not await features.is_on(interaction.guild_id, FEATURE_KEY):
            await interaction.response.send_message(
                "「Apex ランク募集」はこのサーバーでは使えません。", ephemeral=True
            )
            return None
        data = await get_recruitment(interaction.message.id)
        if data is None:
            await interaction.response.send_message(
                "この募集データが見つかりません。パネルを設置し直してください。", ephemeral=True
            )
            return None
        return data

    @ui.button(label="参加", style=discord.ButtonStyle.success, custom_id="apex_rank_recruit:join")
    async def join_button(self, interaction: discord.Interaction, button: ui.Button):
        async with self.cog.lock:
            data = await self._load(interaction)
            if data is None:
                return
            state = recruitment_state(len(data["members"]), data["status"] == "closed")
            error = join_error(data["members"], str(interaction.user.id), state)
            if error:
                return await interaction.response.send_message(error, ephemeral=True)
            data["members"].append(str(interaction.user.id))
            await update_recruitment(data)
            state = recruitment_state(len(data["members"]))
            await interaction.response.defer(ephemeral=True)
            await interaction.message.edit(embed=make_embed(data), view=ApexRecruitmentView(self.cog, state))
            await interaction.followup.send("募集に参加しました。", ephemeral=True)

    @ui.button(label="参加を取り消す", style=discord.ButtonStyle.secondary, custom_id="apex_rank_recruit:leave")
    async def leave_button(self, interaction: discord.Interaction, button: ui.Button):
        async with self.cog.lock:
            data = await self._load(interaction)
            if data is None:
                return
            if data["status"] == "closed":
                return await interaction.response.send_message("募集は終了しています。", ephemeral=True)
            user_id = str(interaction.user.id)
            if user_id == data["host_id"]:
                return await interaction.response.send_message(
                    "募集主は参加を取り消せません。募集を終了してください。", ephemeral=True
                )
            if user_id not in data["members"]:
                return await interaction.response.send_message("この募集には参加していません。", ephemeral=True)
            data["members"].remove(user_id)
            await update_recruitment(data)
            state = recruitment_state(len(data["members"]))
            await interaction.response.defer(ephemeral=True)
            await interaction.message.edit(embed=make_embed(data), view=ApexRecruitmentView(self.cog, state))
            await interaction.followup.send("参加を取り消しました。", ephemeral=True)

    @ui.button(label="募集を終了", style=discord.ButtonStyle.danger, custom_id="apex_rank_recruit:close")
    async def close_button(self, interaction: discord.Interaction, button: ui.Button):
        async with self.cog.lock:
            data = await self._load(interaction)
            if data is None:
                return
            if str(interaction.user.id) != data["host_id"]:
                return await interaction.response.send_message(
                    "募集を終了できるのは募集主だけです。", ephemeral=True
                )
            if data["status"] == "closed":
                return await interaction.response.send_message("この募集は終了済みです。", ephemeral=True)
            data["status"] = "closed"
            await update_recruitment(data)
            await interaction.response.defer(ephemeral=True)
            await interaction.message.edit(embed=make_embed(data), view=ApexRecruitmentView(self.cog, "closed"))
            await interaction.followup.send("募集を終了しました。", ephemeral=True)


class ApexRecruitPanelView(ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    @ui.button(label="ランク募集を作成", style=discord.ButtonStyle.primary, custom_id="apex_rank_recruit:create")
    async def create_recruitment(self, interaction: discord.Interaction, button: ui.Button):
        if not await features.is_on(interaction.guild_id, FEATURE_KEY):
            return await interaction.response.send_message(
                "「Apex ランク募集」はこのサーバーでは使えません。", ephemeral=True
            )
        if interaction.guild is None or interaction.channel is None:
            return await interaction.response.send_message("サーバー内で使用してください。", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        data = {
            "guild_id": interaction.guild.id,
            "channel_id": interaction.channel.id,
            "host_id": str(interaction.user.id),
            "members": [str(interaction.user.id)],
            "status": "open",
        }
        message = await interaction.channel.send(
            embed=make_embed(data),
            view=ApexRecruitmentView(self.cog),
        )
        data["message_id"] = message.id
        try:
            await save_recruitment(data)
        except Exception:
            await message.delete()
            raise
        await interaction.followup.send("ランク募集を作成しました。", ephemeral=True)


class ApexRecruitmentCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    async def cog_load(self):
        await ensure_table()

    @app_commands.command(
        name="apex_recruit_panel",
        description="【管理者】Apexランク募集パネルをこのチャンネルに設置します",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_recruitment_panel(self, interaction: discord.Interaction):
        if not await features.is_on(interaction.guild_id, FEATURE_KEY):
            return await interaction.response.send_message(
                "「Apex ランク募集」はこのサーバーでは使えません。", ephemeral=True
            )
        if interaction.guild is None or interaction.channel is None:
            return await interaction.response.send_message("サーバー内で使用してください。", ephemeral=True)
        embed = discord.Embed(
            title="APEX RANKED // RECRUITMENT PANEL",
            description=(
                "Apex Legends のランク募集パネルです。\n"
                "「ランク募集を作成」を押すと、募集主を含む3人の募集投稿が作成されます。\n"
                "参加・参加取り消し・募集終了は、作成された募集投稿から操作できます。"
            ),
            color=discord.Color.blurple(),
        )
        await interaction.channel.send(embed=embed, view=ApexRecruitPanelView(self))
        await interaction.response.send_message("Apexランク募集パネルを設置しました。", ephemeral=True)


async def setup(bot):
    cog = ApexRecruitmentCog(bot)
    await bot.add_cog(cog)
    bot.add_view(ApexRecruitPanelView(cog))
    bot.add_view(ApexRecruitmentView(cog))
