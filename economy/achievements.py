"""実績（クエスト）の定義・進捗計算・解除と報酬"""
import datetime
from dataclasses import dataclass

from economy import predictions
from economy.db import EQUIP_COLUMNS, RANKING_COLUMNS, EconomyDB, LevelUp, calculate_level_from_xp


# ==========================================
# 定義
# ==========================================
@dataclass(frozen=True)
class Category:
    key: str
    name: str
    icon: str    # バッジに描くアイコン（economy/achievement_render.py の ICONS のキー）
    emoji: str   # セレクトメニュー用
    color: str


CATEGORIES = [
    Category("chat", "チャット", "chat", "💬", "#5DE2FF"),
    Category("reaction", "リアクション", "reaction", "❤️", "#FF8FA3"),
    Category("voice", "ボイス", "voice", "🎙️", "#B6FF6B"),
    Category("level", "レベル", "level", "⬆️", "#C77DFF"),
    Category("daily", "デイリー", "daily", "📅", "#FFC94A"),
    Category("economy", "エコノミー", "economy", "💰", "#2ECC71"),
    Category("ranking", "ランキング", "ranking", "🏆", "#FF9F43"),
    Category("community", "コミュニティ", "community", "🤝", "#FF7AB6"),
    Category("secret", "シークレット", "sparkle", "❓", "#9AA3B2"),
]
CATEGORY_MAP = {c.key: c for c in CATEGORIES}

# 報酬の大きさ（DP, XP）
SMALL, MEDIUM, LARGE, HUGE, EPIC = (30, 10), (80, 30), (200, 60), (500, 150), (1000, 300)


@dataclass(frozen=True)
class Achievement:
    id: str
    name: str
    desc: str          # 解除条件（プレイヤー向けの説明）
    category: str
    metric: str        # 進捗に使う値。"rank:<列>" はランキング順位、"manual" は運営承認、"event" は特定の行動で解除
    goal: int = 1      # rank: の場合は「この順位以内」
    reward: tuple = SMALL
    secret: bool = False
    hint: str = None   # シークレット実績の未解除時に出すヒント
    reward_title: str = None

    @property
    def auto(self) -> bool:
        return self.metric not in ("manual", "event")

    @property
    def is_rank(self) -> bool:
        return self.metric.startswith("rank:")

    @property
    def reward_dp(self) -> int:
        return self.reward[0]

    @property
    def reward_xp(self) -> int:
        return self.reward[1]


A = Achievement
ACHIEVEMENTS = [
    # --- チャット ---
    A("chat_1", "はじめの一言", "メッセージを1回送信する", "chat", "messages", 1, SMALL),
    A("chat_100", "おしゃべりエージェント", "メッセージを累計100回送信する", "chat", "messages", 100, MEDIUM),
    A("chat_1000", "チャットの常連", "メッセージを累計1,000回送信する", "chat", "messages", 1000, LARGE),
    A("chat_5000", "語り部", "メッセージを累計5,000回送信する", "chat", "messages", 5000, HUGE),
    A("chat_10000", "伝説の口", "メッセージを累計10,000回送信する", "chat", "messages", 10000, EPIC, reward_title="伝説の口"),
    # --- リアクション ---
    A("react_1", "はじめてのリアクション", "メッセージにリアクションを1回つける", "reaction", "reactions", 1, SMALL),
    A("react_100", "ナイスリアクション", "リアクションを累計100回つける", "reaction", "reactions", 100, MEDIUM),
    A("react_1000", "リアクション職人", "リアクションを累計1,000回つける", "reaction", "reactions", 1000, LARGE),
    A("react_5000", "盛り上げ隊長", "リアクションを累計5,000回つける", "reaction", "reactions", 5000, HUGE, reward_title="盛り上げ隊長"),
    # --- ボイス ---
    A("vc_1", "はじめてのボイス", "VCに合計1時間参加する", "voice", "vc_hours", 1, SMALL),
    A("vc_10", "VCなかま", "VCに合計10時間参加する", "voice", "vc_hours", 10, MEDIUM),
    A("vc_50", "VC常連", "VCに合計50時間参加する", "voice", "vc_hours", 50, LARGE),
    A("vc_100", "VCの住人", "VCに合計100時間参加する", "voice", "vc_hours", 100, LARGE),
    A("vc_500", "声の守護者", "VCに合計500時間参加する", "voice", "vc_hours", 500, HUGE),
    A("vc_1000", "VCの主", "VCに合計1,000時間参加する", "voice", "vc_hours", 1000, EPIC, reward_title="VCの主"),
    # --- レベル ---
    A("lv_5", "駆け出しエージェント", "レベル5に到達する", "level", "level", 5, MEDIUM),
    A("lv_10", "一人前のエージェント", "レベル10に到達する", "level", "level", 10, LARGE),
    A("lv_20", "ベテランエージェント", "レベル20に到達する", "level", "level", 20, HUGE),
    A("lv_30", "エリートエージェント", "レベル30に到達する", "level", "level", 30, HUGE),
    A("lv_50", "歴戦のエージェント", "レベル50に到達する", "level", "level", 50, EPIC, reward_title="歴戦のエージェント"),
    # --- デイリー ---
    A("daily_1", "はじめてのデイリー", "/daily で報酬を受け取る", "daily", "daily_total", 1, SMALL),
    A("daily_30", "デイリー30回", "/daily を累計30回受け取る", "daily", "daily_total", 30, LARGE),
    A("daily_100", "デイリーマスター", "/daily を累計100回受け取る", "daily", "daily_total", 100, HUGE),
    A("streak_3", "三日坊主卒業", "/daily を3日連続で受け取る", "daily", "best_streak", 3, MEDIUM),
    A("streak_7", "一週間皆勤", "/daily を7日連続で受け取る", "daily", "best_streak", 7, LARGE),
    A("streak_30", "皆勤賞", "/daily を30日連続で受け取る", "daily", "best_streak", 30, EPIC, reward_title="皆勤賞"),
    # --- エコノミー ---
    A("wallet", "財布デビュー", "財布を作成する", "economy", "wallet", 1, SMALL),
    A("shop_1", "はじめてのお買い物", "/shop でアイテムを1つ購入する", "economy", "purchases", 1, MEDIUM),
    A("collect_5", "コレクター", "アイテムを5つ所持する", "economy", "owned_items", 5, LARGE),
    A("collect_15", "大コレクター", "アイテムを15個所持する", "economy", "owned_items", 15, HUGE),
    A("dress_up", "フルカスタム", "背景・フォント・称号・カラーをすべて装備する", "economy", "equipped_kinds", 4, LARGE),
    A("rich", "お金持ち", "10,000 DP を所持する", "economy", "dp", 10000, HUGE),
    # 予想（cogs/predict.py。チームを選ぶだけでも参加・的中になる）
    A("predict_1", "はじめての予想", "試合の予想に参加する", "economy", "prediction_picks", 1, MEDIUM),
    A("predict_hit_1", "初的中", "予想をはじめて的中させる", "economy", "prediction_correct", 1, MEDIUM),
    A("predict_streak_3", "三連的中", "予想を3回連続で的中させる", "economy", "prediction_best_streak", 3, LARGE),
    A("predict_win_5", "予想上手", "予想を5回的中させる", "economy", "prediction_correct", 5, LARGE),
    A("predict_streak_5", "未来が見える", "予想を5回連続で的中させる", "economy", "prediction_best_streak", 5, HUGE),
    A("predict_win_10", "予言者", "予想を10回的中させる", "economy", "prediction_correct", 10, HUGE, reward_title="予言者"),
    # --- ランキング ---
    A("rank_lv_10", "トップランナー", "レベルランキングでTOP10に入る", "ranking", "rank:xp", 10, LARGE),
    A("rank_lv_3", "表彰台", "レベルランキングでTOP3に入る", "ranking", "rank:xp", 3, HUGE, reward_title="表彰台"),
    A("rank_msg_10", "チャットランカー", "メッセージ数ランキングでTOP10に入る", "ranking", "rank:messages", 10, LARGE),
    A("rank_react_10", "リアクションランカー", "リアクション数ランキングでTOP10に入る", "ranking", "rank:reactions", 10, LARGE),
    A("rank_vc_10", "VCランカー", "VC時間ランキングでTOP10に入る", "ranking", "rank:vc_seconds", 10, LARGE),
    A("rank_dp_10", "資産家", "DPランキングでTOP10に入る（財布作成者のみ）", "ranking", "rank:dp", 10, LARGE),
    # --- コミュニティ ---
    A("intro", "はじめまして！", "自己紹介チャンネルで自己紹介を投稿する", "community", "intro", 1, MEDIUM),
    A("bio", "ひとこと", "/profile_bio でカードに一言を設定する", "community", "bio", 1, SMALL),
    A("days_30", "なじんできた", "サーバー参加から30日が経つ", "community", "member_days", 30, MEDIUM),
    A("days_180", "古参の仲間", "サーバー参加から180日が経つ", "community", "member_days", 180, LARGE),
    A("longtime", "ロングタイムユーザー", "サーバー参加から1年が経つ", "community", "member_days", 365, HUGE),
    A("event_join", "イベント参加", "サーバーのイベントに参加する（運営が承認）", "community", "manual", 1, LARGE),
    A("artist", "アーティスト", "お絵描きチャンネルにイラストを投稿して認定される", "community", "manual", 1, LARGE),
    A("ramen", "ラーメン投稿", "ラーメンチャンネルにラーメンを投稿して認定される", "community", "manual", 1, MEDIUM),
    A("minecraft", "マインクラフター", "マイクラサーバーに参加する（運営が承認）", "community", "manual", 1, MEDIUM),
    # --- シークレット ---
    A("night_owl", "深夜の住人", "深夜3時〜5時にメッセージを送る", "secret", "event", 1, LARGE, secret=True, hint="みんなが寝静まったころに…"),
    A("early_bird", "早起きエージェント", "朝5時〜7時にメッセージを送る", "secret", "event", 1, LARGE, secret=True, hint="朝日とともに…"),
    A("lucky_777", "ラッキーセブン", "所持DPがちょうど777になる", "secret", "dp_777", 1, HUGE, secret=True, hint="財布の中身が縁起のいい数字に…"),
    A("top1", "サーバーの頂点", "レベルランキングで1位になる", "secret", "rank:xp", 1, EPIC, secret=True, hint="誰よりも高みへ…"),
    A("achiever", "アチーバー", "実績を25個解除する", "secret", "achievements", 25, HUGE, secret=True, hint="実績をたくさん集めると…", reward_title="アチーバー"),
]
ACHIEVEMENT_MAP = {a.id: a for a in ACHIEVEMENTS}
MANUAL_ACHIEVEMENTS = [a for a in ACHIEVEMENTS if a.metric == "manual"]


# ==========================================
# 進捗の計算
# ==========================================
async def collect_metrics(member) -> dict:
    gid, uid = member.guild.id, member.id
    stats = await EconomyDB.get_member(gid, uid)
    unlocked = await EconomyDB.get_unlocked(gid, uid)
    owned = await EconomyDB.owned_item_ids(gid, uid)
    pstats = await predictions.user_stats(gid, uid)
    metrics = {
        "messages": stats["messages"],
        "reactions": stats["reactions"],
        "vc_hours": stats["vc_seconds"] // 3600,
        "level": calculate_level_from_xp(stats["xp"]),
        "daily_total": stats["daily_total"],
        "best_streak": stats["best_streak"],
        "wallet": int(bool(stats["wallet"])),
        "purchases": await EconomyDB.count_ledger(gid, uid, "purchase:%"),
        "owned_items": len(owned),
        "equipped_kinds": sum(1 for col in EQUIP_COLUMNS.values() if stats.get(col)),
        "dp": stats["dp"],
        "dp_777": int(stats["dp"] == 777),
        "prediction_picks": await predictions.count_picks(gid, uid),
        "prediction_correct": pstats["correct"],
        "prediction_best_streak": pstats["best_streak"],
        "bio": int(bool(stats["bio"])),
        "intro": int(bool((await EconomyDB.get_intro(gid, uid) or {}).get("post_message_id"))),
        "member_days": 0,
        "achievements": len(unlocked),
    }
    if getattr(member, "joined_at", None):
        metrics["member_days"] = (datetime.datetime.now(datetime.timezone.utc) - member.joined_at).days

    # ランキング順位（その項目がまだ0なら圏外。DPは財布作成者のみ）と、ランキングに載っている人数
    for column in RANKING_COLUMNS:
        ranked = stats[column] > 0 and (column != "dp" or stats["wallet"])
        metrics[f"rank:{column}"] = await EconomyDB.get_rank(gid, uid, column) if ranked else None
        metrics[f"ranked:{column}"] = await EconomyDB.count_ranked(gid, column, wallet_only=(column == "dp"))
    return metrics


def min_competitors(ach: Achievement) -> int:
    """ランキング実績が有効になる参加人数（人数が少ないうちは誰でも上位に入れてしまうため）"""
    return max(ach.goal * 3, 10)


def progress_of(ach: Achievement, metrics: dict, unlocked: dict):
    """(現在値, 目標値)。ランキング・手動・イベント実績は達成しているかどうかの 0/1"""
    if not ach.auto:
        return (1 if ach.id in unlocked else 0), 1
    if ach.is_rank:
        rank = metrics.get(ach.metric)
        enough = metrics.get("ranked:" + ach.metric[5:], 0) >= min_competitors(ach)
        return (1 if enough and rank is not None and rank <= ach.goal else 0), 1
    current = metrics.get(ach.metric, 0)
    if ach.metric == "achievements":
        current -= 1 if ach.id in unlocked else 0  # 自分自身は数えない
    return min(current, ach.goal), ach.goal


def progress_label(ach: Achievement, metrics: dict, unlocked: dict) -> str:
    """一覧に出す進捗の文字（例: 7 / 10、現在 12位 / TOP10、参加 8/30人）"""
    if ach.is_rank:
        competitors = metrics.get("ranked:" + ach.metric[5:], 0)
        if competitors < min_competitors(ach):
            return f"参加 {competitors}/{min_competitors(ach)}人で解放"
        rank = metrics.get(ach.metric)
        target = "1位" if ach.goal == 1 else f"TOP{ach.goal}"
        return f"{'圏外' if rank is None else f'現在 {rank}位'} / {target}"
    current, goal = progress_of(ach, metrics, unlocked)
    return f"{current:,} / {goal:,}"


def is_met(ach: Achievement, metrics: dict, unlocked: dict) -> bool:
    current, goal = progress_of(ach, metrics, unlocked)
    return current >= goal


def newly_met(metrics: dict, unlocked: dict) -> list:
    return [a for a in ACHIEVEMENTS if a.auto and a.id not in unlocked and is_met(a, metrics, unlocked)]


# ==========================================
# 解除と報酬
# ==========================================
@dataclass
class Unlock:
    achievement: Achievement
    dp: int
    xp: int
    title: str = None
    level_up: LevelUp = None


async def grant(member, ach: Achievement) -> Unlock:
    """実績を解除して報酬を渡す。すでに解除済みなら None"""
    gid, uid = member.guild.id, member.id
    if not await EconomyDB.unlock_achievement(gid, uid, ach.id):
        return None
    stats = await EconomyDB.get_member(gid, uid)
    dp = ach.reward_dp if stats["wallet"] else 0
    if dp:
        await EconomyDB.adjust_dp(gid, uid, dp, f"achievement:{ach.id}")
    level_up = await EconomyDB.grant_xp(gid, uid, ach.reward_xp, reason=f"achievement:{ach.id}")
    if ach.reward_title:
        item_id = await EconomyDB.ensure_reward_item(gid, "title", ach.reward_title, value=ach.reward_title)
        await EconomyDB.give_item(gid, uid, item_id)
    return Unlock(ach, dp, ach.reward_xp, ach.reward_title, level_up)


async def check_and_unlock(member) -> list:
    """条件を満たした実績をまとめて解除。報酬でレベルや所持数が変わるので数回繰り返す"""
    results = []
    for _ in range(4):
        metrics = await collect_metrics(member)
        unlocked = await EconomyDB.get_unlocked(member.guild.id, member.id)
        targets = newly_met(metrics, unlocked)
        if not targets:
            break
        for ach in targets:
            result = await grant(member, ach)
            if result:
                results.append(result)
    return results
