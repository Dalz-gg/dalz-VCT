"""BOT専用のカスタム絵文字。起動時にアプリ絵文字としてDiscordへ登録し、どのサーバーでも使えるようにする"""
import json
import os

import discord

from economy import config
from economy.emoji_art import ICON_VERSION, ICONS, render_icon

PREFIX = "dz_"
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
    _save_state(state)
