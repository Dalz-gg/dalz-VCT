"""Apex のアカウント連携（economy/apex_link.py・cogs/apex_link.py）。

公開リポジトリなので、IDや名前はすべて架空のもの。Apex の API は、テストの中で立てた偽物のサーバーで代わりに返す。
"""
import asyncio
import os
import sys
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import apex_link as AX
from economy import features, settings

GID, U1, U2 = 500000, 500001, 500002


def raw_player(name="TestPlayer", uid=1000123, rank="Gold", div=2, rp=7250, level=312, online=1, in_game=0, ladder=-1):
    """API（bridge）の返事の形（必要なところだけ）"""
    return {
        "global": {"name": name, "uid": uid, "platform": "PC", "level": level,
                   "rank": {"rankScore": rp, "rankName": rank, "rankDiv": div, "ladderPosPlatform": ladder,
                            "rankImg": "https://example.invalid/rank.png"}},
        "realtime": {"isOnline": online, "isInGame": in_game, "selectedLegend": "Wraith", "currentStateAsText": "In lobby"},
        "legends": {"selected": {"LegendName": "Wraith", "ImgAssets": {"icon": "https://example.invalid/wraith.png"}}},
    }


def setup_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    features.clear_cache()
    settings._cache.clear()


# ---------- 純粋な関数 ----------
def test_parse_player():
    d = AX.parse_player(raw_player())
    assert d["name"] == "TestPlayer" and d["uid"] == "1000123" and d["level"] == 312
    assert d["rank_name"] == "Gold" and d["rank_div"] == 2 and d["rank_score"] == 7250
    assert d["legend"] == "Wraith" and d["online"] and not d["in_game"]
    with pytest.raises(AX.ApexError) as err:
        AX.parse_player({"Error": "Player not found. Try again?"})
    assert err.value.code == "not_found"
    with pytest.raises(AX.ApexError):
        AX.parse_player({"global": {}})
    with pytest.raises(AX.ApexError):
        AX.parse_player("oops")


def test_rank_label_status_sort():
    assert AX.rank_label({"rank_name": "Gold", "rank_div": 2}) == "ゴールド 2"
    assert AX.rank_label({"rank_name": "Master", "rank_div": 0}) == "マスター"
    assert AX.rank_label({"rank_name": "Apex Predator", "ladder_pos": 42}) == "プレデター #42"
    assert AX.rank_label({"rank_name": "Unranked"}) == "ランクなし"
    assert AX.status({"online": True, "in_game": True}) == "playing"
    assert AX.status({"online": True}) == "lobby" and AX.status({}) == "offline"
    rows = [{"user_id": "a", "data": {"rank_score": 100, "level": 500}}, {"user_id": "b", "data": {"rank_score": 900, "level": 10}}]
    assert [r["user_id"] for r in AX.sort_ranking(rows, "rp")] == ["b", "a"]
    assert [r["user_id"] for r in AX.sort_ranking(rows, "level")] == ["a", "b"]
    now = 10_000
    assert AX.needs_refresh({"fetched_at": None}, now)
    assert AX.needs_refresh({"fetched_at": now - 601, "data": {"online": True}}, now)
    assert not AX.needs_refresh({"fetched_at": now - 601, "data": {"online": False}}, now)
    assert AX.ago(now - 125, now) == "2分前"


# ---------- DB ----------
def test_links_db(tmp_path):
    setup_db(tmp_path)

    async def main():
        d = AX.parse_player(raw_player())
        await AX.save_link(U1, "TestPlayer", "PC", d, 100.0)
        link = await AX.get_link(U1)
        assert link["player"] == "TestPlayer" and link["data"]["rank_score"] == 7250 and link["fetched_at"] == 100.0
        with pytest.raises(AX.ApexError) as err:  # 同じ Apex アカウントは 1 人だけ
            await AX.save_link(U2, "TestPlayer", "PC", d, 100.0)
        assert err.value.code == "taken"
        await AX.save_link(U1, "TestPlayer", "PC", {**d, "level": 313}, 200.0)  # 本人の登録し直しはできる
        await AX.update_data(U1, {**d, "rank_score": 8000}, 300.0)
        assert (await AX.get_link(U1))["data"]["rank_score"] == 8000
        assert [r["user_id"] for r in await AX.links_for([U1, U2])] == [str(U1)]
        assert await AX.delete_link(U1) and not await AX.delete_link(U1)
        await AX.save_link(U2, "TestPlayer", "PC", d, 100.0)  # 解除したら、ほかの人が連携できる

    asyncio.run(main())


# ---------- API（偽物のサーバー） ----------
def test_api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(AX, "MIN_INTERVAL", 0)
    calls = []

    async def bridge(request):
        calls.append(dict(request.query))
        player = request.query.get("player")
        if player == "limited":
            return web.json_response({"Error": "rate"}, status=429, headers={"Retry-After": "30"})
        if player == "nobody":
            return web.json_response({"Error": "Player not found"})
        if request.query.get("uid"):
            return web.json_response(raw_player(name="ByUid", uid=int(request.query["uid"])))
        if player == "missing404":
            return web.json_response({"Error": "Player not found"}, status=404)
        if request.query.get("auth") == "wrong":
            return web.Response(text='Error: Please provide an API Key use "auth" GET parameter')
        return web.json_response(raw_player(name=player))

    async def main():
        app = web.Application()
        app.router.add_get("/bridge", bridge)
        async with TestServer(app) as server:
            monkeypatch.setattr(AX, "BRIDGE_URL", str(server.make_url("/bridge")))
            api = AX.ApexAPI(key="dummy-key")
            d = await api.player("Someone", "PC")
            assert d["name"] == "Someone" and calls[-1] == {"auth": "dummy-key", "player": "Someone", "platform": "PC"}
            with pytest.raises(AX.ApexError) as err:
                await api.player("nobody", "PC")
            assert err.value.code == "not_found" and "EA アカウント" in err.value.message
            with pytest.raises(AX.ApexError) as err:
                await api.player("missing404", "PC")
            assert err.value.code == "not_found" and "UID" in err.value.message
            d = await api.player("1009876543", "PC")  # 数字だけなら番号（UID）で探す
            assert d["name"] == "ByUid" and calls[-1] == {"auth": "dummy-key", "uid": "1009876543", "platform": "PC"}
            with pytest.raises(AX.ApexError) as err:
                await api.player("Someone", "N64")
            assert err.value.code == "bad_platform"
            with pytest.raises(AX.ApexError) as err:
                await api.player("limited", "PC")
            assert err.value.code == "rate_limited"
            n = len(calls)
            with pytest.raises(AX.ApexError) as err:  # 429 のあとは、しばらく呼ばない
                await api.player("Someone", "PC")
            assert err.value.code == "rate_limited" and len(calls) == n
            await api.close()
            wrong = AX.ApexAPI(key="wrong")
            with pytest.raises(AX.ApexError) as err:
                await wrong.player("Someone", "PC")
            assert err.value.code == "bad_key"
            await wrong.close()
        with pytest.raises(AX.ApexError) as err:
            await AX.ApexAPI(key="").player("Someone", "PC")
        assert err.value.code == "disabled"

    asyncio.run(main())


# ---------- ランクロールの付け替え ----------
class FakeRole:
    def __init__(self, rid, name):
        self.id, self.name = rid, name

    def __eq__(self, other):
        return isinstance(other, FakeRole) and other.id == self.id

    def __hash__(self):
        return self.id


class FakeMember:
    def __init__(self, uid, roles=()):
        self.id, self.bot, self.roles = uid, False, list(roles)

    async def add_roles(self, *roles, reason=None):
        self.roles += [r for r in roles if r not in self.roles]

    async def remove_roles(self, *roles, reason=None):
        self.roles = [r for r in self.roles if r not in roles]


class FakeGuild:
    def __init__(self, roles, members):
        self.id, self.roles, self.members = GID, roles, members

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)

    def get_member(self, uid):
        return next((m for m in self.members if m.id == uid), None)


def test_rank_roles_and_link_flow(tmp_path):
    from cogs import apex_link as cog_mod

    setup_db(tmp_path)
    roles = {name: FakeRole(510000 + i, name) for i, name in enumerate(AX.RANK_ORDER)}
    other = FakeRole(519999, "関係ないロール")
    member = FakeMember(U1, [roles["Silver"], other])
    guild = FakeGuild(list(roles.values()) + [other], [member])
    bot = types.SimpleNamespace(guilds=[guild])

    async def main():
        for name, key in settings.APEX_RANK_KEYS.items():
            await settings.set_id(GID, key, roles[name].id)
        cog = cog_mod.ApexLinkCog(bot)

        async def fake_player(name, platform):
            return AX.parse_player(raw_player(name=name, rank="Gold"))
        cog.api.player = fake_player

        link = await cog.link(member, "TestPlayer", "PC")
        assert link["player"] == "TestPlayer"
        assert roles["Gold"] in member.roles and roles["Silver"] not in member.roles and other in member.roles
        await features.set_enabled(GID, "apex", False)  # OFF のサーバーでは触らない
        await cog.sync_roles(U1, AX.parse_player(raw_player(rank="Diamond")))
        assert roles["Gold"] in member.roles
        await features.set_enabled(GID, "apex", True)
        assert await cog.unlink(member)
        assert not any(r in member.roles for r in roles.values()) and other in member.roles

        rows = [{"user_id": str(U1), "data": AX.parse_player(raw_player(online=1, in_game=1)), "fetched_at": 0}]
        assert "試合中　1人" in cog_mod.online_embed(rows, 100).description
        text = cog_mod.ranking_embed(guild, rows, "rp").description
        assert "7,250 RP" in text and "ゴールド 2" in text
        viewer = types.SimpleNamespace(mention="<@1>")
        stats = cog_mod.stats_embed(viewer, {"player": "p", "platform": "PC", "data": rows[0]["data"], "fetched_at": 0}, 100)
        assert not cog_mod.panel_embed().fields and not stats.fields and "Lv" not in stats.description and "レベル **312**" in stats.description

    asyncio.run(main())


def test_settings_pages_include_apex():
    titles = [t for t, _ in settings.PAGES]
    assert "Apexランクロール" in titles
    keys = dict(settings.PAGES)["Apexランクロール"]
    assert keys == list(settings.APEX_RANK_KEYS.values()) and not set(keys) & set(dict(settings.PAGES)["ロール"])


# ---------- ダッシュボード: 運営が連携を解除する ----------
def test_dashboard_unlink(tmp_path):
    import test_features as tf
    from economy.db import EconomyDB

    async def body(client, guild):
        await AX.save_link(tf.M1, "TestPlayer", "PC", AX.parse_player(raw_player()), 100.0)
        status, _ = await tf.call(client, "DELETE", f"/members/{tf.M1}/apex", uid=tf.STAFF)
        assert status == 403  # 管理者だけ
        status, data = await tf.call(client, "DELETE", f"/members/{tf.M1}/apex")
        assert status == 200 and await AX.get_link(tf.M1) is None
        status, _ = await tf.call(client, "DELETE", f"/members/{tf.M1}/apex")
        assert status == 400
        logs = await EconomyDB.get_admin_log(tf.GID, None, limit=5)
        assert logs[0]["action"] == "Apex"

    tf.run(tmp_path, body)


# ---------- 名前検索が混んでいるとき（"low priority search service"） ----------
BUSY = {"Error": "Player not found. Alternatively, we may have encountered an issue while connecting to low priority search service."}


def test_search_busy_retry_and_fallback(monkeypatch):
    monkeypatch.setattr(AX, "MIN_INTERVAL", 0)
    monkeypatch.setattr(AX, "SEARCH_WAITS", (0, 0, 0))
    calls = []

    async def bridge(request):
        q = dict(request.query)
        calls.append(("bridge", q.get("player") or q.get("uid")))
        if q.get("uid"):
            return web.json_response(raw_player(name="FoundByUid", uid=int(q["uid"])))
        name = q["player"]
        if name == "flaky" and sum(1 for c in calls if c == ("bridge", "flaky")) >= 3:
            return web.json_response(raw_player(name="flaky"))  # 3 回目で見つかる
        return web.json_response(BUSY, status=404)

    async def nametouid(request):
        name = request.query["player"]
        calls.append(("nametouid", name))
        if name == "viaUid":
            return web.json_response({"name": "viaUid", "uid": "1007777777"})
        return web.json_response({"Error": "Player not found"}, status=404)

    async def main():
        app = web.Application()
        app.router.add_get("/bridge", bridge)
        app.router.add_get("/nametouid", nametouid)
        async with TestServer(app) as server:
            monkeypatch.setattr(AX, "BRIDGE_URL", str(server.make_url("/bridge")))
            monkeypatch.setattr(AX, "NAMETOUID_URL", str(server.make_url("/nametouid")))
            api = AX.ApexAPI(key="dummy-key")
            assert (await api.player("flaky", "PC"))["name"] == "flaky"  # やり直して見つかる
            assert (await api.player("viaUid", "PC"))["name"] == "FoundByUid"  # 名前 → 番号で見つかる
            assert ("nametouid", "viaUid") in calls and ("bridge", "1007777777") in calls
            with pytest.raises(AX.ApexError) as err:
                await api.player("never", "PC")
            assert err.value.code == "search_busy" and "UID" in err.value.message
            assert calls.count(("bridge", "never")) == 3
            await api.close()

    asyncio.run(main())


# ---------- EA の窓口（origin）・名前で見つからないとき・URL での連携 ----------
def test_origin_fallback_and_uid_link(tmp_path, monkeypatch):
    from cogs import apex_link as cog_mod

    setup_db(tmp_path)
    monkeypatch.setattr(AX, "MIN_INTERVAL", 0)
    monkeypatch.setattr(AX, "SEARCH_WAITS", (0, 0, 0))
    state = {"busy": True}

    async def bridge(request):
        q = dict(request.query)
        if q.get("uid"):
            return web.json_response(raw_player(name="EaName", uid=int(q["uid"]), rank="Platinum"))
        if q["player"] == "pendingUser" and not state["busy"]:
            return web.json_response(raw_player(name="pendingUser", uid=1005555555, rank="Diamond"))
        return web.json_response(BUSY, status=404)

    async def nametouid(request):
        return web.json_response({"Error": "Player not found"}, status=404)

    async def origin(request):
        if request.query["player"] == "EaName":
            return web.json_response([{"name": "eaname_other", "uid": "1001111111"}, {"name": "EaName", "uid": "1002222222"}])
        return web.json_response({"Error": "Player not found"})

    roles = {name: FakeRole(520000 + i, name) for i, name in enumerate(AX.RANK_ORDER)}
    member = FakeMember(U1)
    guild = FakeGuild(list(roles.values()), [member])
    sent = []

    class Bot:
        guilds = [guild]

        def get_user(self, uid):
            return types.SimpleNamespace(send=lambda text: _record(text))

    async def _record(text):
        sent.append(text)

    async def main():
        for name, key in settings.APEX_RANK_KEYS.items():
            await settings.set_id(GID, key, roles[name].id)
        app = web.Application()
        app.router.add_get("/bridge", bridge)
        app.router.add_get("/nametouid", nametouid)
        app.router.add_get("/origin", origin)
        async with TestServer(app) as server:
            monkeypatch.setattr(AX, "BRIDGE_URL", str(server.make_url("/bridge")))
            monkeypatch.setattr(AX, "NAMETOUID_URL", str(server.make_url("/nametouid")))
            monkeypatch.setattr(AX, "ORIGIN_URL", str(server.make_url("/origin")))
            cog = cog_mod.ApexLinkCog(Bot())
            cog.api = AX.ApexAPI(key="dummy-key")

            # EA の窓口で番号が見つかる（名前がぴったり合うほうを選ぶ）
            link = await cog.link(member, "EaName", "PC")
            assert AX.is_linked(link) and link["uid"] == "1002222222" and roles["Platinum"] in member.roles
            await cog.unlink(member)

            # 名前ではどこでも見つからない → UID の調べ方を出すためのエラー（確認中にはしない）
            with pytest.raises(AX.ApexError) as err:
                await cog.link(member, "pendingUser", "PC")
            assert err.value.code == "search_busy" and "UID" in err.value.message
            assert await AX.get_link(U1) is None and not member.roles

            # プロフィールのアドレス（URL）を貼ると、番号と機種を読み取って連携できる
            link = await cog.link(member, "https://apexlegendsstatus.com/profile/uid/PC/1003333333", "PS4")
            assert AX.is_linked(link) and link["uid"] == "1003333333" and link["platform"] == "PC"
            assert roles["Platinum"] in member.roles
            # 前の「確認中」の受付は片付ける
            await AX.save_link(U2, "x", "PC", {"pending": True, "since": 0}, 0.0)
            assert await AX.delete_pending() == 1 and await AX.get_link(U2) is None and AX.is_linked(await AX.get_link(U1))
            await cog.api.close()

    asyncio.run(main())


def test_parse_uid_input():
    assert AX.parse_uid_input("https://apexlegendsstatus.com/profile/uid/PC/1000123456789") == ("1000123456789", "PC")
    assert AX.parse_uid_input("apexlegendsstatus.com/profile/uid/PS4/2000000001?foo=1") == ("2000000001", "PS4")
    assert AX.parse_uid_input("apexlegendsstatus.com/profile/uid/N64/2000000001") == ("2000000001", None)
    assert AX.parse_uid_input(" 1000 1234 5678 ") == ("100012345678", None)
    assert AX.parse_uid_input("Dalz01") == (None, None)
    assert AX.parse_uid_input("12345") == (None, None)  # 短すぎる数字は名前扱い


def test_panel_has_site_button():
    from cogs import apex_link as cog_mod

    async def main():
        view = cog_mod.ApexPanelView()
        urls = [getattr(i, "url", None) for i in view.children]
        assert AX.SITE_URL in urls and view.is_persistent()
        assert "UID" in cog_mod.panel_embed().description

    asyncio.run(main())


# ---------- 戦績の記録 ----------
def hist(at, rp, level=100, kills=None, rank="Gold", div=2, legend="Wraith", uid="1"):
    return {"at": at, "rank_score": rp, "level": level, "kills": kills, "damage": None, "rank_name": rank,
            "rank_div": div, "legend": legend, "uid": uid}


def test_parse_player_trackers():
    raw = raw_player()
    assert AX.parse_player(raw)["kills"] is None
    raw["total"] = {"kills": {"name": "BR Kills", "value": 1234}, "damage": {"value": "-1"}}
    d = AX.parse_player(raw)
    assert d["kills"] == 1234 and d["damage"] is None


def test_history_changes_and_summary():
    rows = [hist(0, 7000, kills=10), hist(100, 7045, kills=13), hist(200, 7045, level=101, kills=13),
            hist(300, 6990, kills=12), hist(400, 7600, rank="Platinum", div=4, kills=20)]
    changes = AX.history_changes(rows)
    assert [c["rp"] for c in changes] == [610, -55, 0, 45]  # 新しい順
    assert changes[0]["rank_move"] == 1 and changes[0]["rank_after"] == "プラチナ 4"
    assert changes[1]["kills"] is None  # トラッカーが減ったら分からない扱い
    assert changes[2]["level"] == 1 and changes[3]["kills"] == 3
    sm = AX.period_summary(rows, 150)
    assert sm["rp"] == 7600 - 7045 and sm["count"] == 3 and sm["peak"] == 7600
    inside = AX.period_summary([hist(0, 9000), hist(200, 1000), hist(300, 1100)], 100, inside=True)
    assert inside["rp"] == 100  # スプリットの始めのリセットは含めない
    assert AX.period_summary(rows, 999) is None and AX.period_summary([], 0) is None
    assert AX.rp_points(rows, 150) == [(150, 7045), (200, 7045), (300, 6990), (400, 7600)]


def test_history_db_and_stats_embed(tmp_path):
    setup_db(tmp_path)
    from cogs import apex_link as cog_mod

    async def main():
        d = AX.parse_player(raw_player(rp=7000))
        assert await AX.add_history(U1, d, 1000)
        assert not await AX.add_history(U1, d, 1600)  # 変わっていなければ足さない
        assert await AX.add_history(U1, AX.parse_player(raw_player(rp=7050)), 2200)
        rows = await AX.get_history(U1, 1500)
        assert [r["rank_score"] for r in rows] == [7000, 7050]  # 1500 より前の最後の 1 行も入る
        assert await AX.add_history(U1, AX.parse_player(raw_player(uid=999, rp=100)), 2800)  # 別のアカウント
        assert [r["rank_score"] for r in await AX.get_history(U1)] == [100]
        await AX.delete_history(U1)
        assert await AX.get_history(U1) == []

        viewer = types.SimpleNamespace(mention="<@1>", id=U1)
        link = {"player": "p", "platform": "PC", "data": AX.parse_player(raw_player(rp=7050)), "fetched_at": 2200}
        history = [hist(1000, 7000), hist(2200, 7050)]
        em = cog_mod.stats_embed(viewer, link, 2300, history, split_start=500)
        assert not em.fields and "前回の変化" in em.description and "+50 RP" in em.description
        assert "今スプリット" in em.description and "レベル **312**" in em.description
        rec = cog_mod.records_embed(viewer, history)
        assert not rec.fields and "+50 RP" in rec.description

    asyncio.run(main())


def test_rp_chart_renders():
    import io
    from PIL import Image
    from economy import apex_charts as AC
    png = AC.render_rp_history([(0, 7000), (40000, 7100), (90000, 6900), (200000, 7500)], 0, 14 * 86400)
    assert Image.open(io.BytesIO(png)).size == (900, 480)
    assert Image.open(io.BytesIO(AC.render_rp_history([], 0, 100))).size == (900, 480)
