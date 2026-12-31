"""Apex の画像（ランダムのレジェンド・武器・マップ、インフォボードのシーズン画像）を BOT が取ってきて、ファイルとして送る。

Discord に画像の URL だけを渡すと、相手のサイトの都合で画像が出ないことがあるため、
一度取ってきて小さくし、data/apex_images/ に保存して使い回す（data/ はコミットしない）。
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import os

import aiohttp
from PIL import Image

from economy import config

CACHE_DIR = os.path.join(config.DATA_DIR, "apex_images")
MAX_WIDTH = 960
MEMORY_LIMIT = 80   # メモリに置いておく枚数


def _shrink(raw: bytes) -> tuple[bytes, str]:
    """幅を MAX_WIDTH までに縮める。透明があれば PNG、無ければ JPEG"""
    img = Image.open(io.BytesIO(raw))
    img.load()
    if img.width > MAX_WIDTH:
        img = img.resize((MAX_WIDTH, round(img.height * MAX_WIDTH / img.width)), Image.LANCZOS)
    out = io.BytesIO()
    if img.mode in ("RGBA", "LA", "P"):
        img.convert("RGBA").save(out, "PNG", optimize=True)
        return out.getvalue(), "png"
    img.convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue(), "jpg"


class ImageStore:
    def __init__(self, cache_dir: str = CACHE_DIR):
        self.cache_dir = cache_dir
        self.memory: dict[str, tuple[bytes, str]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.session: aiohttp.ClientSession | None = None

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def _path(self, url: str, ext: str) -> str:
        return os.path.join(self.cache_dir, hashlib.sha1(url.encode()).hexdigest()[:20] + "." + ext)

    def _from_disk(self, url: str):
        for ext in ("png", "jpg"):
            path = self._path(url, ext)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    return f.read(), ext
        return None

    async def _download(self, url: str) -> bytes:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                                 headers={"User-Agent": "Mozilla/5.0 (compatible; DalzBot/1.0)"})
        async with self.session.get(url) as resp:
            if resp.status != 200 or not resp.headers.get("Content-Type", "").startswith("image"):
                raise ValueError(f"HTTP {resp.status}")
            return await resp.read()

    async def get(self, url: str) -> tuple[bytes, str] | None:
        """(画像のバイト列, 拡張子)。取れなければ None"""
        if url in self.memory:
            return self.memory[url]
        async with self.locks.setdefault(url, asyncio.Lock()):
            if url in self.memory:
                return self.memory[url]
            hit = await asyncio.to_thread(self._from_disk, url)
            if not hit:
                try:
                    hit = await asyncio.to_thread(_shrink, await self._download(url))
                except Exception as err:  # 通信・画像の形式のどちらで失敗しても、画像なしで続ける
                    print(f"[ApexImages] 取れませんでした: {url[:80]} ({err})")
                    return None
                try:
                    os.makedirs(self.cache_dir, exist_ok=True)
                    with open(self._path(url, hit[1]), "wb") as f:
                        f.write(hit[0])
                except OSError:
                    pass
            if len(self.memory) >= MEMORY_LIMIT:
                self.memory.pop(next(iter(self.memory)))
            self.memory[url] = hit
            return hit

    async def warm(self, urls, pause: float = 0.5):
        """まだ保存していない画像を、少しずつ取っておく（起動したとき）"""
        for url in urls:
            if await asyncio.to_thread(self._from_disk, url):
                continue
            await self.get(url)
            await asyncio.sleep(pause)
