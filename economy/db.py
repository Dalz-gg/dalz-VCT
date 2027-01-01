import datetime
import os
import random
from dataclasses import dataclass, field

import aiosqlite

from economy import config

# テストから差し替えられるようにモジュール変数で持つ
DB_PATH = config.DB_PATH

_initialized_paths = set()

# wallet: 初期FP（config.START_BONUS）を配ったかどうかの印。昔の「財布」の名残でカラム名だけ残している。
# 0 の人は次にデータに触れたとき（と起動時）に初期FPを受け取る（全リセット後も同じ）
MEMBER_DEFAULTS = {
    "xp": 0, "dp": 0, "wallet": 0,
    "messages": 0, "reactions": 0, "vc_seconds": 0,
    "last_xp_message_at": 0.0, "last_xp_reaction_at": 0.0,
    "last_daily_at": None, "daily_streak": 0, "daily_total": 0, "best_streak": 0,
    "bio": None,
    "bg_item_id": None, "font_item_id": None, "title_item_id": None, "color_item_id": None,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    dp INTEGER NOT NULL DEFAULT 0,
    wallet INTEGER NOT NULL DEFAULT 0,
    messages INTEGER NOT NULL DEFAULT 0,
    reactions INTEGER NOT NULL DEFAULT 0,
    vc_seconds INTEGER NOT NULL DEFAULT 0,
    last_xp_message_at REAL NOT NULL DEFAULT 0,
    last_xp_reaction_at REAL NOT NULL DEFAULT 0,
    last_daily_at TEXT,
    daily_streak INTEGER NOT NULL DEFAULT 0,
    daily_total INTEGER NOT NULL DEFAULT 0,
    best_streak INTEGER NOT NULL DEFAULT 0,
    bio TEXT,
    bg_item_id INTEGER,
    font_item_id INTEGER,
    title_item_id INTEGER,
    color_item_id INTEGER,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS dp_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    balance INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS achievements (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    ach_id TEXT NOT NULL,
    unlocked_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id, ach_id)
);
CREATE TABLE IF NOT EXISTS shop_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    price INTEGER NOT NULL,
    asset_path TEXT,
    value TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    acquired_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id, item_id)
);
CREATE TABLE IF NOT EXISTS admin_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    admin_id TEXT NOT NULL,
    target_id TEXT,
    action TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id TEXT PRIMARY KEY,
    levelup_mode TEXT NOT NULL DEFAULT 'same',
    levelup_channel_id INTEGER,
    achievement_mode TEXT NOT NULL DEFAULT 'same',
    achievement_channel_id INTEGER,
    intro_forum_id INTEGER
);
CREATE TABLE IF NOT EXISTS intros (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    nickname TEXT,
    personality TEXT,
    games TEXT,
    playtime TEXT,
    about TEXT,
    post_channel_id INTEGER,  -- カードを投稿した場所（フォーラムならその投稿のスレッド）
    post_message_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
-- ピン止め: 新しいメッセージが来るたびに消して送り直し、常に一番下に置くパネル
CREATE TABLE IF NOT EXISTS dashboard_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    name TEXT NOT NULL,
    mode TEXT NOT NULL,
    doc TEXT NOT NULL,
    channel_id TEXT,
    message_id TEXT,
    webhook_id TEXT,
    sent_mode TEXT,
    created_by TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    sent_at REAL
);
CREATE INDEX IF NOT EXISTS idx_dashboard_posts_guild ON dashboard_posts (guild_id, updated_at);

-- 投票（economy/polls.py）。status: open（受付中）/ closed（締め切り）
CREATE TABLE IF NOT EXISTS polls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    options TEXT NOT NULL,         -- 選択肢（JSON の配列）
    max_choices INTEGER NOT NULL DEFAULT 1,
    hide_results INTEGER NOT NULL DEFAULT 0,  -- 1 = 締め切りまで結果を隠す
    closes_at INTEGER,             -- 締め切り（unix 秒）。NULL = 運営が締め切るまで
    status TEXT NOT NULL DEFAULT 'open',
    channel_id INTEGER,
    message_id INTEGER,
    created_by TEXT,
    created_at TEXT NOT NULL,
    closed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_polls_guild ON polls (guild_id, id);
CREATE TABLE IF NOT EXISTS poll_votes (
    poll_id INTEGER NOT NULL,
    user_id TEXT NOT NULL,
    choice INTEGER NOT NULL,       -- 選択肢の番号（0 から）
    voted_at TEXT NOT NULL,
    PRIMARY KEY (poll_id, user_id, choice)
);
-- Apex Legends のアカウント連携（economy/apex_link.py）。Discord のユーザーごとに 1 つ（サーバー共通）
CREATE TABLE IF NOT EXISTS apex_links (
    user_id TEXT PRIMARY KEY,
    player TEXT NOT NULL,          -- 登録したプレイヤー名
    platform TEXT NOT NULL,        -- PC / PS4 / X1 / SWITCH
    uid TEXT,                      -- Apex のユーザーID（同じアカウントは 1 人だけ）
    data TEXT,                     -- 最後に取った情報（JSON）
    fetched_at REAL,               -- 最後に API で取った時刻（unix 秒）
    linked_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS apex_links_uid ON apex_links (uid) WHERE uid IS NOT NULL;
-- Apex の戦績の記録（economy/apex_link.py）。取り直したときに、前と変わっていれば 1 行足す（連携を解除したら消す）
CREATE TABLE IF NOT EXISTS apex_history (
    user_id TEXT NOT NULL,
    at REAL NOT NULL,              -- 取った時刻（unix 秒）
    uid TEXT,                      -- Apex のユーザーID（別のアカウントに連携し直したら記録を消す）
    rank_name TEXT,
    rank_div INTEGER,
    rank_score INTEGER,            -- RP
    level INTEGER,
    legend TEXT,                   -- そのとき選んでいたレジェンド
    kills INTEGER,                 -- バナーのトラッカーで分かる合計（分からなければ NULL）
    damage INTEGER
);
CREATE INDEX IF NOT EXISTS apex_history_user ON apex_history (user_id, at);
-- 機能の ON/OFF（economy/features.py）。行が無い機能は ON
CREATE TABLE IF NOT EXISTS guild_features (
    guild_id TEXT NOT NULL,
    feature TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    PRIMARY KEY (guild_id, feature)
);
CREATE TABLE IF NOT EXISTS bot_settings (
    guild_id TEXT NOT NULL,
    key TEXT NOT NULL,        -- 項目（economy/settings.py の SETTINGS のキー）
    value TEXT NOT NULL,      -- チャンネル・ロール・カテゴリ・ユーザーのID
    PRIMARY KEY (guild_id, key)
);
-- 試合ごとの予想（economy/predictions.py）。kind: match = VCT FAN の試合に連動 / custom = 運営が作った2択
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    match_id INTEGER,         -- VCT FAN の試合ID（custom は NULL）
    title TEXT NOT NULL,
    option1 TEXT NOT NULL,
    option2 TEXT NOT NULL,
    url TEXT,                 -- VCT FAN の試合ページ
    closes_at INTEGER NOT NULL,  -- 受付の締切（unix 秒。試合なら開始時刻）
    status TEXT NOT NULL DEFAULT 'open',  -- open（受付中）/ closed（締切・結果待ち）/ settled（精算済み）/ cancelled（中止・返金済み）
    winner INTEGER,           -- 1 / 2
    channel_id INTEGER,
    message_id INTEGER,
    meta TEXT,                -- 大会名・ラウンドなど表示用（JSON）
    created_by TEXT,
    created_at TEXT NOT NULL,
    settled_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS predictions_match ON predictions (guild_id, match_id);
CREATE TABLE IF NOT EXISTS prediction_picks (
    prediction_id INTEGER NOT NULL,
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    choice INTEGER NOT NULL,  -- 1 / 2
    bet INTEGER NOT NULL DEFAULT 0,  -- 賭けたFP（0 = チームを選んだだけ）
    payout INTEGER,           -- 精算後に払ったFP（賭けていなければ NULL）
    correct INTEGER,          -- 精算後: 的中 1 / ハズレ 0
    picked_at TEXT NOT NULL,
    PRIMARY KEY (prediction_id, user_id)
);
CREATE INDEX IF NOT EXISTS prediction_picks_user ON prediction_picks (guild_id, user_id);
CREATE TABLE IF NOT EXISTS sticky_panels (
    channel_id INTEGER PRIMARY KEY,
    guild_id TEXT NOT NULL,
    kind TEXT NOT NULL,       -- パネルの種類（cogs/sticky.py に登録された作り方のキー）
    message_id INTEGER
);
-- 日ごとの活動（日本時間の日付）。ファンサイトの「自分のデータ」のグラフ用で、この表ができた日から貯まる
CREATE TABLE IF NOT EXISTS member_daily (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    date TEXT NOT NULL,       -- YYYY-MM-DD（JST）
    messages INTEGER NOT NULL DEFAULT 0,
    vc_seconds INTEGER NOT NULL DEFAULT 0,
    xp INTEGER NOT NULL DEFAULT 0,  -- その日に増えたXP（運営による没収などのマイナスは数えない）
    dp INTEGER NOT NULL DEFAULT 0,  -- その日に稼いだFP（購入などの支出・運営の編集・返金は数えない）
    PRIMARY KEY (guild_id, user_id, date)
);
-- 絵文字の記録（日本時間の日ごと・絵文字ごと）。マイページの「マイデータ」用で、この表ができた日から貯まる
-- emoji: サーバー絵文字は "c:<ID>"、ふつうの絵文字はその文字。messages は「その絵文字を使ったメッセージの数」
CREATE TABLE IF NOT EXISTS member_emoji_daily (
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    date TEXT NOT NULL,
    emoji TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',          -- サーバー絵文字の名前（最後に使ったときの名前）
    animated INTEGER NOT NULL DEFAULT 0,
    messages INTEGER NOT NULL DEFAULT 0,
    reactions INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, date, emoji)
);
-- 荒らし対策の設定（economy/antispam.py）。1サーバー1行の JSON。行が無いサーバーでは動かない
CREATE TABLE IF NOT EXISTS antispam_settings (
    guild_id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
-- Twitch の配信通知（economy/twitch_notify.py）。設定は 1 サーバー 1 行の JSON
CREATE TABLE IF NOT EXISTS twitch_settings (
    guild_id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
-- 配信情報の編集パネル（cogs/twitch.py）で使う、配信者本人の Twitch の連携（ダッシュボードで連携。トークンは BOT が自動で取り直す）
CREATE TABLE IF NOT EXISTS twitch_broadcaster (
    guild_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,         -- Twitch のユーザーID（数字）
    login TEXT NOT NULL,
    name TEXT,
    access_token TEXT NOT NULL,    -- 秘密の値（画面やログに出さない）
    refresh_token TEXT NOT NULL,
    expires_at REAL NOT NULL,
    linked_by TEXT,                -- 連携した Discord のユーザーID
    linked_at REAL
);
-- 配信者ごとの今の状態（送った通知のメッセージ。終わったら書き換える）
CREATE TABLE IF NOT EXISTS twitch_live (
    guild_id TEXT NOT NULL,
    login TEXT NOT NULL,           -- Twitch のユーザー名（小文字）
    stream_id TEXT,                -- 最後に通知した配信の番号
    channel_id TEXT,
    message_id TEXT,
    started_at REAL,
    ended_at REAL,                 -- 終わったと判断した時刻（配信中は NULL）
    seen_at REAL,                  -- 最後に配信中だと確かめた時刻
    viewers INTEGER,               -- 最後に調べたときの視聴者数
    peak INTEGER,                  -- この配信でいちばん多かった視聴者数
    missed INTEGER NOT NULL DEFAULT 0,  -- 配信が見つからなかった回数（続けて見つからなければ終了）
    title TEXT,
    game TEXT,
    PRIMARY KEY (guild_id, login)
);
-- 荒らし対策が検知・対処した記録（サーバーごとに新しい500件だけ残す）
CREATE TABLE IF NOT EXISTS antispam_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    user_name TEXT NOT NULL DEFAULT '',
    rule TEXT NOT NULL,        -- ルールのキー（flood など）/ escalation
    action TEXT NOT NULL,      -- 実際にした対処の説明
    detail TEXT NOT NULL DEFAULT '',
    channel_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS antispam_events_guild ON antispam_events (guild_id, id);
"""

# 名前 / 性格を一言で / 好きなゲーム / 遊べる時間・プレイスタイル / ひとこと
INTRO_FIELDS = ("nickname", "personality", "games", "playtime", "about")

EQUIP_COLUMNS = {"background": "bg_item_id", "font": "font_item_id", "title": "title_item_id", "color": "color_item_id"}
RANKING_COLUMNS = ("xp", "dp", "messages", "reactions", "vc_seconds")

# 運営が値を直接書き換えられる項目
EDITABLE_COLUMNS = ("xp", "dp", "messages", "reactions", "vc_seconds", "daily_total", "daily_streak", "best_streak")

# リセットできる項目 → members テーブルで初期値に戻す列（achievements / items は別テーブル）
RESET_PARTS = {
    "xp": ("XP・レベル", {"xp": 0}),
    "dp": ("FP", {"dp": 0}),
    "stats": ("統計（メッセージ・リアクション・VC時間・絵文字）", {"messages": 0, "reactions": 0, "vc_seconds": 0}),
    "daily": ("デイリー（回数・連続記録）", {"last_daily_at": None, "daily_streak": 0, "daily_total": 0, "best_streak": 0}),
    "achievements": ("実績", {}),
    "items": ("所持アイテム（装備も外す）", {col: None for col in EQUIP_COLUMNS.values()}),
    "profile": ("プロフィール（一言・装備）", {"bio": None, **{col: None for col in EQUIP_COLUMNS.values()}}),
    "intro": ("自己紹介（フォーラムの投稿は残ります）", {}),
    "predict": ("予想の成績（受付中・結果待ちの予想は残ります）", {}),
    "all": ("すべて（初期FPも配り直し）", {}),
}


# 日別の活動（member_daily）の「稼いだFP」に数えない理由（dp_ledger.reason の「:」より前）
NOT_EARNED_REASONS = ("admin", "admin_set", "admin_reset", "adjust", "prediction_refund", "wallet_delete", "wallet_bonus", "start_bonus",
                      "blackjack_payout")  # ブラックジャックの払い戻しは勝ち越した分だけ economy/blackjack.py で足す

JST = datetime.timezone(datetime.timedelta(hours=9))

# 予想の成績のリセットで消す参加記録（精算・中止済みの予想のもの。賭けが動いている予想の記録は残す）
_FINISHED_PICKS = "prediction_id IN (SELECT id FROM predictions WHERE status IN ('settled', 'cancelled'))"


# ==========================================
# レベル計算
# ==========================================
def calculate_level_from_xp(xp: int) -> int:
    return int((max(0, xp) / config.XP_BASE) ** 0.5) + 1


def get_base_xp_for_level(level: int) -> int:
    return config.XP_BASE * ((level - 1) ** 2)


def get_xp_for_next_level(level: int) -> int:
    return get_base_xp_for_level(level + 1) - get_base_xp_for_level(level)


def get_level_progress(xp: int):
    """(レベル, レベル内XP, 次レベルまでの必要XP, 0.0〜1.0の進捗)"""
    level = calculate_level_from_xp(xp)
    xp_in_level = max(0, xp - get_base_xp_for_level(level))
    needed = get_xp_for_next_level(level)
    return level, xp_in_level, needed, min(1.0, xp_in_level / needed)


def level_up_dp_reward(old_level: int, new_level: int) -> int:
    return sum(config.LEVEL_UP_DP_BASE + lv * config.LEVEL_UP_DP_PER_LEVEL for lv in range(old_level + 1, new_level + 1))


@dataclass
class LevelUp:
    user_id: str
    old_level: int
    new_level: int
    dp_reward: int


@dataclass
class DailyResult:
    claimed: bool
    xp: int = 0
    dp: int = 0
    streak: int = 0
    wait_seconds: int = 0
    level_up: LevelUp = None


@dataclass
class PurchaseResult:
    ok: bool
    message: str
    balance: int = 0
    item: dict = field(default_factory=dict)
    reason: str = ""  # 失敗の理由: not_found / inactive / already_owned / not_enough


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def daily_day(at: datetime.datetime) -> datetime.date:
    """デイリーの「日」。日本時間の朝5時（config.DAILY_RESET_HOUR）で切り替わる"""
    return (at.astimezone(JST) - datetime.timedelta(hours=config.DAILY_RESET_HOUR)).date()


def next_daily_reset(now: datetime.datetime) -> datetime.datetime:
    """次にデイリーが受け取れるようになる時刻（次の日本時間の朝5時。UTC で返す）"""
    local = now.astimezone(JST)
    reset = local.replace(hour=config.DAILY_RESET_HOUR, minute=0, second=0, microsecond=0)
    if local >= reset:
        reset += datetime.timedelta(days=1)
    return reset.astimezone(datetime.timezone.utc)


def jst_date(now: datetime.datetime = None) -> str:
    """日別の活動を数える日付（日本時間の YYYY-MM-DD）"""
    return (now or _now()).astimezone(JST).date().isoformat()


# ==========================================
# データベース
# ==========================================
class EconomyDB:
    @staticmethod
    async def _connect():
        path = DB_PATH
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        db = await aiosqlite.connect(path)
        db.row_factory = aiosqlite.Row
        if path not in _initialized_paths:
            await db.executescript(SCHEMA)
            # 後から増えたカラムを既存DBに追加
            async with db.execute("PRAGMA table_info(members)") as cur:
                columns = {row[1] for row in await cur.fetchall()}
            for column in ("daily_total", "best_streak"):
                if column not in columns:
                    await db.execute(f"ALTER TABLE members ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
            async with db.execute("PRAGMA table_info(guild_settings)") as cur:
                columns = {row[1] for row in await cur.fetchall()}
            if "achievement_mode" not in columns:
                await db.execute("ALTER TABLE guild_settings ADD COLUMN achievement_mode TEXT NOT NULL DEFAULT 'same'")
            if "achievement_channel_id" not in columns:
                await db.execute("ALTER TABLE guild_settings ADD COLUMN achievement_channel_id INTEGER")
            if "intro_forum_id" not in columns:
                await db.execute("ALTER TABLE guild_settings ADD COLUMN intro_forum_id INTEGER")
            async with db.execute("PRAGMA table_info(intros)") as cur:
                columns = {row[1] for row in await cur.fetchall()}
            for column, kind in (("personality", "TEXT"), ("games", "TEXT"), ("post_channel_id", "INTEGER"), ("post_message_id", "INTEGER")):
                if column not in columns:
                    await db.execute(f"ALTER TABLE intros ADD COLUMN {column} {kind}")
            async with db.execute("PRAGMA table_info(twitch_live)") as cur:
                columns = {row[1] for row in await cur.fetchall()}
            for column in ("viewers", "peak"):
                if column not in columns:
                    await db.execute(f"ALTER TABLE twitch_live ADD COLUMN {column} INTEGER")
            # 初期FPをまだ受け取っていない人（財布を作っていなかった人）に配る
            async with db.execute("SELECT guild_id, user_id FROM members WHERE wallet = 0") as cur:
                pending = [(r[0], r[1]) for r in await cur.fetchall()]
            for gid, uid in pending:
                await EconomyDB._give_start_bonus(db, gid, uid)
            await db.commit()
            _initialized_paths.add(path)
        return db

    @staticmethod
    async def _ensure_member(db, gid, uid):
        """メンバーの行を用意する。初めての人（と全リセットされた人）には初期FPを配る"""
        await db.execute("INSERT OR IGNORE INTO members (guild_id, user_id) VALUES (?, ?)", (gid, uid))
        async with db.execute("SELECT wallet FROM members WHERE guild_id = ? AND user_id = ?", (gid, uid)) as cur:
            given = (await cur.fetchone())[0]
        if not given:
            await EconomyDB._give_start_bonus(db, gid, uid)

    @staticmethod
    async def _give_start_bonus(db, gid, uid):
        # 先に印を付ける（_change_dp → _ensure_member で二重に配らないように）
        await db.execute("UPDATE members SET wallet = 1 WHERE guild_id = ? AND user_id = ?", (gid, uid))
        if config.START_BONUS:
            await EconomyDB._change_dp(db, gid, uid, config.START_BONUS, "start_bonus")

    @staticmethod
    async def _fetch_member(db, gid, uid) -> dict:
        await EconomyDB._ensure_member(db, gid, uid)
        async with db.execute("SELECT * FROM members WHERE guild_id = ? AND user_id = ?", (gid, uid)) as cur:
            return dict(await cur.fetchone())

    @staticmethod
    async def _bump_daily(db, gid, uid, messages=0, vc_seconds=0, xp=0, dp=0):
        """今日（JST）の活動に足す。チャット・VC・XP・FPを数えている場所から呼ぶ"""
        await db.execute(
            "INSERT INTO member_daily (guild_id, user_id, date, messages, vc_seconds, xp, dp) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (guild_id, user_id, date) DO UPDATE SET messages = messages + excluded.messages, "
            "vc_seconds = vc_seconds + excluded.vc_seconds, xp = xp + excluded.xp, dp = dp + excluded.dp",
            (gid, uid, jst_date(), messages, vc_seconds, xp, dp)
        )

    @staticmethod
    async def _change_dp(db, gid, uid, amount, reason) -> int:
        """FPを増減してログに残す。残高は0未満にならない。新しい残高を返す"""
        await EconomyDB._ensure_member(db, gid, uid)
        await db.execute("UPDATE members SET dp = MAX(0, dp + ?) WHERE guild_id = ? AND user_id = ?", (amount, gid, uid))
        async with db.execute("SELECT dp FROM members WHERE guild_id = ? AND user_id = ?", (gid, uid)) as cur:
            balance = (await cur.fetchone())[0]
        if amount:
            await db.execute(
                "INSERT INTO dp_ledger (guild_id, user_id, amount, balance, reason, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (gid, uid, amount, balance, reason, _now().isoformat())
            )
        if amount > 0 and reason.partition(":")[0] not in NOT_EARNED_REASONS:
            await EconomyDB._bump_daily(db, gid, uid, dp=amount)
        return balance

    @staticmethod
    async def _grant_xp(db, gid, uid, amount, dp_amount=0, reason="activity"):
        """XP とFPを付与。レベルが上がったら LevelUp を返す"""
        member = await EconomyDB._fetch_member(db, gid, uid)
        old_level = calculate_level_from_xp(member["xp"])
        new_level = calculate_level_from_xp(member["xp"] + amount)
        await db.execute("UPDATE members SET xp = MAX(0, xp + ?) WHERE guild_id = ? AND user_id = ?", (amount, gid, uid))
        if amount > 0:
            await EconomyDB._bump_daily(db, gid, uid, xp=amount)

        reward = level_up_dp_reward(old_level, new_level)
        if dp_amount:
            await EconomyDB._change_dp(db, gid, uid, dp_amount, reason)
        if reward:
            await EconomyDB._change_dp(db, gid, uid, reward, f"level_up:{new_level}")
        if new_level > old_level:
            return LevelUp(uid, old_level, new_level, reward)
        return None

    # --- 取得 ---
    @staticmethod
    async def get_member(gid, uid) -> dict:
        db = await EconomyDB._connect()
        try:
            member = await EconomyDB._fetch_member(db, str(gid), str(uid))
            await db.commit()
            return member
        finally:
            await db.close()

    @staticmethod
    async def get_rank(gid, uid, column="xp") -> int:
        if column not in RANKING_COLUMNS:
            raise ValueError(column)
        db = await EconomyDB._connect()
        try:
            member = await EconomyDB._fetch_member(db, str(gid), str(uid))
            async with db.execute(
                f"SELECT COUNT(*) FROM members WHERE guild_id = ? AND {column} > ?", (str(gid), member[column])
            ) as cur:
                return (await cur.fetchone())[0] + 1
        finally:
            await db.close()

    @staticmethod
    async def count_ranked(gid, column) -> int:
        """ランキングに載っている人数（その項目が0より大きい人）"""
        if column not in RANKING_COLUMNS:
            raise ValueError(column)
        db = await EconomyDB._connect()
        try:
            async with db.execute(f"SELECT COUNT(*) FROM members WHERE guild_id = ? AND {column} > 0", (str(gid),)) as cur:
                return (await cur.fetchone())[0]
        finally:
            await db.close()

    @staticmethod
    async def get_top(gid, column, limit=50):
        if column not in RANKING_COLUMNS:
            raise ValueError(column)
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                f"SELECT user_id, {column} AS value FROM members WHERE guild_id = ? AND {column} > 0 ORDER BY {column} DESC LIMIT ?",
                (str(gid), limit)
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    # --- 活動記録 ---
    @staticmethod
    async def record_message(gid, uid, now_ts: float):
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            member = await EconomyDB._fetch_member(db, gid, uid)
            await db.execute("UPDATE members SET messages = messages + 1 WHERE guild_id = ? AND user_id = ?", (gid, uid))
            await EconomyDB._bump_daily(db, gid, uid, messages=1)
            level_up = None
            if now_ts - member["last_xp_message_at"] >= config.MESSAGE_XP_COOLDOWN:
                await db.execute("UPDATE members SET last_xp_message_at = ? WHERE guild_id = ? AND user_id = ?", (now_ts, gid, uid))
                level_up = await EconomyDB._grant_xp(db, gid, uid, config.XP_PER_MESSAGE, config.DP_PER_MESSAGE, "message")
            await db.commit()
            return level_up
        finally:
            await db.close()

    @staticmethod
    async def record_reaction(gid, uid, now_ts: float):
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            member = await EconomyDB._fetch_member(db, gid, uid)
            await db.execute("UPDATE members SET reactions = reactions + 1 WHERE guild_id = ? AND user_id = ?", (gid, uid))
            level_up = None
            if now_ts - member["last_xp_reaction_at"] >= config.REACTION_XP_COOLDOWN:
                await db.execute("UPDATE members SET last_xp_reaction_at = ? WHERE guild_id = ? AND user_id = ?", (now_ts, gid, uid))
                level_up = await EconomyDB._grant_xp(db, gid, uid, config.XP_PER_REACTION, 0, "reaction")
            await db.commit()
            return level_up
        finally:
            await db.close()

    @staticmethod
    async def record_vc_seconds(gid, seconds_by_user: dict) -> list:
        """VCにいた時間（秒）を足す。XP は1分ごと、FP は数分ごと（足す前と後で何分の区切りをまたいだかで決める）"""
        gid = str(gid)
        dp_amount, every = config.DP_PER_VC_MINUTES
        level_ups = []
        db = await EconomyDB._connect()
        try:
            for uid, seconds in seconds_by_user.items():
                seconds = int(seconds)
                if seconds <= 0:
                    continue
                uid = str(uid)
                member = await EconomyDB._fetch_member(db, gid, uid)
                before = max(0, member["vc_seconds"])
                after = before + seconds
                await db.execute("UPDATE members SET vc_seconds = vc_seconds + ? WHERE guild_id = ? AND user_id = ?", (seconds, gid, uid))
                await EconomyDB._bump_daily(db, gid, uid, vc_seconds=seconds)
                minutes = after // 60 - before // 60
                dp = (after // (60 * every) - before // (60 * every)) * dp_amount
                if minutes or dp:
                    lu = await EconomyDB._grant_xp(db, gid, uid, minutes * config.XP_PER_VC_MINUTE, dp, "vc")
                    if lu:
                        level_ups.append(lu)
            await db.commit()
            return level_ups
        finally:
            await db.close()

    @staticmethod
    async def record_emojis(gid, uid, emojis, kind: str, now: datetime.datetime = None):
        """絵文字を使った記録。emojis は [(emoji, name, animated), ...]、kind は messages か reactions"""
        if kind not in ("messages", "reactions") or not emojis:
            return
        gid, uid, date = str(gid), str(uid), jst_date(now)
        db = await EconomyDB._connect()
        try:
            for emoji, name, animated in emojis:
                await db.execute(
                    f"INSERT INTO member_emoji_daily (guild_id, user_id, date, emoji, name, animated, {kind}) VALUES (?, ?, ?, ?, ?, ?, 1) "
                    f"ON CONFLICT(guild_id, user_id, date, emoji) DO UPDATE SET {kind} = {kind} + 1, name = excluded.name, animated = excluded.animated",
                    (gid, uid, date, emoji, name or "", int(bool(animated)))
                )
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def get_emoji_activity(gid, uid, since: str) -> list[dict]:
        """絵文字の記録（since 以降・日付の古い順）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT date, emoji, name, animated, messages, reactions FROM member_emoji_daily "
                "WHERE guild_id = ? AND user_id = ? AND date >= ? ORDER BY date",
                (str(gid), str(uid), since)
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    # --- XP / FP 操作 ---
    @staticmethod
    async def grant_xp(gid, uid, amount, reason="admin"):
        db = await EconomyDB._connect()
        try:
            lu = await EconomyDB._grant_xp(db, str(gid), str(uid), amount, 0, reason)
            await db.commit()
            return lu
        finally:
            await db.close()

    @staticmethod
    async def adjust_dp(gid, uid, amount, reason="adjust") -> int:
        db = await EconomyDB._connect()
        try:
            balance = await EconomyDB._change_dp(db, str(gid), str(uid), int(amount), reason)
            await db.commit()
            return balance
        finally:
            await db.close()

    @staticmethod
    async def spend_dp(gid, uid, amount, reason) -> bool:
        """残高が足りるときだけ引き落とす"""
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await db.execute("BEGIN IMMEDIATE")
            member = await EconomyDB._fetch_member(db, gid, uid)
            if member["dp"] < amount:
                await db.rollback()
                return False
            await EconomyDB._change_dp(db, gid, uid, -amount, reason)
            await db.commit()
            return True
        finally:
            await db.close()

    @staticmethod
    async def set_dp_bulk(gid, uids, amount, mode, reason="admin"):
        gid = str(gid)
        db = await EconomyDB._connect()
        try:
            for uid in map(str, uids):
                member = await EconomyDB._fetch_member(db, gid, uid)
                if mode == "add":
                    delta = amount
                elif mode == "remove":
                    delta = -amount
                else:
                    delta = amount - member["dp"]
                await EconomyDB._change_dp(db, gid, uid, delta, f"{reason}:{mode}")
            await db.commit()
        finally:
            await db.close()

    # --- デイリー ---
    @staticmethod
    async def claim_daily(gid, uid, now: datetime.datetime = None) -> DailyResult:
        gid, uid = str(gid), str(uid)
        now = now or _now()
        db = await EconomyDB._connect()
        try:
            await db.execute("BEGIN IMMEDIATE")
            member = await EconomyDB._fetch_member(db, gid, uid)
            streak = 1
            if member["last_daily_at"]:
                # 毎朝5時（日本時間）に新しい日。同じ日のうちは1回だけ、前の日に受け取っていれば連続
                gap = (daily_day(now) - daily_day(datetime.datetime.fromisoformat(member["last_daily_at"]))).days
                if gap <= 0:
                    await db.rollback()
                    return DailyResult(False, wait_seconds=max(1, int((next_daily_reset(now) - now).total_seconds())))
                if gap == 1:
                    streak = member["daily_streak"] + 1

            xp = random.randint(*config.DAILY_XP_RANGE)
            dp = config.DAILY_DP + config.DAILY_STREAK_BONUS * min(streak - 1, config.DAILY_STREAK_BONUS_CAP)
            await db.execute(
                "UPDATE members SET last_daily_at = ?, daily_streak = ?, daily_total = daily_total + 1, "
                "best_streak = MAX(best_streak, ?) WHERE guild_id = ? AND user_id = ?",
                (now.isoformat(), streak, streak, gid, uid)
            )
            level_up = await EconomyDB._grant_xp(db, gid, uid, xp, dp, "daily")
            await db.commit()
            return DailyResult(True, xp=xp, dp=dp, streak=streak, level_up=level_up)
        finally:
            await db.close()

    # --- プロフィール ---
    @staticmethod
    async def set_bio(gid, uid, bio):
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await EconomyDB._ensure_member(db, gid, uid)
            await db.execute("UPDATE members SET bio = ? WHERE guild_id = ? AND user_id = ?", (bio, gid, uid))
            await db.commit()
        finally:
            await db.close()

    # --- 自己紹介 ---
    @staticmethod
    async def get_intro(gid, uid) -> dict:
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT * FROM intros WHERE guild_id = ? AND user_id = ?", (str(gid), str(uid))) as cur:
                row = await cur.fetchone()
            return dict(row) if row else None
        finally:
            await db.close()

    @staticmethod
    async def save_intro(gid, uid, **values):
        """自己紹介の内容を保存（INTRO_FIELDS のみ）"""
        values = {k: (v or None) for k, v in values.items() if k in INTRO_FIELDS}
        now = _now().isoformat()
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await db.execute(
                "INSERT OR IGNORE INTO intros (guild_id, user_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (gid, uid, now, now)
            )
            sets = ", ".join(f"{k} = ?" for k in values)
            await db.execute(
                f"UPDATE intros SET {sets}{', ' if sets else ''}updated_at = ? WHERE guild_id = ? AND user_id = ?",
                (*values.values(), now, gid, uid)
            )
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def set_intro_post(gid, uid, channel_id, message_id):
        db = await EconomyDB._connect()
        try:
            await db.execute("UPDATE intros SET post_channel_id = ?, post_message_id = ? WHERE guild_id = ? AND user_id = ?",
                             (channel_id, message_id, str(gid), str(uid)))
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def delete_intro(gid, uid):
        """自己紹介の内容と投稿の記録を消す（解除済みの実績はそのまま）"""
        db = await EconomyDB._connect()
        try:
            await db.execute("DELETE FROM intros WHERE guild_id = ? AND user_id = ?", (str(gid), str(uid)))
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def set_intro_forum(gid, forum_id):
        """自己紹介カードを投稿するチャンネル（フォーラムまたはテキストチャンネル）"""
        db = await EconomyDB._connect()
        try:
            await db.execute("INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)", (str(gid),))
            await db.execute("UPDATE guild_settings SET intro_forum_id = ? WHERE guild_id = ?", (forum_id, str(gid)))
            await db.commit()
        finally:
            await db.close()

    # --- ピン止め ---
    @staticmethod
    async def get_sticky_panels() -> list[dict]:
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT * FROM sticky_panels") as cur:
                return [dict(row) for row in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def save_sticky_panel(channel_id, gid, kind, message_id):
        db = await EconomyDB._connect()
        try:
            await db.execute("INSERT OR REPLACE INTO sticky_panels (channel_id, guild_id, kind, message_id) VALUES (?, ?, ?, ?)",
                             (channel_id, str(gid), kind, message_id))
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def delete_sticky_panel(channel_id):
        db = await EconomyDB._connect()
        try:
            await db.execute("DELETE FROM sticky_panels WHERE channel_id = ?", (channel_id,))
            await db.commit()
        finally:
            await db.close()

    # --- 実績 ---
    @staticmethod
    async def unlock_achievement(gid, uid, ach_id) -> bool:
        db = await EconomyDB._connect()
        try:
            cur = await db.execute(
                "INSERT OR IGNORE INTO achievements (guild_id, user_id, ach_id, unlocked_at) VALUES (?, ?, ?, ?)",
                (str(gid), str(uid), ach_id, _now().isoformat())
            )
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    @staticmethod
    async def get_unlocked(gid, uid) -> dict:
        """{実績ID: 解除日時(ISO文字列)}"""
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT ach_id, unlocked_at FROM achievements WHERE guild_id = ? AND user_id = ?", (str(gid), str(uid))) as cur:
                return {r[0]: r[1] for r in await cur.fetchall()}
        finally:
            await db.close()

    @staticmethod
    async def achievement_rates(gid):
        """({実績ID: 達成人数}, サーバーの記録対象人数)"""
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT ach_id, COUNT(*) FROM achievements WHERE guild_id = ? GROUP BY ach_id", (str(gid),)) as cur:
                counts = {r[0]: r[1] for r in await cur.fetchall()}
            async with db.execute("SELECT COUNT(*) FROM members WHERE guild_id = ?", (str(gid),)) as cur:
                total = (await cur.fetchone())[0]
            return counts, total
        finally:
            await db.close()

    @staticmethod
    async def count_ledger(gid, uid, reason_like: str) -> int:
        """FP履歴のうち理由が条件に合う件数（購入回数・予想の参加/的中回数など）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT COUNT(*) FROM dp_ledger WHERE guild_id = ? AND user_id = ? AND reason LIKE ?",
                (str(gid), str(uid), reason_like)
            ) as cur:
                return (await cur.fetchone())[0]
        finally:
            await db.close()

    @staticmethod
    async def ensure_reward_item(gid, kind, name, value=None, description="実績の報酬（非売品）") -> int:
        """実績報酬用の非売品アイテムを取得（なければ作成）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT id FROM shop_items WHERE guild_id = ? AND kind = ? AND name = ? AND active = 0 AND description = ?",
                (str(gid), kind, name, description)
            ) as cur:
                row = await cur.fetchone()
            if row:
                return row[0]
            cur = await db.execute(
                "INSERT INTO shop_items (guild_id, kind, name, description, price, value, active, created_at) VALUES (?, ?, ?, ?, 0, ?, 0, ?)",
                (str(gid), kind, name, description, value, _now().isoformat())
            )
            await db.commit()
            return cur.lastrowid
        finally:
            await db.close()

    # --- サーバー設定 ---
    @staticmethod
    async def get_settings(gid) -> dict:
        db = await EconomyDB._connect()
        try:
            await db.execute("INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)", (str(gid),))
            await db.commit()
            async with db.execute("SELECT * FROM guild_settings WHERE guild_id = ?", (str(gid),)) as cur:
                return dict(await cur.fetchone())
        finally:
            await db.close()

    @staticmethod
    async def set_notify_mode(gid, target, mode, channel_id=None):
        """通知の送り先を設定。target は "levelup" または "achievement"、mode は same / channel / off"""
        if target not in ("levelup", "achievement"):
            raise ValueError(target)
        db = await EconomyDB._connect()
        try:
            await db.execute("INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)", (str(gid),))
            await db.execute(
                f"UPDATE guild_settings SET {target}_mode = ?, {target}_channel_id = ? WHERE guild_id = ?",
                (mode, channel_id, str(gid))
            )
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def set_levelup_mode(gid, mode, channel_id=None):
        await EconomyDB.set_notify_mode(gid, "levelup", mode, channel_id)

    # --- 機能の ON/OFF ---
    @staticmethod
    async def get_disabled_features(gid) -> set[str]:
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT feature FROM guild_features WHERE guild_id = ? AND enabled = 0", (str(gid),)) as cur:
                return {row[0] for row in await cur.fetchall()}
        finally:
            await db.close()

    @staticmethod
    async def set_feature(gid, feature, enabled: bool):
        db = await EconomyDB._connect()
        try:
            await db.execute("INSERT OR REPLACE INTO guild_features (guild_id, feature, enabled) VALUES (?, ?, ?)",
                             (str(gid), feature, int(bool(enabled))))
            await db.commit()
        finally:
            await db.close()

    # --- ショップ ---
    @staticmethod
    async def add_item(gid, kind, name, price, description=None, asset_path=None, value=None) -> int:
        if kind not in config.ITEM_KINDS:
            raise ValueError(kind)
        db = await EconomyDB._connect()
        try:
            cur = await db.execute(
                "INSERT INTO shop_items (guild_id, kind, name, description, price, asset_path, value, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (str(gid), kind, name, description, int(price), asset_path, value, _now().isoformat())
            )
            await db.commit()
            return cur.lastrowid
        finally:
            await db.close()

    @staticmethod
    async def update_item(gid, item_id, **fields):
        allowed = {k: v for k, v in fields.items() if k in ("name", "description", "price", "active", "asset_path", "value") and v is not None}
        if not allowed:
            return
        sets = ", ".join(f"{k} = ?" for k in allowed)
        db = await EconomyDB._connect()
        try:
            await db.execute(f"UPDATE shop_items SET {sets} WHERE guild_id = ? AND id = ?", (*allowed.values(), str(gid), int(item_id)))
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def get_item(gid, item_id):
        if item_id is None:
            return None
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT * FROM shop_items WHERE guild_id = ? AND id = ?", (str(gid), int(item_id))) as cur:
                row = await cur.fetchone()
                return dict(row) if row else None
        finally:
            await db.close()

    @staticmethod
    async def list_items(gid, kind=None, active_only=True):
        query = "SELECT * FROM shop_items WHERE guild_id = ?"
        params = [str(gid)]
        if kind:
            query += " AND kind = ?"
            params.append(kind)
        if active_only:
            query += " AND active = 1"
        query += " ORDER BY kind, price, id"
        db = await EconomyDB._connect()
        try:
            async with db.execute(query, params) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def asset_items():
        """画像・フォントのファイルを持つ商品（全サーバー分）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT id, guild_id, kind, name, asset_path FROM shop_items WHERE asset_path IS NOT NULL AND asset_path != ''") as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def owned_item_ids(gid, uid) -> set:
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT item_id FROM inventory WHERE guild_id = ? AND user_id = ?", (str(gid), str(uid))) as cur:
                return {r[0] for r in await cur.fetchall()}
        finally:
            await db.close()

    @staticmethod
    async def purchase(gid, uid, item_id) -> PurchaseResult:
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute("SELECT * FROM shop_items WHERE guild_id = ? AND id = ?", (gid, int(item_id))) as cur:
                row = await cur.fetchone()
            if not row or not row["active"]:
                await db.rollback()
                return PurchaseResult(False, "このアイテムは販売されていません。", reason="inactive" if row else "not_found")
            item = dict(row)
            member = await EconomyDB._fetch_member(db, gid, uid)
            async with db.execute("SELECT 1 FROM inventory WHERE guild_id = ? AND user_id = ? AND item_id = ?", (gid, uid, item["id"])) as cur:
                if await cur.fetchone():
                    await db.rollback()
                    return PurchaseResult(False, "すでに所持しています。", member["dp"], item, "already_owned")
            if member["dp"] < item["price"]:
                await db.rollback()
                return PurchaseResult(False, f"FPが足りません（あと {item['price'] - member['dp']} FP）。", member["dp"], item, "not_enough")
            balance = await EconomyDB._change_dp(db, gid, uid, -item["price"], f"purchase:{item['id']}")
            await db.execute(
                "INSERT INTO inventory (guild_id, user_id, item_id, acquired_at) VALUES (?, ?, ?, ?)",
                (gid, uid, item["id"], _now().isoformat())
            )
            await db.commit()
            return PurchaseResult(True, "購入しました！", balance, item)
        finally:
            await db.close()

    @staticmethod
    async def give_item(gid, uid, item_id) -> bool:
        db = await EconomyDB._connect()
        try:
            cur = await db.execute(
                "INSERT OR IGNORE INTO inventory (guild_id, user_id, item_id, acquired_at) VALUES (?, ?, ?, ?)",
                (str(gid), str(uid), int(item_id), _now().isoformat())
            )
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    # --- 運営によるデータ管理 ---
    @staticmethod
    async def set_member_value(gid, uid, column, value, admin_id=None) -> int:
        """値を直接書き換える（レベルアップ報酬などは発生しない）。変更前の値を返す"""
        if column not in EDITABLE_COLUMNS:
            raise ValueError(column)
        gid, uid = str(gid), str(uid)
        value = max(0, int(value))
        db = await EconomyDB._connect()
        try:
            member = await EconomyDB._fetch_member(db, gid, uid)
            old = member[column]
            if column == "dp":
                await EconomyDB._change_dp(db, gid, uid, value - old, f"admin_set:{admin_id}")
            else:
                await db.execute(f"UPDATE members SET {column} = ? WHERE guild_id = ? AND user_id = ?", (value, gid, uid))
            await db.commit()
            return old
        finally:
            await db.close()

    @staticmethod
    async def reset_member(gid, uid, part, admin_id=None):
        """1人分のデータを項目ごとに初期化する"""
        if part not in RESET_PARTS:
            raise ValueError(part)
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await EconomyDB._ensure_member(db, gid, uid)
            if part == "all":
                member = await EconomyDB._fetch_member(db, gid, uid)
                if member["dp"]:
                    await EconomyDB._change_dp(db, gid, uid, -member["dp"], f"admin_reset:{admin_id}")
                await db.execute("DELETE FROM members WHERE guild_id = ? AND user_id = ?", (gid, uid))
                await db.execute("DELETE FROM member_daily WHERE guild_id = ? AND user_id = ?", (gid, uid))
            if part in ("stats", "all"):
                await db.execute("DELETE FROM member_emoji_daily WHERE guild_id = ? AND user_id = ?", (gid, uid))
            if part in ("achievements", "all"):
                await db.execute("DELETE FROM achievements WHERE guild_id = ? AND user_id = ?", (gid, uid))
            if part in ("items", "all"):
                await db.execute("DELETE FROM inventory WHERE guild_id = ? AND user_id = ?", (gid, uid))
            if part in ("intro", "all"):
                await db.execute("DELETE FROM intros WHERE guild_id = ? AND user_id = ?", (gid, uid))
            if part in ("predict", "all"):
                await db.execute(f"DELETE FROM prediction_picks WHERE guild_id = ? AND user_id = ? AND {_FINISHED_PICKS}", (gid, uid))
            if part == "dp":
                member = await EconomyDB._fetch_member(db, gid, uid)
                await EconomyDB._change_dp(db, gid, uid, -member["dp"], f"admin_reset:{admin_id}")
            elif RESET_PARTS[part][1]:
                columns = RESET_PARTS[part][1]
                sets = ", ".join(f"{c} = ?" for c in columns)
                await db.execute(f"UPDATE members SET {sets} WHERE guild_id = ? AND user_id = ?", (*columns.values(), gid, uid))
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def reset_guild(gid, part) -> int:
        """サーバー全員のデータを項目ごとに初期化する。対象になったメンバー数を返す"""
        if part not in RESET_PARTS:
            raise ValueError(part)
        gid = str(gid)
        db = await EconomyDB._connect()
        try:
            async with db.execute("SELECT COUNT(*) FROM members WHERE guild_id = ?", (gid,)) as cur:
                count = (await cur.fetchone())[0]
            if part in ("stats", "all"):
                await db.execute("DELETE FROM member_emoji_daily WHERE guild_id = ?", (gid,))
            if part in ("achievements", "all"):
                await db.execute("DELETE FROM achievements WHERE guild_id = ?", (gid,))
            if part in ("items", "all"):
                await db.execute("DELETE FROM inventory WHERE guild_id = ?", (gid,))
            if part in ("intro", "all"):
                await db.execute("DELETE FROM intros WHERE guild_id = ?", (gid,))
            if part in ("predict", "all"):
                await db.execute(f"DELETE FROM prediction_picks WHERE guild_id = ? AND {_FINISHED_PICKS}", (gid,))
            if part == "all":
                await db.execute("DELETE FROM members WHERE guild_id = ?", (gid,))
                await db.execute("DELETE FROM member_daily WHERE guild_id = ?", (gid,))
            elif RESET_PARTS[part][1]:
                columns = RESET_PARTS[part][1]
                sets = ", ".join(f"{c} = ?" for c in columns)
                await db.execute(f"UPDATE members SET {sets} WHERE guild_id = ?", (*columns.values(), gid))
            await db.commit()
            return count
        finally:
            await db.close()

    @staticmethod
    async def revoke_achievement(gid, uid, ach_id) -> bool:
        """実績の解除を取り消す（受け取った報酬はそのまま）"""
        db = await EconomyDB._connect()
        try:
            cur = await db.execute("DELETE FROM achievements WHERE guild_id = ? AND user_id = ? AND ach_id = ?", (str(gid), str(uid), ach_id))
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    @staticmethod
    async def remove_item(gid, uid, item_id) -> bool:
        """所持アイテムを没収する。装備中なら外す"""
        gid, uid, item_id = str(gid), str(uid), int(item_id)
        db = await EconomyDB._connect()
        try:
            cur = await db.execute("DELETE FROM inventory WHERE guild_id = ? AND user_id = ? AND item_id = ?", (gid, uid, item_id))
            for column in EQUIP_COLUMNS.values():
                await db.execute(f"UPDATE members SET {column} = NULL WHERE guild_id = ? AND user_id = ? AND {column} = ?", (gid, uid, item_id))
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    @staticmethod
    async def log_admin(gid, admin_id, target_id, action, detail=None):
        db = await EconomyDB._connect()
        try:
            await db.execute(
                "INSERT INTO admin_log (guild_id, admin_id, target_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (str(gid), str(admin_id), str(target_id) if target_id else None, action, detail, _now().isoformat())
            )
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def get_admin_log(gid, target_id=None, limit=15):
        query = "SELECT * FROM admin_log WHERE guild_id = ?"
        params = [str(gid)]
        if target_id:
            query += " AND target_id = ?"
            params.append(str(target_id))
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        db = await EconomyDB._connect()
        try:
            async with db.execute(query, params) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    # --- Webダッシュボード用の読み取り ---
    @staticmethod
    async def list_members(gid) -> list[dict]:
        """サーバーの記録があるメンバー全員（実績の解除数つき）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT m.*, (SELECT COUNT(*) FROM achievements a WHERE a.guild_id = m.guild_id AND a.user_id = m.user_id) AS achievements "
                "FROM members m WHERE m.guild_id = ?", (str(gid),)
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def get_ledger(gid, uid, limit=60, exclude=("message", "reaction", "vc")) -> list[dict]:
        """FPの増減の記録（新しい順）。チャット・VCなど細かく積み上がるものは exclude で除く"""
        query = "SELECT * FROM dp_ledger WHERE guild_id = ? AND user_id = ?"
        params = [str(gid), str(uid)]
        if exclude:
            query += f" AND reason NOT IN ({', '.join('?' * len(exclude))})"
            params += list(exclude)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        db = await EconomyDB._connect()
        try:
            async with db.execute(query, params) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def get_inventory(gid, uid) -> list[dict]:
        """所持アイテム（入手日時つき・新しい順）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT i.item_id, i.acquired_at, s.kind, s.name FROM inventory i LEFT JOIN shop_items s ON s.id = i.item_id "
                "WHERE i.guild_id = ? AND i.user_id = ? ORDER BY i.acquired_at DESC", (str(gid), str(uid))
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def equip(gid, uid, kind, item_id):
        """item_id=None でデフォルトに戻す。所持チェックは呼び出し側で行う"""
        column = EQUIP_COLUMNS[kind]
        gid, uid = str(gid), str(uid)
        db = await EconomyDB._connect()
        try:
            await EconomyDB._ensure_member(db, gid, uid)
            await db.execute(f"UPDATE members SET {column} = ? WHERE guild_id = ? AND user_id = ?", (item_id, gid, uid))
            await db.commit()
        finally:
            await db.close()

    @staticmethod
    async def get_daily_activity(gid, uid, since: str) -> list[dict]:
        """日別の活動（since 以降の日付・古い順）。since は YYYY-MM-DD（JST）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT date, messages, vc_seconds, xp, dp FROM member_daily WHERE guild_id = ? AND user_id = ? AND date >= ? ORDER BY date",
                (str(gid), str(uid), since)
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        finally:
            await db.close()

    @staticmethod
    async def unlocked_by_member(gid) -> dict[str, list[str]]:
        """サーバー全員の解除済み実績 {user_id: [実績ID, ...]}（解除した順）"""
        db = await EconomyDB._connect()
        try:
            async with db.execute(
                "SELECT user_id, ach_id FROM achievements WHERE guild_id = ? ORDER BY unlocked_at, ach_id", (str(gid),)
            ) as cur:
                result: dict[str, list[str]] = {}
                for uid, ach_id in await cur.fetchall():
                    result.setdefault(uid, []).append(ach_id)
                return result
        finally:
            await db.close()
