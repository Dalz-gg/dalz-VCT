"""サーバーごとの設定（チャンネル・ロール・カテゴリ・担当者）。

コードに直接書いていたIDをここに集め、/settings コマンドで変えられるようにした。
設定していない項目は default（今のサーバーで使っていたID）を使う。別のサーバーで使うときは /settings で設定する。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import discord

from economy import db as edb

Kind = Literal["channel", "role", "category", "user"]


@dataclass(frozen=True)
class Setting:
    label: str
    kind: Kind
    default: int | None = None


SETTINGS: dict[str, Setting] = {
    # --- チャンネル ---
    "topic_post_channel": Setting("話題チャンネル（お題の投稿先）", "channel", 1531824726706622472),
    "event_daily_channel": Setting("今日のイベント予定の投稿先", "channel", 1495243831551983807),
    "event_role_channel": Setting("イベント通知ロールの解除案内チャンネル", "channel"),  # 以前のリンクは別サーバーのものだったので未設定
    "vc_log_channel": Setting("VCチャットのログ", "channel", 1531824727155544258),
    "bug_report_channel": Setting("不具合報告の送り先", "channel", 1531824726509486336),
    "rank_register_channel": Setting("ランク登録チャンネル（案内のリンク先）", "channel", 1534936395527885011),
    "achievement_review_channel": Setting("実績の画像承認リクエストの送り先", "channel", 1485860923616002128),
    "art_channel": Setting("お絵描きチャンネル（実績「artist」）", "channel", 1492347651218215105),
    "ramen_channel": Setting("ラーメンチャンネル（実績「ramen」）", "channel", 1492472697597333687),
    # --- カテゴリ ---
    "valo_vc_category": Setting("VALORANT募集のVCを作るカテゴリ", "category", 1531824727436431459),
    "game_vc_category": Setting("ゲーム募集の専用VCを作るカテゴリ", "category", 1531824727436431459),
    # --- ロール ---
    "event_role": Setting("イベント通知ロール", "role", 1495053704284475612),
    "wallet_role": Setting("財布を作った人に付けるロール", "role", 1531824725855047743),
    "twitch_role": Setting("Twitch通知パネルを使えるロール", "role", 1535181159858704404),
    "fullparty_role": Setting("フルパ募集でメンションするロール", "role", 1534900505422069790),
    "rank_iron": Setting("ランクロール: アイアン", "role", 1531824725876146195),
    "rank_bronze": Setting("ランクロール: ブロンズ", "role", 1531824725876146194),
    "rank_silver": Setting("ランクロール: シルバー", "role", 1531824725876146193),
    "rank_gold": Setting("ランクロール: ゴールド", "role", 1531824725876146192),
    "rank_platinum": Setting("ランクロール: プラチナ", "role", 1531824725876146191),
    "rank_diamond": Setting("ランクロール: ダイヤモンド", "role", 1531824725876146190),
    "rank_ascendant": Setting("ランクロール: アセンダント", "role", 1531824725876146189),
    "rank_immortal": Setting("ランクロール: イモータル", "role", 1531824725876146188),
    "rank_radiant": Setting("ランクロール: レディアント", "role", 1531824725876146187),
    # --- 担当者 ---
    "ticket_owner": Setting("チケット（問い合わせ）の担当者", "user", 1220256562371756042),
}

# VALORANT のランク名（API の表記）→ 設定キー
RANK_KEYS = {
    "Iron": "rank_iron", "Bronze": "rank_bronze", "Silver": "rank_silver", "Gold": "rank_gold",
    "Platinum": "rank_platinum", "Diamond": "rank_diamond", "Ascendant": "rank_ascendant",
    "Immortal": "rank_immortal", "Radiant": "rank_radiant",
}

_cache: dict[str, dict[str, int]] = {}


def keys_of(kind: Kind) -> list[str]:
    return [k for k, s in SETTINGS.items() if s.kind == kind]


async def overrides(guild_id: int | str) -> dict[str, int]:
    """/settings で設定した値だけ（未設定の項目は入らない）"""
    gid = str(guild_id)
    if gid not in _cache:
        db = await edb.EconomyDB._connect()
        try:
            async with db.execute("SELECT key, value FROM bot_settings WHERE guild_id = ?", (gid,)) as cur:
                rows = await cur.fetchall()
        finally:
            await db.close()
        _cache[gid] = {r["key"]: int(r["value"]) for r in rows if r["key"] in SETTINGS and str(r["value"]).isdigit()}
    return _cache[gid]


async def get_id(guild_id: int | str, key: str) -> int | None:
    """設定されたID。未設定なら default"""
    return (await overrides(guild_id)).get(key, SETTINGS[key].default)


async def set_id(guild_id: int | str, key: str, value: int | None):
    """value=None で設定を消して default に戻す"""
    if key not in SETTINGS:
        raise KeyError(key)
    gid = str(guild_id)
    db = await edb.EconomyDB._connect()
    try:
        if value is None:
            await db.execute("DELETE FROM bot_settings WHERE guild_id = ? AND key = ?", (gid, key))
        else:
            await db.execute(
                "INSERT INTO bot_settings (guild_id, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(guild_id, key) DO UPDATE SET value = excluded.value",
                (gid, key, str(value)),
            )
        await db.commit()
    finally:
        await db.close()
    _cache.pop(gid, None)


async def channel(guild: discord.Guild, key: str):
    """設定されたチャンネル / カテゴリ（見つからなければ None）"""
    cid = await get_id(guild.id, key)
    return guild.get_channel(cid) if cid else None


async def role(guild: discord.Guild, key: str) -> discord.Role | None:
    rid = await get_id(guild.id, key)
    return guild.get_role(rid) if rid else None


async def channel_link(guild: discord.Guild, key: str) -> str | None:
    """チャンネルへのリンク（このサーバーのチャンネルとして作る）"""
    cid = await get_id(guild.id, key)
    return f"https://discord.com/channels/{guild.id}/{cid}" if cid else None


async def keys_for_channel(guild_id: int | str, channel_id: int, keys: list[str]) -> list[str]:
    """このチャンネルが設定されている項目（例: 画像実績のチャンネル判定）"""
    return [k for k in keys if await get_id(guild_id, k) == channel_id]


def clear_cache():
    _cache.clear()
