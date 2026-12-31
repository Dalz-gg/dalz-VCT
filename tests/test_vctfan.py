import asyncio
import copy
import io
import json
import os
import sys
import types

import discord

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from vctfan import client, render

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "vctfan_matches.json")

FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="ja">
  <title>ニュース</title>
  <entry>
    <title>新しい記事</title>
    <id>tag:vct-fan-guide,2026:news/2026-12-11-b</id>
    <link rel="alternate" type="text/html" href="2026-12-11-b"/>
    <published>2026-12-11T09:00:00+09:00</published>
    <category term="大会・日程"/>
    <summary>要約B</summary>
  </entry>
  <entry>
    <title>古い記事</title>
    <id>tag:vct-fan-guide,2026:news/2026-12-10-a</id>
    <link rel="alternate" type="text/html" href="2026-12-10-a"/>
    <updated>2026-12-10T00:00:00+09:00</updated>
  </entry>
</feed>"""


def load():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)


def test_parse_feed_resolves_links():
    items = client.parse_feed(FEED, "https://example.com/news/feed.xml")
    assert [n["title"] for n in items] == ["新しい記事", "古い記事"]
    assert items[0]["url"] == "https://example.com/news/2026-12-11-b"
    assert items[0]["category"] == "大会・日程"
    assert items[1]["published"].startswith("2026-12-10")
    assert client.parse_feed("not xml", "https://example.com/") == []


def test_result_embed_shows_score_and_maps():
    m = load()["results"][0]
    e = render.match_embed(m, "result")
    assert "`2-0`" in e.description
    assert "Bind ZETA `14-12` SEN" in e.description
    assert "**[ZETA DIVISION]" in e.description  # 勝ったほうが太字
    assert e.url == m["url"]


def test_upcoming_embed_uses_discord_timestamp():
    m = load()["upcoming"][0]
    e = render.match_embed(m)
    assert f"<t:{render.unix(m['start'])}:F>" in e.description
    assert "`" not in e.description.split("\n")[1]  # 予定はスコアを出さない


def test_panel_and_region_filter():
    data = load()
    assert render.by_region(data["results"], "Japan") == []
    assert len(render.by_region(data["results"], "international")) == 2
    e = render.panel_embed(data, "All")
    assert "配信中の試合" in e.description and "次の試合" in e.description
    assert render.panel_embed(None, "All").description.endswith("更新されます。")
    assert "大会とトーナメント表" in render.events_embed(data, "All").title


def test_announce_only_after_first_run(tmp_path, monkeypatch):
    from cogs import vct

    monkeypatch.setattr(vct, "DB_PATH", str(tmp_path / "vct.db"))
    monkeypatch.setattr(vct.config, "DATA_DIR", str(tmp_path))
    cog = vct.VCTCog.__new__(vct.VCTCog)
    sent = []

    async def fake_send(kind, embed, image=None):
        sent.append((kind, embed.description, image))

    async def fake_image(m):
        return b"card"

    cog._send = fake_send
    cog._result_image = fake_image
    data = load()

    async def run():
        await cog.init_db()
        await cog.announce_matches(data)  # 初回は覚えるだけ
        assert sent == []
        nxt = copy.deepcopy(data)
        live = nxt["live"].pop(0)
        live.update(status="finished", winner=1)
        live["team1"]["score"], live["team2"]["score"] = 2, 1
        nxt["results"].insert(0, live)
        up = nxt["upcoming"].pop(0)
        up["status"] = "live"
        nxt["live"].append(up)
        await cog.announce_matches(nxt)
        await cog.announce_matches(nxt)  # 同じ状態では二度送らない

    asyncio.run(run())
    assert [s[0] for s in sent] == ["start", "result"]
    assert "`2-1`" in sent[1][1]
    assert sent[0][2] is None and sent[1][2] == b"card"  # 画像は結果のお知らせだけ


def _png(size=(64, 64)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", size, (255, 0, 0, 255)).save(buf, "PNG")
    return buf.getvalue()


def test_result_card_renders_with_and_without_logos():
    from PIL import Image
    from vctfan.result_card import render_result_card
    m = load()["results"][0]
    for logos in ({}, {m["team1"]["logo"]: _png(), m["team2"]["logo"]: b"not an image"}):
        img = Image.open(io.BytesIO(render_result_card(m, logos)))
        assert img.size == (1200, 630)
    # マップ5つ・名前が長い・勝者なしでも落ちない
    m2 = copy.deepcopy(m)
    m2.update(winner=None, maps=[{"order": i, "name": "Map" * 20, "score1": 13, "score2": 13} for i in range(1, 6)])
    m2["team1"]["name"] = "Very Long Team Name " * 5
    assert Image.open(io.BytesIO(render_result_card(m2))).size == (1200, 630)


def test_result_image_falls_back(monkeypatch):
    import cogs.vct as vct
    cog = vct.VCTCog.__new__(vct.VCTCog)
    cog.session, cog._logos = None, {}

    async def no_logo(session, url):
        return None

    monkeypatch.setattr(vct.client, "fetch_image", no_logo)
    m = load()["results"][0]
    assert asyncio.run(cog._result_image(m)).startswith(b"\x89PNG")  # ロゴが取れなくても描く

    def broken(*a):
        raise RuntimeError("boom")

    monkeypatch.setattr(vct.result_card, "render_result_card", broken)
    assert asyncio.run(cog._result_image(m)) is None  # 描けなければ None（埋め込みだけで送る）


def test_send_attaches_card_per_channel():
    import cogs.vct as vct
    cog = vct.VCTCog.__new__(vct.VCTCog)
    sent = []

    class Ch(discord.TextChannel):
        async def send(self, **kw):
            sent.append(kw)

    ch = object.__new__(Ch)
    cog.bot = types.SimpleNamespace(get_channel=lambda cid: ch)

    async def targets(kind):
        return [(1, 10, None), (2, 20, 5)]

    cog._targets = targets
    embed = discord.Embed(description="x")
    asyncio.run(cog._send("result", embed, _png()))
    assert len(sent) == 2 and sent[0]["file"] is not sent[1]["file"]
    assert embed.image.url == "attachment://result.png"
    sent.clear()
    asyncio.run(cog._send("start", discord.Embed(description="y")))
    assert "file" not in sent[0]
