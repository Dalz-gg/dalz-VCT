"""VCT FAN サイトへ送るコミュニティのスナップショット（レベル・FP・実績・予想の成績）。

サイトの受け口は POST {VCTFAN_URL}/api/v1/community/snapshot（Authorization: Bearer <VCTFAN_SYNC_SECRET>）。
本文の形と検証はサイトの web/lib/community/validate.ts が正なので、ここでも同じ上限・同じ文字の掃除をして、
1人の変な名前でスナップショット全体が弾かれないようにする。BOTが止まっているあいだ、サイトはこのデータで表示する。
"""
from __future__ import annotations

import datetime
import json
import re

import aiohttp

from economy import member_actions
from economy import predictions as P
from economy.achievements import ACHIEVEMENT_MAP
from economy.db import EQUIP_COLUMNS, EconomyDB, get_level_progress

PATH = "/api/v1/community/snapshot"
TIMEOUT = aiohttp.ClientTimeout(total=30)

# サイトの SNAPSHOT_LIMITS と同じ
LIMITS = {"members": 5000, "achievements": 300, "name": 100, "title": 64, "achievement_name": 100, "category": 50,
          "url": 500, "level": 100_000}
BODY_BUDGET = 3_900_000  # サイトの上限 4,000,000 バイトより少し小さく
BIG = 1_000_000_000_000

SNOWFLAKE = re.compile(r"^[0-9]{5,25}$")
ACH_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
DISCORD_CDN = re.compile(r"^https://(cdn\.discordapp\.com|media\.discordapp\.net)/[^\s\"'<>\\]+$")
# 制御文字・文字の向きを変える記号・幅のない空白（サイトの STRIP と同じ範囲）
_STRIP = re.compile("[\u0000-\u001F\u007F-\u009F​-‏‪-‮⁠-⁩﻿]")


def clean_text(s: str) -> str:
    """サイトの cleanText と同じ: 改行・タブを空白に、見えない文字を除き、空白の連続を1つにして前後を削る"""
    s = re.sub(r"[\t\n\v\f\r]", " ", s or "")
    return re.sub(r"\s+", " ", _STRIP.sub("", s)).strip()


def _text(s, limit: int) -> str:
    return clean_text(s)[:limit].strip()


def cdn_url(url) -> str | None:
    """Discord の CDN の https URL だけ（サイトは <img> で出すので、それ以外は送らない）"""
    url = str(url) if url else ""
    return url if url and len(url) <= LIMITS["url"] and DISCORD_CDN.match(url) else None


def _clamp(value, low, high) -> int:
    return max(low, min(high, int(value or 0)))


def member_json(member, row: dict, unlocked: list, items: dict, pstats: dict | None, now: datetime.datetime) -> dict:
    """1人分。row は members 表の行（記録が無ければ空の dict）"""
    row = row or {}
    xp = _clamp(row.get("xp"), 0, BIG)
    level, xp_in, needed, _ = get_level_progress(xp)
    wallet = bool(row.get("wallet"))
    title_item = items.get(row.get(EQUIP_COLUMNS["title"]))
    title = _text(title_item["value"] or title_item["name"], LIMITS["title"]) if title_item else ""
    name = _text(member.display_name, LIMITS["name"]) or _text(member.name, LIMITS["name"]) or f"ID {member.id}"
    achievements = [{"id": a, "name": _text(ACHIEVEMENT_MAP[a].name, LIMITS["achievement_name"]),
                     "category": _text(ACHIEVEMENT_MAP[a].category, LIMITS["category"])}
                    for a in dict.fromkeys(unlocked) if a in ACHIEVEMENT_MAP and ACH_ID.match(a)]
    pstats = pstats or {}
    total = _clamp(pstats.get("total"), 0, 10_000_000)
    current = _clamp(pstats.get("current_streak"), 0, total)
    daily = member_actions.daily_state({"last_daily_at": row.get("last_daily_at"), "daily_streak": row.get("daily_streak", 0)}, now)
    return {
        "discord_id": str(member.id),
        "name": name,
        "avatar": cdn_url(member.display_avatar.url),
        "level": min(level, LIMITS["level"]),
        "xp": xp,
        "xp_in_level": _clamp(xp_in, 0, BIG),
        "xp_needed": _clamp(needed, 0, BIG),
        "dp": _clamp(row.get("dp"), -BIG, BIG) if wallet else 0,
        "messages": _clamp(row.get("messages"), 0, BIG),
        "vc_seconds": _clamp(row.get("vc_seconds"), 0, BIG),
        "daily_streak": _clamp(daily["streak"], 0, 1_000_000),
        "title": title or None,
        "achievements": achievements[:LIMITS["achievements"]],
        "predictions": {
            "total": total,
            "correct": _clamp(pstats.get("correct"), 0, total),
            "current_streak": current,
            "best_streak": max(_clamp(pstats.get("best_streak"), 0, total), current),
            "profit": _clamp(pstats.get("profit"), -BIG, BIG),
        },
    }


def iso_z(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_snapshot(guild, rows: dict, unlocked: dict, items: dict, pred_stats: dict,
                   now: datetime.datetime = None) -> dict | None:
    """送る本文。いまサーバーにいる人間のメンバーだけ（XPの多い順・上限と本文の大きさに収まるまで）。
    rows / unlocked / pred_stats は user_id（文字列）→ 値、items は 商品ID → 商品。送る人がいなければ None"""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    people = [m for m in guild.members if not m.bot and SNOWFLAKE.match(str(m.id))]
    people.sort(key=lambda m: (-(rows.get(str(m.id)) or {}).get("xp", 0), m.id))
    head = {"guild": {"id": str(guild.id), "name": _text(guild.name, LIMITS["name"]) or f"ID {guild.id}",
                      "icon": cdn_url(guild.icon.url) if guild.icon else None},
            "generated_at": iso_z(now)}
    size = len(json.dumps({**head, "members": []}, ensure_ascii=False).encode("utf-8"))
    members = []
    for m in people[:LIMITS["members"]]:
        uid = str(m.id)
        data = member_json(m, rows.get(uid), unlocked.get(uid, []), items, pred_stats.get(uid), now)
        size += len(json.dumps(data, ensure_ascii=False).encode("utf-8")) + 1
        if size > BODY_BUDGET:  # 大きすぎるとサイトに弾かれるので、XPの少ない人から省く
            break
        members.append(data)
    if not members:
        return None  # 空のスナップショットはサイトが受け付けない（全員消える）
    return {**head, "members": members}


async def collect(guild) -> dict | None:
    """DBから集めて本文を作る"""
    rows = {r["user_id"]: r for r in await EconomyDB.list_members(guild.id)}
    unlocked = await EconomyDB.unlocked_by_member(guild.id)
    items = {i["id"]: i for i in await EconomyDB.list_items(guild.id, active_only=False)}
    pred_stats = await P.prediction_stats(guild.id)
    return build_snapshot(guild, rows, unlocked, items, pred_stats)


async def send(session: aiohttp.ClientSession, base_url: str, secret: str, body: dict, user_agent: str) -> tuple[bool, str]:
    """サイトへ送る。(成功したか, ログに出す一言)。通信の失敗も例外にせず返す"""
    url = base_url.rstrip("/") + PATH
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json", "User-Agent": user_agent}
    try:
        async with session.post(url, data=data, headers=headers, timeout=TIMEOUT) as res:
            text = (await res.text())[:200]
            if res.status == 200:
                return True, f"{len(body['members'])}人分を送りました"
            if res.status == 409:
                return False, "サイトにもっと新しいデータがあるため、今回の分は使われませんでした（409）"
            return False, f"HTTP {res.status}: {text}"
    except (aiohttp.ClientError, TimeoutError) as err:
        return False, f"接続できませんでした: {err!r}"
