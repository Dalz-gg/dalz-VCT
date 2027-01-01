"""Twitch の配信通知（economy/twitch_notify.py・cogs/twitch_notify.py）。

公開リポジトリなので、名前や ID はすべて架空のもの。Twitch の API は、テストの中で立てた偽物のサーバーで代わりに返す。
"""
import asyncio
import os
import sys
import types

from aiohttp import web
from aiohttp.test_utils import TestServer

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import features, settings
from economy import twitch_notify as TN

GID = 700000


def setup_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    features.clear_cache()
    settings._cache.clear()
    TN.clear_cache()


def stream(sid="s1", login="test_streamer", started="2030-01-01T10:00:00Z", title="テスト配信", game="VALORANT", viewers=120):
    return {"id": sid, "user_login": login, "user_name": "TestStreamer", "type": "live", "title": title, "viewer_count": viewers,
            "game_name": game, "started_at": started,
            "thumbnail_url": "https://example.invalid/live_{width}x{height}.jpg"}


T0 = TN.parse_time("2030-01-01T10:00:00Z")


# ---------- 純粋な関数 ----------
def test_parse_login_and_normalize():
    assert TN.parse_login("Test_Streamer") == "test_streamer"
    assert TN.parse_login("https://www.twitch.tv/Test_Streamer?sr=a") == "test_streamer"
    assert TN.parse_login("@abc_123") == "abc_123"
    assert TN.parse_login("ab") is None and TN.parse_login("bad name") is None and TN.parse_login("") is None
    s = TN.normalize({"enabled": 1, "channel": "123", "role": "x", "message": " {name} です ",
                      "streamers": "a_one\nhttps://twitch.tv/A_ONE\nbad name\nb_two\n"})
    assert s == {"enabled": True, "channel": "123", "role": None, "message": "{name} です", "streamers": ["a_one", "b_two"]}
    assert TN.invalid_names("a_one\nbad name\n\n") == ["bad name"]
    assert TN.normalize(None) == TN.default_settings()
    assert TN.render_message("{name} が配信", "ABC") == "ABC が配信"
    assert TN.duration_text(3 * 3600 + 5 * 60 + 30) == "3時間5分" and TN.duration_text(59) == "0分"
    assert TN.preview_url(stream(), 600).startswith("https://example.invalid/live_1280x720.jpg?t=")


def test_decide():
    now = T0 + 600
    assert TN.decide(None, stream(), now) == "start"
    assert TN.decide(None, None, now) == "none"
    live = {"stream_id": "s1", "message_id": "9", "ended_at": None, "missed": 0, "seen_at": now - 120, "started_at": T0}
    assert TN.decide(live, stream(), now) == "update"
    assert TN.decide(live, None, now) == "miss"  # 1 回見つからないだけでは終わらせない
    assert TN.decide({**live, "missed": 1}, None, now) == "end"
    ended = {**live, "ended_at": now - 300}
    assert TN.decide(ended, None, now) == "none"
    assert TN.decide(ended, stream("s2", started="2030-01-01T10:12:00Z"), now) == "resume"  # すぐ始め直した
    long_ago = {**live, "ended_at": T0 - 86400}
    assert TN.decide(long_ago, stream("s2"), now) == "start"
    assert TN.decide({**live, "seen_at": T0 - 2 * 86400}, stream("s3"), now) == "start"  # BOT が止まっていたあいだの別の配信


# ---------- 偽物の Twitch ----------
def fake_twitch(live: dict, tokens: list):
    async def token(request):
        form = await request.post()
        tokens.append(form.get("client_secret"))
        if form.get("client_secret") != "secret":
            return web.json_response({"message": "invalid client secret"}, status=403)
        return web.json_response({"access_token": f"tok{len(tokens)}", "expires_in": 3600})

    async def streams(request):
        if request.headers.get("Authorization") == "Bearer expired":
            return web.json_response({}, status=401)
        logins = request.query.getall("user_login", [])
        return web.json_response({"data": [s for l, s in live.items() if l in logins]})

    async def users(request):
        return web.json_response({"data": [{"login": l, "display_name": l.upper(), "profile_image_url": f"https://example.invalid/{l}.png"}
                                           for l in request.query.getall("login", []) if l != "nobody_here"]})

    app = web.Application()
    app.router.add_post("/token", token)
    app.router.add_get("/helix/streams", streams)
    app.router.add_get("/helix/users", users)
    return app


def test_api_token_and_streams():
    async def main():
        live, tokens = {"test_streamer": stream()}, []
        server = TestServer(fake_twitch(live, tokens))
        await server.start_server()
        api = TN.TwitchAPI("cid", "secret", "")
        api.helix, api.token_url = str(server.make_url("/helix")), str(server.make_url("/token"))
        try:
            got = await api.streams(["test_streamer", "other_one"])
            assert list(got) == ["test_streamer"] and tokens == ["secret"]
            await api.streams(["test_streamer"])
            assert len(tokens) == 1  # トークンは使い回す
            api._token = "expired"
            await api.streams(["test_streamer"])
            assert len(tokens) == 2  # 切れていたら取り直す
            assert list(await api.users(["abc_one", "nobody_here"])) == ["abc_one"]
            bad = TN.TwitchAPI("cid", "wrong", "")
            bad.helix, bad.token_url = api.helix, api.token_url
            try:
                await bad.streams(["x_y_z"])
                assert False
            except TN.TwitchError as err:
                assert "キー" in str(err)
            await bad.close()
            assert not TN.TwitchAPI("", "", "").enabled and TN.TwitchAPI("cid", "", "usertoken").enabled
        finally:
            await api.close()
            await server.close()

    asyncio.run(main())


# ---------- 通知を送る・書き換える ----------
class FakeMessage:
    def __init__(self, store, mid):
        self.store, self.id = store, mid

    async def edit(self, **kwargs):
        self.store.edits.append((self.id, kwargs))


class FakeChannel:
    def __init__(self, cid=800):
        self.id, self.name, self.sent, self.edits = cid, "stream-info", [], []

    async def send(self, **kwargs):
        self.sent.append(kwargs)
        return types.SimpleNamespace(id=900 + len(self.sent))

    def get_partial_message(self, mid):
        return FakeMessage(self, mid)


def test_cog_start_update_end_resume(tmp_path, monkeypatch):
    setup_db(tmp_path)
    import discord
    from cogs import twitch_notify as cog_mod
    monkeypatch.setattr(cog_mod.discord, "TextChannel", FakeChannel)
    channel = FakeChannel()
    guild = types.SimpleNamespace(id=GID, get_channel=lambda cid: channel, get_channel_or_thread=lambda cid: channel)

    async def main():
        settings_ = await TN.save(GID, {"enabled": True, "channel": "800", "role": "555", "message": "{name} さんが配信を始めました",
                                        "streamers": ["test_streamer"]})
        cog = cog_mod.TwitchNotifyCog.__new__(cog_mod.TwitchNotifyCog)
        cog.user_cache = {"test_streamer": (10**12, {"display_name": "TestStreamer", "profile_image_url": "https://example.invalid/a.png"})}
        users = {"test_streamer": cog.user_cache["test_streamer"][1]}
        live = {"test_streamer": stream()}

        await cog.check_guild(guild, settings_, live, users, T0 + 60)
        assert len(channel.sent) == 1
        sent = channel.sent[0]
        assert sent["content"] == "<@&555> TestStreamer さんが配信を始めました"
        assert not sent["embed"].fields and "テスト配信" in sent["embed"].description and sent["embed"].image.url
        desc = sent["embed"].description
        assert desc.startswith("## TestStreamer\n") and "配信中" not in desc  # 一番上は配信者名だけ
        assert "**[テスト配信](https://www.twitch.tv/test_streamer)**" in desc  # タイトルはリンク
        assert "カテゴリー：**VALORANT**\n視聴者：**120人**" in desc  # 改行だけ（1 行あけない）
        assert "-#" not in desc and sent["embed"].footer.text == "配信時間：1分"
        assert sent["embed"].author.name == "ONLINE" and sent["embed"].author.icon_url == "attachment://twitch_online.png"
        assert sent["file"].filename == "twitch_online.png"
        assert sent["view"].children[0].url == "https://www.twitch.tv/test_streamer"
        assert [r.id for r in sent["allowed_mentions"].roles] == [555]

        await cog.check_guild(guild, settings_, live, users, T0 + 180)
        assert len(channel.sent) == 1 and len(channel.edits) == 1  # 同じ配信: 送り直さず、書き換える（配信時間）
        assert channel.edits[0][1]["embed"].footer.text == "配信時間：3分"
        await cog.check_guild(guild, settings_, {"test_streamer": stream(title="新しいタイトル", viewers=340)}, users, T0 + 300)
        assert len(channel.edits) == 2 and "新しいタイトル" in channel.edits[1][1]["embed"].description
        assert "視聴者：**340人**" in channel.edits[1][1]["embed"].description
        assert [f.filename for f in channel.edits[1][1]["attachments"]] == ["twitch_online.png"]

        await cog.check_guild(guild, settings_, {}, users, T0 + 420)
        assert len(channel.edits) == 2  # 1 回目はまだ終わらせない
        await cog.check_guild(guild, settings_, {}, users, T0 + 540)
        end = channel.edits[-1][1]["embed"].description
        assert "最大視聴者：**340人**" in end and channel.edits[-1][1]["embed"].author.name == "OFFLINE"
        assert [f.filename for f in channel.edits[-1][1]["attachments"]] == ["twitch_offline.png"]
        assert channel.edits[-1][1]["embed"].footer.text == "配信時間：5分"
        state = (await TN.states(GID))["test_streamer"]
        assert state["ended_at"] == T0 + 300

        await cog.check_guild(guild, settings_, {"test_streamer": stream("s2", started="2030-01-01T10:12:00Z")}, users, T0 + 760)
        assert len(channel.sent) == 1 and channel.edits[-1][1]["embed"].author.name == "ONLINE"  # 前の通知を戻す

        await TN.save(GID, {**settings_, "streamers": []})
        assert await TN.states(GID) == {}  # 外した人の状態は消える

    asyncio.run(main())


def test_test_message_does_not_ping():
    from cogs import twitch_notify as cog_mod
    content, allowed = cog_mod.notify_content({"message": "{name} 配信", "role": "555"}, "ABC", ping=False)
    assert content == "<@&555> ABC 配信" and allowed.roles is False
    content, _ = cog_mod.notify_content({"message": "", "role": None}, "ABC")
    assert content is None


def test_expired_user_token_message_points_to_env():
    async def main():
        server = TestServer(fake_twitch({}, []))
        await server.start_server()
        api = TN.TwitchAPI("cid", "", "expired")  # シークレットが読み込まれず、期限切れのトークンで調べたとき
        api.helix = str(server.make_url("/helix"))
        try:
            await api.streams(["test_streamer"])
            assert False
        except TN.TwitchError as err:
            assert "TWITCH_CLIENT_SECRET" in str(err) and ".env" in str(err)
        finally:
            await api.close()
            await server.close()

    asyncio.run(main())


# ---------- 配信者本人の連携（配信情報の編集パネル） ----------
def fake_broadcaster(calls: dict):
    async def token(request):
        form = await request.post()
        calls.setdefault("token", []).append(form.get("grant_type"))
        if form.get("client_secret") != "secret":
            return web.json_response({"message": "bad"}, status=403)
        if form.get("grant_type") == "authorization_code" and form.get("code") == "good":
            return web.json_response({"access_token": "ua1", "refresh_token": "r1", "expires_in": 14000,
                                      "scope": ["channel:manage:broadcast"]})
        if form.get("grant_type") == "refresh_token" and form.get("refresh_token") == "r1":
            return web.json_response({"access_token": "ua2", "refresh_token": "r2", "expires_in": 14000})
        return web.json_response({"message": "invalid"}, status=400)

    async def validate(request):
        return web.json_response({"user_id": "4242", "login": "test_streamer"})

    async def channels(request):
        if request.headers.get("Authorization") not in ("Bearer ua1", "Bearer ua2"):
            return web.json_response({}, status=401)
        assert request.query.get("broadcaster_id") == "4242"
        if request.method == "PATCH":
            calls["patch"] = await request.json()
            return web.Response(status=204)
        return web.json_response({"data": [{"title": "いまのタイトル", "game_name": "VALORANT"}]})

    async def search(request):
        return web.json_response({"data": [{"id": "1", "name": "Apex Legends Mobile"}, {"id": "2", "name": "Apex Legends"}]})

    app = web.Application()
    app.router.add_post("/token", token)
    app.router.add_get("/validate", validate)
    app.router.add_route("*", "/helix/channels", channels)
    app.router.add_get("/helix/search/categories", search)
    return app


def test_broadcaster_link_refresh_and_update(tmp_path):
    setup_db(tmp_path)

    async def main():
        calls = {}
        server = TestServer(fake_broadcaster(calls))
        await server.start_server()
        api = TN.TwitchAPI("cid", "secret", "")
        api.helix, api.token_url = str(server.make_url("/helix")), str(server.make_url("/token"))
        b = TN.BroadcasterAPI(api)
        b.validate_url = str(server.make_url("/validate"))
        try:
            try:
                await b.current(GID)
                assert False
            except TN.TwitchError as err:
                assert "連携" in str(err)
            try:
                await b.link(GID, "bad", "https://example.invalid/twitch/callback", 1, 100.0)
                assert False
            except TN.TwitchError:
                pass
            row = await b.link(GID, "good", "https://example.invalid/twitch/callback", 1, 100.0)
            assert row["user_id"] == "4242" and row["login"] == "test_streamer"
            # 期限切れ（100 秒 + 14000 秒は過去）→ 取り直してから呼ぶ
            info = await b.current(GID)
            assert info["title"] == "いまのタイトル" and calls["token"][-2:] == ["authorization_code", "refresh_token"]
            saved = await TN.get_broadcaster(GID)
            assert saved["access_token"] == "ua2" and saved["refresh_token"] == "r2"
            game = await b.find_category(GID, "apex legends")
            assert game["id"] == "2"  # 名前が完全に合うものを先に
            await b.update(GID, "新しいタイトル", game["id"])
            assert calls["patch"] == {"title": "新しいタイトル", "game_id": "2"}
            assert await TN.delete_broadcaster(GID) and await TN.get_broadcaster(GID) is None
            url = TN.authorize_url("cid", "https://example.invalid/twitch/callback", "s")
            assert "scope=channel%3Amanage%3Abroadcast" in url and "force_verify=true" in url
        finally:
            await api.close()
            await server.close()

    asyncio.run(main())
