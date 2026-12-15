"""投票（運営が作り、メンバーがリストから選んで投票する）。

- 1人が選べる数は投票ごとに決める（1 = 1つだけ）。選び直すと前の投票と入れ替わる
- 締め切りの時刻を決めておくと自動で締め切る（決めなければ運営が締め切るまで受け付ける）
- 「結果を締め切りまで隠す」にすると、受付中のパネルには票数を出さない

ここにはDBの操作と、Discord に送らない純粋な関数だけを置く（パネルの表示とボタンは cogs/poll.py）。
"""
from __future__ import annotations

import json
import re

from economy.db import EconomyDB, _now
from economy.emojis import e

MIN_OPTIONS, MAX_OPTIONS = 2, 10
TITLE_MAX, DESC_MAX, OPTION_MAX = 150, 1000, 80
MAX_DAYS = 30
GAUGE_WIDTH = 12
COLOR_OPEN, COLOR_CLOSED = 0x35D3F2, 0x4C5566
NUMBERS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


class PollError(Exception):
    """画面にそのまま出せる理由"""


# ==========================================
# 純粋な関数
# ==========================================
def parse_options(text: str) -> list[str]:
    """1行に1つ書いた選択肢を読む（先頭の「・」「-」「1.」などは取る）"""
    out = []
    for line in str(text or "").splitlines():
        line = re.sub(r"^\s*(?:[・\-*•]|\d+[.)．、])\s*", "", line).strip()
        if line:
            out.append(line)
    return out


def validate(title, description, options, max_choices, closes_at, now: float) -> dict:
    """入力を確かめて、保存できる形にする。だめなら PollError"""
    title = str(title or "").strip()
    description = str(description or "").strip() or None
    options = [str(o).strip() for o in options or [] if str(o).strip()]
    if not title:
        raise PollError("タイトルを入力してください。")
    if len(title) > TITLE_MAX:
        raise PollError(f"タイトルは{TITLE_MAX}文字までです。")
    if description and len(description) > DESC_MAX:
        raise PollError(f"説明は{DESC_MAX}文字までです。")
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        raise PollError(f"選択肢は{MIN_OPTIONS}〜{MAX_OPTIONS}個にしてください。")
    if any(len(o) > OPTION_MAX for o in options):
        raise PollError(f"選択肢は1つ{OPTION_MAX}文字までです。")
    if len({o.casefold() for o in options}) != len(options):
        raise PollError("同じ選択肢が入っています。")
    try:
        max_choices = int(max_choices or 1)
    except (TypeError, ValueError):
        raise PollError("選べる数は数字で入力してください。")
    if not 1 <= max_choices <= len(options):
        raise PollError(f"選べる数は1〜{len(options)}にしてください。")
    if closes_at is not None:
        closes_at = int(closes_at)
        if closes_at <= now + 60:
            raise PollError("締め切りは今より後（1分以上先）にしてください。")
        if closes_at > now + MAX_DAYS * 86400:
            raise PollError(f"締め切りは{MAX_DAYS}日以内にしてください。")
    return {"title": title, "description": description, "options": options, "max_choices": max_choices, "closes_at": closes_at}


def gauge(ratio: float, width: int = GAUGE_WIDTH) -> str:
    """███░░░ のゲージ（票があれば最低1マス）"""
    filled = round(max(0.0, min(1.0, ratio)) * width)
    if ratio > 0 and filled == 0:
        filled = 1
    return "█" * filled + "░" * (width - filled)


def results(poll: dict, counts: dict[int, int]) -> list[dict]:
    """選択肢ごとの票数・割合・1位か"""
    total = sum(counts.values())
    top = max(counts.values(), default=0)
    return [{
        "index": i, "label": label, "count": counts.get(i, 0),
        "ratio": counts.get(i, 0) / total if total else 0.0,
        "leader": top > 0 and counts.get(i, 0) == top,
    } for i, label in enumerate(poll["options"])]


def panel_text(poll: dict, counts: dict[int, int], voters: int) -> str:
    """パネルの本文（Embed の description 1つ。fields は使わない）"""
    is_open = poll["status"] == "open"
    hidden = is_open and poll["hide_results"]
    lines = [f"## {e('chart')}{poll['title']}"]
    if poll.get("description"):
        lines.append(poll["description"])
    lines.append("")
    for r in results(poll, counts):
        num = NUMBERS[r["index"]] if r["index"] < len(NUMBERS) else f"{r['index'] + 1}."
        crown = " 👑" if r["leader"] and not hidden and not is_open else ""
        name = f"**{r['label']}**" if r["leader"] and not hidden else r["label"]
        lines.append(f"{num} {name}{crown}")
        if hidden:
            lines.append("`" + "░" * GAUGE_WIDTH + "` 結果は締め切り後に表示")
        else:
            lines.append(f"`{gauge(r['ratio'])}` **{round(r['ratio'] * 100)}%** ・ {r['count']}票")
    lines.append("")
    meta = [f"{e('users')}{voters}人が投票"]
    if poll["max_choices"] > 1:
        meta.append(f"1人{poll['max_choices']}つまで選べます")
    if is_open:
        meta.append(f"{e('clock')}締め切り <t:{poll['closes_at']}:R>" if poll.get("closes_at") else "締め切りは運営が決めます")
    else:
        meta.append(f"{e('lock')}締め切りました")
    lines.append("-# " + " ・ ".join(meta))
    return "\n".join(lines)


# ==========================================
# DB
# ==========================================
def _row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["options"] = json.loads(d["options"])
    d["hide_results"] = bool(d["hide_results"])
    return d


async def create(gid, *, title, description, options, max_choices, closes_at, hide_results, created_by) -> int:
    db = await EconomyDB._connect()
    try:
        cur = await db.execute(
            "INSERT INTO polls (guild_id, title, description, options, max_choices, hide_results, closes_at, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(gid), title, description, json.dumps(options, ensure_ascii=False), int(max_choices), int(bool(hide_results)),
             closes_at, str(created_by) if created_by else None, _now().isoformat()))
        await db.commit()
        return cur.lastrowid
    finally:
        await db.close()


async def set_message(pid, channel_id, message_id):
    db = await EconomyDB._connect()
    try:
        await db.execute("UPDATE polls SET channel_id = ?, message_id = ? WHERE id = ?", (channel_id, message_id, int(pid)))
        await db.commit()
    finally:
        await db.close()


async def get(pid) -> dict | None:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM polls WHERE id = ?", (int(pid),)) as cur:
            return _row(await cur.fetchone())
    finally:
        await db.close()


async def list_guild(gid, limit=50) -> list[dict]:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM polls WHERE guild_id = ? ORDER BY id DESC LIMIT ?", (str(gid), limit)) as cur:
            return [_row(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def list_expired(now: float) -> list[dict]:
    """締め切りの時刻を過ぎた受付中の投票"""
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM polls WHERE status = 'open' AND closes_at IS NOT NULL AND closes_at <= ?", (int(now),)) as cur:
            return [_row(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def counts(pid) -> tuple[dict[int, int], int]:
    """(選択肢ごとの票数, 投票した人数)"""
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT choice, COUNT(*) FROM poll_votes WHERE poll_id = ? GROUP BY choice", (int(pid),)) as cur:
            per = {r[0]: r[1] for r in await cur.fetchall()}
        async with db.execute("SELECT COUNT(DISTINCT user_id) FROM poll_votes WHERE poll_id = ?", (int(pid),)) as cur:
            voters = (await cur.fetchone())[0]
        return per, voters
    finally:
        await db.close()


async def my_choices(pid, uid) -> list[int]:
    db = await EconomyDB._connect()
    try:
        async with db.execute("SELECT choice FROM poll_votes WHERE poll_id = ? AND user_id = ? ORDER BY choice", (int(pid), str(uid))) as cur:
            return [r[0] for r in await cur.fetchall()]
    finally:
        await db.close()


async def vote(pid, gid, uid, choices: list[int], now: float) -> dict:
    """投票する（前の投票と入れ替える）。choices が空なら取り消し。だめなら PollError"""
    db = await EconomyDB._connect()
    try:
        await db.execute("BEGIN IMMEDIATE")
        async with db.execute("SELECT * FROM polls WHERE id = ?", (int(pid),)) as cur:
            poll = _row(await cur.fetchone())
        if not poll or poll["guild_id"] != str(gid):
            raise PollError("この投票は見つかりません。")
        if poll["status"] != "open" or (poll["closes_at"] and poll["closes_at"] <= now):
            raise PollError("この投票は締め切られています。")
        choices = sorted(set(int(c) for c in choices))
        if any(not 0 <= c < len(poll["options"]) for c in choices):
            raise PollError("選択肢が正しくありません。")
        if len(choices) > poll["max_choices"]:
            raise PollError(f"選べるのは{poll['max_choices']}つまでです。")
        await db.execute("DELETE FROM poll_votes WHERE poll_id = ? AND user_id = ?", (int(pid), str(uid)))
        for c in choices:
            await db.execute("INSERT INTO poll_votes (poll_id, user_id, choice, voted_at) VALUES (?, ?, ?, ?)",
                             (int(pid), str(uid), c, _now().isoformat()))
        await db.commit()
        return poll
    except Exception:
        await db.rollback()
        raise
    finally:
        await db.close()


async def close(pid) -> bool:
    """締め切る（受付中だったときだけ True）"""
    db = await EconomyDB._connect()
    try:
        cur = await db.execute("UPDATE polls SET status = 'closed', closed_at = ? WHERE id = ? AND status = 'open'",
                               (_now().isoformat(), int(pid)))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()


async def delete(pid):
    db = await EconomyDB._connect()
    try:
        await db.execute("DELETE FROM poll_votes WHERE poll_id = ?", (int(pid),))
        await db.execute("DELETE FROM polls WHERE id = ?", (int(pid),))
        await db.commit()
    finally:
        await db.close()
