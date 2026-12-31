"""VCT FAN の API とニュースフィードの取得（ネットワーク部分）と、フィードの読み取り（純粋な関数）。"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

import aiohttp

# 接続先。テスト用のサイトに向けたいときは .env の VCTFAN_URL で変える（最後の / なし）
BASE_URL = (os.getenv("VCTFAN_URL") or "").strip().rstrip("/") or "https://vct-sigma.vercel.app"
USER_AGENT = "DALZ-GAMES-Discord-Bot (+https://github.com/Dalz-gg/dalz-VCT)"
TIMEOUT = aiohttp.ClientTimeout(total=12)

ATOM = "{http://www.w3.org/2005/Atom}"
_OG_IMAGE = re.compile(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"')


async def _get(session: aiohttp.ClientSession, url: str, params: dict | None = None) -> str | None:
    try:
        async with session.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT) as res:
            if res.status != 200:
                print(f"[VCT FAN] {url} -> HTTP {res.status}")
                return None
            return await res.text()
    except (aiohttp.ClientError, TimeoutError) as err:
        print(f"[VCT FAN] {url} に接続できませんでした: {err!r}")
        return None


async def fetch_image(session: aiohttp.ClientSession, url: str, limit: int = 2_000_000) -> bytes | None:
    """チームロゴなどの画像。取れない・大きすぎるときは None"""
    try:
        async with session.get(url, headers={"User-Agent": USER_AGENT}, timeout=aiohttp.ClientTimeout(total=8)) as res:
            if res.status != 200:
                return None
            data = await res.content.read(limit + 1)
            return data if len(data) <= limit else None
    except (aiohttp.ClientError, TimeoutError) as err:
        print(f"[VCT FAN] 画像を取れませんでした {url}: {err!r}")
        return None


async def fetch_matches(session: aiohttp.ClientSession, *, upcoming: int = 10, results: int = 10,
                        tournament: str | None = None) -> dict | None:
    """試合データ（live / upcoming / results / tournaments）。取れなければ None"""
    params = {"upcoming": str(upcoming), "results": str(results)}
    if tournament:
        params["tournament"] = tournament
    text = await _get(session, f"{BASE_URL}/api/v1/matches", params)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("configured") else None


async def fetch_news(session: aiohttp.ClientSession) -> list[dict] | None:
    """ニュースの新しい順の一覧。取れなければ None"""
    feed_url = f"{BASE_URL}/news/feed.xml"
    text = await _get(session, feed_url)
    return None if text is None else parse_feed(text, feed_url)


async def fetch_og_image(session: aiohttp.ClientSession, page_url: str) -> str | None:
    """記事ページのプレビュー画像（記事の画像、なければサイトが作ったカード）"""
    html = await _get(session, page_url)
    if not html:
        return None
    m = _OG_IMAGE.search(html)
    return m.group(1).replace("&amp;", "&") if m else None


def parse_feed(xml_text: str, feed_url: str) -> list[dict]:
    """Atom フィード → [{id, title, url, summary, category, published}]（フィードの並び＝新しい順）"""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items = []
    for entry in root.findall(f"{ATOM}entry"):
        link = entry.find(f"{ATOM}link[@rel='alternate']")
        if link is None:
            link = entry.find(f"{ATOM}link")
        href = link.get("href", "") if link is not None else ""
        cat = entry.find(f"{ATOM}category")
        uid = (entry.findtext(f"{ATOM}id") or href).strip()
        if not uid:
            continue
        items.append({
            "id": uid,
            "title": (entry.findtext(f"{ATOM}title") or "").strip(),
            "url": urljoin(feed_url, href) if href else None,
            "summary": (entry.findtext(f"{ATOM}summary") or "").strip(),
            "category": cat.get("term", "") if cat is not None else "",
            "published": (entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated") or "").strip(),
        })
    return items
