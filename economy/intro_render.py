"""自己紹介カード — プロフィールカード（A案）と同じ見た目で、自己紹介の内容を載せる"""
import asyncio
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps

from economy import config
from economy.render import (
    MUTED, SCALE, SUB, TEXT, _cut_corner_mask, _executor, _is_light, _load_background, _mix, _overlay,
    draw_text, fit_size, hex_to_rgb, text_width, truncate,
)

INTRO_W, INTRO_H = 1200, 760


@dataclass
class IntroCardData:
    display_name: str
    username: str
    avatar_bytes: bytes
    level: int
    nickname: str = None
    personality: str = None
    games: str = None
    playtime: str = None
    about: str = None
    title: str = None
    accent: str = config.DEFAULT_ACCENT
    background_path: str = None
    font_path: str = None


def wrap_text(text, font_path, size, max_width, max_lines):
    """1文字ずつ折り返す（日本語向け）。英単語の途中で切れそうなら直前の空白で折る。入りきらない分は…"""
    lines = []
    for para in (text or "").splitlines() or [""]:
        line = ""
        for ch in para:
            if text_width(line + ch, font_path, size) <= max_width:
                line += ch
                continue
            cut = line.rfind(" ")
            if ch != " " and 0 < cut and len(line) - cut < 14:
                lines.append(line[:cut])
                line = line[cut + 1:] + ch
            else:
                lines.append(line)
                line = ch.lstrip()
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = truncate(lines[-1] + "　…", font_path, size, max_width)
    return lines


def render_intro_card(data: IntroCardData) -> BytesIO:
    S = SCALE
    W, H = INTRO_W * S, INTRO_H * S
    accent = hex_to_rgb(data.accent)
    on_accent = (15, 25, 35) if _is_light(accent) else (245, 246, 248)
    font_path = data.font_path or config.DEFAULT_FONT_PATH
    base_font = config.DEFAULT_FONT_PATH
    x, right = 500, INTRO_W - 60

    def T(draw, px, py, text, size, fill, font=base_font, anchor_right=False, shadow=False):
        draw_text(draw, (px * S, py * S), text, font, size * S, fill, anchor_right=anchor_right, shadow=shadow)

    # --- 背景（プロフィールカードと同じ: 右ほど背景が見え、文字の下は暗く） ---
    card = Image.new("RGB", (W, H), (15, 25, 35))
    bg = ImageOps.fit(_load_background(data), (W, H), Image.LANCZOS)
    ramp = Image.linear_gradient("L").rotate(90).resize((W, H)).point(lambda v: int(90 + v * 0.65))
    card.paste(bg, (0, 0), ramp)
    card = _overlay(card, lambda d: d.rectangle(((x - 40) * S, 0, W, H), fill=(8, 12, 18, 120)))

    # --- 左の斜めの色帯 ---
    def slab(d):
        d.polygon([(0, 0), (420 * S, 0), (310 * S, H), (0, H)], fill=(*accent, 240))
        d.polygon([(432 * S, 0), (450 * S, 0), (340 * S, H), (322 * S, H)], fill=(*accent, 120))
        for i in range(12):
            lx = (36 + i * 22) * S
            d.line([(lx, H - 40 * S), (lx + 12 * S, H - 52 * S)], fill=(*on_accent, 70), width=2 * S)
    card = _overlay(card, slab)

    # 透かしの「HELLO」（色帯の内側に収める）
    hello_size = fit_size("HELLO", base_font, 120 * S, 290 * S, min_size=60 * S) // S
    card = _overlay(card, lambda d: T(d, 18, INTRO_H - 70 - hello_size, "HELLO", hello_size, (*on_accent, 45)))

    # --- アバター ---
    av_size, av_x, av_y = 270, 70, 80
    try:
        avatar = Image.open(BytesIO(data.avatar_bytes)).convert("RGBA")
    except Exception:
        avatar = Image.new("RGBA", (256, 256), (60, 64, 72, 255))
    flat = Image.new("RGBA", (av_size * S, av_size * S), (15, 25, 35, 255))
    flat.alpha_composite(ImageOps.fit(avatar, flat.size, Image.LANCZOS))
    border = 6
    card.paste(Image.new("RGB", ((av_size + border * 2) * S,) * 2, on_accent), ((av_x - border) * S, (av_y - border) * S), _cut_corner_mask((av_size + border * 2) * S))
    card.paste(flat.convert("RGB"), (av_x * S, av_y * S), _cut_corner_mask(av_size * S))

    # アバターの下: レベル
    draw = ImageDraw.Draw(card, "RGBA")
    T(draw, av_x, av_y + av_size + 30, "LEVEL", 18, (*on_accent, 200))
    T(draw, av_x, av_y + av_size + 52, str(data.level), 64, (*on_accent, 255))

    # --- ヘッダー ---
    T(draw, x, 56, f"SELF INTRODUCTION  //  {config.BRAND_NAME}", 18, (*SUB, 255))
    card = _overlay(card, lambda d: d.line([(x * S, 88 * S), (right * S, 88 * S)], fill=(255, 255, 255, 70), width=2 * S))
    draw = ImageDraw.Draw(card, "RGBA")
    for i in range(6):
        draw.rectangle(((right - i * 14) * S - 6 * S, 82 * S, (right - i * 14) * S, 94 * S), fill=(*accent, 255))

    # --- 名前（フォームの名前、空欄なら表示名）・称号 ---
    display = data.nickname or data.display_name
    name_max = (right - x) * S
    name_size = fit_size(display, font_path, 70 * S, name_max, min_size=36 * S) // S
    T(draw, x, 100, truncate(display, font_path, name_size * S, name_max), name_size, (*TEXT, 255), font=font_path, shadow=True)
    y = 122 + name_size
    if data.title:
        title = truncate(data.title, font_path, 22 * S, name_max - 32 * S)
        tw = text_width(title, font_path, 22 * S) / S
        box = (x * S, (y - 4) * S, (x + tw + 32) * S, (y + 34) * S)
        card = _overlay(card, lambda d: d.rounded_rectangle(box, radius=19 * S, fill=(*accent, 34), outline=(*accent, 255), width=2 * S))
        draw = ImageDraw.Draw(card, "RGBA")
        T(draw, x + 16, y + 2, title, 22, (*accent, 255), font=font_path)
        y += 46
    T(draw, x, y, truncate(f"@{data.username}", base_font, 22 * S, name_max), 22, (*SUB, 255))

    # --- 項目（性格・好きなゲーム・遊べる時間とプレイスタイル） ---
    rows = [("PERSONALITY", data.personality), ("FAVORITE GAMES", data.games), ("PLAYTIME / STYLE", data.playtime)]
    y = 272
    for label, value in rows:
        card = _overlay(card, lambda d, y=y: d.line([(x * S, (y + 68) * S), (right * S, (y + 68) * S)], fill=(255, 255, 255, 40), width=S))
        draw = ImageDraw.Draw(card, "RGBA")
        draw.rectangle((x * S, (y + 10) * S, (x + 5) * S, (y + 58) * S), fill=(*accent, 255))
        T(draw, x + 18, y + 8, label, 14, (*MUTED, 255))
        v_max = (right - x - 18) * S
        if value:
            v_size = fit_size(value, base_font, 26 * S, v_max, min_size=18 * S) // S
            T(draw, x + 18, y + 30 + (26 - v_size) // 2, truncate(value, base_font, v_size * S, v_max), v_size, (*TEXT, 255))
        else:
            T(draw, x + 18, y + 32, "未記入", 22, (*MUTED, 255))
        y += 74

    # --- ひとこと ---
    top, bottom = 512, INTRO_H - 40
    card = _overlay(card, lambda d: d.rounded_rectangle((x * S, top * S, right * S, bottom * S), radius=14 * S,
                                                        fill=(10, 14, 20, 150), outline=(*_mix(accent, (255, 255, 255), 0.2), 110), width=2 * S))
    draw = ImageDraw.Draw(card, "RGBA")
    T(draw, x + 22, top + 16, "MESSAGE", 15, (*accent, 255))
    if data.about:
        size, line_h = 21, 32
        max_lines = (bottom - top - 56) // line_h
        for i, line in enumerate(wrap_text(data.about, base_font, size * S, (right - x - 44) * S, max_lines)):
            T(draw, x + 22, top + 46 + i * line_h, line, size, (*TEXT, 255))
    else:
        T(draw, x + 22, top + 50, "まだ書かれていません", 21, (*MUTED, 255))

    out = card.resize((INTRO_W, INTRO_H), Image.LANCZOS)
    buf = BytesIO()
    out.save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


async def render_intro_card_async(data: IntroCardData) -> BytesIO:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, render_intro_card, data)
