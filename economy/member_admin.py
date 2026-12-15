"""運営によるメンバーデータの編集（Webダッシュボードから使う）。
どの操作も運営の操作ログ（admin_log）に残す。"""
from economy.achievements import ACHIEVEMENT_MAP
from economy.db import RESET_PARTS, EconomyDB, calculate_level_from_xp, get_base_xp_for_level

# 編集できる項目: キー → (表示名, DBの列, 入力値をDBの値に変換する関数)
FIELDS = {
    "level": ("レベル", "xp", get_base_xp_for_level),
    "xp": ("XP（累計）", "xp", int),
    "dp": ("FP", "dp", int),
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


POINT_KINDS = {"fp": "FP", "xp": "XP"}
POINT_MODES = {"add": "付与", "remove": "没収", "set": "設定"}  # XP は add / remove だけ
MAX_POINTS = 10_000_000


async def bulk_points(bot, guild, admin, targets, kind, mode, amount, target_label, target_id=None, via="") -> str:
    """FP・XP をまとめて付与・没収・設定する（targets はメンバーのリスト、target_id は1人だけのときのID）。結果の文を返す"""
    if kind not in POINT_KINDS or mode not in POINT_MODES or (kind == "xp" and mode == "set"):
        raise ValueError((kind, mode))
    ids = [m.id for m in targets]
    if kind == "fp":
        await EconomyDB.set_dp_bulk(guild.id, ids, amount, mode, reason=f"admin:{admin.id}")
    else:
        card = bot.get_cog("CardCog") if bot else None
        delta = amount if mode == "add" else -amount
        for uid in ids:
            level_up = await EconomyDB.grant_xp(guild.id, uid, delta, reason=f"admin:{admin.id}")
            if level_up and card:
                await card.notify_level_up(guild, level_up)  # 「指定チャンネル」のときだけ通知が出る
    detail = f"{amount:,} {POINT_KINDS[kind]} を{POINT_MODES[mode]}（{target_label}・{len(ids)}人）"
    await EconomyDB.log_admin(guild.id, admin.id, target_id, POINT_KINDS[kind], detail + via)
    return detail


async def reset_server(guild, admin, part, via="") -> str:
    """サーバー全員のデータを項目ごとにリセットする。結果の文を返す"""
    count = await EconomyDB.reset_guild(guild.id, part)
    detail = f"{RESET_PARTS[part][0]} をリセット（{count}人）"
    await EconomyDB.log_admin(guild.id, admin.id, None, "サーバーリセット", detail + via)
    return detail
