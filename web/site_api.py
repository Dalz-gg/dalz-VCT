"""VCT FAN サイト用のメンバーAPI（/api/site/v1/...）。

ファンサイト（Next.js）がサーバー側からだけ呼ぶ。サイトは Discord でログインした本人のIDを
X-Discord-User ヘッダーに入れ、.env の SITE_API_SECRET を Bearer で送る（秘密を知っているのはサイトだけなので、
BOTはそのIDを信じる）。ダッシュボードと同じ aiohttp サーバー・同じポートに sub-app として載せる。

公開プロフィール用の /members/{id}/card.png と /achievements（実績の一覧）は X-Discord-User を使わない。
ほかのメンバーのカードを見せてよいか（サイトの「ランキングに表示する」）はサイト側が確かめてから呼ぶ。

購入・着せ替え・一言・デイリーは economy/member_actions.py を通し、Discord のコマンドと同じ記録になるようにする。
ブラックジャック（/games/blackjack）は economy/blackjack.py を通し、Discord の /blackjack と同じゲーム・同じFPの記録になる。
返事は JSON。エラーは {"error": コード, "message": 日本語の説明}。
"""
import asyncio
import datetime
import hmac
import json
import os
import re
import traceback

from aiohttp import web

from economy import achievements as ach_mod
from economy import activity, config, member_actions
from economy.blackjack import MAX_BET, MIN_BET, Blackjack, BlackjackError
from economy import predictions as P
from economy.achievements import ACHIEVEMENT_MAP, ACHIEVEMENTS, CATEGORIES
from economy.db import EQUIP_COLUMNS, EconomyDB, get_level_progress, jst_date
from economy.emoji_art import ICON_VERSION
from economy.profile import build_profile_card
from economy.shop_admin import render_thumb

SITE_PREFIX = "/api/site/v1"
SECRET_MIN_LENGTH = 16
SNOWFLAKE = re.compile(r"^[0-9]{5,25}$")
HISTORY_DAYS = (1, 365)  # history の days に指定できる範囲
EMOJI_TOP = 12  # マイデータに出す「よく使う絵文字」の数
LEDGER_LIMIT = 100
EVENT_LIMIT = 100
THUMB_KINDS = ("background", "font")



def emoji_summary(dates: list[str], rows: list[dict]) -> dict:
    """絵文字の記録をマイデータ用にまとめる: 合計・メッセージ/リアクションの内訳・よく使う絵文字（日ごとの推移つき）"""
    index = {d: i for i, d in enumerate(dates)}
    by_date: dict[str, int] = {}
    per: dict[str, dict] = {}
    for r in rows:
        if r["date"] not in index:
            continue
        n = r["messages"] + r["reactions"]
        by_date[r["date"]] = by_date.get(r["date"], 0) + n
        e = per.get(r["emoji"])
        if not e:
            e = per[r["emoji"]] = {**activity.emoji_json(r["emoji"], r["name"], bool(r["animated"])),
                                   "count": 0, "messages": 0, "reactions": 0, "trend": [0] * len(dates)}
        elif r["name"]:
            e["name"] = r["name"]  # 日付の古い順なので、最後に使ったときの名前になる
        e["count"] += n
        e["messages"] += r["messages"]
        e["reactions"] += r["reactions"]
        e["trend"][index[r["date"]]] += n
    top = sorted(per.values(), key=lambda e: (-e["count"], -e["messages"], e["key"]))
    return {
        "total": sum(e["count"] for e in per.values()),
        "messages": sum(e["messages"] for e in per.values()),
        "reactions": sum(e["reactions"] for e in per.values()),
        "kinds": len(per),
        "top": top[:EMOJI_TOP],
        "by_date": by_date,
    }

class SiteError(Exception):
    """サイトに返すエラー（status, コード, 日本語の説明）"""

    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


def _json(data: dict, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False),
                             headers={"Cache-Control": "no-store"})


def iso_z(value) -> str | None:
    """日時を ISO8601（UTC・末尾 Z）に。DBの文字列・datetime・unix 秒を受け付ける"""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        dt = datetime.datetime.fromtimestamp(value, datetime.timezone.utc)
    elif isinstance(value, str):
        try:
            dt = datetime.datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        dt = value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def item_value(item: dict) -> str | None:
    """称号はカードに出る文字、テーマカラーは #RRGGBB。ほかは None"""
    if item["kind"] == "title":
        return item["value"] or item["name"]
    if item["kind"] == "color":
        return item["value"]
    return None


def has_thumb(item: dict) -> bool:
    path = item.get("asset_path")
    return item["kind"] in THUMB_KINDS and bool(path) and os.path.exists(path)


def shop_item_json(item: dict, owned: set, equipped: dict) -> dict:
    return {
        "id": item["id"], "kind": item["kind"], "name": item["name"], "description": item["description"] or "",
        "price": item["price"], "value": item_value(item), "has_thumb": has_thumb(item),
        "owned": item["id"] in owned, "equipped": equipped.get(item["kind"]) == item["id"],
    }


def equipped_json(stats: dict) -> dict:
    return {kind: stats.get(column) for kind, column in EQUIP_COLUMNS.items()}


def _int(value, name: str) -> int:
    if isinstance(value, bool):
        raise SiteError(400, "bad_request", f"{name} は数字で指定してください。")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise SiteError(400, "bad_request", f"{name} は数字で指定してください。")


async def _rank_register_url(guild):
    from economy import settings
    return await settings.channel_link(guild, "rank_register_channel")


class SiteAPI:
    def __init__(self, bot, secret: str = None):
        self.bot = bot
        # 起動時の .env の値（テストでは直接渡す）
        self.secret = (os.getenv("SITE_API_SECRET", "") if secret is None else secret).strip()
        self.thumb_cache = {}  # (商品ID, 更新時刻) → サムネイルのPNG
        app = web.Application(middlewares=[self.guard])
        app.add_routes([
            web.get("/health", self.health),
            web.get("/me", self.me),
            web.get("/me/card.png", self.card),
            web.get("/members/{uid}/card.png", self.member_card),
            web.get("/achievements", self.catalog),
            web.get("/me/inventory", self.inventory),
            web.get("/me/history", self.history),
            web.post("/me/equip", self.equip),
            web.post("/me/bio", self.bio),
            web.post("/me/daily", self.daily),
            web.get("/shop", self.shop),
            web.get("/shop/items/{iid}/thumb.png", self.thumb),
            web.post("/shop/buy", self.buy),
            web.get("/games/blackjack", self.blackjack),
            web.post("/games/blackjack/start", self.blackjack_start),
            web.post("/games/blackjack/action", self.blackjack_action),
            web.get("/recruits", self.recruits),
            web.post("/recruits/join", self.recruit_join),
        ])
        self.app = app

    @property
    def enabled(self) -> bool:
        return len(self.secret) >= SECRET_MIN_LENGTH

    # ==========================================
    # 認証・エラーの形
    # ==========================================
    @web.middleware
    async def guard(self, request: web.Request, handler):
        try:
            if not self.enabled:
                raise SiteError(503, "disabled", "BOTの .env に SITE_API_SECRET（16文字以上）が設定されていません。")
            scheme, _, token = request.headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), self.secret.encode()):
                raise SiteError(401, "unauthorized", "認証に失敗しました。")
            return await handler(request)
        except SiteError as err:
            return _json({"error": err.code, "message": err.message, **err.extra}, err.status)
        except web.HTTPException as err:
            if err.status == 404:
                return _json({"error": "not_found", "message": "見つかりません。"}, 404)
            return _json({"error": "bad_request", "message": err.reason or "不正なリクエストです。"}, err.status)
        except Exception:  # BOT本体は止めず、サイトには 500 だけ返す
            traceback.print_exc()
            return _json({"error": "internal", "message": "BOTでエラーが発生しました。"}, 500)

    async def _body(self, request) -> dict:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            raise SiteError(400, "bad_request", "本文は JSON で送ってください。")
        if not isinstance(body, dict):
            raise SiteError(400, "bad_request", "本文は JSON のオブジェクトで送ってください。")
        return body

    def _context(self, request, body: dict = None, need_member: bool = True):
        """(サーバー, 本人)。本人は X-Discord-User のID（need_member=False なら None のことがある）"""
        raw = body.get("guild_id") if body is not None and "guild_id" in body else request.query.get("guild_id")
        gid = str(raw).strip() if raw is not None and not isinstance(raw, bool) else ""
        if not SNOWFLAKE.match(gid):
            raise SiteError(400, "bad_request", "guild_id を指定してください。")
        guild = self.bot.get_guild(int(gid))
        if not guild:
            raise SiteError(404, "not_found", "BOTはこのサーバーに参加していません。")
        uid = request.headers.get("X-Discord-User", "").strip()
        if not uid and not need_member:
            return guild, None
        if not SNOWFLAKE.match(uid):
            raise SiteError(400, "bad_request", "X-Discord-User に Discord のユーザーIDを指定してください。")
        member = guild.get_member(int(uid))
        if not member or member.bot:
            raise SiteError(404, "not_member", "このサーバーのメンバーではありません。")
        return guild, member

    # ==========================================
    # 状態の確認
    # ==========================================
    async def health(self, request):
        return _json({"ok": True, "bot": config.BRAND_NAME, "icon_version": ICON_VERSION})

    # ==========================================
    # 自分のデータ
    # ==========================================
    async def me(self, request):
        guild, member = self._context(request)
        gid, uid = guild.id, member.id
        stats = await EconomyDB.get_member(gid, uid)
        level, xp_in, needed, _ = get_level_progress(stats["xp"])
        daily = member_actions.daily_state(stats)
        title_item = await EconomyDB.get_item(gid, stats.get(EQUIP_COLUMNS["title"]))
        unlocked = await EconomyDB.get_unlocked(gid, uid)
        metrics = await ach_mod.collect_metrics(member)

        achievements = []
        for a in ACHIEVEMENTS:
            done = a.id in unlocked
            current, goal = ach_mod.progress_of(a, metrics, unlocked)
            hidden = a.secret and not done  # 未解除のシークレット実績は名前を伏せ、説明の代わりにヒントを出す
            achievements.append({
                "id": a.id, "name": "？？？" if hidden else a.name, "description": a.hint if hidden else a.desc,
                "category": a.category, "unlocked": done, "unlocked_at": iso_z(unlocked.get(a.id)),
                "progress": goal if done else current, "goal": goal,
                "reward_dp": a.reward_dp, "reward_xp": a.reward_xp, "reward_title": a.reward_title,
                "secret": a.secret, "hint": a.hint if a.secret else None,
            })

        pstats = await P.user_stats(gid, uid)
        rank_accuracy = None
        if pstats["total"] >= P.MIN_PICKS_FOR_ACCURACY:
            ranked = [u for u, _ in P.rank(await P.prediction_stats(gid), "accuracy") if u.isdigit() and guild.get_member(int(u))]
            rank_accuracy = ranked.index(str(uid)) + 1 if str(uid) in ranked else None
        picks = await P.user_active_picks(gid, uid)

        return _json({
            "guild": {"id": str(gid), "name": guild.name, "icon": guild.icon.url if guild.icon else None},
            "member": {
                "discord_id": str(uid), "name": member.display_name, "avatar": member.display_avatar.url,
                "level": level, "xp": stats["xp"], "xp_in_level": xp_in, "xp_needed": needed,
                "wallet": True, "dp": stats["dp"],  # wallet は財布の廃止後も互換のため常に true
                "messages": stats["messages"], "reactions": stats["reactions"], "vc_seconds": stats["vc_seconds"],
                "daily_streak": daily["streak"], "daily_claimed_today": not daily["claimable"],
                "daily_next_at": iso_z(daily["next_at"]),
                "title": item_value(title_item) if title_item else None, "bio": stats["bio"],
                "equipped": equipped_json(stats),
                "joined_at": iso_z(member.joined_at),
            },
            "achievements": achievements,
            "categories": [{"key": c.key, "name": c.name, "color": c.color} for c in CATEGORIES],
            "predictions": {**{k: pstats[k] for k in ("total", "correct", "current_streak", "best_streak", "profit")},
                            "rank_accuracy": rank_accuracy},
            "active_picks": [{
                "id": p["id"], "title": p["title"], "choice_name": p["option1"] if p["choice"] == 1 else p["option2"],
                "bet": p["bet"], "closes_at": iso_z(p["closes_at"]),
            } for p in picks],
        })

    async def card(self, request):
        """プロフィールカード。try_kind / try_item で、その商品を着けた試着画像（保存はしない）"""
        guild, member = self._context(request)
        kind, raw = request.query.get("try_kind"), request.query.get("try_item")
        preview = None
        if kind or raw:
            if kind not in config.ITEM_KINDS:
                raise SiteError(400, "bad_request", "try_kind は background / font / title / color のどれかです。")
            if raw in (None, "", "none", "default"):
                preview = {kind: None}  # デフォルトに戻した見た目
            else:
                item = await EconomyDB.get_item(guild.id, _int(raw, "try_item"))
                if not item:
                    raise SiteError(404, "not_found", "商品が見つかりません。")
                if item["kind"] != kind:
                    raise SiteError(400, "bad_request", "try_kind と商品の種類が違います。")
                preview = {kind: item}
        image = await build_profile_card(member, preview=preview)
        return web.Response(body=image.getvalue(), content_type="image/png", headers={"Cache-Control": "no-store"})

    # ==========================================
    # 公開プロフィール（サイトが「ランキングに表示する」を確かめてから呼ぶ）
    # ==========================================
    async def member_card(self, request):
        """ほかのメンバーのプロフィールカード（試着なし）。公開してよいかの判断はサイト側が行う"""
        guild, _ = self._context(request, need_member=False)
        uid = request.match_info.get("uid", "")
        if not SNOWFLAKE.match(uid):
            raise SiteError(400, "bad_request", "メンバーのIDが正しくありません。")
        member = guild.get_member(int(uid))
        if not member or member.bot:
            raise SiteError(404, "not_member", "このサーバーのメンバーではありません。")
        image = await build_profile_card(member)
        return web.Response(body=image.getvalue(), content_type="image/png", headers={"Cache-Control": "no-store"})

    async def catalog(self, request):
        """実績の一覧（カテゴリーと実績。メンバーごとの解除状況は含まない）。シークレットは名前を伏せ、ヒントを出す"""
        return _json({
            "categories": [{"key": c.key, "name": c.name, "color": c.color} for c in CATEGORIES],
            "achievements": [{
                "id": a.id, "name": "？？？" if a.secret else a.name, "description": a.hint if a.secret else a.desc,
                "category": a.category, "secret": a.secret,
            } for a in ACHIEVEMENTS],
        })

    async def inventory(self, request):
        guild, member = self._context(request)
        stats = await EconomyDB.get_member(guild.id, member.id)
        all_items = {i["id"]: i for i in await EconomyDB.list_items(guild.id, active_only=False)}
        rows = [r for r in await EconomyDB.get_inventory(guild.id, member.id) if r["item_id"] in all_items]
        owned = {r["item_id"] for r in rows}
        equipped = equipped_json(stats)
        return _json({
            "equipped": equipped,
            "items": [{**shop_item_json(all_items[r["item_id"]], owned, equipped), "acquired_at": iso_z(r["acquired_at"])} for r in rows],
        })

    async def equip(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        kind = body.get("kind")
        if kind not in EQUIP_COLUMNS:
            raise SiteError(400, "bad_request", "kind は background / font / title / color のどれかです。")
        item_id = body.get("item_id")
        if item_id is not None:
            item_id = _int(item_id, "item_id")
            if item_id not in await EconomyDB.owned_item_ids(guild.id, member.id):
                raise SiteError(409, "not_owned", "このアイテムを所持していません。")
            item = await EconomyDB.get_item(guild.id, item_id)
            if not item or item["kind"] != kind:
                raise SiteError(400, "bad_request", "kind とアイテムの種類が違います。")
        await member_actions.equip(self.bot, member, kind, item_id)
        stats = await EconomyDB.get_member(guild.id, member.id)
        return _json({"ok": True, "equipped": equipped_json(stats)})

    async def bio(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        raw = body.get("bio")
        if raw is not None and not isinstance(raw, str):
            raise SiteError(400, "bad_request", "bio は文字列か null で指定してください。")
        bio = member_actions.normalize_bio(raw)
        if bio and len(bio) > member_actions.BIO_MAX:
            raise SiteError(400, "bad_request", f"一言は{member_actions.BIO_MAX}文字までです。")
        await member_actions.set_bio(self.bot, member, bio)
        return _json({"ok": True, "bio": bio})

    async def daily(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        # /daily と同じ処理。サイトには返事の埋め込みが無いので、レベルアップ通知は設定どおりに送る
        result = await member_actions.claim_daily(self.bot, member, announce_level_up=True)
        if not result.claimed:
            next_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=result.wait_seconds)
            raise SiteError(409, "already_claimed", f"まだ受け取れません。あと {member_actions.wait_text(result.wait_seconds)} で受け取れます。",
                            next_at=iso_z(next_at))
        parts = [f"+{result.xp} XP"] + ([f"+{result.dp:,} FP"] if result.dp else [])
        message = f"デイリー報酬を受け取りました！ {' / '.join(parts)}（連続{result.streak}日目）"
        level_up = {"level": result.level_up.new_level} if result.level_up else None
        if level_up:
            message += f" Lv.{level_up['level']} にアップ！"
        return _json({"ok": True, "xp": result.xp, "dp": result.dp, "streak": result.streak, "level_up": level_up, "message": message})

    # ==========================================
    # ブラックジャック
    # ==========================================
    async def _blackjack_reply(self, guild, member, game, balance):
        if game and game["status"] == "finished":
            self.bot.dispatch("economy_activity", member, None, True)
        summary = await Blackjack.summary(guild.id, member.id)
        return _json({"ok": True, "game": game, "balance": balance, "limits": {"min": MIN_BET, "max": MAX_BET}, "summary": summary})

    @staticmethod
    def _blackjack_error(err: BlackjackError):
        status = 400 if err.code in ("bad_bet",) else 409
        return SiteError(status, err.code, err.message)

    async def blackjack(self, request):
        guild, member = self._context(request)
        game, balance = await Blackjack.current(guild.id, member.id)
        return await self._blackjack_reply(guild, member, game, balance)

    async def blackjack_start(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        bet = body.get("bet")
        if not isinstance(bet, int) or isinstance(bet, bool):
            raise SiteError(400, "bad_bet", "bet は整数で指定してください。")
        try:
            game = await Blackjack.start(guild.id, member.id, bet, source="site")
        except BlackjackError as err:
            raise self._blackjack_error(err)
        stats = await EconomyDB.get_member(guild.id, member.id)
        return await self._blackjack_reply(guild, member, game, stats["dp"])

    async def blackjack_action(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        game_id, action = body.get("game_id"), body.get("action")
        if not isinstance(game_id, str) or not re.fullmatch(r"[0-9a-f]{16}", game_id):
            raise SiteError(400, "bad_request", "game_id を指定してください。")
        try:
            game = await Blackjack.act(guild.id, member.id, game_id, action)
        except BlackjackError as err:
            raise self._blackjack_error(err)
        stats = await EconomyDB.get_member(guild.id, member.id)
        return await self._blackjack_reply(guild, member, game, stats["dp"])

    async def history(self, request):
        guild, member = self._context(request)
        gid, uid = guild.id, member.id
        try:
            days = int(request.query.get("days", 30))
        except ValueError:
            raise SiteError(400, "bad_request", "days は数字で指定してください。")
        days = max(HISTORY_DAYS[0], min(HISTORY_DAYS[1], days))

        all_items = {i["id"]: i for i in await EconomyDB.list_items(gid, active_only=False)}
        ledger = await EconomyDB.get_ledger(gid, uid, limit=500)  # チャット・VCなどの細かい加算は除いてある

        # 日別（JST）。記録がない日は 0 で埋め、古い順に並べる
        today = datetime.datetime.now(datetime.timezone.utc)
        dates = [jst_date(today - datetime.timedelta(days=n)) for n in range(days - 1, -1, -1)]
        rows = {r["date"]: r for r in await EconomyDB.get_daily_activity(gid, uid, dates[0])}
        daily = [{"date": d, **{k: (rows[d][k] if d in rows else 0) for k in ("messages", "vc_seconds", "xp", "dp")}} for d in dates]
        emojis = emoji_summary(dates, await EconomyDB.get_emoji_activity(gid, uid, dates[0]))
        for d in daily:
            d["emojis"] = emojis["by_date"].get(d["date"], 0)

        # 出来事: 実績の解除・アイテムの入手・レベルアップ（レベルアップ報酬の記録から）
        events = [{"at": iso_z(at), "type": "achievement", "label": f"実績「{ACHIEVEMENT_MAP[a].name}」を解除"}
                  for a, at in (await EconomyDB.get_unlocked(gid, uid)).items() if a in ACHIEVEMENT_MAP]
        events += [{"at": iso_z(r["acquired_at"]), "type": "item", "label": f"アイテム「{r['name']}」を入手"}
                   for r in await EconomyDB.get_inventory(gid, uid) if r["name"]]
        events += [{"at": iso_z(r["created_at"]), "type": "level", "label": f"Lv.{r['reason'].partition(':')[2]} に到達"}
                   for r in ledger if r["reason"].startswith("level_up:")]
        events.sort(key=lambda ev: ev["at"] or "", reverse=True)

        return _json({
            "ledger": [{"at": iso_z(r["created_at"]), "amount": r["amount"], "reason": r["reason"].partition(":")[0],
                        "label": member_actions.ledger_label(r["reason"], all_items)} for r in ledger[:LEDGER_LIMIT]],
            "daily": daily,
            "emojis": {k: v for k, v in emojis.items() if k != "by_date"},
            "events": events[:EVENT_LIMIT],
        })

    # ==========================================
    # ショップ
    # ==========================================
    async def shop(self, request):
        guild, member = self._context(request)
        stats = await EconomyDB.get_member(guild.id, member.id)
        owned = await EconomyDB.owned_item_ids(guild.id, member.id)
        equipped = equipped_json(stats)
        items = await EconomyDB.list_items(guild.id, active_only=True)
        return _json({
            "wallet": True, "dp": stats["dp"],
            "kinds": dict(config.ITEM_KINDS),
            "items": [shop_item_json(i, owned, equipped) for i in items],
        })

    async def thumb(self, request):
        """背景・フォントのサムネイル（本人の情報は使わないので X-Discord-User は無くてもよい）"""
        guild, _ = self._context(request, need_member=False)
        item = await EconomyDB.get_item(guild.id, _int(request.match_info["iid"], "id"))
        if not item or not has_thumb(item):
            raise SiteError(404, "not_found", "サムネイルがありません。")
        key = (item["id"], os.path.getmtime(item["asset_path"]))
        if key not in self.thumb_cache:
            self.thumb_cache[key] = await asyncio.to_thread(render_thumb, item["kind"], item["asset_path"])
        return web.Response(body=self.thumb_cache[key], content_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    # ==========================================
    # ランク募集（cogs/valo.py と同じ募集。サイトから見る・参加する）
    # ==========================================
    def _recruit_cog(self):
        cog = self.bot.get_cog("RankRecruit")
        if cog is None:
            raise SiteError(503, "recruit_off", "ランク募集の機能が動いていません。")
        return cog

    async def recruits(self, request):
        """募集中の一覧。X-Discord-User（メンバー）があるときだけ名前・アイコン・自分が参加中かを入れる"""
        guild, member = self._context(request, need_member=False)
        cog = self._recruit_cog()
        items = [cog.recruit_json(guild, mid, data, ch, viewer=member) for mid, data, ch in cog.open_recruits(guild)]
        return _json({"recruits": items, "register_url": await _rank_register_url(guild)})

    async def recruit_join(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        cog = self._recruit_cog()
        from cogs.valo import RecruitError, lookup_rank
        msg_id = _int(body.get("recruit_id"), "recruit_id")
        found = next(((mid, d, ch) for mid, d, ch in cog.open_recruits(guild) if mid == msg_id), None)
        if not found:
            raise SiteError(409, "closed", "この募集はすでに終了しています。")
        try:
            data = await cog.add_participant(msg_id, member, await lookup_rank(guild, member))
        except RecruitError as err:
            if err.code != "already_joined":
                raise SiteError(409, err.code, str(err), register_url=await _rank_register_url(guild))
            data = found[1]
        else:
            await cog.refresh_message(msg_id)
        return _json({"ok": True, "vc_url": data.get("vc_link") or None,
                      "recruit": cog.recruit_json(guild, msg_id, data, found[2], viewer=member)})

    async def buy(self, request):
        body = await self._body(request)
        guild, member = self._context(request, body)
        item_id = _int(body.get("item_id"), "item_id")
        result = await member_actions.purchase(self.bot, member, item_id)
        if not result.ok:
            if result.reason == "not_found":
                raise SiteError(404, "not_found", "商品が見つかりません。")
            raise SiteError(409, result.reason or "inactive", result.message)
        stats = await EconomyDB.get_member(guild.id, member.id)
        owned = await EconomyDB.owned_item_ids(guild.id, member.id)
        return _json({"ok": True, "message": f"「{result.item['name']}」を購入しました！", "dp": result.balance,
                      "item": shop_item_json(result.item, owned, equipped_json(stats))})
