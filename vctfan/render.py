"""VCT FAN の試合データ・ニュースを Discord の埋め込み（Embed）にする。ネットワークを使わない純粋な関数だけ。"""
from __future__ import annotations

import datetime as dt

import discord

from economy.emojis import e as em

SITE_NAME = "VCT FAN"
RED = 0xFF4655      # サイトと同じ VALORANT レッド
NAVY = 0x0F1923
GRAY = 0x8B978F

# /vct で選べる地域（大会の region と照らし合わせる。All は絞り込みなし）
REGIONS = ("All", "Japan", "Pacific", "Americas", "EMEA", "China", "International")


def unix(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return int(dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def by_region(matches: list[dict], region: str) -> list[dict]:
    if not region or region == "All":
        return matches
    r = region.lower()
    return [m for m in matches if ((m.get("tournament") or {}).get("region") or "").lower() == r]


def _team(t: dict, won: bool) -> str:
    name = t.get("name") or "TBD"
    label = f"[{name}]({t['url']})" if t.get("url") else name
    return f"**{label}**" if won else label


def _where(m: dict) -> str:
    t = m.get("tournament") or {}
    parts = [t.get("name") or ""]
    round_ = " ".join(x for x in (m.get("stage"), m.get("round")) if x)
    if round_:
        parts.append(round_)
    if m.get("best_of"):
        parts.append(f"Bo{m['best_of']}")
    return "・".join(p for p in parts if p)


def _when(m: dict) -> str:
    ts = unix(m.get("start"))
    if not ts:
        return "日程未定"
    if m.get("time_tbd"):
        return f"<t:{ts}:D>（時間未定）"
    return f"<t:{ts}:F>（<t:{ts}:R>）"


def _maps(m: dict) -> list[str]:
    a = (m.get("team1") or {}).get("short") or "T1"
    b = (m.get("team2") or {}).get("short") or "T2"
    maps = [x for x in m.get("maps") or [] if x.get("score1") is not None or x.get("score2") is not None]
    lines = []
    for i, x in enumerate(maps):
        mark = "┖" if i == len(maps) - 1 else "┣"
        live = f" {em('dot_red')}LIVE" if x.get("status") == "live" else ""
        name = x.get("name") or f"Map {x.get('order')}"
        lines.append(f"{mark}{name} {a} `{x.get('score1') or 0}-{x.get('score2') or 0}` {b}{live}")
    return lines


def _links(m: dict) -> str:
    out = [f"[{em('link')}試合ページ]({m['url']})"] if m.get("url") else []
    for s in (m.get("streams") or [])[:2]:
        if s.get("url"):
            out.append(f"[{em('stream')}{s.get('label') or '配信'}]({s['url']})")
    return " ・ ".join(out)


def match_block(m: dict, *, with_links: bool = True) -> str:
    """1試合分の本文。結果・配信中はスコアとマップ、予定は日時"""
    t1, t2 = m.get("team1") or {}, m.get("team2") or {}
    w = m.get("winner")
    lines = [f"-# {_where(m)}"] if _where(m) else []
    if m.get("status") == "upcoming":
        lines.append(f"## {_team(t1, False)} vs {_team(t2, False)}")
        lines.append(f"{em('clock')}{_when(m)}")
    else:
        s1, s2 = t1.get("score") or 0, t2.get("score") or 0
        lines.append(f"## {_team(t1, w == 1)} `{s1}-{s2}` {_team(t2, w == 2)}")
        lines.extend(_maps(m))
    if with_links and _links(m):
        lines.append(_links(m))
    return "\n".join(lines)


def _footer(embed: discord.Embed) -> discord.Embed:
    embed.set_footer(text=f"{SITE_NAME}（非公式ファンサイト）・時間は日本時間")
    return embed


def match_embed(m: dict, kind: str = "auto") -> discord.Embed:
    """kind: result（結果のお知らせ）/ start（試合開始のお知らせ）/ auto（状態に合わせる）"""
    status = m.get("status")
    if kind == "start" or (kind == "auto" and status == "live"):
        title, color = f"{em('dot_red')}試合開始", RED
    elif kind == "result" or (kind == "auto" and status == "finished"):
        title, color = f"{em('trophy')}試合結果", NAVY
    else:
        title, color = f"{em('calendar')}試合予定", GRAY
    embed = discord.Embed(title=title, description=match_block(m), color=color, url=m.get("url"))
    logo = ((m.get("team1") or {}) if m.get("winner") != 2 else (m.get("team2") or {})).get("logo")
    if logo:
        embed.set_thumbnail(url=logo)
    return _footer(embed)


def panel_embed(data: dict | None, region: str) -> discord.Embed:
    """1分ごとに更新するライブパネル：配信中（なければ直近の結果）と次の予定"""
    label = "すべて" if region == "All" else region
    embed = discord.Embed(title=f"{em('board')}VCT ライブパネル（{label}）", color=RED)
    if data is None:
        embed.description = f"{em('alert')}VCT FAN に接続できませんでした。しばらくしてから更新されます。"
        return _footer(embed)
    live = by_region(data.get("live") or [], region)
    results = by_region(data.get("results") or [], region)
    upcoming = by_region(data.get("upcoming") or [], region)
    parts = ["-# 1分ごとに自動で更新されます"]
    if live:
        parts.append(f"**{em('dot_red')}配信中の試合**")
        parts.extend(match_block(m) for m in live[:3])
    elif results:
        parts.append(f"**{em('flag')}直近の結果**")
        parts.append(match_block(results[0]))
    else:
        parts.append(f"**{em('flag')}直近の結果**\n-# まだありません")
    parts.append(f"**{em('next')}次の試合**")
    if upcoming:
        for m in upcoming[:3]:
            ts = unix(m.get("start"))
            when = f"<t:{ts}:f>（<t:{ts}:R>）" if ts and not m.get("time_tbd") else "時間未定"
            t1, t2 = (m.get("team1") or {}).get("name") or "TBD", (m.get("team2") or {}).get("name") or "TBD"
            parts.append(f"-# {when}\n[{t1} vs {t2}]({m['url']})" if m.get("url") else f"-# {when}\n{t1} vs {t2}")
    else:
        parts.append("-# 予定されている試合はありません")
    site = data.get("site")
    if site:
        parts.append(f"[{em('globe')}VCT FAN の LIVE ページ]({site}/live)")
    embed.description = "\n\n".join(parts)[:4000]
    return _footer(embed)


def list_embeds(matches: list[dict], title: str, limit: int = 4) -> list[discord.Embed]:
    """/vct results・/vct schedule 用（1試合1枚、最大 limit 枚）"""
    return [match_embed(m) for m in matches[:limit]] or [
        _footer(discord.Embed(title=title, description="該当する試合はありません。", color=GRAY))
    ]


def events_embed(data: dict | None, region: str) -> discord.Embed:
    """開催中・開催予定の大会と、トーナメント表のページへのリンク"""
    embed = discord.Embed(title=f"{em('trophy')}大会とトーナメント表", color=RED)
    if data is None:
        embed.description = f"{em('alert')}VCT FAN に接続できませんでした。"
        return _footer(embed)
    ts = [t for t in data.get("tournaments") or [] if region == "All" or (t.get("region") or "").lower() == region.lower()]
    st = {"live": "開催中", "upcoming": "開催前", "finished": "終了"}
    lines = []
    for t in ts[:10]:
        days = " 〜 ".join(x for x in (t.get("start_date"), t.get("end_date")) if x)
        lines.append(f"**[{t.get('name')}]({t.get('url')})**\n-# {st.get(t.get('status'), '')}・{t.get('region') or ''}・{days}")
    embed.description = "\n".join(lines) or "開催中・開催予定の大会はありません。"
    return _footer(embed)


def news_embed(item: dict, image: str | None = None) -> discord.Embed:
    embed = discord.Embed(title=item.get("title") or "ニュース", url=item.get("url"), description=item.get("summary") or None, color=RED)
    embed.set_author(name=f"{SITE_NAME} ニュース" + (f"・{item['category']}" if item.get("category") else ""))
    ts = unix(item.get("published"))
    if ts:
        embed.timestamp = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
    if image:
        embed.set_image(url=image)
    embed.set_footer(text=f"{SITE_NAME}（非公式ファンサイト）")
    return embed
