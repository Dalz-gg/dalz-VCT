"""ショップ商品の登録（/shop_admin コマンドとWebダッシュボードの両方から使う）"""
import asyncio
import os
import re
import uuid
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont, ImageOps

from economy import config
from economy.catalog import STARTER_BACKGROUNDS, STARTER_COLORS, STARTER_TITLES
from economy.db import EconomyDB
from economy.render import generate_background, prepare_background_upload, validate_font_file

HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
FONT_EXTS = (".ttf", ".otf", ".ttc")


class ShopError(Exception):
    """登録できなかった理由（そのまま利用者に見せる文）"""


def asset_dir(guild_id, kind) -> str:
    path = os.path.join(config.SHOP_ASSET_DIR, str(guild_id), kind)
    os.makedirs(path, exist_ok=True)
    return path


def normalize_color(color: str) -> str:
    if not HEX_RE.match((color or "").strip()):
        raise ShopError("カラーコードは #5DE2FF の形式で入力してください。")
    return "#" + color.strip().lstrip("#").upper()


async def add_background(gid, name, price, description, data: bytes) -> int:
    if len(data) > config.MAX_IMAGE_BYTES:
        raise ShopError("画像は10MB以下にしてください。")
    path = os.path.join(asset_dir(gid, "background"), f"{uuid.uuid4().hex}.png")
    try:
        await asyncio.to_thread(prepare_background_upload, data, path)
    except Exception as err:
        raise ShopError(f"画像を読み込めませんでした: {err}")
    return await EconomyDB.add_item(gid, "background", name, price, description, asset_path=path)


async def add_font(gid, name, price, description, filename: str, data: bytes):
    """(商品ID, 日本語を含むか) を返す"""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in FONT_EXTS:
        raise ShopError(".ttf / .otf / .ttc のフォントファイルを選んでください。")
    if len(data) > config.MAX_FONT_BYTES:
        raise ShopError("フォントは20MB以下にしてください。")
    path = os.path.join(asset_dir(gid, "font"), f"{uuid.uuid4().hex}{ext}")
    with open(path, "wb") as f:
        f.write(data)
    ok, has_japanese = await asyncio.to_thread(validate_font_file, path)
    if not ok:
        os.remove(path)
        raise ShopError("フォントとして読み込めませんでした。")
    return await EconomyDB.add_item(gid, "font", name, price, description, asset_path=path), has_japanese


async def add_title(gid, text, price, description) -> int:
    return await EconomyDB.add_item(gid, "title", text, price, description, value=text)


async def add_color(gid, name, price, description, color) -> int:
    return await EconomyDB.add_item(gid, "color", name, price, description, value=normalize_color(color))


async def seed_starter_items(gid) -> int:
    """スターター商品（背景・称号・カラー）のうち、まだないものを登録して個数を返す"""
    existing = {(i["kind"], i["name"]) for i in await EconomyDB.list_items(gid, active_only=False)}
    added = 0
    for name, desc, price, a, b, glow in STARTER_BACKGROUNDS:
        if ("background", name) in existing:
            continue
        path = os.path.join(asset_dir(gid, "background"), f"starter_{uuid.uuid4().hex[:8]}.png")
        image = await asyncio.to_thread(generate_background, a, b, glow)
        await asyncio.to_thread(image.save, path, "PNG")
        await EconomyDB.add_item(gid, "background", name, price, desc, asset_path=path)
        added += 1
    for text, desc, price in STARTER_TITLES:
        if ("title", text) not in existing:
            await add_title(gid, text, price, desc)
            added += 1
    for name, desc, price, value in STARTER_COLORS:
        if ("color", name) not in existing:
            await EconomyDB.add_item(gid, "color", name, price, desc, value=value)
            added += 1
    return added


def render_thumb(kind: str, path: str) -> bytes:
    """一覧に出す小さな画像（背景は縮小、フォントは見本の文字）"""
    if kind == "background":
        image = ImageOps.fit(Image.open(path).convert("RGB"), (480, 256), Image.LANCZOS)
    else:
        image = Image.new("RGB", (480, 256), (20, 23, 29))
        draw = ImageDraw.Draw(image)
        for text, size, y, fill in (("Aa あア 字", 64, 70, (245, 246, 248)), ("VCT FAN JP 0123", 30, 170, (140, 148, 162))):
            try:
                font = ImageFont.truetype(path, size)
            except OSError:
                font = ImageFont.truetype(config.DEFAULT_FONT_PATH, size)
            draw.text((240, y), text, font=font, fill=fill, anchor="mm")
    buf = BytesIO()
    image.save(buf, "PNG", optimize=True)
    return buf.getvalue()
