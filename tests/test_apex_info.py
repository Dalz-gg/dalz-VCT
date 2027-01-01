"""Apex の全体の情報（economy/apex_info.py・economy/apex_charts.py・cogs/apex_link.py の画面）。

数値はすべて架空のもの。通信はしない（ApexInfo._fetch を差し替える）。
"""
import asyncio
import datetime
import io
import os
import sys

from PIL import Image

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from economy import apex_charts as AC
from economy import apex_info as AI

SEASON = {"info": {"season": 99, "title": "Test", "description": "desc", "split": 2,
                   "data": {"tagline": "テストの標語", "url": "https://example.com/s99"}},
          "dates": {"start": {"timestamp": 1000}, "split": {"timestamp": 5000},
                    "end": {"timestamp": 11000, "rankedEnd": 10900}}}

SERVERS = {
    "Origin_login": {"Asia": {"Status": "UP", "ResponseTime": 40}, "EU-West": {"Status": "SLOW", "ResponseTime": 900}},
    "EA_novafusion": {"Asia": {"Status": "DOWN"}, "US-East": {"Status": "UP"}},
    "selfCoreTest": {"Status-website": {"Status": "UP"}},
    "otherPlatforms": {"Playstation-Network": {"Status": "UP"}, "Xbox-Live": {"Status": "weird"}},
}

PREDATOR = {"RP": {"PC": {"val": 21000, "totalMastersAndPreds": 5000, "updateTimestamp": 1700000000},
                   "PS4": {"val": 19000, "totalMastersAndPreds": 3000},
                   "X1": {"val": 0}},
            "AP": {}}

DIST_HTML = "".join(
    f'<div class="pfp-tier"><span class="pfp-tier__name">{name}</span>\n'
    f'<span class="pfp-tier__pct">{pct}%</span>\n<span class="pfp-tier__count">{count} players</span></div>'
    for name, pct, count in [("Rookie", "5.00", "500"), ("Bronze", "10.00", "1,000"), ("Silver", "20.00", "2,000"),
                             ("Gold", "30.00", "3,000"), ("Platinum", "20.00", "2,000"), ("Diamond", "13.00", "1,300"),
                             ("Master", "1.50", "150"), ("Apex Predator", "0.50", "50")]
) + ('<h2>Rank distribution (Battle Royale)<span class="hint">Updated 01 Jan 2030, 12:00 UTC, 10,000 ranked players'
     ' in the ALS database</span></h2><p>for Season 99 Split 2</p>')


def test_parse_season_and_progress():
    s = AI.parse_season(SEASON)
    assert (s["number"], s["title"], s["split"], s["split_at"], s["ranked_end"]) == (99, "Test", 2, 5000, 10900)
    assert s["tagline"] == "テストの標語" and s["url"] == "https://example.com/s99"
    assert AI.season_progress(s, 6000) == 0.5
    assert AI.season_progress(s, 0) == 0.0 and AI.season_progress(s, 99999) == 1.0


def test_parse_servers_and_problems():
    s = AI.parse_servers(SERVERS)
    labels = [label for label, _ in s["services"]]
    assert labels == ["EA ログイン", "EA のゲームサーバー"]
    assert s["services"][0][1][0] == ("アジア", "UP", 40)  # アジアを先に
    assert ("Xbox Live", "UNKNOWN") in s["platforms"]
    problems = AI.server_problems(s)
    assert problems == ["EA ログイン: 欧州西（遅い）", "EA のゲームサーバー: アジア（停止）"]


def test_parse_predator():
    p = AI.parse_predator(PREDATOR)
    assert list(p) == ["PC", "PS4"]  # 0 の機種は出さない
    assert p["PC"] == {"rp": 21000, "masters": 5000, "updated": 1700000000}


def test_parse_history_years_and_gaps():
    raw = [{"name": "Date", "data": ["12/30", "12/31", "01/01", "01/03"]},
           {"name": "PC", "data": [100, 200, 300, 400]},
           {"name": "Playstation", "data": [None, 150, 160, 170]},
           {"name": "Unknown", "data": [1, 2, 3, 4]}]
    h = AI.parse_history(raw, datetime.date(2030, 1, 4))
    assert h["dates"] == [datetime.date(2029, 12, 30), datetime.date(2029, 12, 31),
                          datetime.date(2030, 1, 1), datetime.date(2030, 1, 3)]
    assert set(h["series"]) == {"PC", "PS4"}
    assert h["series"]["PS4"][0] is None
    part = AI.history_since(h, datetime.date(2030, 1, 1))
    assert part["dates"][0] == datetime.date(2030, 1, 1) and part["series"]["PC"] == [300, 400]
    assert AI.last_change(h["series"]["PC"]) == 100


def test_parse_distribution_and_top_percent():
    d = AI.parse_distribution(DIST_HTML)
    assert [t["rank"] for t in d["tiers"]] == AI.RANKS
    assert d["tiers"][3] == {"rank": "Gold", "pct": 30.0, "count": 3000}
    assert d["players"] == 10000 and d["season"] == (99, 2)
    assert d["updated"] == int(datetime.datetime(2030, 1, 1, 12, tzinfo=datetime.timezone.utc).timestamp())
    assert AI.top_percent(d, "Diamond") == 15.0
    assert AI.top_percent(d, "Unranked") is None


def test_parse_errors():
    for parse, bad in ((AI.parse_season, {}), (AI.parse_servers, {"Error": "x"}), (AI.parse_predator, {"RP": {}}),
                       (AI.parse_distribution, "<html></html>")):
        try:
            parse(bad)
        except AI.InfoError:
            continue
        raise AssertionError(parse.__name__)


def test_charts_render_png():
    d = AI.parse_distribution(DIST_HTML)
    img = Image.open(io.BytesIO(AC.render_distribution(d["tiers"])))
    assert img.size == (1000, 560)
    dates = [datetime.date(2030, 1, 1) + datetime.timedelta(days=i) for i in range(30)]
    series = {"PC": [15000 + i * 100 for i in range(30)], "PS4": [None] + [15000 + i * 50 for i in range(29)]}
    img = Image.open(io.BytesIO(AC.render_predator(dates, series, datetime.date(2030, 1, 15))))
    assert img.size == (1000, 720)
    assert Image.open(io.BytesIO(AC.render_predator([], {}))).size == (1000, 720)  # データが無くても落ちない


def test_cache_and_stale_fallback():
    info = AI.ApexInfo(key="dummy")
    now = [1000.0]
    info.clock = lambda: now[0]
    calls = []

    async def fake_fetch(url, params=None, as_json=True):
        calls.append(url)
        if len(calls) >= 2:
            raise AI.InfoError("落ちています")
        return SEASON

    info._fetch = fake_fetch

    async def main():
        a = await info.season()
        b = await info.season()
        assert a == b and len(calls) == 1  # 1時間は使い回す
        now[0] += AI.TTL["season"] + 1
        c = await info.season()  # 取り直しに失敗 → 前のデータ
        assert c == a and len(calls) == 2
        now[0] += AI.STALE_OK
        try:
            await info.season()
        except AI.InfoError:
            pass
        else:
            raise AssertionError("古すぎるデータは出さない")

    asyncio.run(main())


def test_servers_need_key():
    info = AI.ApexInfo(key="")

    async def main():
        try:
            await info.servers()
        except AI.InfoError as err:
            assert "APEX_API_KEY" in str(err)
        else:
            raise AssertionError

    asyncio.run(main())


def test_embeds_have_no_fields():
    from cogs import apex_link as cog
    season = AI.parse_season(SEASON)
    embeds = [
        cog.season_embed(season, 6000),
        cog.servers_embed(AI.parse_servers(SERVERS)),
        cog.predator_embed(AI.parse_predator(PREDATOR),
                           {"dates": [datetime.date(2030, 1, 1)], "series": {"PC": [20800], "PS4": [19000]}}, season),
        cog.predator_embed(None, {"dates": [datetime.date(2030, 1, 1)] * 2, "series": {"PC": [20000, 20500]}}, None),
        cog.distribution_embed(AI.parse_distribution(DIST_HTML), {"rank_name": "Diamond", "rank_div": 2}),
    ]
    for em in embeds:
        assert not em.fields and em.description
    assert "あと" in embeds[0].description and "日程" in embeds[0].description
    assert "2 か所" in embeds[1].description and "アジアが停止" in embeds[1].description
    assert "apexlegendsstatus.com" in embeds[1].description
    assert "+2,000 RP** (5,000人)" in embeds[2].description and "apexlegendsstatus" not in embeds[2].description
    assert "**20,500 RP**" in embeds[3].description and "前日の記録" in embeds[3].description  # マスターの RP が分からないとき
    assert "上位 15.0%" in embeds[4].description


def test_board_and_season_card():
    from cogs import apex_link as cog
    season = AI.parse_season(SEASON)
    em = cog.board_embed(season, "attachment://season.jpg")
    assert not em.fields and "APEX INFO" in em.description and "シーズン99「Test」" in em.description
    assert em.image.url == "attachment://season.jpg" and "RP" not in em.description  # 細かい情報は載せない
    assert cog.board_embed(None).description
    img = Image.open(io.BytesIO(AC.render_season(season, 6000)))
    assert img.size == (900, 420)


def test_season_art_and_master_floor():
    page = '<head><meta content="https://img.example.com/s99.jpg?a=1&amp;b=2" property="og:image"/></head>'
    assert AI.parse_og_image(page) == "https://img.example.com/s99.jpg?a=1&b=2"
    assert AI.season_slug(AI.parse_season(SEASON)) == "s99"
    history = {"dates": [datetime.date(2030, 1, d) for d in (1, 2, 3)],
               "series": {"PC": [30000, 16000, 16500], "PS4": [25000, None, 16000]}}
    assert AI.master_floor(history, datetime.date(2030, 1, 2)) == 16000
    assert AI.master_floor(history, None) is None
    from cogs import apex_link as cog
    season = dict(AI.parse_season(SEASON), split_at=int(datetime.datetime(2030, 1, 2, tzinfo=AI.JST).timestamp()))
    em = cog.predator_embed({"PC": {"rp": 18175}}, history, season)
    assert "**+2,175 RP**" in em.description and "マスター" not in em.description and "18,175" not in em.description


def test_no_default_emoji_in_apex_screens():
    import re
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "cogs", "apex_link.py")
    text = open(path, encoding="utf-8").read()
    assert not re.search("[\U0001F300-\U0001FAFF\u2600-\u27BF]", text)


def test_apex_icons_render():
    from economy.emoji_art import FALLBACK_ICONS, ICONS, render_icon
    from economy.emojis import URL_EMOJIS
    from cogs import apex_link as cog
    keys = {*cog.STATUS_ICON.values(), *cog.SERVER_ICON.values(), *cog.PLATFORM_ICON.values(), "server"}
    for key in keys:
        assert key in ICONS
        assert Image.open(io.BytesIO(render_icon(key))).size == (128, 128)
    for key in cog.RANK_ICON.values():  # ランクは実際の画像から。取れないときの絵もある
        assert key in URL_EMOJIS and URL_EMOJIS[key][0].startswith("https://") and key in FALLBACK_ICONS
        assert key not in ICONS
        assert Image.open(io.BytesIO(render_icon(key))).size == (128, 128)
    for tier in ("rookie", "bronze", "silver", "gold", "platinum", "diamond"):
        assert all(f"rank_{tier}{d}" in URL_EMOJIS for d in (1, 2, 3, 4))


def test_rank_icon_prefers_division(monkeypatch):
    from cogs import apex_link as cog
    got = {"rank_gold2": "<G2>", "rank_gold": "<G>", "rank_master": "<M>"}
    monkeypatch.setattr(cog, "e", lambda key: got.get(key, ""))
    assert cog.rank_icon("Gold", 2) == "<G2>"
    assert cog.rank_icon("Gold", 3) == "<G>"      # 絵文字がまだ無ければ、数字の無い方
    assert cog.rank_icon("Gold") == "<G>"
    assert cog.rank_icon("Master", 1) == "<M>"    # マスターに数字は無い
    assert cog.rank_icon("Unranked") == ""


def test_url_emoji_image_is_square_png():
    from economy.emojis import _fallback_key, _to_emoji
    raw = io.BytesIO()
    img = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    img.paste((255, 0, 0, 255), (50, 20, 350, 280))
    img.save(raw, "PNG")
    out = Image.open(io.BytesIO(_to_emoji(raw.getvalue())))
    assert out.size == (128, 128) and out.format == "PNG"
    assert _fallback_key("rank_gold2") == "rank_gold" and _fallback_key("rank_predator") == "rank_predator"
    assert _fallback_key("unknown1") is None


def test_random_data_and_embeds():
    import random
    from economy import apex_random as AR
    from cogs import apex_link as cog
    assert len(AR.LEGENDS) >= 28 and len(AR.WEAPONS) >= 29 and len(AR.MAPS) >= 6
    assert {"Olympus", "E-District"} <= {p.ja for p in AR.MAPS}  # マップは英語のまま
    for items in AR.CATEGORIES.values():
        assert len({p.ja for p in items}) == len(items)  # 同じ名前が無い
        for p in items:
            assert p.ja and p.en and p.kind and p.image.startswith("https://")
    load = AR.loadout(random.Random(1))
    assert load["weapons"][0] != load["weapons"][1]
    em = cog.pick_embed("legend", AR.LEGENDS[0], "attachment://pick.jpg")
    assert not em.fields and em.image.url == "attachment://pick.jpg" and AR.LEGENDS[0].en not in em.description
    embeds = cog.loadout_embeds(load, {p: "attachment://x.png" for p in [load["legend"], *load["weapons"], load["map"]]})
    assert len(embeds) == 5 and not embeds[0].thumbnail.url and all(e.image.url for e in embeds[1:])
    assert load["legend"].ja in embeds[1].description  # レジェンドも画像つきのカード
    menu = cog.random_menu_embed().description
    assert "下のボタンで、ランダムに選ぶものを決めてください。" in menu and "みんな" not in menu


def test_random_result_uses_attachments_and_falls_back():
    from economy import apex_random as AR
    from cogs import apex_link as cog

    class Store:
        def __init__(self, ok):
            self.ok = ok

        async def get(self, url):
            return (b"img", "png") if self.ok else None

    fake = cog.ApexLinkCog.__new__(cog.ApexLinkCog)

    async def main():
        fake.images_store = Store(True)
        embeds, files = await fake.random_result("loadout")
        assert len(files) == 4 and embeds[1].image.url.startswith("attachment://")
        fake.images_store = Store(False)  # 取れないときは URL のまま
        embeds, files = await fake.random_result("weapon")
        assert not files and embeds[0].image.url.startswith("https://")

    asyncio.run(main())


def test_image_store_shrinks_and_caches(tmp_path):
    from economy import apex_images as AIMG
    store = AIMG.ImageStore(str(tmp_path))
    big = io.BytesIO()
    Image.new("RGB", (2000, 1000), (200, 0, 0)).save(big, "PNG")
    calls = []

    async def fake_download(url):
        calls.append(url)
        return big.getvalue()

    store._download = fake_download

    async def main():
        data, ext = await store.get("https://example.com/a.png")
        assert ext == "jpg" and Image.open(io.BytesIO(data)).width == AIMG.MAX_WIDTH
        store.memory.clear()
        assert await store.get("https://example.com/a.png") and len(calls) == 1  # 保存したものを使う

        async def broken(url):
            raise ValueError("x")
        store._download = broken
        assert await store.get("https://example.com/b.png") is None

    asyncio.run(main())


def test_info_board_buttons():
    from cogs import apex_link as cog

    async def main():
        view = cog.ApexBoardView()
        labels = [c.label for c in view.children]
        assert labels == ["シーズン", "プレデター", "ランク分布", "サーバー", "ランダム"]  # マップはボードの上のカード
        assert all(c.style == cog.discord.ButtonStyle.secondary and c.custom_id for c in view.children)
        assert [c.row for c in view.children] == [0, 0, 1, 1, 2]  # スマホで折り返さないよう 1 段に 2 つ

    asyncio.run(main())


def test_board_has_ranked_map_card_on_top():
    import types
    from cogs import apex_link as cog

    async def main():
        card = (cog.discord.Embed(description="ランクのマップ"), None)

        class FakeMaps:
            async def ranked_card(self):
                return card

        class FakeInfo:
            async def season(self):
                raise AI.InfoError("x")

        link = cog.ApexLinkCog.__new__(cog.ApexLinkCog)
        link.bot = types.SimpleNamespace(get_cog=lambda name: FakeMaps() if name == "ApexMapCog" else None)
        link.info = FakeInfo()
        embeds, files = await link.board()
        assert [e.description for e in embeds][0] == "ランクのマップ" and "APEX INFO" in embeds[1].description
        link.bot = types.SimpleNamespace(get_cog=lambda name: None)  # マップを取れないときはボードだけ
        embeds, _ = await link.board()
        assert len(embeds) == 1

    asyncio.run(main())
