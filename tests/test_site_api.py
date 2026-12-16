"""ファンサイト用のメンバーAPI（web/site_api.py）: 認証・本人の確認・ショップ・着せ替え・一言・デイリー・履歴。

公開リポジトリなので、IDや名前はすべて架空のもの（サーバー 100000、メンバー 100001 など）。
ダッシュボードと同じ aiohttp アプリに載せた状態で、テスト用のサーバーを立てて呼ぶ。
"""
import asyncio
import datetime
import os
import sys
import types

import pytest
from aiohttp.test_utils import TestClient, TestServer

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import config
from economy.db import EconomyDB
from web.server import Dashboard
from web.site_api import SITE_PREFIX

SECRET = "test-secret-0123456789"
GID, UID, OTHER, BOT_UID = "100000", "100001", "100002", "100003"


class FakeAsset:
    url = "https://cdn.discordapp.com/embed/avatars/0.png"

    def replace(self, **kw):
        return self

    async def read(self):
        from io import BytesIO
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", (8, 8), (200, 50, 50)).save(buf, "PNG")
        return buf.getvalue()


class FakeGuild:
    def __init__(self, gid):
        self.id = int(gid)
        self.name = "テストサーバー"
        self.icon = None
        self.members = []

    def get_member(self, uid):
        return next((m for m in self.members if m.id == uid), None)


def fake_member(guild, uid, bot=False, name="テスト太郎"):
    m = types.SimpleNamespace(id=int(uid), guild=guild, display_name=name, name="test_user", bot=bot,
                              display_avatar=FakeAsset(),
                              joined_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc))
    guild.members.append(m)
    return m


class FakeBot:
    def __init__(self, guild):
        self.guild = guild
        self.events = []

    def get_guild(self, gid):
        return self.guild if gid == self.guild.id else None

    def get_cog(self, name):
        return None

    def dispatch(self, name, *args):
        self.events.append((name, args))


def run(tmp_path, body, secret=SECRET):
    """テスト用のDB・サーバーを用意して body(client, bot) を実行する"""
    edb.DB_PATH = str(tmp_path / "economy.db")
    config.VALORANT_DB_PATH = str(tmp_path / "none.db")
    guild = FakeGuild(GID)
    fake_member(guild, UID)
    fake_member(guild, BOT_UID, bot=True, name="ボット")
    bot = FakeBot(guild)

    async def main():
        dashboard = Dashboard(bot, "http://localhost", "dummy", 0)
        dashboard.site.secret = secret
        async with TestClient(TestServer(dashboard.app)) as client:
            await body(client, bot)

    asyncio.run(main())


def headers(uid=UID, secret=SECRET):
    h = {"Authorization": f"Bearer {secret}"}
    if uid:
        h["X-Discord-User"] = uid
    return h


async def get(client, path, uid=UID, secret=SECRET, **params):
    res = await client.get(SITE_PREFIX + path, params={"guild_id": GID, **params}, headers=headers(uid, secret))
    return res.status, (await res.json() if res.content_type == "application/json" else await res.read())


async def post(client, path, body, uid=UID):
    res = await client.post(SITE_PREFIX + path, json={"guild_id": GID, **body}, headers=headers(uid))
    return res.status, await res.json()


# ==========================================
# 認証
# ==========================================
def test_auth_missing_wrong_and_disabled(tmp_path):
    async def body(client, bot):
        res = await client.get(SITE_PREFIX + "/health")
        assert res.status == 401 and (await res.json())["error"] == "unauthorized"
        status, data = await get(client, "/health", secret="wrong-secret-0123456789")
        assert status == 401 and data["error"] == "unauthorized"
        status, data = await get(client, "/health", uid=None)
        assert status == 200 and data["ok"] is True and data["bot"] == config.BRAND_NAME
        # ダッシュボードのログイン（Cookie）は要らない
        status, _ = await get(client, "/me")
        assert status == 200
        # ダッシュボード側のAPIは今までどおりログインが必要
        res = await client.get("/api/me")
        assert res.status == 401

    run(tmp_path, body)

    async def disabled(client, bot):
        status, data = await get(client, "/health", secret="short")
        assert status == 503 and data["error"] == "disabled"

    run(tmp_path, disabled, secret="short")  # 16文字未満は無効
    run(tmp_path, disabled, secret="")


def test_not_member_and_bad_request(tmp_path):
    async def body(client, bot):
        status, data = await get(client, "/me", uid=OTHER)
        assert status == 404 and data["error"] == "not_member"
        status, data = await get(client, "/me", uid=BOT_UID)
        assert status == 404 and data["error"] == "not_member"
        status, data = await get(client, "/me", uid=None)
        assert status == 400 and data["error"] == "bad_request"
        status, data = await get(client, "/me", guild_id="99999")
        assert status == 404 and data["error"] == "not_found"
        status, data = await get(client, "/me", guild_id="abc")
        assert status == 400 and data["error"] == "bad_request"

    run(tmp_path, body)


# ==========================================
# 自分のデータ
# ==========================================
def test_me(tmp_path):
    async def body(client, bot):
        await EconomyDB.record_message(GID, UID, 1000.0)
        await EconomyDB.set_bio(GID, UID, "よろしく")
        status, data = await get(client, "/me")
        assert status == 200
        m = data["member"]
        assert m["discord_id"] == UID and m["wallet"] is True and m["dp"] >= config.START_BONUS
        assert m["messages"] == 1 and m["level"] == 1 and m["xp_needed"] > 0 and m["bio"] == "よろしく"
        assert m["daily_claimed_today"] is False and m["daily_next_at"] is None
        assert m["equipped"] == {"background": None, "font": None, "title": None, "color": None}
        assert m["joined_at"] == "2026-01-01T00:00:00Z"
        assert data["guild"] == {"id": GID, "name": "テストサーバー", "icon": None}
        secret = next(a for a in data["achievements"] if a["id"] == "night_owl")
        assert secret["name"] == "？？？" and secret["description"] == secret["hint"] and not secret["unlocked"]
        chat = next(a for a in data["achievements"] if a["id"] == "chat_100")
        assert chat["progress"] == 1 and chat["goal"] == 100
        assert {c["key"] for c in data["categories"]} >= {"chat", "secret"}
        assert data["predictions"]["total"] == 0 and data["predictions"]["rank_accuracy"] is None
        assert data["active_picks"] == []

    run(tmp_path, body)


# ==========================================
# ショップ・購入
# ==========================================
async def add_items():
    title = await EconomyDB.add_item(GID, "title", "テスト称号", 300, "説明", value="テスト称号")
    color = await EconomyDB.add_item(GID, "color", "テスト色", 99999, value="#112233")
    hidden = await EconomyDB.add_item(GID, "title", "販売停止", 10, value="販売停止")
    await EconomyDB.update_item(GID, hidden, active=0)
    return title, color, hidden


def test_shop_list(tmp_path):
    async def body(client, bot):
        title, color, hidden = await add_items()
        status, data = await get(client, "/shop")
        assert status == 200 and data["wallet"] is True and data["dp"] == config.START_BONUS  # 初めてでも初期FPあり
        assert data["kinds"]["title"] == "称号"
        ids = [i["id"] for i in data["items"]]
        assert title in ids and color in ids and hidden not in ids  # 販売中のものだけ
        item = next(i for i in data["items"] if i["id"] == color)
        assert item["value"] == "#112233" and item["has_thumb"] is False and item["owned"] is False

    run(tmp_path, body)


def test_buy(tmp_path):
    async def body(client, bot):
        title, color, hidden = await add_items()
        status, data = await post(client, "/shop/buy", {"item_id": title})  # 財布の作成なしで買える
        assert status == 200 and data["ok"] and data["item"]["owned"] is True
        assert data["dp"] == config.START_BONUS - 300
        # Discord で買ったときと同じ記録（FP履歴・実績の判定）
        assert await EconomyDB.count_ledger(GID, UID, f"purchase:{title}") == 1
        assert ("economy_activity", (bot.guild.get_member(int(UID)), None, True)) in bot.events

        status, data = await post(client, "/shop/buy", {"item_id": title})
        assert status == 409 and data["error"] == "already_owned"
        status, data = await post(client, "/shop/buy", {"item_id": color})
        assert status == 409 and data["error"] == "not_enough"
        status, data = await post(client, "/shop/buy", {"item_id": hidden})
        assert status == 409 and data["error"] == "inactive"
        status, data = await post(client, "/shop/buy", {"item_id": 9999})
        assert status == 404 and data["error"] == "not_found"
        status, data = await post(client, "/shop/buy", {"item_id": "x"})
        assert status == 400 and data["error"] == "bad_request"

    run(tmp_path, body)


# ==========================================
# 着せ替え・一言
# ==========================================
def test_equip_and_unequip(tmp_path):
    async def body(client, bot):
        title, color, _ = await add_items()
        status, data = await post(client, "/me/equip", {"kind": "title", "item_id": title})
        assert status == 409 and data["error"] == "not_owned"

        await EconomyDB.give_item(GID, UID, title)
        status, data = await post(client, "/me/equip", {"kind": "color", "item_id": title})
        assert status == 400  # 種類が違う
        status, data = await post(client, "/me/equip", {"kind": "title", "item_id": title})
        assert status == 200 and data["equipped"]["title"] == title
        assert any(name == "profile_updated" for name, _ in bot.events)

        status, data = await get(client, "/me")
        assert data["member"]["title"] == "テスト称号"
        status, data = await get(client, "/me/inventory")
        assert status == 200 and data["equipped"]["title"] == title
        assert data["items"][0]["id"] == title and data["items"][0]["equipped"] is True and data["items"][0]["acquired_at"].endswith("Z")

        status, data = await post(client, "/me/equip", {"kind": "title", "item_id": None})
        assert status == 200 and data["equipped"]["title"] is None

    run(tmp_path, body)


def test_bio(tmp_path):
    async def body(client, bot):
        status, data = await post(client, "/me/bio", {"bio": "  はじめまして  "})
        assert status == 200 and data["bio"] == "はじめまして"
        assert (await EconomyDB.get_member(GID, UID))["bio"] == "はじめまして"
        status, data = await post(client, "/me/bio", {"bio": "あ" * 61})
        assert status == 400 and data["error"] == "bad_request"
        status, data = await post(client, "/me/bio", {"bio": None})
        assert status == 200 and data["bio"] is None

    run(tmp_path, body)


# ==========================================
# デイリー・履歴
# ==========================================
def test_daily(tmp_path):
    async def body(client, bot):
        status, data = await post(client, "/me/daily", {})
        assert status == 200 and data["ok"] and data["streak"] == 1
        assert config.DAILY_XP_RANGE[0] <= data["xp"] <= config.DAILY_XP_RANGE[1] and data["dp"] == config.DAILY_DP
        assert await EconomyDB.count_ledger(GID, UID, "daily") == 1

        status, data = await post(client, "/me/daily", {})
        assert status == 409 and data["error"] == "already_claimed" and data["next_at"].endswith("Z")
        status, data = await get(client, "/me")
        assert data["member"]["daily_claimed_today"] is True and data["member"]["daily_streak"] == 1
        assert data["member"]["daily_next_at"].endswith("Z")

    run(tmp_path, body)


def test_history(tmp_path):
    async def body(client, bot):
        title, _, _ = await add_items()
        await EconomyDB.record_message(GID, UID, 1000.0)
        await EconomyDB.record_vc_seconds(GID, {UID: 300})  # 5分 = XP 5、FP 1回
        await EconomyDB.record_emojis(GID, UID, [("😂", "", False), ("c:111111111111111111", "pog", False)], "messages")
        await EconomyDB.record_emojis(GID, UID, [("😂", "", False)], "reactions")
        await post(client, "/shop/buy", {"item_id": title})
        await EconomyDB.unlock_achievement(GID, UID, "chat_1")

        status, data = await get(client, "/me/history", days=7)
        assert status == 200
        assert len(data["daily"]) == 7 and data["daily"][-1]["date"] == edb.jst_date()
        today = data["daily"][-1]
        assert today["messages"] == 1 and today["vc_seconds"] == 300
        assert today["xp"] == config.XP_PER_MESSAGE + 5 * config.XP_PER_VC_MINUTE
        # チャット + VC のFP（初期FP・購入の支出は数えない）
        assert today["dp"] == config.DP_PER_MESSAGE + config.DP_PER_VC_MINUTES[0]
        reasons = [r["reason"] for r in data["ledger"]]
        assert reasons[0] == "purchase" and "start_bonus" in reasons and "message" not in reasons
        assert data["ledger"][0]["label"] == "購入「テスト称号」"
        types_ = {e["type"] for e in data["events"]}
        assert {"achievement", "item"} <= types_
        # 絵文字の記録
        assert today["emojis"] == 3
        em = data["emojis"]
        assert em["total"] == 3 and em["messages"] == 2 and em["reactions"] == 1 and em["kinds"] == 2
        assert em["top"][0]["char"] == "😂" and em["top"][0]["count"] == 2 and em["top"][0]["trend"][-1] == 2
        assert em["top"][1]["kind"] == "custom" and em["top"][1]["name"] == "pog" and em["top"][1]["url"].startswith("https://cdn.discordapp.com/emojis/111111111111111111.png")

    run(tmp_path, body)


@pytest.mark.skipif(not os.path.exists(config.DEFAULT_FONT_PATH), reason="data/font.ttf が無い環境ではカードを描けない")
def test_card_png(tmp_path):
    async def body(client, bot):
        title, _, _ = await add_items()
        status, data = await get(client, "/me/card.png")
        assert status == 200 and data[:8] == b"\x89PNG\r\n\x1a\n"
        status, data = await get(client, "/me/card.png", try_kind="title", try_item=str(title))
        assert status == 200 and data[:4] == b"\x89PNG"
        status, data = await get(client, "/me/card.png", try_kind="color", try_item=str(title))
        assert status == 400

    run(tmp_path, body)


# ==========================================
# 公開プロフィール用（ほかのメンバーのカード・実績の一覧）
# ==========================================
def test_catalog(tmp_path):
    from economy.achievements import ACHIEVEMENTS, CATEGORIES

    async def body(client, bot):
        status, data = await get(client, "/achievements", uid=None)
        assert status == 200
        assert [c["key"] for c in data["categories"]] == [c.key for c in CATEGORIES]
        assert len(data["achievements"]) == len(ACHIEVEMENTS)
        by_id = {a["id"]: a for a in data["achievements"]}
        for a in ACHIEVEMENTS:
            got = by_id[a.id]
            assert got["category"] == a.category and got["secret"] == a.secret
            if a.secret:  # シークレットは名前を伏せる
                assert got["name"] == "？？？" and got["description"] == a.hint
            else:
                assert got["name"] == a.name and got["description"] == a.desc
        # 秘密が違えば読めない
        status, data = await get(client, "/achievements", uid=None, secret="wrong-secret-0123456789")
        assert status == 401

    run(tmp_path, body)


def test_member_card_errors(tmp_path):
    async def body(client, bot):
        status, data = await get(client, f"/members/{OTHER}/card.png", uid=None)
        assert status == 404 and data["error"] == "not_member"
        status, data = await get(client, f"/members/{BOT_UID}/card.png", uid=None)
        assert status == 404 and data["error"] == "not_member"
        status, data = await get(client, "/members/abc/card.png", uid=None)
        assert status == 400 and data["error"] == "bad_request"
        status, data = await get(client, f"/members/{UID}/card.png", uid=None, guild_id="99999")
        assert status == 404 and data["error"] == "not_found"
        status, data = await get(client, f"/members/{UID}/card.png", uid=None, secret="wrong-secret-0123456789")
        assert status == 401

    run(tmp_path, body)


@pytest.mark.skipif(not os.path.exists(config.DEFAULT_FONT_PATH), reason="data/font.ttf が無い環境ではカードを描けない")
def test_member_card_png(tmp_path):
    async def body(client, bot):
        # X-Discord-User なし（サイトはサーバー側で公開設定を確かめてから呼ぶ）
        status, data = await get(client, f"/members/{UID}/card.png", uid=None)
        assert status == 200 and data[:8] == b"\x89PNG\r\n\x1a\n"

    run(tmp_path, body)
