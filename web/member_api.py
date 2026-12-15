"""ダッシュボードのマイページ用API（/api/my/...）。サーバー管理の権限が無いメンバーがログインしたときに使う。

中身は VCT FAN サイト用のAPI（web/site_api.py）と同じ処理を使う（同じ記録・同じFP・同じゲーム）。違うのは本人の決め方だけ:
- サイト用: SITE_API_SECRET と X-Discord-User ヘッダー
- マイページ用: ダッシュボードのログイン（Cookie。Dashboard.guard が request["user"] に入れる）
サーバーは guild_id（クエリか本文）で選ぶ。ほかのメンバーのカード（/members/{id}/card.png）は出さない。
機能の ON/OFF（economy/features.py）で OFF の機能は使えない。
"""
import traceback

from aiohttp import web

from economy import features
from economy import predictions as P
from economy.db import EconomyDB
from web.site_api import SNOWFLAKE, SiteAPI, SiteError, _json

MY_PREFIX = "/api/my"

# パス（MY_PREFIX より後ろ）の始まり → 必要な機能
PATH_FEATURES = (
    ("/shop", "shop"), ("/me/equip", "shop"), ("/me/inventory", "shop"),
    ("/games/blackjack", "blackjack"),
    ("/me/daily", "economy"), ("/me/ranks", "economy"), ("/me/history", "economy"), ("/me/bio", "economy"), ("/me/card.png", "economy"),
)


def feature_of_path(path: str) -> str | None:
    return next((f for prefix, f in PATH_FEATURES if path == prefix or path.startswith(prefix + "/")), None)


class MemberAPI(SiteAPI):
    def __init__(self, bot):
        super().__init__(bot, secret="")
        self.app.router.add_get("/me/ranks", self.ranks)

    async def ranks(self, request):
        """サーバーの中での順位（レベル・FP・予想的中率・最高連続的中）。載っていない項目は rank が null"""
        guild, member = self._context(request)
        gid, uid = guild.id, member.id
        stats = await EconomyDB.get_member(gid, uid)
        out = {}
        for key, column in (("level", "xp"), ("dp", "dp")):
            size = await EconomyDB.count_ranked(gid, column)
            out[key] = {"rank": await EconomyDB.get_rank(gid, uid, column) if stats[column] > 0 else None, "of": size}
        pstats = await P.prediction_stats(gid)
        for key, view in (("accuracy", "accuracy"), ("streak", "best_streak")):
            ranked = [u for u, _ in P.rank(pstats, view) if u.isdigit() and guild.get_member(int(u))]
            out[key] = {"rank": ranked.index(str(uid)) + 1 if str(uid) in ranked else None, "of": len(ranked)}
        return _json({"ranks": out, "min_picks": P.MIN_PICKS_FOR_ACCURACY})

    @web.middleware
    async def guard(self, request: web.Request, handler):
        try:
            user = request.get("user")  # Dashboard.guard がログインを確かめて入れている
            if not user:
                raise SiteError(401, "unauthorized", "ログインしてください。")
            path = request.path[len(MY_PREFIX):] if request.path.startswith(MY_PREFIX) else request.path
            if path.startswith("/members/") or path == "/health":
                raise SiteError(404, "not_found", "見つかりません。")
            feature = feature_of_path(path)
            if feature:
                gid = await self._guild_id(request)
                if gid and not await features.is_on(gid, feature):
                    raise SiteError(403, "feature_off", f"「{features.FEATURES[feature].label}」はこのサーバーでは使えません。")
            return await handler(request)
        except SiteError as err:
            return _json({"error": err.code, "message": err.message, **err.extra}, err.status)
        except web.HTTPException as err:
            if err.status == 404:
                return _json({"error": "not_found", "message": "見つかりません。"}, 404)
            return _json({"error": "bad_request", "message": err.reason or "不正なリクエストです。"}, err.status)
        except Exception:
            traceback.print_exc()
            return _json({"error": "internal", "message": "BOTでエラーが発生しました。"}, 500)

    @staticmethod
    async def _guild_id(request) -> str | None:
        raw = request.query.get("guild_id")
        if raw is None and request.method == "POST" and request.can_read_body:
            try:
                body = await request.json()  # 本文は aiohttp が覚えているので、あとで処理側がもう一度読める
            except ValueError:
                body = None
            raw = body.get("guild_id") if isinstance(body, dict) else None
        gid = str(raw).strip() if raw is not None and not isinstance(raw, bool) else ""
        return gid if SNOWFLAKE.match(gid) else None

    def _context(self, request, body: dict = None, need_member: bool = True):
        """(サーバー, 本人)。本人はログインしている人"""
        raw = body.get("guild_id") if body is not None and "guild_id" in body else request.query.get("guild_id")
        gid = str(raw).strip() if raw is not None and not isinstance(raw, bool) else ""
        if not SNOWFLAKE.match(gid):
            raise SiteError(400, "bad_request", "サーバーを選んでください。")
        guild = self.bot.get_guild(int(gid))
        if not guild:
            raise SiteError(404, "not_found", "BOTはこのサーバーに参加していません。")
        member = guild.get_member(int(request["user"]["id"]))
        if not member or member.bot:  # マイページでは、サムネイルなども含めてメンバーだけが見られる
            raise SiteError(404, "not_member", "このサーバーのメンバーではありません。")
        return guild, member
