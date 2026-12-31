"""機能の ON/OFF（サーバーごと）。Web ダッシュボードの「BOT設定 → 機能の ON/OFF」で切り替える。

OFF にした機能は、そのサーバーでは
- スラッシュコマンドを使えない（「このサーバーでは使えません」と本人だけに返す。main.py の CommandTree で判定）
- 自動の処理（XP・FP の記録、実績の判定、予想・VCT の自動投稿など）をしない
- 置いてあるパネルのボタンも反応しない
何も設定していない機能は ON（今までのサーバーの動きは変わらない）。
"""
from __future__ import annotations

from dataclasses import dataclass

import discord

from economy import db as edb
from economy.db import EconomyDB


@dataclass(frozen=True)
class Feature:
    label: str
    desc: str
    icon: str
    requires: tuple[str, ...] = ()  # これが OFF だと、この機能も使えない


FEATURES: dict[str, Feature] = {
    "economy": Feature("レベル・FP", "発言・リアクション・VCで XP と FP がたまる。レベルアップ通知、/profile /daily /ranking", "levelup"),
    "achievements": Feature("実績", "実績の判定と解除の通知、/achievement", "trophy", ("economy",)),
    "shop": Feature("ショップ・着せ替え", "/shop /customize", "cart", ("economy",)),
    "blackjack": Feature("ブラックジャック", "/blackjack", "gamepad", ("economy",)),
    "predict": Feature("試合予想", "VCT の試合予想の自動投稿、/predict", "predict", ("economy",)),
    "vct": Feature("VCT 情報", "/vct の結果・日程・トーナメント表、ライブパネル、自動のお知らせ", "megaphone"),
    "valorant": Feature("VALORANT 戦績", "/valo-rank /valo-status と VALORANT ポータル", "crosshair"),
    "apex_recruitment": Feature("Apex ランク募集", "Apex Legends の3人ランク募集パネル", "crosshair"),
    "apex": Feature("Apex 戦績", "Apex のアカウント連携・ランクロールの自動付与・サーバー内ランキング・オンライン状況、シーズン・サーバー状況・プレデターのボーダー・ランク分布・ランダム（/apex）", "crosshair"),
    "twitch_notify": Feature("Twitch 配信通知", "登録した配信者が配信を始めたら通知する（設定はダッシュボードの「Twitch通知」）", "stream"),
    "intro": Feature("自己紹介", "/intro と自己紹介パネル", "intro"),
    "poll": Feature("投票", "投票パネル（作るのは運営）", "chart"),
}

# スラッシュコマンド（いちばん上の名前）→ 機能
COMMANDS: dict[str, str] = {
    "profile": "economy", "profile_bio": "economy", "daily": "economy", "ranking": "economy",
    "achievement": "achievements",
    "shop": "shop", "customize": "shop",
    "blackjack": "blackjack",
    "predict": "predict", "predict_admin": "predict",
    "vct": "vct", "vct_panel": "vct",
    "valo-rank": "valorant", "valo-status": "valorant", "send_valo_portal": "valorant",
    "apex_recruit_panel": "apex_recruitment",
    "apex": "apex",
    "intro": "intro",
    "poll": "poll",
}

_cache: dict[tuple[str, str], set[str]] = {}  # (DBの場所, サーバーID) → OFF の機能


def clear_cache():
    _cache.clear()


async def disabled(guild_id) -> set[str]:
    """OFF にしてある機能（requires で使えなくなるものは含まない）"""
    key = (edb.DB_PATH, str(guild_id))
    if key not in _cache:
        _cache[key] = await EconomyDB.get_disabled_features(guild_id)
    return _cache[key]


async def is_on(guild_id, feature: str) -> bool:
    if guild_id is None:
        return True
    off = await disabled(guild_id)
    return feature not in off and not any(r in off for r in FEATURES[feature].requires)


async def set_enabled(guild_id, feature: str, enabled: bool):
    if feature not in FEATURES:
        raise ValueError(feature)
    await EconomyDB.set_feature(guild_id, feature, enabled)
    _cache.pop((edb.DB_PATH, str(guild_id)), None)


async def states(guild_id) -> list[dict]:
    """ダッシュボードに出す一覧"""
    off = await disabled(guild_id)
    return [{
        "key": key, "label": f.label, "desc": f.desc, "icon": f.icon,
        "enabled": key not in off,
        "blocked_by": [FEATURES[r].label for r in f.requires if r in off],
        "requires": [FEATURES[r].label for r in f.requires],
    } for key, f in FEATURES.items()]


def feature_of_command(command) -> str | None:
    """コマンド（サブコマンドも可）が属する機能"""
    root = command
    while getattr(root, "parent", None) is not None:
        root = root.parent
    return COMMANDS.get(getattr(root, "name", None))


async def deny(interaction: discord.Interaction, feature: str | None) -> bool:
    """機能が OFF なら本人だけに伝えて True を返す"""
    if not feature or await is_on(getattr(interaction, "guild_id", None), feature):
        return False
    if getattr(interaction, "type", None) == discord.InteractionType.autocomplete:
        return True  # 入力候補には返事を出せない
    message = f"「{FEATURES[feature].label}」はこのサーバーでは使えません。"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        pass
    return True
