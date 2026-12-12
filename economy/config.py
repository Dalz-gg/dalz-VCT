import os

# --- パス ---
DATA_DIR = "data"
DB_PATH = os.path.join(DATA_DIR, "economy.db")  # 旧 points.db はバックアップとして残す
SHOP_ASSET_DIR = os.path.join(DATA_DIR, "shop")
DEFAULT_FONT_PATH = os.path.join(DATA_DIR, "font.ttf")
VALORANT_DB_PATH = os.path.join(DATA_DIR, "valorant_system.db")

# --- 表示 ---
class AppEmoji:
    """BOTのアプリ絵文字（economy/emojis.py）を、文字にするときに引く。
    他のサーバーの絵文字はBOTが変わると表示されないので使わない。起動前に import されても大丈夫"""

    def __init__(self, key: str, fallback: str):
        self.key, self.fallback = key, fallback

    def __str__(self):
        from economy.emojis import e
        return e(self.key).strip() or self.fallback

    def __format__(self, spec):
        return format(str(self), spec)


POINT_EMOJI = AppEmoji("points", "FP")    # FAN Point（economy/emoji_art.py の points）
XP_EMOJI = AppEmoji("levelup", "XP")
BRAND_NAME = "VCT FAN JP"
DEFAULT_ACCENT = "#F2F2F2"  # 初期テーマカラーは白（レッド・ゴールドはショップで購入）

# --- 初期FP ---
# サーバーで初めて記録されたメンバーに配るFP（財布の作成は不要。既存メンバーで未受け取りの人には起動時に配る）
START_BONUS = 1000

# --- レベル ---
XP_BASE = 100  # Lv.N に必要な累計XP = XP_BASE * (N-1)^2

# --- XP 獲得量 ---
XP_PER_MESSAGE = 3
XP_PER_REACTION = 2
XP_PER_VC_MINUTE = 1
MESSAGE_XP_COOLDOWN = 30   # 秒。連投しても30秒に1回だけXP/FPが入る
REACTION_XP_COOLDOWN = 10  # 秒

# --- FP 獲得量 ---
DP_PER_MESSAGE = 1              # MESSAGE_XP_COOLDOWN ごとに1回
DP_PER_VC_MINUTES = (1, 5)      # 5分ごとに1DP
LEVEL_UP_DP_BASE = 50           # レベルアップ報酬 = BASE + 新レベル * PER_LEVEL
LEVEL_UP_DP_PER_LEVEL = 10

# --- デイリー ---
DAILY_XP_RANGE = (20, 50)
DAILY_DP = 100
DAILY_STREAK_BONUS = 20      # 連続日数1日ごとの上乗せ
DAILY_STREAK_BONUS_CAP = 10  # 上乗せは最大10日分（+200DP）
DAILY_COOLDOWN_HOURS = 20    # 前回から20時間で受け取り可能
DAILY_STREAK_RESET_HOURS = 48

# ブラックジャック（economy/blackjack.py）: 1回のベットの下限・上限（FP）
BLACKJACK_MIN_BET = 10
BLACKJACK_MAX_BET = 1000

# --- VC ---
VC_MIN_HUMANS = 1  # VCにいる人間がこの人数以上のときだけ加算（2にすると1人放置対策）

# --- ショップ ---
ITEM_KINDS = {
    "background": "背景",
    "font": "フォント",
    "title": "称号",
    "color": "テーマカラー",
}
MAX_FONT_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024

# --- 実績（定義は economy/achievements.py） ---
ACHIEVEMENT_CHECK_COOLDOWN = 20  # 秒。チャット等での実績チェックの間隔

# 画像投稿で承認リクエストを出すチャンネル（/settings の項目）→ 実績ID
# 送り先は /settings channel achievement_review_channel
IMAGE_ACHIEVEMENT_CHANNELS = {
    "art_channel": "artist",  # お絵描きチャンネル
    "ramen_channel": "ramen",  # ラーメンチャンネル
}
