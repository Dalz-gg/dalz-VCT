import asyncio
import copy
import json
import os
import sys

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

    async def fake_send(kind, embed):
        sent.append((kind, embed.description))

    cog._send = fake_send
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
    assert [k for k, _ in sent] == ["start", "result"]
    assert "`2-1`" in sent[1][1]
