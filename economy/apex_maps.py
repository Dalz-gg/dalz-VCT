"""Apex のマップローテーションの記録と、この先の予想（Apex インフォボードの「マップ」ボタン）。

Apex Legends Status の API（/maprotation）は「今」と「次」のマップしか返さない。
そこで BOT が見たローテーションを data/apex_map_history.json に記録しておき、
「今」と「次」と同じ並びが前にあったら、そのあとに来た順番と長さで「次の次」から先を予想する（画面では「予想」と書く）。
記録が足りないうちは、分かる分（今と次）だけを出す。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HISTORY_FILE = Path(__file__).resolve().parent.parent / "data" / "apex_map_history.json"
KEEP = 300          # モードごとに残す数
TOLERANCE = 120     # 時刻のずれ（秒）はこのくらいまで同じとみなす


def _same_slot(a: dict, b: dict) -> bool:
    """マップと長さが同じ"""
    return a["map"] == b["map"] and abs((a["end"] - a["start"]) - (b["end"] - b["start"])) <= TOLERANCE


def add(history: list[dict], slot: dict) -> list[dict]:
    """ローテーション 1 つを記録する（同じ開始時刻のものは上書き）。古い順に並べて返す"""
    if not slot.get("map") or not slot.get("start") or not slot.get("end") or slot["end"] <= slot["start"]:
        return history
    item = {"map": str(slot["map"]), "start": int(slot["start"]), "end": int(slot["end"])}
    out = [h for h in history if abs(h["start"] - item["start"]) > TOLERANCE]
    out.append(item)
    out.sort(key=lambda h: h["start"])
    return out[-KEEP:]


def _contiguous(seq: list[dict]) -> bool:
    return all(abs(b["start"] - a["end"]) <= TOLERANCE for a, b in zip(seq, seq[1:]))


def upcoming(history: list[dict], current: dict, nxt: dict | None, count: int = 4) -> list[dict]:
    """今のあとの count 個: [{"map", "start", "end", "predicted"}]。1 つ目は API の「次」（予想ではない）"""
    if not nxt:
        return []
    out = [{**nxt, "predicted": False}]
    # 前に「今 → 次」と同じ並びがあった場所を、新しいほうから探す（今より前に終わったものだけ）
    past = [h for h in history if h["end"] <= current["start"] + TOLERANCE]
    # 並びは繰り返すので、記録の続きに「今」「次」もつなげて読む（記録が 1 周分ちょっとでも先まで出せる）
    seq = past + [current, nxt]
    for i in range(len(past) - 2, -1, -1):
        if not (_same_slot(past[i], current) and _same_slot(past[i + 1], nxt)):
            continue
        follow = seq[i + 1:i + 1 + count]
        if len(follow) < 2 or not _contiguous(follow):
            continue
        t = nxt["end"]
        for h in follow[1:count]:
            length = h["end"] - h["start"]
            out.append({"map": h["map"], "start": t, "end": t + length, "predicted": True})
            t += length
        break
    return out[:count]


def load() -> dict[str, list[dict]]:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(v, list)} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: dict[str, list[dict]]):
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, HISTORY_FILE)
