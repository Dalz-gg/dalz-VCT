import aiohttp
import asyncio
import discord
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont, ImageOps
import colorsys
from concurrent.futures import ThreadPoolExecutor
import re

class BannerImageUtil:
    _executor = ThreadPoolExecutor(max_workers=5)

    @staticmethod
    def _create_bg_sync(width, height, name):
        hash_val = sum(ord(c) for c in name)
        hue = abs(hash_val) % 360
        c1 = colorsys.hls_to_rgb(hue/360, 0.6, 0.5)
        c2 = colorsys.hls_to_rgb(((hue + 60) % 360)/360, 0.6, 0.4)
        base = Image.new('RGB', (width, height))
        for i in range(width):
            r = int((c1[0] + (c2[0] - c1[0]) * (i / width)) * 255)
            g = int((c1[1] + (c2[1] - c1[1]) * (i / width)) * 255)
            b = int((c1[2] + (c2[2] - c1[2]) * (i / width)) * 255)
            ImageDraw.Draw(base).line([(i, 0), (i, height)], fill=(r, g, b))
        return base

    @staticmethod
    def _get_emoji_image_url(emoji):
        # Discordのカスタム絵文字の形式: <:name:id> または <a:name:id>
        custom_match = re.match(r'<a?:[^:]+:(\d+)>', emoji)
        if custom_match:
            emoji_id = custom_match.group(1)
            return f"https://cdn.discordapp.com/emojis/{emoji_id}.png"
        # Unicode絵文字の場合、簡易的に対応（twemojiのようなライブラリが必要だが、ここでは省略）
        # 実際には twemoji や emoji ライブラリを使用
        return None

    @staticmethod
    def _process_sync(bg_data, event_name, avatar_data=None, emoji=None):
        width, height = 512, 80
        bg = Image.open(BytesIO(bg_data)).convert("RGBA") if bg_data else None
        if not bg: bg = BannerImageUtil._create_bg_sync(width, height, event_name).convert("RGBA")
        bg = ImageOps.fit(bg, (width, height))

        # オーバーレイとテキスト
        overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        d_ov = ImageDraw.Draw(overlay)
        for y in range(height):
            alpha = int((y / height) * 102)
            d_ov.line([(0, y), (width, y)], fill=(0, 0, 0, alpha))
        bg = Image.alpha_composite(bg, overlay)

        draw = ImageDraw.Draw(bg)
        try: font = ImageFont.truetype("data/font.ttf", 20)
        except: font = ImageFont.load_default()
        
        # テキストシャドウ
        text_x = 21
        text_y = height - 31
        draw.text((text_x + 1, text_y + 1), event_name, font=font, fill=(0, 0, 0, 200))
        draw.text((text_x, text_y), event_name, font=font, fill=(255, 255, 255, 255))

        # 絵文字処理
        if emoji:
            emoji_url = BannerImageUtil._get_emoji_image_url(emoji)
            if emoji_url:
                # ここでは簡易的に省略（実際には画像ダウンロードが必要）
                pass  # 絵文字画像を合成する処理を追加

        if avatar_data:
            av = Image.open(BytesIO(avatar_data)).convert("RGBA").resize((32, 32))
            mask = Image.new('L', (32, 32), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, 32, 32), fill=255)
            bg.paste(av, (width - 40, 8), mask)
            draw.ellipse((width-41, 7, width-7, 41), outline="white", width=2)

        buf = BytesIO()
        bg.save(buf, format='PNG')
        buf.seek(0)
        return buf

    @classmethod
    async def process_image(cls, loop, cover_url, event_name, avatar_url=None):
        async with aiohttp.ClientSession() as session:
            bg_d = None
            if cover_url:
                async with session.get(cover_url) as r: bg_d = await r.read()
            av_d = None
            if avatar_url:
                async with session.get(avatar_url) as r: av_d = await r.read()
            
            # CPU負荷の高い画像処理を別スレッドで実行（これがフリーズ対策の肝）
            return await loop.run_in_executor(cls._executor, cls._process_sync, bg_d, event_name, av_d)