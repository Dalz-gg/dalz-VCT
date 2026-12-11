import os

# --- パス ---
DATA_DIR = "data"
DB_PATH = os.path.join(DATA_DIR, "economy.db")  # 旧 points.db はバックアップとして残す
SHOP_ASSET_DIR = os.path.join(DATA_DIR, "shop")
DEFAULT_FONT_PATH = os.path.join(DATA_DIR, "font.ttf")
VALORANT_DB_PATH = os.path.join(DATA_DIR, "valorant_system.db")

# --- 表示 ---
POINT_EMOJI = "<:dzpoints:1490689042541711371>"
XP_EMOJI = "<:XP:1528677564921413782>"
BRAND_NAME = "DALZ GAMES"
DEFAULT_ACCENT = "#F2F2F2"  # 初期テーマカラーは白（レッド・ゴールドはショップで購入）

# --- 財布 ---
WALLET_ROLE_ID = 1531824725855047743  # 財布作成者に付与するロールID
WALLET_START_BONUS = 1000

# --- レベル ---
XP_BASE = 100  # Lv.N に必要な累計XP = XP_BASE * (N-1)^2

# --- XP 獲得量 ---
XP_PER_MESSAGE = 3
XP_PER_REACTION = 2
XP_PER_VC_MINUTE = 1
MESSAGE_XP_COOLDOWN = 30   # 秒。連投しても30秒に1回だけXP/DPが入る
REACTION_XP_COOLDOWN = 10  # 秒

# --- DP 獲得量（財布作成者のみ） ---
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

# 画像投稿で承認リクエストを出すチャンネル → 実績ID
IMAGE_ACHIEVEMENT_CHANNELS = {
    1492347651218215105: "artist",  # お絵描きチャンネル
    1492472697597333687: "ramen",   # ラーメンチャンネル
}
ACHIEVEMENT_REVIEW_CHANNEL_ID = 1485860923616002128
