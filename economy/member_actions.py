"""メンバー本人の操作（購入・着せ替え・一言・デイリー）と、その後の共通処理。

Discord のコマンド（cogs/shop.py・cogs/card.py）とファンサイト用API（web/site_api.py）の両方から使い、
どこから操作しても同じ記録（FP履歴・実績の判定・レベルアップの扱い）になるようにする。
channel はその操作をした場所（サイトからの操作なら None。通知は「指定チャンネル」の設定のときだけ送られる）。
"""
import datetime

from economy import config
from economy.achievements import ACHIEVEMENT_MAP
from economy.db import DailyResult, EconomyDB, PurchaseResult

BIO_MAX = 60

# FPの増減の理由（dp_ledger.reason の「:」より前）→ 表示名
LEDGER_LABELS = {
    "daily": "デイリー報酬", "start_bonus": "はじめのFP", "wallet_bonus": "はじめのFP", "wallet_delete": "運営がFPをリセット",
    "admin_set": "運営がFPを編集", "admin_reset": "運営がFPをリセット", "admin": "運営がFPを操作", "adjust": "FPの調整",
    "prediction_bet": "予想にベット", "prediction_payout": "予想の払い戻し", "prediction_refund": "予想の返金",
    "blackjack_bet": "ブラックジャックにベット", "blackjack_payout": "ブラックジャックの払い戻し",
    "activity": "活動", "message": "チャット", "reaction": "リアクション", "vc": "VC",
}


def ledger_label(reason: str, items: dict) -> str:
    """FP履歴の理由を表示用の文に。items は {商品ID: 商品}"""
    base, _, arg = reason.partition(":")
    if base == "level_up":
        return f"レベルアップ報酬（Lv.{arg}）"
    if base == "purchase":
        item = items.get(int(arg)) if arg.isdigit() else None
        return f"購入「{item['name']}」" if item else "アイテムを購入"
    if base == "achievement":
        ach = ACHIEVEMENT_MAP.get(arg)
        return f"実績「{ach.name}」の報酬" if ach else "実績の報酬"
    return LEDGER_LABELS.get(base, reason)


def normalize_bio(text) -> str | None:
    """一言の前後の空白を除く（空なら None = 削除）"""
    text = (text or "").strip()
    return text or None


def daily_state(stats: dict, now: datetime.datetime = None) -> dict:
    """デイリーの状態: 今受け取れるか・次に受け取れる時刻・今も続いている連続日数"""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if not stats.get("last_daily_at"):
        return {"claimable": True, "next_at": None, "streak": 0}
    last = datetime.datetime.fromisoformat(stats["last_daily_at"])
    elapsed = (now - last).total_seconds()
    claimable = elapsed >= config.DAILY_COOLDOWN_HOURS * 3600
    # 48時間を過ぎていたら、次に受け取ると1日目に戻るので、連続記録はもう途切れている
    streak = stats["daily_streak"] if elapsed < config.DAILY_STREAK_RESET_HOURS * 3600 else 0
    next_at = None if claimable else last + datetime.timedelta(hours=config.DAILY_COOLDOWN_HOURS)
    return {"claimable": claimable, "next_at": next_at, "streak": streak}


def wait_text(seconds: int) -> str:
    hours, rem = divmod(int(seconds), 3600)
    return f"{hours}時間{rem // 60}分" if hours else f"{rem // 60 + 1}分"


# ==========================================
# 操作
# ==========================================
async def purchase(bot, member, item_id, channel=None) -> PurchaseResult:
    result = await EconomyDB.purchase(member.guild.id, member.id, item_id)
    if result.ok:
        bot.dispatch("economy_activity", member, channel, True)  # 「はじめてのお買い物」などの実績
    return result


async def equip(bot, member, kind, item_id, channel=None):
    """item_id=None でデフォルトに戻す。所持チェックは呼び出し側で行う"""
    await EconomyDB.equip(member.guild.id, member.id, kind, item_id)
    bot.dispatch("economy_activity", member, channel, True)
    bot.dispatch("profile_updated", member.guild, member.id)  # 自己紹介カードも着せ替え


async def set_bio(bot, member, bio, channel=None):
    await EconomyDB.set_bio(member.guild.id, member.id, bio)
    bot.dispatch("economy_activity", member, channel, True)


async def claim_daily(bot, member, channel=None, announce_level_up=False) -> DailyResult:
    """デイリー報酬を受け取る。announce_level_up=True はレベルアップ通知を設定どおりに送る
    （Discord の /daily は返事の埋め込みにレベルアップを書くので False）"""
    result = await EconomyDB.claim_daily(member.guild.id, member.id)
    if not result.claimed:
        return result
    if result.level_up:
        card = bot.get_cog("CardCog")
        if announce_level_up and card:
            await card.notify_level_up(member.guild, result.level_up, channel)
        else:
            bot.dispatch("profile_updated", member.guild, result.level_up.user_id)  # 自己紹介カードのレベル表示を更新
    bot.dispatch("economy_activity", member, channel, True)
    return result
