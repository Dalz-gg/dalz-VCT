"""ランクロールをまとめて作る（VALORANT: アイアン〜レディアント、Apex: ルーキー〜プレデター）。

ダッシュボードの「ランクロール」ページのボタンから呼ぶ。
- BOTの設定（rank_*）がすでにあって、そのロールがサーバーにあるものは触らない
- 同じ名前のロールがあればそれを使う（作り直さない）
- 無ければランクの色で作る。サーバーが「ロールアイコン」を使えるとき（ブースト Lv.2 以上）は data/rank の画像も付ける
作ったロール・使ったロールは設定に書き込む（あとからダッシュボードで変えられる）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import discord

from economy import settings

RANK_DIR = os.path.join("data", "rank")


@dataclass(frozen=True)
class RankRole:
    key: str     # 設定キー（economy/settings.py の RANK_KEYS の値）
    tier: str    # API の表記（Iron など）
    name: str    # ロール名
    color: int
    icon: str    # data/rank の画像ファイル名


# 低い順。色はゲーム内のランクアイコンに合わせた
RANK_ROLES: list[RankRole] = [
    RankRole("rank_iron", "Iron", "アイアン", 0x7D7D7D, "アイアン3.png"),
    RankRole("rank_bronze", "Bronze", "ブロンズ", 0xA8724B, "ブロンズ3.png"),
    RankRole("rank_silver", "Silver", "シルバー", 0xC3CCD1, "シルバー3.png"),
    RankRole("rank_gold", "Gold", "ゴールド", 0xE8B94A, "ゴールド3.png"),
    RankRole("rank_platinum", "Platinum", "プラチナ", 0x3CB4C4, "プラチナ3.png"),
    RankRole("rank_diamond", "Diamond", "ダイヤモンド", 0xC17FF0, "ダイヤモンド3.png"),
    RankRole("rank_ascendant", "Ascendant", "アセンダント", 0x2EB872, "アセンダント3.png"),
    RankRole("rank_immortal", "Immortal", "イモータル", 0xC4314B, "イモータル3.png"),
    RankRole("rank_radiant", "Radiant", "レディアント", 0xFFF1A8, "レディアント.png"),
]
assert [r.key for r in RANK_ROLES] == list(settings.RANK_KEYS.values())

# Apex Legends（低い順）。アイコンの画像は無いので色だけ
APEX_RANK_ROLES: list[RankRole] = [
    RankRole("apex_rank_rookie", "Rookie", "Apex ルーキー", 0x8A7B6B, ""),
    RankRole("apex_rank_bronze", "Bronze", "Apex ブロンズ", 0xB07A4E, ""),
    RankRole("apex_rank_silver", "Silver", "Apex シルバー", 0xB9C2C9, ""),
    RankRole("apex_rank_gold", "Gold", "Apex ゴールド", 0xE3B04B, ""),
    RankRole("apex_rank_platinum", "Platinum", "Apex プラチナ", 0x4FB3BF, ""),
    RankRole("apex_rank_diamond", "Diamond", "Apex ダイヤモンド", 0x5D8CF0, ""),
    RankRole("apex_rank_master", "Master", "Apex マスター", 0xA65CE8, ""),
    RankRole("apex_rank_predator", "Apex Predator", "Apex プレデター", 0xE0393E, ""),
]
assert [r.key for r in APEX_RANK_ROLES] == list(settings.APEX_RANK_KEYS.values())

GAMES = {"valorant": RANK_ROLES, "apex": APEX_RANK_ROLES}


def _icon_bytes(spec: RankRole) -> bytes | None:
    if not spec.icon:
        return None
    path = os.path.join(RANK_DIR, spec.icon)
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


async def create_rank_roles(guild: discord.Guild, reason: str = "ランクロールをまとめて作成", game: str = "valorant") -> dict:
    """{"created": [名前], "linked": [名前], "kept": [名前]} を返す。
    BOT に「ロールの管理」が無いときは discord.Forbidden がそのまま出る"""
    current = await settings.overrides(guild.id)
    by_name = {r.name: r for r in guild.roles if not r.managed and not r.is_default()}
    use_icons = "ROLE_ICONS" in guild.features
    created, linked, kept = [], [], []
    specs = GAMES[game]
    # 新しいロールは一番下に入るので、上に来てほしい高いランクから作る
    for spec in reversed(specs):
        role_id = current.get(spec.key)
        if role_id and guild.get_role(role_id):
            kept.append(spec.name)
            continue
        role = by_name.get(spec.name)
        if role:
            linked.append(spec.name)
        else:
            kwargs = {"name": spec.name, "colour": discord.Colour(spec.color), "mentionable": False, "hoist": False, "reason": reason}
            icon = _icon_bytes(spec) if use_icons else None
            try:
                role = await guild.create_role(**kwargs, **({"display_icon": icon} if icon else {}))
            except discord.HTTPException:
                if not icon:
                    raise
                role = await guild.create_role(**kwargs)  # アイコンだけ断られたときは無しで作る
            created.append(spec.name)
        await settings.set_id(guild.id, spec.key, role.id)
    order = [r.name for r in specs]
    return {k: sorted(v, key=order.index) for k, v in (("created", created), ("linked", linked), ("kept", kept))}
