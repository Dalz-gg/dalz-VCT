"""Apex のマップローテーションの記録と予想（economy/apex_maps.py・cogs/apex.py のインフォボード用カード）"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from economy import apex_maps as AM

H = 3600
CYCLE = [("Kings Canyon", 90 * 60), ("World's Edge", 60 * 60), ("Olympus", 90 * 60), ("E-District", 60 * 60)]


def rotations(start, n):
    out, t = [], start
    for i in range(n):
        name, length = CYCLE[i % len(CYCLE)]
        out.append({"map": name, "start": t, "end": t + length})
        t += length
    return out


def test_add_dedupes_and_sorts():
    h = AM.add([], {"map": "A", "start": 200, "end": 300})
    h = AM.add(h, {"map": "B", "start": 100, "end": 200})
    h = AM.add(h, {"map": "A2", "start": 230, "end": 330})  # 同じ開始時刻（2 分以内）は上書き
    assert [x["map"] for x in h] == ["B", "A2"]
    assert AM.add(h, {"map": "C", "start": 10, "end": 5}) == h  # 長さが変なものは入れない


def test_upcoming_predicts_from_history():
    past = rotations(0, 10)
    cur, nxt = rotations(0, 12)[10], rotations(0, 12)[11]
    history = []
    for r in past + [cur, nxt]:
        history = AM.add(history, r)
    up = AM.upcoming(history, cur, nxt)
    assert len(up) == 4 and up[0] == {**nxt, "predicted": False}
    expected = rotations(0, 15)[12:15]
    assert [(u["map"], u["start"], u["end"]) for u in up[1:]] == [(r["map"], r["start"], r["end"]) for r in expected]
    assert all(u["predicted"] for u in up[1:])


def test_upcoming_without_history_shows_only_next():
    cur, nxt = rotations(0, 2)
    assert AM.upcoming([], cur, nxt) == [{**nxt, "predicted": False}]
    assert AM.upcoming([], cur, None) == []
    # 途中が抜けている記録からは予想しない
    gap = rotations(0, 6)
    del gap[3]
    cur2, nxt2 = rotations(0, 10)[8], rotations(0, 10)[9]
    assert len(AM.upcoming(gap, cur2, nxt2)) == 1


def test_schedule_embed():
    from cogs import apex as cog
    info = {"current_name": "Kings Canyon", "start_ts": 0, "end_ts": 5400, "next_name": "World's Edge",
            "next_start_ts": 5400, "next_end_ts": 9000, "asset": None}
    up = [{"map": "World's Edge", "start": 5400, "end": 9000, "predicted": False},
          {"map": "Olympus", "start": 9000, "end": 14400, "predicted": True}]
    em = cog.build_schedule_embed("カジュアル", info, up, 0)
    assert not em.fields and "### Kings Canyon" in em.description
    assert "<t:5400:t> 〜 <t:9000:t>　**World's Edge**\n" in em.description and "**Olympus**　予想" in em.description
    assert "記録が貯まると" in em.description  # 4 つそろっていない
    full = up + [{"map": "E-District", "start": 14400, "end": 18000, "predicted": True},
                 {"map": "Kings Canyon", "start": 18000, "end": 23400, "predicted": True}]
    assert "記録が貯まると" not in cog.build_schedule_embed("ランク", info, full, 0).description
    info2 = dict(info, next_end_ts=None)
    assert cog.extract_map_info({"ranked": {"current": {"map": "A", "start": 1, "end": 2},
                                            "next": {"map": "B", "start": 2, "end": 90000}}}, "ranked")["next_end_ts"] == 90000
