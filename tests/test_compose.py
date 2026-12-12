import asyncio
import os
import sys

import pytest

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import economy.db as edb
from economy import compose
from economy.compose import ComposeError


def v2(*blocks):
    return {"mode": "v2", "blocks": list(blocks)}


def test_v2_payload_shapes():
    doc = compose.normalize(v2(
        {"type": "text", "id": "t1", "content": "# お知らせ\n本文"},
        {"type": "section", "id": "s1", "texts": ["横の文字", ""],
         "accessory": {"kind": "image", "url": "upload:0123456789abcdef.png", "description": "画像"}},
        {"type": "separator", "id": "p1", "divider": False, "spacing": "large"},
        {"type": "container", "id": "c1", "accent": "#ff4655", "blocks": [
            {"type": "gallery", "id": "g1", "items": [{"url": "https://example.com/a.png"}]},
            {"type": "buttons", "id": "b1", "buttons": [
                {"id": "x1", "label": "サイト", "action": "link", "url": "https://example.com"},
                {"id": "x2", "label": "ロール", "action": "role", "role_id": "123", "style": "success"},
            ]},
        ]},
        {"type": "select", "id": "m1", "placeholder": "選ぶ", "options": [
            {"id": "o1", "label": "A", "action": "reply", "reply": "Aです"},
        ]},
    ))
    payload, uploads = compose.build_payload(doc, 7)
    assert payload["flags"] == 1 << 15
    types = [c["type"] for c in payload["components"]]
    assert types == [10, 9, 14, 17, 1]
    section = payload["components"][1]
    assert [c["content"] for c in section["components"]] == ["横の文字"]  # 空のテキストは消える
    assert section["accessory"]["media"]["url"] == "attachment://0123456789abcdef.png"
    assert uploads == ["0123456789abcdef.png"]
    assert payload["components"][2] == {"type": 14, "divider": False, "spacing": 2}
    container = payload["components"][3]
    assert container["accent_color"] == 0xFF4655
    link, role = container["components"][1]["components"]
    assert link == {"type": 2, "style": 5, "label": "サイト", "url": "https://example.com"}
    assert role["custom_id"] == "dzp:7:x2" and role["style"] == 3
    select = payload["components"][4]["components"][0]
    assert select["custom_id"] == "dzp:7:m1" and select["options"][0]["value"] == "o1"


def test_find_action_and_roles():
    doc = compose.normalize(v2(
        {"type": "container", "id": "c1", "blocks": [
            {"type": "buttons", "id": "b1", "buttons": [{"id": "x1", "label": "返事", "action": "reply", "reply": "こんにちは"}]}]},
        {"type": "select", "id": "m1", "options": [
            {"id": "o1", "label": "A", "action": "role", "role_id": "55"},
            {"id": "o2", "label": "B", "action": "reply", "reply": "B"}]},
    ))
    assert compose.find_action(doc, "x1")["reply"] == "こんにちは"
    assert compose.find_action(doc, "m1", "o1")["role_id"] == "55"
    assert compose.find_action(doc, "m1", "zz") is None
    assert compose.find_action(doc, "nope") is None
    assert compose.role_ids(doc) == {"55"}


def test_embed_payload():
    doc = compose.normalize({"mode": "embed", "content": "上の文字", "embeds": [{
        "color": "#0F1923", "title": "タイトル", "description": "本文", "fields": [{"name": "A", "value": "1", "inline": True},
                                                                                 {"name": "", "value": ""}],
        "image": "upload:fedcba9876543210.jpg", "footer": {"text": "フッター"}, "timestamp": True,
    }], "buttons": [{"id": f"b{i}", "label": str(i), "action": "link", "url": "https://example.com"} for i in range(7)]})
    payload, uploads = compose.build_payload(doc, 1)
    embed = payload["embeds"][0]
    assert embed["color"] == 0x0F1923 and embed["fields"] == [{"name": "A", "value": "1", "inline": True}]
    assert embed["image"]["url"] == "attachment://fedcba9876543210.jpg" and "timestamp" in embed
    assert [len(r["components"]) for r in payload["components"]] == [5, 2]
    assert uploads == ["fedcba9876543210.jpg"]


@pytest.mark.parametrize("doc, message", [
    ({"mode": "v2", "blocks": []}, "部品を1つ以上"),
    (v2({"type": "text", "id": "t1", "content": ""}), "テキストを入力"),
    (v2({"type": "text", "id": "t1", "content": "x" * 4001}), "4000文字"),
    (v2({"type": "container", "id": "c1", "blocks": [{"type": "container", "id": "c2", "blocks": []}]}), "ボックスの中にボックス"),
    (v2({"type": "buttons", "id": "b1", "buttons": [{"id": "x", "label": "a", "action": "link", "url": "javascript:alert(1)"}]}), "URL"),
    (v2({"type": "buttons", "id": "b1", "buttons": [{"id": "x", "label": "a", "action": "role"}]}), "ロールを選んで"),
    (v2({"type": "text", "id": "t1", "content": "a"}, {"type": "text", "id": "t1", "content": "b"}), "重なって"),
    (v2({"type": "text", "id": "BAD ID", "content": "a"}), "ID"),
    ({"mode": "embed", "content": "", "embeds": []}, "本文か埋め込み"),
    ({"mode": "embed", "embeds": [{"title": "", "description": ""}]}, "空です"),
    ({"mode": "embed", "embeds": [{"description": "x" * 4096}, {"description": "y" * 2000}]}, "6000"),
    ({"mode": "embed", "embeds": [{"title": "a", "image": "file:///etc/passwd"}]}, "URL"),
])
def test_rejects_bad_docs(doc, message):
    with pytest.raises(ComposeError) as err:
        compose.normalize(doc)
    assert message in str(err.value)


def test_component_limit():
    buttons = [{"type": "buttons", "id": f"b{i}", "buttons": [
        {"id": f"x{i}{j}", "label": "a", "action": "link", "url": "https://example.com"} for j in range(5)]} for i in range(7)]
    with pytest.raises(ComposeError) as err:
        compose.normalize(v2(*buttons))  # 7列 × (1 + 5) = 42
    assert "40" in str(err.value)


def test_save_list_and_mark_sent(tmp_path):
    edb.DB_PATH = str(tmp_path / "economy.db")

    async def run():
        doc = compose.normalize(v2({"type": "text", "id": "t1", "content": "# こんにちは"}))
        pid = await compose.save_post(1, None, "テスト", doc, 9)
        await compose.save_post(2, None, "別サーバー", doc, 9)
        assert [p["name"] for p in await compose.list_posts(1)] == ["テスト"]
        assert await compose.get_post(2, pid) is None  # 他のサーバーのものは見えない
        await compose.mark_sent(1, pid, 100, 200, "v2")
        post = await compose.get_post(1, pid)
        assert (post["channel_id"], post["message_id"], post["sent_mode"]) == ("100", "200", "v2")
        assert compose.summary(post["doc"]) == "こんにちは"
        await compose.delete_post(1, pid)
        assert await compose.list_posts(1) == []

    asyncio.run(run())
