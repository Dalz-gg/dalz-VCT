"""BOT専用のカスタム絵文字。起動時にアプリ絵文字としてDiscordへ登録し、どのサーバーでも使えるようにする"""
import json
import os
import re

import aiohttp

import discord

from economy import config
from economy import card_art
from economy.emoji_art import FALLBACK_ICONS, ICON_VERSION, ICONS, render_icon

PREFIX = "dz_"
# 絵を描くのではなく画像ファイルから登録する絵文字（キー → ファイル）。ファイルを変えたら版を上げる
# 例: {"key": (os.path.join(config.DATA_DIR, "images", "xxx.png"), 1)}
FILE_EMOJIS: dict[str, tuple[str, int]] = {}
# 画像の URL から登録する絵文字（キー → (URL, 版)）。画像はリポジトリに入れず、登録するときだけ取ってくる。
# Apex のランク: Apex Legends Status（API の画像置き場）にある実際のランクの画像。
# rank_<ランク> はディビジョンの数字が入っていない画像（ルーキーだけは無いので IV）、rank_<ランク><1〜4> はディビジョンつき
APEX_RANK_IMAGES = "https://api.mozambiquehe.re/assets/ranks/"
URL_EMOJIS: dict[str, tuple[str, int]] = {
    "rank_rookie": (APEX_RANK_IMAGES + "rookie4.png", 1),
    **{f"rank_{t}": (APEX_RANK_IMAGES + f"{t}.png", 1) for t in ("bronze", "silver", "gold", "platinum", "diamond", "master")},
    "rank_predator": (APEX_RANK_IMAGES + "apexpredator1.png", 1),
    **{f"rank_{t}{d}": (APEX_RANK_IMAGES + f"{t}{d}.png", 1)
       for t in ("rookie", "bronze", "silver", "gold", "platinum", "diamond") for d in (1, 2, 3, 4)},
}
STATE_PATH = os.path.join(config.DATA_DIR, "app_emojis.json")  # 登録した絵柄のバージョン

_emojis: dict[str, discord.Emoji] = {}


def e(key: str) -> str:
    """メッセージに埋め込む文字列（登録できていなければ空文字）"""
    emoji = _emojis.get(key)
    return f"{emoji} " if emoji else ""


def pe(key: str):
    """ボタンなどに渡す絵文字（登録できていなければ None）"""
    return _emojis.get(key)


def set_emojis(view: discord.ui.View, **items):
    """@discord.ui.button で作ったボタンに絵文字を付ける。
    デコレーターはBOTの起動前（絵文字の読み込み前）に評価されるので、View の __init__ で呼ぶ"""
    for attr, key in items.items():
        getattr(view, attr).emoji = pe(key)


def _load_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(state: dict):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


async def sync(client: discord.Client):
    """足りない絵文字を登録し、絵柄が古いものは描き直す"""
    state = _load_state()
    existing = {em.name: em for em in await client.fetch_application_emojis()}
    for key in ICONS:
        name = PREFIX + key
        emoji = existing.get(name)
        if emoji and state.get(name) != ICON_VERSION:
            await emoji.delete()
            emoji = None
        if not emoji:
            emoji = await client.create_application_emoji(name=name, image=render_icon(key))
            state[name] = ICON_VERSION
        _emojis[key] = emoji
    for key in card_art.KEYS:  # トランプ（ブラックジャック）
        name = PREFIX + key
        version = f"card{card_art.CARD_VERSION}"
        emoji = existing.get(name)
        if emoji and state.get(name) != version:
            await emoji.delete()
            emoji = None
        if not emoji:
            try:
                emoji = await client.create_application_emoji(name=name, image=card_art.render_card(key))
            except discord.HTTPException as err:
                print(f"[emoji] {key} を登録できませんでした: {err}")
                continue
            state[name] = version
            _save_state(state)  # 途中で止まっても、登録できた分は次の起動で作り直さない
        _emojis[key] = emoji
    for key, (path, version) in FILE_EMOJIS.items():
        name = PREFIX + key
        emoji = existing.get(name)
        if emoji and state.get(name) != f"file{version}":
            await emoji.delete()
            emoji = None
        if not emoji:
            try:
                emoji = await client.create_application_emoji(name=name, image=_file_image(path))
            except (OSError, discord.HTTPException) as err:
                print(f"[emoji] {path} を絵文字にできませんでした: {err}")
                continue
            state[name] = f"file{version}"
        _emojis[key] = emoji
    _save_state(state)
    await _sync_url_emojis(client, existing, state)
    _save_state(state)


async def _download(session: aiohttp.ClientSession, url: str) -> bytes:
    async with session.get(url) as resp:
        if resp.status != 200 or not resp.headers.get("Content-Type", "").startswith("image"):
            raise ValueError(f"HTTP {resp.status}")
        return await resp.read()


def _fallback_key(key: str) -> str | None:
    """取れなかったときに代わりに描く絵（rank_gold2 → rank_gold）"""
    base = re.sub(r"\d+$", "", key)
    return base if base in FALLBACK_ICONS else None


async def _sync_url_emojis(client: discord.Client, existing: dict, state: dict):
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (compatible; DalzBot/1.0)"}) as session:
        for key, (url, version) in URL_EMOJIS.items():
            name, want = PREFIX + key, f"url{version}"
            emoji = existing.get(name)
            if emoji and state.get(name) == want:
                _emojis[key] = emoji
                continue
            image, mark = None, want
            try:
                image = _to_emoji(await _download(session, url))
            except Exception as err:  # 通信・画像のどちらで失敗しても、ほかの絵文字の登録は続ける
                print(f"[emoji] {key} の画像を取れませんでした: {err}")
                if emoji:  # 前の絵文字があれば、それをそのまま使う（次の起動でまた試す）
                    _emojis[key] = emoji
                    continue
                fallback = _fallback_key(key)
                if not fallback:
                    continue
                image, mark = render_icon(fallback), "fallback"
            try:
                if emoji:
                    await emoji.delete()
                emoji = await client.create_application_emoji(name=name, image=image)
            except discord.HTTPException as err:
                print(f"[emoji] {key} を登録できませんでした: {err}")
                continue
            state[name] = mark
            _save_state(state)
            _emojis[key] = emoji


def _to_emoji(raw: bytes) -> bytes:
    """余白を切り、正方形にして、Discordの絵文字の上限（256KB）に収まるよう128pxにして返す"""
    from io import BytesIO

    from PIL import Image
    img = Image.open(BytesIO(raw)).convert("RGBA")
    box = img.getchannel("A").getbbox()
    if box:
        img = img.crop(box)
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    square = square.resize((128, 128), Image.LANCZOS) if side > 128 else square
    buf = BytesIO()
    square.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _file_image(path: str) -> bytes:
    """Discordの絵文字の上限（256KB）に収まるよう128pxにして返す"""
    with open(path, "rb") as f:
        return _to_emoji(f.read())
