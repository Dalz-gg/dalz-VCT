"""運営によるメンバーデータの編集（/data コマンドとWebダッシュボードの両方から使う）。
どの操作も運営の操作ログ（admin_log）に残す。"""
from economy.achievements import ACHIEVEMENT_MAP
from economy.db import RESET_PARTS, EconomyDB, calculate_level_from_xp, get_base_xp_for_level

# 編集できる項目: キー → (表示名, DBの列, 入力値をDBの値に変換する関数)
FIELDS = {
    "level": ("レベル", "xp", get_base_xp_for_level),
    "xp": ("XP（累計）", "xp", int),
    "dp": ("DP", "dp", int),
    "messages": ("メッセージ数", "messages", int),
    "reactions": ("リアクション数", "reactions", int),
    "vc_hours": ("VC時間（時間）", "vc_seconds", lambda v: int(v) * 3600),
    "daily_total": ("デイリー受取回数", "daily_total", int),
    "daily_streak": ("デイリー連続日数", "daily_streak", int),
    "best_streak": ("デイリー最長連続日数", "best_streak", int),
}


def field_value(stats: dict, key: str) -> int:
    """編集画面に出す現在値（DBの値を表示用の単位に戻す）"""
    if key == "level":
        return calculate_level_from_xp(stats["xp"])
    if key == "vc_hours":
        return stats["vc_seconds"] // 3600
    return stats[FIELDS[key][1]]


async def apply_set(guild, admin, member, key, value, via="") -> str:
    label, column, convert = FIELDS[key]
    if key == "level":
        value = max(1, value)
    old = await EconomyDB.set_member_value(guild.id, member.id, column, convert(value), admin_id=admin.id)
    old_shown = calculate_level_from_xp(old) if key == "level" else (old // 3600 if key == "vc_hours" else old)
    detail = f"{label}: {old_shown:,} → {value:,}"
    await EconomyDB.log_admin(guild.id, admin.id, member.id, "編集", detail + via)
    return detail


async def apply_reset(guild, admin, member, part, via="") -> str:
    await EconomyDB.reset_member(guild.id, member.id, part, admin_id=admin.id)
    detail = f"{RESET_PARTS[part][0]} をリセット"
    await EconomyDB.log_admin(guild.id, admin.id, member.id, "リセット", detail + via)
    return detail


async def revoke_achievement(guild, admin, member, ach_id, via=""):
    """(成功したか, 結果の文)"""
    ach = ACHIEVEMENT_MAP.get(ach_id)
    if not ach or not await EconomyDB.revoke_achievement(guild.id, member.id, ach_id):
        return False, "その実績は解除されていません。"
    detail = f"実績「{ach.name}」を取り消し"
    await EconomyDB.log_admin(guild.id, admin.id, member.id, "実績", detail + via)
    return True, detail


async def remove_item(guild, admin, member, item_id, via=""):
    """(成功したか, 結果の文)"""
    item = await EconomyDB.get_item(guild.id, item_id)
    if not item or not await EconomyDB.remove_item(guild.id, member.id, item_id):
        return False, "そのアイテムは所持していません。"
    detail = f"アイテム「{item['name']}」を没収"
    await EconomyDB.log_admin(guild.id, admin.id, member.id, "アイテム", detail + via)
    return True, detail


async def give_item(guild, admin, member, item_id, via=""):
    """(成功したか, 結果の文)"""
    item = await EconomyDB.get_item(guild.id, item_id)
    if not item:
        return False, "商品が見つかりません。"
    if not await EconomyDB.give_item(guild.id, member.id, item_id):
        return False, "すでに所持しています。"
    detail = f"アイテム「{item['name']}」をプレゼント"
    await EconomyDB.log_admin(guild.id, admin.id, member.id, "アイテム", detail + via)
    return True, detail
