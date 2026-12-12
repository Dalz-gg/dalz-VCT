"""ダッシュボードで作るメッセージ（埋め込み / コンポーネントV2）。

画面で組み立てた内容（doc）をここで確かめて、Discordに送る形（payload）に変える。
ボタンやメニューの「押したときの動き」（返事を出す・ロールを付け外し）は doc に残し、
押されたら cogs/compose.py が find_action で探して実行する。

doc の形
- 埋め込み: {"mode": "embed", "content": str, "embeds": [embed...], "buttons": [button...]}
- V2:      {"mode": "v2", "blocks": [block...]}
  block: text / section / gallery / separator / buttons / select / container（中に container 以外の block）
画像は https の URL か、ダッシュボードで上げた画像（"upload:<キー>"）。
"""
from __future__ import annotations

import json
import os
import re
import time

from economy import config
from economy import db as edb

UPLOAD_DIR = os.path.join(config.DATA_DIR, "dashboard_uploads")
UPLOAD_RE = re.compile(r"^upload:([0-9a-f]{16}\.(?:png|jpg|gif|webp))$")
ID_RE = re.compile(r"^[a-z0-9]{1,12}$")
URL_RE = re.compile(r"^https?://[^\s<>\"]{1,1990}$")
CUSTOM_PREFIX = "dzp"

STYLES = {"primary": 1, "secondary": 2, "success": 3, "danger": 4}
ACTIONS = ("link", "reply", "role")
BLOCK_TYPES = ("text", "section", "gallery", "separator", "buttons", "select", "container")

MAX_V2_COMPONENTS = 40
MAX_V2_TEXT = 4000
MAX_EMBED_TOTAL = 6000


class ComposeError(ValueError):
    """画面にそのまま出すエラー"""


# ==========================================
# 入力の確認（足りない・長すぎるものはエラー、空の項目は消す）
# ==========================================
def _text(value, limit: int, label: str, required=False) -> str:
    value = value if isinstance(value, str) else ""
    value = value.replace("\r\n", "\n").strip()
    if required and not value:
        raise ComposeError(f"{label}を入力してください。")
    if len(value) > limit:
        raise ComposeError(f"{label}は{limit}文字までです（いま{len(value)}文字）。")
    return value


def _id(value, label="部品") -> str:
    if not isinstance(value, str) or not ID_RE.match(value):
        raise ComposeError(f"{label}のIDが正しくありません。画面を開き直してください。")
    return value


def _url(value, label: str, image=False, required=False) -> str | None:
    value = (value or "").strip() if isinstance(value, str) else ""
    if not value:
        if required:
            raise ComposeError(f"{label}を入力してください。")
        return None
    if image and UPLOAD_RE.match(value):
        return value
    if not URL_RE.match(value):
        raise ComposeError(f"{label}は http:// か https:// で始まるURLにしてください。")
    return value


def _color(value) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", value.strip()):
        return int(value.strip().lstrip("#"), 16)
    raise ComposeError("色は #FF4655 のような形で指定してください。")


def _button(b: dict, where: str) -> dict:
    if not isinstance(b, dict):
        raise ComposeError(f"{where}のボタンが正しくありません。")
    action = b.get("action") if b.get("action") in ACTIONS else "link"
    out = {"id": _id(b.get("id"), "ボタン"), "label": _text(b.get("label"), 80, f"{where}のボタンの文字", required=True),
           "action": action}
    if action == "link":
        out["url"] = _url(b.get("url"), f"{where}のボタン「{out['label']}」のリンク先", required=True)
    else:
        out["style"] = b.get("style") if b.get("style") in STYLES else "primary"
        out.update(_action_body(b, f"ボタン「{out['label']}」"))
    return out


def _action_body(x: dict, label: str) -> dict:
    """返事 / ロールの付け外し（ボタンとメニューの選択肢で共通）"""
    if x.get("action") == "role":
        role_id = str(x.get("role_id") or "")
        if not role_id.isdigit():
            raise ComposeError(f"{label}で付け外しするロールを選んでください。")
        return {"role_id": role_id}
    return {"reply": _text(x.get("reply"), 2000, f"{label}を押したときの返事", required=True)}


def _image(item: dict, label: str) -> dict:
    return {"url": _url(item.get("url"), label, image=True, required=True),
            "description": _text(item.get("description"), 1024, f"{label}の説明"),
            "spoiler": bool(item.get("spoiler"))}


def _block(b: dict, inside_container=False) -> dict:
    if not isinstance(b, dict) or b.get("type") not in BLOCK_TYPES:
        raise ComposeError("知らない部品があります。画面を開き直してください。")
    kind = b["type"]
    out = {"type": kind, "id": _id(b.get("id"))}
    if kind == "text":
        out["content"] = _text(b.get("content"), MAX_V2_TEXT, "テキスト", required=True)
    elif kind == "section":
        texts = [_text(t, MAX_V2_TEXT, "横並びのテキスト") for t in (b.get("texts") or [])]
        texts = [t for t in texts if t]
        if not 1 <= len(texts) <= 3:
            raise ComposeError("横並び（セクション）のテキストは1〜3個にしてください。")
        out["texts"] = texts
        acc = b.get("accessory") or {}
        if acc.get("kind") == "button":
            out["accessory"] = {"kind": "button", **_button(acc, "横並び")}
        else:
            out["accessory"] = {"kind": "image", **_image(acc, "横並びの画像")}
    elif kind == "gallery":
        items = [_image(i, f"ギャラリーの{n + 1}枚目") for n, i in enumerate(b.get("items") or []) if isinstance(i, dict)]
        if not 1 <= len(items) <= 10:
            raise ComposeError("ギャラリーの画像は1〜10枚にしてください。")
        out["items"] = items
    elif kind == "separator":
        out["divider"] = bool(b.get("divider", True))
        out["spacing"] = "large" if b.get("spacing") == "large" else "small"
    elif kind == "buttons":
        buttons = [_button(x, "ボタン列") for x in (b.get("buttons") or [])]
        if not 1 <= len(buttons) <= 5:
            raise ComposeError("ボタン列のボタンは1〜5個にしてください。")
        out["buttons"] = buttons
    elif kind == "select":
        out["placeholder"] = _text(b.get("placeholder"), 150, "メニューの案内文")
        options = []
        for o in b.get("options") or []:
            if not isinstance(o, dict):
                continue
            opt = {"id": _id(o.get("id"), "選択肢"), "label": _text(o.get("label"), 100, "選択肢の名前", required=True),
                   "description": _text(o.get("description"), 100, "選択肢の説明"),
                   "action": "role" if o.get("action") == "role" else "reply"}
            opt.update(_action_body({**o, "action": opt["action"]}, f"選択肢「{opt['label']}」"))
            options.append(opt)
        if not 1 <= len(options) <= 25:
            raise ComposeError("メニューの選択肢は1〜25個にしてください。")
        out["options"] = options
    elif kind == "container":
        if inside_container:
            raise ComposeError("ボックスの中にボックスは入れられません。")
        out["accent"] = _color(b.get("accent"))
        out["spoiler"] = bool(b.get("spoiler"))
        out["blocks"] = [_block(x, inside_container=True) for x in (b.get("blocks") or [])]
        if not out["blocks"]:
            raise ComposeError("ボックスの中に部品を1つ以上入れてください。")
    return out


def _embed(e: dict, n: int) -> dict:
    label = f"{n}つ目の埋め込み"
    out = {
        "color": _color(e.get("color")),
        "author": {"name": _text((e.get("author") or {}).get("name"), 256, f"{label}の作者名"),
                   "url": _url((e.get("author") or {}).get("url"), f"{label}の作者リンク"),
                   "icon": _url((e.get("author") or {}).get("icon"), f"{label}の作者アイコン", image=True)},
        "title": _text(e.get("title"), 256, f"{label}のタイトル"),
        "url": _url(e.get("url"), f"{label}のタイトルのリンク"),
        "description": _text(e.get("description"), 4096, f"{label}の本文"),
        "fields": [],
        "image": _url(e.get("image"), f"{label}の大きい画像", image=True),
        "thumbnail": _url(e.get("thumbnail"), f"{label}の小さい画像", image=True),
        "footer": {"text": _text((e.get("footer") or {}).get("text"), 2048, f"{label}のフッター"),
                   "icon": _url((e.get("footer") or {}).get("icon"), f"{label}のフッターアイコン", image=True)},
        "timestamp": bool(e.get("timestamp")),
    }
    for f in (e.get("fields") or [])[:26]:
        if not isinstance(f, dict):
            continue
        name = _text(f.get("name"), 256, f"{label}の項目名")
        value = _text(f.get("value"), 1024, f"{label}の項目の内容")
        if name or value:
            if not (name and value):
                raise ComposeError(f"{label}の項目は、名前と内容の両方を入力してください。")
            out["fields"].append({"name": name, "value": value, "inline": bool(f.get("inline"))})
    if len(out["fields"]) > 25:
        raise ComposeError(f"{label}の項目は25個までです。")
    if not (out["title"] or out["description"] or out["fields"] or out["image"] or out["thumbnail"]
            or out["author"]["name"] or out["footer"]["text"]):
        raise ComposeError(f"{label}が空です。タイトルや本文を入力するか、埋め込みを消してください。")
    return out


def normalize(doc) -> dict:
    """画面から来た doc を確かめて、きれいにした doc を返す（だめなら ComposeError）"""
    if not isinstance(doc, dict) or doc.get("mode") not in ("embed", "v2"):
        raise ComposeError("内容が正しくありません。画面を開き直してください。")
    if doc["mode"] == "embed":
        out = {"mode": "embed", "content": _text(doc.get("content"), 2000, "メッセージ本文"),
               "embeds": [_embed(e, n + 1) for n, e in enumerate(doc.get("embeds") or []) if isinstance(e, dict)],
               "buttons": [_button(b, "下") for b in (doc.get("buttons") or [])]}
        if len(out["embeds"]) > 10:
            raise ComposeError("埋め込みは10個までです。")
        if len(out["buttons"]) > 25:
            raise ComposeError("ボタンは25個までです。")
        if not out["content"] and not out["embeds"]:
            raise ComposeError("本文か埋め込みを入れてください。")
        if embed_chars(out) > MAX_EMBED_TOTAL:
            raise ComposeError(f"埋め込みの文字数の合計は{MAX_EMBED_TOTAL}文字までです（いま{embed_chars(out)}文字）。")
    else:
        out = {"mode": "v2", "blocks": [_block(b) for b in (doc.get("blocks") or [])]}
        if not out["blocks"]:
            raise ComposeError("部品を1つ以上入れてください。")
        count, chars = v2_counts(out["blocks"])
        if count > MAX_V2_COMPONENTS:
            raise ComposeError(f"部品の数が多すぎます（{count} / {MAX_V2_COMPONENTS}）。ボタンや選択肢も1つずつ数えます。")
        if chars > MAX_V2_TEXT:
            raise ComposeError(f"テキストの合計は{MAX_V2_TEXT}文字までです（いま{chars}文字）。")
    ids = list(_all_ids(out))
    if len(ids) != len(set(ids)):
        raise ComposeError("部品のIDが重なっています。画面を開き直してください。")
    return out


def embed_chars(doc: dict) -> int:
    total = 0
    for e in doc["embeds"]:
        total += len(e["title"]) + len(e["description"]) + len(e["author"]["name"]) + len(e["footer"]["text"])
        total += sum(len(f["name"]) + len(f["value"]) for f in e["fields"])
    return total


def v2_counts(blocks: list) -> tuple[int, int]:
    """(部品の数, テキストの文字数) — Discord の上限を数える"""
    count = chars = 0
    for b in blocks:
        count += 1
        if b["type"] == "text":
            chars += len(b["content"])
        elif b["type"] == "section":
            count += len(b["texts"]) + 1
            chars += sum(len(t) for t in b["texts"])
        elif b["type"] == "buttons":
            count += len(b["buttons"])
        elif b["type"] == "select":
            count += 1
        elif b["type"] == "container":
            c, t = v2_counts(b["blocks"])
            count, chars = count + c, chars + t
    return count, chars


def _all_ids(doc: dict):
    """ボタン・メニュー・選択肢のID（重なりの確認と、押されたときの検索に使う）"""
    def from_blocks(blocks):
        for b in blocks:
            yield b["id"]
            if b["type"] == "buttons":
                yield from (x["id"] for x in b["buttons"])
            elif b["type"] == "section" and b["accessory"]["kind"] == "button":
                yield b["accessory"]["id"]
            elif b["type"] == "select":
                yield from (o["id"] for o in b["options"])
            elif b["type"] == "container":
                yield from from_blocks(b["blocks"])
    if doc["mode"] == "embed":
        yield from (b["id"] for b in doc["buttons"])
    else:
        yield from from_blocks(doc["blocks"])


# ==========================================
# Discord に送る形にする
# ==========================================
def custom_id(post_id: int, elem_id: str) -> str:
    return f"{CUSTOM_PREFIX}:{post_id}:{elem_id}"


def _media(url: str, uploads: list) -> str:
    m = UPLOAD_RE.match(url)
    if m:
        if m.group(1) not in uploads:
            uploads.append(m.group(1))
        return f"attachment://{m.group(1)}"
    return url


def _button_json(b: dict, post_id: int) -> dict:
    if b["action"] == "link":
        return {"type": 2, "style": 5, "label": b["label"], "url": b["url"]}
    return {"type": 2, "style": STYLES[b["style"]], "label": b["label"], "custom_id": custom_id(post_id, b["id"])}


def _v2_json(b: dict, post_id: int, uploads: list) -> dict:
    kind = b["type"]
    if kind == "text":
        return {"type": 10, "content": b["content"]}
    if kind == "section":
        acc = b["accessory"]
        accessory = (_button_json(acc, post_id) if acc["kind"] == "button" else
                     {"type": 11, "media": {"url": _media(acc["url"], uploads)}, "description": acc["description"] or None,
                      "spoiler": acc["spoiler"]})
        return {"type": 9, "components": [{"type": 10, "content": t} for t in b["texts"]], "accessory": accessory}
    if kind == "gallery":
        return {"type": 12, "items": [{"media": {"url": _media(i["url"], uploads)}, "description": i["description"] or None,
                                       "spoiler": i["spoiler"]} for i in b["items"]]}
    if kind == "separator":
        return {"type": 14, "divider": b["divider"], "spacing": 2 if b["spacing"] == "large" else 1}
    if kind == "buttons":
        return {"type": 1, "components": [_button_json(x, post_id) for x in b["buttons"]]}
    if kind == "select":
        select = {"type": 3, "custom_id": custom_id(post_id, b["id"]),
                  "options": [{"label": o["label"], "value": o["id"], **({"description": o["description"]} if o["description"] else {})}
                              for o in b["options"]]}
        if b["placeholder"]:
            select["placeholder"] = b["placeholder"]
        return {"type": 1, "components": [select]}
    container = {"type": 17, "components": [_v2_json(x, post_id, uploads) for x in b["blocks"]], "spoiler": b["spoiler"]}
    if b["accent"] is not None:
        container["accent_color"] = b["accent"]
    return container


def _embed_json(e: dict, uploads: list) -> dict:
    out = {}
    for key in ("title", "url", "description"):
        if e[key]:
            out[key] = e[key]
    if e["color"] is not None:
        out["color"] = e["color"]
    if e["author"]["name"]:
        out["author"] = {"name": e["author"]["name"]}
        if e["author"]["url"]:
            out["author"]["url"] = e["author"]["url"]
        if e["author"]["icon"]:
            out["author"]["icon_url"] = _media(e["author"]["icon"], uploads)
    if e["fields"]:
        out["fields"] = e["fields"]
    if e["image"]:
        out["image"] = {"url": _media(e["image"], uploads)}
    if e["thumbnail"]:
        out["thumbnail"] = {"url": _media(e["thumbnail"], uploads)}
    if e["footer"]["text"]:
        out["footer"] = {"text": e["footer"]["text"]}
        if e["footer"]["icon"]:
            out["footer"]["icon_url"] = _media(e["footer"]["icon"], uploads)
    if e["timestamp"]:
        out["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return out


def build_payload(doc: dict, post_id: int) -> tuple[dict, list[str]]:
    """normalize 済みの doc → (Discord に送る JSON, 添付する画像のキー)"""
    uploads: list[str] = []
    if doc["mode"] == "embed":
        payload = {"content": doc["content"], "embeds": [_embed_json(e, uploads) for e in doc["embeds"]]}
        rows = [doc["buttons"][i:i + 5] for i in range(0, len(doc["buttons"]), 5)]
        payload["components"] = [{"type": 1, "components": [_button_json(b, post_id) for b in row]} for row in rows]
    else:
        payload = {"flags": 1 << 15, "components": [_v2_json(b, post_id, uploads) for b in doc["blocks"]]}
    return payload, uploads


def find_action(doc: dict, elem_id: str, value: str | None = None) -> dict | None:
    """押されたボタン / 選ばれた選択肢の動き（{"action": "reply"|"role", ...}）"""
    def from_buttons(buttons):
        for b in buttons:
            if b["id"] == elem_id and b["action"] != "link":
                return b
        return None

    def from_blocks(blocks):
        for b in blocks:
            if b["type"] == "buttons":
                hit = from_buttons(b["buttons"])
            elif b["type"] == "section" and b["accessory"]["kind"] == "button":
                hit = from_buttons([b["accessory"]])
            elif b["type"] == "select" and b["id"] == elem_id:
                hit = next((o for o in b["options"] if o["id"] == value), None)
            elif b["type"] == "container":
                hit = from_blocks(b["blocks"])
            else:
                hit = None
            if hit:
                return hit
        return None

    return from_buttons(doc["buttons"]) if doc["mode"] == "embed" else from_blocks(doc["blocks"])


def role_ids(doc: dict) -> set[str]:
    """付け外しに使うロール（送る前に、付けられるロールか確かめる）"""
    found = set()

    def visit(x):
        if isinstance(x, dict):
            if x.get("action") == "role" and x.get("role_id"):
                found.add(x["role_id"])
            for v in x.values():
                visit(v)
        elif isinstance(x, list):
            for v in x:
                visit(v)
    visit(doc)
    return found


def summary(doc: dict) -> str:
    """一覧に出す短い説明"""
    if doc["mode"] == "embed":
        first = next((e for e in doc["embeds"] if e["title"] or e["description"]), None)
        text = doc["content"] or (first and (first["title"] or first["description"])) or "埋め込み"
    else:
        def first_text(blocks):
            for b in blocks:
                if b["type"] == "text":
                    return b["content"]
                if b["type"] == "section":
                    return b["texts"][0]
                if b["type"] == "container":
                    t = first_text(b["blocks"])
                    if t:
                        return t
            return None
        text = first_text(doc["blocks"]) or "コンポーネントV2"
    text = re.sub(r"^[#>\-\s*]+", "", text.strip().splitlines()[0] if text.strip() else "")
    return text[:60]


# ==========================================
# 保存（data/economy.db の dashboard_posts）
# ==========================================
def _row(r) -> dict:
    return {**dict(r), "doc": json.loads(r["doc"])}


async def list_posts(guild_id) -> list[dict]:
    db = await edb.EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM dashboard_posts WHERE guild_id = ? ORDER BY updated_at DESC LIMIT 200",
                              (str(guild_id),)) as cur:
            return [_row(r) for r in await cur.fetchall()]
    finally:
        await db.close()


async def get_post(guild_id, post_id: int) -> dict | None:
    db = await edb.EconomyDB._connect()
    try:
        async with db.execute("SELECT * FROM dashboard_posts WHERE id = ? AND guild_id = ?", (int(post_id), str(guild_id))) as cur:
            row = await cur.fetchone()
        return _row(row) if row else None
    finally:
        await db.close()


async def save_post(guild_id, post_id: int | None, name: str, doc: dict, user_id) -> int:
    now = time.time()
    db = await edb.EconomyDB._connect()
    try:
        if post_id is None:
            cur = await db.execute(
                "INSERT INTO dashboard_posts (guild_id, name, mode, doc, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(guild_id), name, doc["mode"], json.dumps(doc, ensure_ascii=False), str(user_id), now, now))
            post_id = cur.lastrowid
        else:
            await db.execute("UPDATE dashboard_posts SET name = ?, mode = ?, doc = ?, updated_at = ? WHERE id = ? AND guild_id = ?",
                             (name, doc["mode"], json.dumps(doc, ensure_ascii=False), now, int(post_id), str(guild_id)))
        await db.commit()
        return int(post_id)
    finally:
        await db.close()


async def mark_sent(guild_id, post_id: int, channel_id, message_id, mode: str, webhook_id=None):
    """送ったメッセージを覚えておく（次の送信はこのメッセージの編集になる）。message_id=None で忘れる"""
    db = await edb.EconomyDB._connect()
    try:
        await db.execute("UPDATE dashboard_posts SET channel_id = ?, message_id = ?, webhook_id = ?, sent_mode = ?, sent_at = ? "
                         "WHERE id = ? AND guild_id = ?",
                         (str(channel_id) if message_id else None, str(message_id) if message_id else None,
                          str(webhook_id) if webhook_id else None, mode if message_id else None,
                          time.time() if message_id else None, int(post_id), str(guild_id)))
        await db.commit()
    finally:
        await db.close()


async def delete_post(guild_id, post_id: int):
    db = await edb.EconomyDB._connect()
    try:
        await db.execute("DELETE FROM dashboard_posts WHERE id = ? AND guild_id = ?", (int(post_id), str(guild_id)))
        await db.commit()
    finally:
        await db.close()


def upload_path(guild_id, key: str) -> str:
    return os.path.join(UPLOAD_DIR, str(guild_id), key)
