import asyncio
import io
import json
import os
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageEnhance

from economy import apex_maps as AM
from economy.emojis import e

MAP_API_URL = "https://api.apexlegendsstatus.com/maprotation"
CACHE_TTL_SECONDS = 300  # 通常キャッシュ時間（5分）
ROTATION_BUFFER_SECONDS = 15  # 切り替わり時刻からAPI反映を待つ秒数
ROTATION_RETRY_SECONDS = 30  # 切り替わり後に未更新だった場合の再確認間隔
DEFAULT_429_COOLDOWN = 60

APEX_EMOJI = "<:apex:1583087291864453154>"

# --- 画像の明るさ補正設定（好みに合わせて調整できます） ---
TARGET_HIGHLIGHT = 220  # 自動補正時に上位2%の明るさが目指す値（0〜255、大きいほど明るい）
MAX_BRIGHTNESS = 2.0  # 自動補正の最大倍率
FORCE_BRIGHTNESS: float | None = None  # 数値を指定（例: 1.7）すると自動判定せず固定倍率で補正
IMAGE_CONTRAST = 1.08  # コントラスト補正（1.0で変更なし）
IMAGE_COLOR = 1.15  # 彩度補正（1.0で変更なし）
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # ダウンロードする画像サイズの上限（10MB）
MAX_IMAGE_CACHE = 16  # メモリに保持する補正済み画像の上限枚数

# 表示順とモードラベル（カジュアル -> ランク）
DISPLAY_MODES = (
    ("battle_royale", "カジュアル"),
    ("ranked", "ランク"),
)

# サーバーごとの固定表示チャンネル・投稿済みメッセージIDの保存先（自動生成）
BASE_DIR = Path(__file__).resolve().parent.parent
STATE_FILE = BASE_DIR / "data" / "apex_map_state.json"


def load_state() -> dict[str, dict]:
    if not STATE_FILE.is_file():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError) as err:
        print(f"[ApexMap] 設定ファイルの読み込みに失敗しました: {err}")
        return {}


def save_state(state: dict[str, dict]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = STATE_FILE.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(STATE_FILE)


def enhance_image_bytes(raw_bytes: bytes) -> tuple[bytes, int, float]:
    with Image.open(io.BytesIO(raw_bytes)) as src:
        if src.mode in ("RGBA", "LA") or (src.mode == "P" and "transparency" in src.info):
            rgba = src.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (43, 45, 49))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            img = bg
        else:
            img = src.convert("RGB")

        p98 = 255
        if FORCE_BRIGHTNESS is not None:
            gain = FORCE_BRIGHTNESS
        else:
            hist = img.convert("L").histogram()
            total = sum(hist)
            if total > 0:
                target_count = total * 0.98
                acc = 0
                for val, count in enumerate(hist):
                    acc += count
                    if acc >= target_count:
                        p98 = val
                        break
            if p98 < TARGET_HIGHLIGHT:
                gain = min(MAX_BRIGHTNESS, TARGET_HIGHLIGHT / max(p98, 1))
            else:
                gain = 1.0

        if gain > 1.02 or gain < 0.98:
            img = ImageEnhance.Brightness(img).enhance(gain)
            if IMAGE_CONTRAST != 1.0:
                img = ImageEnhance.Contrast(img).enhance(IMAGE_CONTRAST)
            if IMAGE_COLOR != 1.0:
                img = ImageEnhance.Color(img).enhance(IMAGE_COLOR)

        out = io.BytesIO()
        img.save(out, format="JPEG", quality=92)
        return out.getvalue(), p98, gain


def extract_map_info(data: dict, mode_key: str) -> dict:
    mode_data = data.get(mode_key)
    if not isinstance(mode_data, dict):
        raise ValueError(f"mode '{mode_key}' がレスポンスに含まれていません")

    current = mode_data.get("current") or {}
    next_map = mode_data.get("next") or {}

    current_name = str(current["map"])
    end_ts = int(current["end"])

    raw_start = current.get("start")
    if raw_start is not None:
        start_ts = int(raw_start)
    elif current.get("DurationInMinutes") is not None:
        start_ts = end_ts - int(current["DurationInMinutes"]) * 60
    else:
        start_ts = None

    next_name = str(next_map["map"])
    raw_next_start = next_map.get("start")
    next_start_ts = int(raw_next_start) if raw_next_start is not None else end_ts
    if next_map.get("end") is not None:
        next_end_ts = int(next_map["end"])
    elif next_map.get("DurationInMinutes") is not None:
        next_end_ts = next_start_ts + int(next_map["DurationInMinutes"]) * 60
    else:
        next_end_ts = None

    asset = current.get("asset")
    return {
        "current_name": current_name,
        "start_ts": start_ts,
        "end_ts": end_ts,
        "next_name": next_name,
        "next_start_ts": next_start_ts,
        "next_end_ts": next_end_ts,
        "asset": asset if isinstance(asset, str) and asset else None,
    }


def extract_all_modes(data: dict) -> dict[str, dict]:
    return {mode_key: extract_map_info(data, mode_key) for mode_key, _ in DISPLAY_MODES}


def build_rotation_state(infos: dict[str, dict]) -> dict[str, dict]:
    return {
        mode_key: {
            "map": info["current_name"],
            "end": info["end_ts"],
        }
        for mode_key, info in infos.items()
    }


def is_state_changed(old_state: dict | None, new_state: dict) -> bool:
    if not isinstance(old_state, dict):
        return True
    for mode_key, _ in DISPLAY_MODES:
        old_mode = old_state.get(mode_key)
        new_mode = new_state.get(mode_key)
        if not isinstance(old_mode, dict) or not isinstance(new_mode, dict):
            return True
        if old_mode.get("map") != new_mode.get("map"):
            return True
        old_end = old_mode.get("end")
        new_end = new_mode.get("end")
        if not isinstance(old_end, int) or not isinstance(new_end, int):
            return True
        # 1〜2秒程度の時刻ズレで再投稿されないよう2分超の変化を切り替えと判定
        if abs(new_end - old_end) > 120:
            return True
    return False


def build_map_embed(
    mode_key: str,
    mode_label: str,
    info: dict,
    image_bytes: bytes | None = None,
) -> tuple[discord.Embed, discord.File | None]:
    current_name = info["current_name"]
    start_ts = info["start_ts"]
    end_ts = info["end_ts"]
    next_name = info["next_name"]
    next_start_ts = info["next_start_ts"]

    if start_ts is not None:
        time_range = f" → <t:{start_ts}:t> ～ <t:{end_ts}:t>"
    else:
        time_range = f" → <t:{end_ts}:t> まで"

    description = (
        f"**{APEX_EMOJI} {mode_label}**\n"
        f"## 現在のマップ :  **{current_name}**\n"
        f"{time_range}\n\n"
        f"-# 次のマップ : **{next_name}** (<t:{next_start_ts}:R>)"
    )

    embed = discord.Embed(description=description, color=0x2B2D31)
    file_to_send = None
    if image_bytes is not None:
        filename = f"map_{mode_key}.jpg"
        file_to_send = discord.File(io.BytesIO(image_bytes), filename=filename)
        embed.set_image(url=f"attachment://{filename}")
    elif info.get("asset"):
        embed.set_image(url=info["asset"])
    return embed, file_to_send


def _ts(ts: int, now: float) -> str:
    """Discord の時刻（見る人の時間で出る）。24 時間より先なら日付も"""
    return f"<t:{ts}:t>" if ts - now < 20 * 3600 else f"<t:{ts}:f>"


def build_schedule_embed(mode_label: str, info: dict, upcoming: list[dict], now: float) -> discord.Embed:
    """インフォボードの「マップ」: 今のマップと、このあと 4 つ（3 つ目から先は記録からの予想）"""
    lines = [
        f"## {e('map')}{mode_label}",
        f"### {info['current_name']}",
        f"{_ts(info['end_ts'], now)} まで（<t:{info['end_ts']}:R>に切り替え）",
    ]
    if upcoming:
        lines += ["", "**このあと**"]
        for slot in upcoming:
            mark = "　予想" if slot["predicted"] else ""
            # 長いもの（ランクなど日をまたぐもの）は、行が長くなりすぎないよう始まりだけ
            when = (f"<t:{slot['start']}:t> 〜 <t:{slot['end']}:t>" if slot["end"] - now < 20 * 3600
                    else f"<t:{slot['start']}:f> 〜")
            lines.append(f"{when}　**{slot['map']}**{mark}")
    if len(upcoming) < 4:
        lines += ["", "-# この先は、ローテーションの記録が貯まると出ます"]
    return discord.Embed(description="\n".join(lines), color=0x2B2D31)


# ==========================================
# 🗺️ Apex Map Cog
# ==========================================
class ApexMapCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api_key = os.environ.get("APEX_API_KEY")
        self.session: aiohttp.ClientSession | None = None
        self.state: dict[str, dict] = load_state()
        self.history: dict[str, list[dict]] = AM.load()  # 見たローテーションの記録（この先の予想に使う）

        self._cache: dict | None = None
        self._cache_wall_time = 0.0
        self._earliest_end_ts: int | None = None
        self._retry_after = 0.0
        self._image_cache: dict[str, bytes] = {}

        self._fetch_lock = asyncio.Lock()
        self._image_lock = asyncio.Lock()
        self._post_lock = asyncio.Lock()

    async def cog_load(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10),
            headers={"User-Agent": "DiscordApexMapBot/1.0"},
        )
        self.map_watcher.start()

    async def cog_unload(self):
        self.map_watcher.cancel()
        if self.session and not self.session.closed:
            await self.session.close()

    map_auto_group = app_commands.Group(
        name="map_auto",
        description="管理者用: Apexマップ固定表示の設定",
        default_permissions=discord.Permissions(administrator=True),
    )

    async def _reply_error(self, interaction: discord.Interaction, message: str = None):
        message = message or f"{e('cross')}エラーが発生しました。"
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    # --- API取得 ---
    def _should_fetch(self, now_wall: float) -> bool:
        if self._cache is None:
            return True
        age = now_wall - self._cache_wall_time
        if self._earliest_end_ts is None or now_wall < self._earliest_end_ts + ROTATION_BUFFER_SECONDS:
            return age >= CACHE_TTL_SECONDS
        # 切り替わり時刻を過ぎていて未反映の可能性があるため短間隔で再確認
        if self._cache_wall_time < self._earliest_end_ts + ROTATION_BUFFER_SECONDS:
            return True
        return age >= ROTATION_RETRY_SECONDS

    async def fetch_map_rotation(self) -> dict:
        if not self.api_key:
            raise RuntimeError("環境変数 APEX_API_KEY が設定されていません。")

        async with self._fetch_lock:
            now_wall = time.time()
            now_mono = time.monotonic()

            if not self._should_fetch(now_wall):
                return self._cache

            if now_mono < self._retry_after:
                wait = int(self._retry_after - now_mono) + 1
                raise RuntimeError(f"HTTP 429 クールダウン中（あと {wait} 秒）")

            if self.session is None or self.session.closed:
                raise RuntimeError("HTTPセッションが初期化されていません。")

            params = {"auth": self.api_key, "version": 2}
            async with self.session.get(MAP_API_URL, params=params) as resp:
                if resp.status == 429:
                    retry_header = resp.headers.get("Retry-After")
                    body = await resp.text()
                    print(f"[ApexMap] HTTP 429 / Retry-After={retry_header} / body={body[:300]}")
                    try:
                        cooldown = max(10, min(600, int(retry_header)))
                    except (TypeError, ValueError):
                        cooldown = DEFAULT_429_COOLDOWN
                    self._retry_after = time.monotonic() + cooldown
                    raise RuntimeError(f"HTTP 429（制限中。約 {cooldown} 秒後にお試しください）")

                if resp.status != 200:
                    body = await resp.text()
                    print(f"[ApexMap] HTTP {resp.status} / body={body[:300]}")
                    raise RuntimeError(f"HTTP {resp.status}")

                data = await resp.json()

            if isinstance(data, dict) and data.get("Error"):
                print(f"[ApexMap] API Error: {str(data.get('Error'))[:300]}")
                raise RuntimeError("APIエラー（詳細はコンソールログを確認してください）")

            end_candidates = []
            for mode_key, _ in DISPLAY_MODES:
                try:
                    end_candidates.append(extract_map_info(data, mode_key)["end_ts"])
                except (KeyError, TypeError, ValueError):
                    pass

            self._cache = data
            self._cache_wall_time = time.time()
            self._earliest_end_ts = min(end_candidates) if end_candidates else None
            self._retry_after = 0.0
            return data

    # --- 画像の取得・明るさ補正 ---
    async def fetch_enhanced_image(self, url: str | None) -> bytes | None:
        if not url:
            return None
        async with self._image_lock:
            cached = self._image_cache.get(url)
            if cached is not None:
                return cached

            if self.session is None or self.session.closed:
                return None

            try:
                async with self.session.get(url) as resp:
                    if resp.status != 200:
                        print(f"[ApexMap] 画像取得失敗 HTTP {resp.status}: {url}")
                        return None
                    raw = await resp.read()
                if len(raw) > MAX_IMAGE_BYTES:
                    print(f"[ApexMap] 画像サイズ超過のため補正をスキップ: {len(raw)} bytes")
                    return None

                enhanced, p98, gain = await asyncio.to_thread(enhance_image_bytes, raw)
                print(f"[ApexMap] 画像を補正しました (p98={p98}, gain={gain:.2f})")
            except Exception as err:
                print(f"[ApexMap] 画像の取得・補正に失敗しました: {err}")
                return None

            while len(self._image_cache) >= MAX_IMAGE_CACHE:
                self._image_cache.pop(next(iter(self._image_cache)))
            self._image_cache[url] = enhanced
            return enhanced

    # --- メッセージ削除 / 差し替え ---
    async def _delete_messages(self, guild: discord.Guild, channel_id: int | None, message_ids: list[int]) -> None:
        if not channel_id or not message_ids:
            return
        channel = guild.get_channel(channel_id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return
        if not hasattr(channel, "get_partial_message"):
            return

        for msg_id in message_ids:
            try:
                await channel.get_partial_message(msg_id).delete()
            except discord.NotFound:
                pass
            except (discord.Forbidden, discord.HTTPException) as err:
                print(f"[ApexMap] メッセージ削除失敗 (guild={guild.id}, msg={msg_id}): {err}")

    async def _replace_guild_messages(
        self,
        guild: discord.Guild,
        target_channel: discord.TextChannel,
        infos: dict[str, dict],
    ) -> list[int]:
        guild_key = str(guild.id)
        old_cfg = self.state.get(guild_key) or {}
        old_channel_id = old_cfg.get("channel_id")
        old_message_ids = list(old_cfg.get("message_ids") or [])

        # 新しいメッセージを先に投稿（カジュアル -> ランクの順）
        new_message_ids: list[int] = []
        try:
            for mode_key, mode_label in DISPLAY_MODES:
                image_bytes = await self.fetch_enhanced_image(infos[mode_key].get("asset"))
                embed, file_to_send = build_map_embed(mode_key, mode_label, infos[mode_key], image_bytes)
                if file_to_send is not None:
                    msg = await target_channel.send(embed=embed, file=file_to_send, silent=True)
                else:
                    msg = await target_channel.send(embed=embed, silent=True)
                new_message_ids.append(msg.id)
        except discord.HTTPException:
            # 途中まで送信できていたら残骸を消してから例外を返す
            await self._delete_messages(guild, target_channel.id, new_message_ids)
            raise

        # 投稿成功後に以前のマップ情報を削除して状態を保存
        await self._delete_messages(guild, old_channel_id, old_message_ids)
        self.state[guild_key] = {
            "channel_id": target_channel.id,
            "message_ids": new_message_ids,
            "last_state": build_rotation_state(infos),
        }
        save_state(self.state)
        return new_message_ids

    def record(self, infos: dict[str, dict]):
        """今と次のローテーションを記録する（この先の予想に使う）"""
        changed = False
        for mode_key, info in infos.items():
            before = self.history.get(mode_key, [])
            after = before
            if info.get("start_ts"):
                after = AM.add(after, {"map": info["current_name"], "start": info["start_ts"], "end": info["end_ts"]})
            if info.get("next_end_ts"):
                after = AM.add(after, {"map": info["next_name"], "start": info["next_start_ts"], "end": info["next_end_ts"]})
            if after != before:
                self.history[mode_key] = after
                changed = True
        if changed:
            try:
                AM.save(self.history)
            except OSError as err:
                print(f"[ApexMap] ローテーションの記録を保存できませんでした: {err}")

    def upcoming(self, mode_key: str, info: dict) -> list[dict]:
        current = {"map": info["current_name"], "start": info["start_ts"] or info["end_ts"], "end": info["end_ts"]}
        nxt = ({"map": info["next_name"], "start": info["next_start_ts"], "end": info["next_end_ts"]}
               if info.get("next_end_ts") else None)
        return AM.upcoming(self.history.get(mode_key, []), current, nxt)

    async def send_schedule(self, interaction: discord.Interaction):
        """インフォボードの「マップ」ボタン: カジュアル・ランクのカードに、今とこのあと 4 つ（本人だけに見える）"""
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            data = await self.fetch_map_rotation()
            infos = extract_all_modes(data)
        except RuntimeError as err:
            return await self._reply_error(interaction, f"{e('cross')}マップ情報の取得に失敗しました（{err}）。")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
            return await self._reply_error(interaction, f"{e('cross')}APIレスポンスの取得または解析に失敗しました。")
        self.record(infos)
        now = time.time()
        embeds, files = [], []
        for mode_key, mode_label in DISPLAY_MODES:
            info = infos[mode_key]
            embed = build_schedule_embed(mode_label, info, self.upcoming(mode_key, info), now)
            image_bytes = await self.fetch_enhanced_image(info.get("asset"))
            if image_bytes is not None:
                name = f"map_{mode_key}.jpg"
                files.append(discord.File(io.BytesIO(image_bytes), filename=name))
                embed.set_image(url=f"attachment://{name}")
            elif info.get("asset"):
                embed.set_image(url=info["asset"])
            embeds.append(embed)
        await interaction.followup.send(embeds=embeds, files=files, ephemeral=True)

    # --- 定期監視 ---
    @tasks.loop(minutes=1)
    async def map_watcher(self):
        if not self.api_key:
            return
        try:
            data = await self.fetch_map_rotation()  # 5 分は使い回す（切り替わりの直後だけ取り直す）
            infos = extract_all_modes(data)
        except Exception as err:
            if self.state:
                print(f"[ApexMap] 自動更新の取得に失敗しました: {err}")
            return
        self.record(infos)  # 固定表示を使っていなくても、予想のために記録する
        if not self.state:
            return

        new_state = build_rotation_state(infos)

        async with self._post_lock:
            for guild_key, cfg in list(self.state.items()):
                guild = self.bot.get_guild(int(guild_key))
                if guild is None:
                    continue
                channel_id = cfg.get("channel_id")
                channel = guild.get_channel(channel_id) if channel_id else None
                if not isinstance(channel, discord.TextChannel):
                    continue

                has_messages = bool(cfg.get("message_ids"))
                if has_messages and not is_state_changed(cfg.get("last_state"), new_state):
                    continue

                try:
                    await self._replace_guild_messages(guild, channel, infos)
                except Exception as err:
                    print(f"[ApexMap] 自動更新エラー (guild={guild.id}, channel={channel.id}): {err}")

    @map_watcher.before_loop
    async def before_map_watcher(self):
        await self.bot.wait_until_ready()

    # --- 管理者用: 固定表示の開始 / 停止 ---
    @map_auto_group.command(name="set", description="指定チャンネルにカジュアル・ランクのマップを固定表示します")
    @app_commands.describe(channel="マップ情報を表示するテキストチャンネル")
    async def map_auto_set(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)

        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.attach_files):
            return await interaction.response.send_message(
                f"{e('cross')}{channel.mention} に「チャンネルを見る」「メッセージを送信」「埋め込みリンク」「ファイルを添付」の権限がありません。",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)

        try:
            data = await self.fetch_map_rotation()
            infos = extract_all_modes(data)
        except RuntimeError as err:
            return await self._reply_error(interaction, f"{e('cross')}マップ情報の取得に失敗しました（{err}）。")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
            return await self._reply_error(interaction, f"{e('cross')}APIレスポンスの取得または解析に失敗しました。")

        async with self._post_lock:
            try:
                await self._replace_guild_messages(interaction.guild, channel, infos)
            except discord.HTTPException as err:
                return await self._reply_error(interaction, f"{e('cross')}チャンネルへの投稿に失敗しました: {err}")

        await interaction.followup.send(
            f"{e('check')}{channel.mention} でマップの自動表示を開始しました。（カジュアル → ランク）",
            ephemeral=True,
        )

    @map_auto_group.command(name="stop", description="マップの自動更新・固定表示を停止します")
    @app_commands.describe(delete_messages="現在表示中のマップメッセージも削除するか（初期値: 削除しない）")
    async def map_auto_stop(self, interaction: discord.Interaction, delete_messages: bool = False):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)

        guild_key = str(interaction.guild.id)
        async with self._post_lock:
            cfg = self.state.pop(guild_key, None)
            if cfg is None:
                return await interaction.response.send_message(
                    f"{e('cross')}このサーバーでは自動表示は設定されていません。",
                    ephemeral=True,
                )
            save_state(self.state)
            if delete_messages:
                await self._delete_messages(
                    interaction.guild,
                    cfg.get("channel_id"),
                    list(cfg.get("message_ids") or []),
                )

        note = "（表示中のメッセージも削除しました）" if delete_messages else ""
        await interaction.response.send_message(
            f"{e('check')}マップの自動表示を停止しました。{note}",
            ephemeral=True,
        )

    # --- 手動確認用コマンド ---
    @app_commands.command(name="map", description="現在のApexのマップローテーションを表示します")
    @app_commands.describe(mode="表示するモード（空欄なら両方）")
    @app_commands.choices(mode=[
        app_commands.Choice(name="両方（カジュアル・ランク）", value="both"),
        app_commands.Choice(name="カジュアル", value="battle_royale"),
        app_commands.Choice(name="ランク", value="ranked"),
    ])
    async def map_cmd(self, interaction: discord.Interaction, mode: app_commands.Choice[str] = None):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        await self.send_maps(interaction, mode.value if mode else "both", ephemeral=False)

    async def send_maps(self, interaction: discord.Interaction, selected: str = "both", ephemeral: bool = False):
        """マップを出す（カジュアル → ランクの順。/map と Apex インフォボードの「マップ」ボタンから）"""
        await interaction.response.defer(ephemeral=ephemeral, thinking=ephemeral)
        try:
            data = await self.fetch_map_rotation()
            target_modes = DISPLAY_MODES if selected == "both" else tuple(
                item for item in DISPLAY_MODES if item[0] == selected
            )
            infos = {mode_key: extract_map_info(data, mode_key) for mode_key, _ in target_modes}
        except RuntimeError as err:
            return await self._reply_error(interaction, f"{e('cross')}マップ情報の取得に失敗しました（{err}）。")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
            return await self._reply_error(interaction, f"{e('cross')}APIレスポンスの取得または解析に失敗しました。")

        embeds, files = [], []
        for mode_key, mode_label in target_modes:
            image_bytes = await self.fetch_enhanced_image(infos[mode_key].get("asset"))
            embed, file_to_send = build_map_embed(mode_key, mode_label, infos[mode_key], image_bytes)
            embeds.append(embed)
            if file_to_send is not None:
                files.append(file_to_send)
        if ephemeral:  # 本人だけに見えるときは 1 つのメッセージにまとめる
            await interaction.followup.send(embeds=embeds, files=files, ephemeral=True)
            return
        for embed in embeds:
            name = (embed.image.url or "").removeprefix("attachment://")
            file = next((f for f in files if f.filename == name), None)
            if file is not None:
                await interaction.followup.send(embed=embed, file=file)
            else:
                await interaction.followup.send(embed=embed)


async def setup(bot):
    await bot.add_cog(ApexMapCog(bot))
