"""VC の時間と、絵文字の記録（cogs/card.py から使う。Discord に依存しない部分だけここに置く）"""
import re

# ==========================================
# VC の時間
# ==========================================
VC_MAX_GAP = 300  # 1回にまとめて足す上限（秒）。BOT が止まっていた間などに大きく足しすぎないため


class VoiceClock:
    """サーバーごと・人ごとに「どこまで数えたか」の時刻を持ち、VC にいた秒数を出す。

    - 入った瞬間から数え始め、出た瞬間（数えない状態になった瞬間）までを数える。
    - 1分ごとの見回り（flush=True）で、続けている人の分もまとめて出す。
    - 1秒未満の端数は次に回す（切り捨てて失わない）。
    """

    def __init__(self):
        self.since: dict[int, dict[int, float]] = {}

    def update(self, gid: int, counting, now: float, flush: bool) -> dict[int, int]:
        """counting = 今 VC で数える人の ID。足す秒数 {user_id: 秒} を返す"""
        cur = self.since.setdefault(gid, {})
        counting = set(counting)
        credits = {}
        for uid, start in list(cur.items()):
            stay = uid in counting
            if stay and not flush:
                continue
            elapsed = now - start
            if elapsed >= VC_MAX_GAP:
                sec, start = VC_MAX_GAP, now
            else:
                sec = max(0, int(elapsed))
                start += sec
            if sec:
                credits[uid] = sec
            if stay:
                cur[uid] = start
            else:
                del cur[uid]
        for uid in counting:
            cur.setdefault(uid, now)
        if not cur:
            self.since.pop(gid, None)
        return credits

    def stop(self, gid: int, now: float) -> dict[int, int]:
        """そのサーバーで数えるのをやめる（機能を OFF にしたときなど）"""
        return self.update(gid, (), now, flush=True)


# ==========================================
# 絵文字
# ==========================================
CUSTOM_EMOJI = re.compile(r"<(a?):([A-Za-z0-9_~]{1,32}):(\d{15,21})>")

# 1文字で絵文字として表示される BMP の文字（Emoji_Presentation=Yes）。これ以外の記号（★ ♪ ✓ など）は
# 後ろに異体字セレクタ U+FE0F が付いたときだけ絵文字として数える
_BMP_EMOJI = (
    "⌚⌛⏩-⏬⏰⏳◽◾☔☕♈-♓♿⚓⚡⚪⚫"
    "⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽✅✊✋✨❌❎"
    "❓-❕❗➕-➗➰➿⬛⬜⭐⭕"
)
_SMP_EMOJI = (
    "\U0001F004\U0001F0CF\U0001F18E\U0001F191-\U0001F19A\U0001F201\U0001F21A\U0001F22F\U0001F232-\U0001F236"
    "\U0001F238-\U0001F23A\U0001F250\U0001F251\U0001F300-\U0001F3FA\U0001F400-\U0001F64F\U0001F680-\U0001F6FF"
    "\U0001F7E0-\U0001F7F0\U0001F90C-\U0001F9FF\U0001FA70-\U0001FAFF"
)
_TEXT_SYMBOL = "©®‼⁉™ℹ↔-↪⌀-⏿Ⓜ▪-◾☀-➿⤴⤵⬅-⭕〰〽㊗㊙\U0001F170-\U0001F251"
_MOD = "[️\U0001F3FB-\U0001F3FF⃣]*"
_ONE = f"(?:[{_SMP_EMOJI}{_BMP_EMOJI}]{_MOD}|[{_TEXT_SYMBOL}]️{_MOD})"
UNICODE_EMOJI = re.compile(
    r"[\U0001F1E6-\U0001F1FF]{2}"                       # 国旗
    r"|[0-9#*]️?⃣"                             # キーキャップ
    rf"|{_ONE}(?:‍{_ONE}|‍[{_TEXT_SYMBOL}{_SMP_EMOJI}{_BMP_EMOJI}]{_MOD})*"   # ZWJ でつながった絵文字
    r"|\U0001F3F4[\U000E0061-\U000E007A]+\U000E007F"     # イングランドなどの旗
)

EMOJI_KEY_MAX = 64


def custom_key(emoji_id) -> str:
    return f"c:{emoji_id}"


_EMOJI_ONE_CHAR = re.compile(f"[{_SMP_EMOJI}{_BMP_EMOJI}]")
_TEXT_ONE_CHAR = re.compile(f"[{_TEXT_SYMBOL}]")


def _normalize(char: str) -> str:
    """同じ絵文字を1つに数える（「❤」と「❤️」など、FE0F の有る無しをそろえる。肌の色は別の絵文字として数える）"""
    bare = char.replace("\uFE0F", "")
    if len(bare) == 1:
        if _EMOJI_ONE_CHAR.fullmatch(bare):
            return bare
        if _TEXT_ONE_CHAR.fullmatch(bare):
            return bare + "\uFE0F"
    if len(bare) == 2 and bare[1] == "\u20E3":  # キーキャップ
        return bare[0] + "\uFE0F\u20E3"
    return char


def emojis_in_text(text: str) -> list[tuple[str, str, bool]]:
    """メッセージの中の絵文字 [(キー, 名前, アニメ), ...]。同じ絵文字は1回だけ（使った順）"""
    if not text:
        return []
    found: dict[str, tuple[str, str, bool]] = {}
    for m in CUSTOM_EMOJI.finditer(text):
        key = custom_key(m.group(3))
        found.setdefault(key, (key, m.group(2), m.group(1) == "a"))
    rest = CUSTOM_EMOJI.sub(" ", text)
    for m in UNICODE_EMOJI.finditer(rest):
        key = _normalize(m.group(0))[:EMOJI_KEY_MAX]
        found.setdefault(key, (key, "", False))
    return list(found.values())


def reaction_emoji(emoji_id, name, animated) -> tuple[str, str, bool] | None:
    """リアクションの絵文字（discord.PartialEmoji の id / name / animated）"""
    if emoji_id:
        return (custom_key(emoji_id), name or "", bool(animated))
    if name:
        return (_normalize(name)[:EMOJI_KEY_MAX], "", False)
    return None


def emoji_json(key: str, name: str, animated: bool) -> dict:
    """マイページに出す形。サーバー絵文字は画像の URL、ふつうの絵文字は文字"""
    if key.startswith("c:"):
        eid = key[2:]
        ext = "gif" if animated else "png"
        return {"key": key, "kind": "custom", "name": name or "emoji", "char": None,
                "url": f"https://cdn.discordapp.com/emojis/{eid}.{ext}?size=64"}
    return {"key": key, "kind": "unicode", "name": "", "char": key, "url": None}
