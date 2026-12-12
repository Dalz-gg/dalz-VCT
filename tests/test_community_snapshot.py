"""VCT FAN サイトへ送るコミュニティのスナップショット（vctfan/community.py）。

サイトの web/lib/community/validate.ts の決まり（必須項目・上限・アバターのURL・見えない文字）に合っているかを確かめる。
公開リポジトリなので、IDや名前はすべて架空のもの。
"""
import asyncio
import datetime
import os
import sys
import types

from aiohttp import web
from aiohttp.test_utils import TestServer
import aiohttp

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import config
from economy.db import EconomyDB
from vctfan import community

NOW = datetime.datetime(2026, 12, 12, 3, 0, tzinfo=datetime.timezone.utc)
CDN = "https://cdn.discordapp.com/avatars/100001/abc.png?size=1024"


def fake_member(uid, name="テスト太郎", bot=False, avatar=CDN):
    return types.SimpleNamespace(id=uid, display_name=name, name="test_user", bot=bot,
                                 display_avatar=types.SimpleNamespace(url=avatar))


def fake_guild(members, gid=100000):
    return types.SimpleNamespace(id=gid, name="テスト​サーバー", icon=None, members=members)


def test_build_snapshot_matches_site_rules():
    members = [
        fake_member(100001, "  ふつう\nの名前‮ "),
        fake_member(100002, "​​", avatar="https://example.com/a.png"),  # 掃除すると空 → ユーザー名、アバターは送らない
        fake_member(100003, "ボット", bot=True),
    ]
    rows = {
        "100001": {"xp": 2500, "dp": 777, "wallet": 1, "messages": 12, "vc_seconds": 3600, "daily_streak": 4,
                   "last_daily_at": (NOW - datetime.timedelta(hours=3)).isoformat(), "title_item_id": 5},
        "100002": {"xp": 10, "dp": 50, "wallet": 0, "daily_streak": 9,
                   "last_daily_at": (NOW - datetime.timedelta(days=5)).isoformat()},
    }
    unlocked = {"100001": ["chat_1", "chat_1", "unknown_id", "night_owl"]}
    items = {5: {"id": 5, "kind": "title", "name": "テスト称号", "value": "テスト称号"}}
    preds = {"100001": {"total": 4, "correct": 3, "current_streak": 2, "best_streak": 3, "profit": -20}}

    body = community.build_snapshot(fake_guild(members), rows, unlocked, items, preds, NOW)
    assert body["guild"] == {"id": "100000", "name": "テストサーバー", "icon": None}
    assert body["generated_at"] == "2026-12-12T03:00:00Z"
    assert [m["discord_id"] for m in body["members"]] == ["100001", "100002"]  # ボットは除く・XPの多い順

    a, b = body["members"]
    assert a["name"] == "ふつう の名前" and a["avatar"] == CDN
    assert a["level"] == 6 and a["xp"] == 2500 and a["xp_in_level"] == 0 and a["xp_needed"] > 0
    assert a["dp"] == 777 and a["messages"] == 12 and a["vc_seconds"] == 3600
    assert a["daily_streak"] == 4 and a["title"] == "テスト称号"
    assert a["achievements"] == [{"id": "chat_1", "name": "はじめの一言", "category": "chat"},
                                 {"id": "night_owl", "name": "深夜の住人", "category": "secret"}]
    assert a["predictions"] == {"total": 4, "correct": 3, "current_streak": 2, "best_streak": 3, "profit": -20}

    assert b["name"] == "test_user" and b["avatar"] is None
    assert b["dp"] == 0  # 財布が無ければ 0
    assert b["daily_streak"] == 0  # 48時間を過ぎて途切れている
    assert b["title"] is None and b["achievements"] == []
    assert b["predictions"] == {"total": 0, "correct": 0, "current_streak": 0, "best_streak": 0, "profit": 0}


def test_build_snapshot_empty_and_size_limit(monkeypatch):
    assert community.build_snapshot(fake_guild([fake_member(100003, bot=True)]), {}, {}, {}, {}, NOW) is None
    monkeypatch.setattr(community, "BODY_BUDGET", 900)
    many = [fake_member(100010 + i) for i in range(20)]
    body = community.build_snapshot(fake_guild(many), {}, {}, {}, {}, NOW)
    assert 0 < len(body["members"]) < 20  # 大きすぎる分は省く


def test_collect_reads_db(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")

    async def run():
        await EconomyDB.create_wallet("100000", "100001")
        await EconomyDB.record_message("100000", "100001", 1000.0)
        await EconomyDB.unlock_achievement("100000", "100001", "wallet")
        await EconomyDB.record_message("100000", "199999", 1000.0)  # もうサーバーにいない人
        body = await community.collect(fake_guild([fake_member(100001)]))
        assert [m["discord_id"] for m in body["members"]] == ["100001"]
        m = body["members"][0]
        assert m["messages"] == 1 and m["dp"] > 0 and m["achievements"][0]["id"] == "wallet"

    asyncio.run(run())


def test_send_handles_ok_conflict_and_errors():
    seen = []

    async def handler(request):
        seen.append((request.headers["Authorization"], request.content_type, await request.json()))
        status = 409 if len(seen) > 1 else 200
        return web.json_response({"ok": status == 200}, status=status)

    async def run():
        app = web.Application()
        app.router.add_post(community.PATH, handler)
        body = community.build_snapshot(fake_guild([fake_member(100001)]), {}, {}, {}, {}, NOW)
        async with TestServer(app) as server, aiohttp.ClientSession() as session:
            base = str(server.make_url(""))
            assert (await community.send(session, base, "s" * 16, body, "test"))[0] is True
            ok, note = await community.send(session, base, "s" * 16, body, "test")
            assert not ok and "409" in note
        assert seen[0][0] == "Bearer " + "s" * 16 and seen[0][1] == "application/json"
        assert seen[0][2]["members"][0]["discord_id"] == "100001"
        async with aiohttp.ClientSession() as session:  # つながらない先でも例外にしない
            ok, note = await community.send(session, "http://127.0.0.1:9", "s" * 16, body, "test")
            assert not ok

    asyncio.run(run())
