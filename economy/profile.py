import discord

from economy import config
from economy.achievements import ACHIEVEMENT_MAP, ACHIEVEMENTS
from economy.db import INTRO_FIELDS, EconomyDB, calculate_level_from_xp, get_level_progress
from economy.intro_render import IntroCardData, render_intro_card_async
from economy.render import CardData, render_profile_card_async


async def resolve_equipment(guild_id, stats: dict, preview: dict = None) -> dict:
    """装備中アイテムを描画用の値に変換。preview={kind: item} で試着"""
    preview = preview or {}
    columns = {"background": "bg_item_id", "font": "font_item_id", "title": "title_item_id", "color": "color_item_id"}
    result = {"background_path": None, "font_path": None, "title": None, "accent": config.DEFAULT_ACCENT}
    for kind, column in columns.items():
        item = preview[kind] if kind in preview else await EconomyDB.get_item(guild_id, stats.get(column))
        if not item:
            continue
        if kind == "background":
            result["background_path"] = item["asset_path"]
        elif kind == "font":
            result["font_path"] = item["asset_path"]
        elif kind == "title":
            result["title"] = item["value"] or item["name"]
        elif kind == "color":
            result["accent"] = item["value"]
    return result


async def build_profile_card(member: discord.Member, preview: dict = None):
    """プロフィールカード画像（BytesIO）を生成"""
    stats = await EconomyDB.get_member(member.guild.id, member.id)
    level, xp_in_level, needed, progress = get_level_progress(stats["xp"])
    rank = await EconomyDB.get_rank(member.guild.id, member.id, "xp")
    unlocked = [a for a in await EconomyDB.get_unlocked(member.guild.id, member.id) if a in ACHIEVEMENT_MAP]
    equipment = await resolve_equipment(member.guild.id, stats, preview)
    avatar = await member.display_avatar.replace(format="png", size=256).read()

    data = CardData(
        display_name=member.display_name,
        username=member.name,
        avatar_bytes=avatar,
        level=level,
        xp_in_level=xp_in_level,
        xp_needed=needed,
        progress=progress,
        total_xp=stats["xp"],
        rank=rank,
        dp=stats["dp"],
        wallet=bool(stats["wallet"]),
        messages=stats["messages"],
        vc_seconds=stats["vc_seconds"],
        achievements=len(unlocked),
        achievements_total=len(ACHIEVEMENTS),
        bio=stats["bio"],
        **equipment,
    )
    return await render_profile_card_async(data)


async def build_intro_card(member: discord.Member, intro: dict):
    """自己紹介カード画像（BytesIO）を生成。見た目はプロフィールカードの装備に合わせる"""
    stats = await EconomyDB.get_member(member.guild.id, member.id)
    equipment = await resolve_equipment(member.guild.id, stats)
    avatar = await member.display_avatar.replace(format="png", size=256).read()
    data = IntroCardData(
        display_name=member.display_name,
        username=member.name,
        avatar_bytes=avatar,
        level=calculate_level_from_xp(stats["xp"]),
        **{k: intro.get(k) for k in INTRO_FIELDS},
        **equipment,
    )
    return await render_intro_card_async(data)
