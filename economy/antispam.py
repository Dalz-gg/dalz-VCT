"""荒らし対策（サーバーごと）。Web ダッシュボードの「荒らし対策」で設定する。

- 設定は 1 サーバー 1 行の JSON（antispam_settings）。何も設定していないサーバーでは動かない（enabled=False）。
- 検知したことは antispam_events に残し、ダッシュボードの「最近の検知」に出す。
- Discord への操作（消す・タイムアウトなど）は cogs/antispam.py。ここは判定と保存だけで、テストしやすいように時刻は引数で受け取る。
"""
from __future__ import annotations

import copy
import datetime
import json
import re
import unicodedata
from collections import deque
from dataclasses import dataclass, field

from economy import db as edb
from economy.activity import CUSTOM_EMOJI, UNICODE_EMOJI

# ==========================================
# ルールの定義（ダッシュボードにもこのまま送る）
# ==========================================
MESSAGE_ACTIONS = {"none": "記録だけ", "warn": "注意する", "timeout": "タイムアウト", "kick": "キック", "ban": "BAN"}
JOIN_ACTIONS = {"notify": "記録だけ", "timeout": "タイムアウト", "kick": "キック", "ban": "BAN"}
ESCALATION_ACTIONS = {"timeout": "タイムアウト", "kick": "キック", "ban": "BAN"}
SEVERITY = {"none": 0, "notify": 0, "warn": 1, "timeout": 2, "kick": 3, "ban": 4}
TIMEOUT_MAX_MIN = 28 * 24 * 60  # Discord のタイムアウトは最長 28 日
LIST_MAX, ITEM_MAX = 200, 60


@dataclass(frozen=True)
class Param:
    key: str
    label: str
    kind: str = "int"   # int / bool / list
    min: int = 1
    max: int = 100
    unit: str = ""
    hint: str = ""


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    desc: str
    kind: str            # message / join
    icon: str
    params: tuple[Param, ...] = ()
    defaults: dict = field(default_factory=dict)


RULES: list[Rule] = [
    Rule("flood", "連投", "短い時間にたくさんのメッセージを送る", "message", "bolt",
         (Param("count", "この件数以上", min=3, max=30, unit="件"), Param("seconds", "この秒数のあいだに", min=2, max=60, unit="秒")),
         {"on": True, "count": 6, "seconds": 5, "delete": True, "action": "timeout", "minutes": 5}),
    Rule("duplicate", "同じ内容の連投", "同じメッセージを何度も送る（チャンネルをまたいでも数える）", "message", "refresh",
         (Param("count", "同じ内容がこの回数以上", min=2, max=20, unit="回"), Param("seconds", "この秒数のあいだに", min=5, max=600, unit="秒")),
         {"on": True, "count": 3, "seconds": 30, "delete": True, "action": "timeout", "minutes": 10}),
    Rule("mentions", "大量メンション", "1つのメッセージでたくさんの人・ロールをメンションする", "message", "users",
         (Param("count", "メンションがこの数以上", min=2, max=50, unit="個"),),
         {"on": True, "count": 6, "delete": True, "action": "timeout", "minutes": 10}),
    Rule("everyone", "@everyone / @here", "権限の無い人が @everyone・@here を書く", "message", "megaphone", (),
         {"on": True, "delete": True, "action": "warn", "minutes": 5}),
    Rule("invites", "招待リンク", "ほかの Discord サーバーへの招待リンクを貼る", "message", "door",
         (Param("allow_own", "このサーバーの招待リンクは許可する", kind="bool"),),
         {"on": True, "allow_own": True, "delete": True, "action": "warn", "minutes": 5}),
    Rule("links", "リンク", "許可していないサイトのリンクを貼る", "message", "link",
         (Param("allow", "許可するサイト（ドメイン）", kind="list", hint="1行に1つ。例: youtube.com（サブドメインも許可）"),),
         {"on": False, "allow": ["youtube.com", "youtu.be", "twitch.tv", "x.com", "twitter.com", "tenor.com", "discord.com",
                                 "vlr.gg", "valorantesports.com", "playvalorant.com", "vercel.app"],
          "delete": True, "action": "none", "minutes": 5}),
    Rule("words", "NGワード", "決めた言葉を含むメッセージ（全角・半角、大文字・小文字の違いは無視）", "message", "cross",
         (Param("words", "NGワード", kind="list", hint="1行に1つ。言葉の一部に含まれていても反応します"),),
         {"on": False, "words": [], "delete": True, "action": "warn", "minutes": 10}),
    Rule("emoji", "絵文字の連打", "1つのメッセージに絵文字をたくさん入れる", "message", "flame",
         (Param("count", "絵文字がこの数以上", min=5, max=100, unit="個"),),
         {"on": False, "count": 15, "delete": True, "action": "none", "minutes": 5}),
    Rule("lines", "改行の連打", "1つのメッセージで改行をたくさん使って画面を流す", "message", "list",
         (Param("count", "この行数以上", min=5, max=200, unit="行"),),
         {"on": False, "count": 30, "delete": True, "action": "none", "minutes": 5}),
    Rule("new_account", "作ったばかりのアカウント", "作られてから日が浅いアカウントがサーバーに入ってきた", "join", "user_add",
         (Param("days", "作成からこの日数未満", min=1, max=90, unit="日"),),
         {"on": False, "days": 7, "action": "notify", "minutes": 60}),
    Rule("raid", "参加の急増（レイド）", "短い時間に大勢が入ってきた。検知したあとしばらくは、入ってきた人全員に対処する", "join", "alert",
         (Param("count", "この人数以上", min=3, max=100, unit="人"), Param("seconds", "この秒数のあいだに", min=10, max=600, unit="秒"),
          Param("lock_minutes", "検知後に警戒する時間", min=1, max=180, unit="分")),
         {"on": True, "count": 10, "seconds": 60, "lock_minutes": 10, "action": "notify", "minutes": 60}),
]
RULE_MAP = {r.key: r for r in RULES}

DEFAULTS = {
    "enabled": False,
    "log_channel": None,       # 検知したことを送るチャンネル（ID の文字列）
    "dm_notice": True,         # 対処した本人に DM で理由を伝える
    "exempt_roles": [],        # 対象外のロール
    "exempt_channels": [],     # 対象外のチャンネル（スレッドは親チャンネルで判定）
    "rules": {r.key: r.defaults for r in RULES},
    "escalation": {"on": True, "count": 3, "hours": 1, "action": "timeout", "minutes": 60},
}


def default_settings() -> dict:
    return copy.deepcopy(DEFAULTS)


def _int(value, lo, hi, fallback):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, n))


def _ids(values, limit=100) -> list[str]:
    out = []
    for v in values if isinstance(values, list) else []:
        s = str(v).strip()
        if s.isdigit() and s not in out:
            out.append(s)
    return out[:limit]


def _text_list(values, domain=False) -> list[str]:
    if isinstance(values, str):
        values = values.splitlines()
    out = []
    for v in values if isinstance(values, list) else []:
        s = str(v).strip()
        if domain:
            s = re.sub(r"^https?://", "", s.lower()).split("/")[0].removeprefix("www.").strip(".")
            if not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", s or ""):
                continue
        s = s[:ITEM_MAX]
        if s and s not in out:
            out.append(s)
    return out[:LIST_MAX]


def normalize(data) -> dict:
    """ダッシュボードから来た設定を、決まった形・範囲に直す（足りない項目は初期値）"""
    data = data if isinstance(data, dict) else {}
    out = default_settings()
    out["enabled"] = bool(data.get("enabled", out["enabled"]))
    out["dm_notice"] = bool(data.get("dm_notice", out["dm_notice"]))
    log = str(data.get("log_channel") or "").strip()
    out["log_channel"] = log if log.isdigit() else None
    out["exempt_roles"] = _ids(data.get("exempt_roles"))
    out["exempt_channels"] = _ids(data.get("exempt_channels"))
    rules_in = data.get("rules") if isinstance(data.get("rules"), dict) else {}
    for rule in RULES:
        src = rules_in.get(rule.key) if isinstance(rules_in.get(rule.key), dict) else {}
        dst = out["rules"][rule.key]
        dst["on"] = bool(src.get("on", dst["on"]))
        actions = MESSAGE_ACTIONS if rule.kind == "message" else JOIN_ACTIONS
        dst["action"] = src.get("action") if src.get("action") in actions else dst["action"]
        dst["minutes"] = _int(src.get("minutes", dst["minutes"]), 1, TIMEOUT_MAX_MIN, dst["minutes"])
        if rule.kind == "message":
            dst["delete"] = bool(src.get("delete", dst["delete"]))
        for p in rule.params:
            if p.kind == "int":
                dst[p.key] = _int(src.get(p.key, dst[p.key]), p.min, p.max, dst[p.key])
            elif p.kind == "bool":
                dst[p.key] = bool(src.get(p.key, dst[p.key]))
            elif p.key in src:
                dst[p.key] = _text_list(src[p.key], domain=(p.key == "allow"))
    esc_in = data.get("escalation") if isinstance(data.get("escalation"), dict) else {}
    esc = out["escalation"]
    esc["on"] = bool(esc_in.get("on", esc["on"]))
    esc["count"] = _int(esc_in.get("count", esc["count"]), 2, 20, esc["count"])
    esc["hours"] = _int(esc_in.get("hours", esc["hours"]), 1, 72, esc["hours"])
    esc["action"] = esc_in.get("action") if esc_in.get("action") in ESCALATION_ACTIONS else esc["action"]
    esc["minutes"] = _int(esc_in.get("minutes", esc["minutes"]), 1, TIMEOUT_MAX_MIN, esc["minutes"])
    return out


def meta() -> dict:
    """ダッシュボードが画面を組み立てるための定義"""
    return {
        "rules": [{"key": r.key, "label": r.label, "desc": r.desc, "kind": r.kind, "icon": r.icon,
                   "params": [{"key": p.key, "label": p.label, "kind": p.kind, "min": p.min, "max": p.max,
                               "unit": p.unit, "hint": p.hint} for p in r.params]} for r in RULES],
        "message_actions": MESSAGE_ACTIONS, "join_actions": JOIN_ACTIONS, "escalation_actions": ESCALATION_ACTIONS,
        "timeout_max": TIMEOUT_MAX_MIN, "defaults": default_settings(),
    }


def describe_action(action: str, minutes: int) -> str:
    if action == "timeout":
        return f"タイムアウト {duration_text(minutes)}"
    return {**MESSAGE_ACTIONS, **JOIN_ACTIONS}.get(action, action)


def duration_text(minutes: int) -> str:
    if minutes % 1440 == 0:
        return f"{minutes // 1440}日"
    if minutes % 60 == 0:
        return f"{minutes // 60}時間"
    return f"{minutes}分"


# ==========================================
# メッセージの中身の判定
# ==========================================
INVITE_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:discord(?:app)?\.com/invite|discord\.gg|dsc\.gg)/([A-Za-z0-9-]{2,32})", re.I)
URL_RE = re.compile(r"https?://([^\s/<>\"'`|)\]]+)", re.I)
EVERYONE_RE = re.compile(r"@(everyone|here)\b")


def fold(text: str) -> str:
    """全角・半角、大文字・小文字の違いをなくす"""
    return unicodedata.normalize("NFKC", text or "").casefold()


def invite_codes(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in INVITE_RE.finditer(text or "")))


def link_domains(text: str) -> list[str]:
    """リンクのドメイン（Discord の招待リンクは「招待リンク」で見るので除く）"""
    rest = INVITE_RE.sub(" ", text or "")
    out = []
    for m in URL_RE.finditer(rest):
        host = m.group(1).lower().split("@")[-1].split(":")[0].rstrip(".").removeprefix("www.")
        if host and host not in out:
            out.append(host)
    return out


def domain_allowed(host: str, allow: list[str]) -> bool:
    return any(host == a or host.endswith("." + a) for a in allow)


def emoji_count(text: str) -> int:
    if not text:
        return 0
    custom = len(CUSTOM_EMOJI.findall(text))
    return custom + len(UNICODE_EMOJI.findall(CUSTOM_EMOJI.sub(" ", text)))


def found_word(text: str, words: list[str]) -> str | None:
    t = fold(text)
    return next((w for w in words if w and fold(w) in t), None)


@dataclass
class Violation:
    rule: str
    detail: str


def check_content(settings: dict, text: str, mentions: int = 0, can_everyone: bool = False,
                  own_invite=lambda code: False) -> list[Violation]:
    """1つのメッセージの中身だけで分かる違反（連投などの回数は Tracker で見る）。
    own_invite(code) は「このサーバーの招待リンクか」（cog が Discord に問い合わせて答える。ここでは同期の関数を受け取る）"""
    rules = settings["rules"]
    out: list[Violation] = []
    text = text or ""
    r = rules["mentions"]
    if r["on"] and mentions >= r["count"]:
        out.append(Violation("mentions", f"メンション {mentions}個"))
    r = rules["everyone"]
    if r["on"] and not can_everyone and EVERYONE_RE.search(text):
        out.append(Violation("everyone", "@everyone / @here"))
    r = rules["invites"]
    if r["on"]:
        bad = [c for c in invite_codes(text) if not (r["allow_own"] and own_invite(c))]
        if bad:
            out.append(Violation("invites", f"招待リンク discord.gg/{bad[0]}"))
    r = rules["links"]
    if r["on"]:
        bad = [h for h in link_domains(text) if not domain_allowed(h, r["allow"])]
        if bad:
            out.append(Violation("links", f"リンク {bad[0]}"))
    r = rules["words"]
    if r["on"] and r["words"]:
        word = found_word(text, r["words"])
        if word:
            out.append(Violation("words", f"NGワード「{word}」"))
    r = rules["emoji"]
    if r["on"]:
        n = emoji_count(text)
        if n >= r["count"]:
            out.append(Violation("emoji", f"絵文字 {n}個"))
    r = rules["lines"]
    if r["on"]:
        n = text.count("\n") + 1
        if n >= r["count"]:
            out.append(Violation("lines", f"{n}行"))
    return out


def strongest(settings: dict, violations: list[Violation]) -> Violation | None:
    """いちばん重い対処のルール（同じ重さなら先に見つかったもの）"""
    if not violations:
        return None
    return max(violations, key=lambda v: SEVERITY.get(settings["rules"][v.rule]["action"], 0))


# ==========================================
# 回数を数える（メモリの中だけ。BOT を再起動すると数え直し）
# ==========================================
@dataclass
class Sent:
    at: float
    channel_id: int
    message_id: int
    key: str  # 内容を比べるためのキー（空白・大文字小文字をそろえたもの）


def content_key(text: str, attachments: int = 0) -> str:
    t = re.sub(r"\s+", " ", fold(text)).strip()
    return f"{t}|{attachments}" if t or attachments else ""


class Tracker:
    """サーバーごと・人ごとの最近の発言、違反の回数、参加の記録"""
    KEEP = 600  # 発言は最大 10 分ぶん持つ

    def __init__(self):
        self.sent: dict[tuple[int, int], deque[Sent]] = {}
        self.strikes: dict[tuple[int, int], deque[float]] = {}
        self.joins: dict[int, deque[tuple[float, int]]] = {}
        self.raid_until: dict[int, float] = {}
        self.quiet: dict[tuple[int, int, str], float] = {}  # 同じ人・同じルールで続けて対処しない時刻

    def add_message(self, gid, uid, sent: Sent, settings: dict) -> list[tuple[Violation, list[Sent]]]:
        """発言を記録し、連投・同じ内容の連投になったら (違反, 該当する発言) を返す"""
        q = self.sent.setdefault((gid, uid), deque())
        q.append(sent)
        while q and sent.at - q[0].at > self.KEEP:
            q.popleft()
        if len(q) > 200:
            q.popleft()
        out = []
        r = settings["rules"]["flood"]
        if r["on"]:
            recent = [s for s in q if sent.at - s.at <= r["seconds"]]
            if len(recent) >= r["count"]:
                out.append((Violation("flood", f"{r['seconds']}秒に{len(recent)}件"), recent))
        r = settings["rules"]["duplicate"]
        if r["on"] and sent.key:
            same = [s for s in q if s.key == sent.key and sent.at - s.at <= r["seconds"]]
            if len(same) >= r["count"]:
                out.append((Violation("duplicate", f"同じ内容を{len(same)}回"), same))
        return out

    def is_quiet(self, gid, uid, rule, now) -> bool:
        return self.quiet.get((gid, uid, rule), 0) > now

    def hush(self, gid, uid, rule, now, seconds=30):
        self.quiet[(gid, uid, rule)] = now + seconds
        if len(self.quiet) > 5000:
            self.quiet = {k: v for k, v in self.quiet.items() if v > now}

    def strike(self, gid, uid, now, settings: dict) -> bool:
        """違反を1回数える。繰り返しの対処をする回数に届いたら True（数え直す）"""
        esc = settings["escalation"]
        q = self.strikes.setdefault((gid, uid), deque())
        q.append(now)
        while q and now - q[0] > esc["hours"] * 3600:
            q.popleft()
        if esc["on"] and len(q) >= esc["count"]:
            q.clear()
            return True
        return False

    def add_join(self, gid, uid, now, settings: dict) -> tuple[bool, list[int]]:
        """参加を記録する。(今レイドを検知したか, 対処する人の ID) を返す。
        警戒中は入ってきた人を、検知した瞬間は数えた全員を返す"""
        r = settings["rules"]["raid"]
        q = self.joins.setdefault(gid, deque())
        q.append((now, uid))
        while q and now - q[0][0] > 600:
            q.popleft()
        if not r["on"]:
            return False, []
        if self.raid_until.get(gid, 0) > now:
            return False, [uid]
        recent = [u for t, u in q if now - t <= r["seconds"]]
        if len(recent) >= r["count"]:
            self.raid_until[gid] = now + r["lock_minutes"] * 60
            return True, list(dict.fromkeys(recent))
        return False, []

    def in_raid(self, gid, now) -> bool:
        return self.raid_until.get(gid, 0) > now

    def forget_guild(self, gid):
        for d in (self.sent, self.strikes):
            for k in [k for k in d if k[0] == gid]:
                del d[k]
        self.joins.pop(gid, None)
        self.raid_until.pop(gid, None)


# ==========================================
# 保存
# ==========================================
_cache: dict[tuple[str, str], dict] = {}


def clear_cache():
    _cache.clear()


async def get(guild_id) -> dict:
    key = (edb.DB_PATH, str(guild_id))
    if key not in _cache:
        db = await edb.EconomyDB._connect()
        try:
            async with db.execute("SELECT data FROM antispam_settings WHERE guild_id = ?", (str(guild_id),)) as cur:
                row = await cur.fetchone()
        finally:
            await db.close()
        try:
            _cache[key] = normalize(json.loads(row["data"])) if row else default_settings()
        except ValueError:
            _cache[key] = default_settings()
    return _cache[key]


async def save(guild_id, data: dict) -> dict:
    settings = normalize(data)
    db = await edb.EconomyDB._connect()
    try:
        await db.execute(
            "INSERT INTO antispam_settings (guild_id, data) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET data = excluded.data",
            (str(guild_id), json.dumps(settings, ensure_ascii=False)),
        )
        await db.commit()
    finally:
        await db.close()
    _cache[(edb.DB_PATH, str(guild_id))] = settings
    return settings


async def add_event(guild_id, user_id, rule: str, action: str, detail: str, channel_id=None, user_name: str = ""):
    db = await edb.EconomyDB._connect()
    try:
        await db.execute(
            "INSERT INTO antispam_events (guild_id, user_id, user_name, rule, action, detail, channel_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(guild_id), str(user_id), user_name[:100], rule, action, detail[:300],
             str(channel_id) if channel_id else None, datetime.datetime.now(datetime.timezone.utc).isoformat()),
        )
        # 古い記録は消す（サーバーごとに新しい 500 件だけ残す）
        await db.execute(
            "DELETE FROM antispam_events WHERE guild_id = ? AND id NOT IN "
            "(SELECT id FROM antispam_events WHERE guild_id = ? ORDER BY id DESC LIMIT 500)",
            (str(guild_id), str(guild_id)),
        )
        await db.commit()
    finally:
        await db.close()


async def events(guild_id, limit=50) -> list[dict]:
    db = await edb.EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM antispam_events WHERE guild_id = ? ORDER BY id DESC LIMIT ?",
                              (str(guild_id), limit)) as cur:
            return [dict(r) for r in await cur.fetchall()]
    finally:
        await db.close()


def rule_label(rule: str) -> str:
    if rule == "escalation":
        return "繰り返しの違反"
    return RULE_MAP[rule].label if rule in RULE_MAP else rule
