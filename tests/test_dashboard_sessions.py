"""ダッシュボードのログインは、BOT を再起動しても保たれる"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.server as server
from web.server import Dashboard


class FakeBot:
    def get_guild(self, gid):
        return None

    def get_cog(self, name):
        return None


def test_sessions_survive_restart_and_store_only_hash(tmp_path, monkeypatch):
    path = str(tmp_path / "dashboard_sessions.json")
    monkeypatch.setattr(server, "SESSIONS_PATH", path)
    d = Dashboard(FakeBot(), "https://example.test", "dummy", 0)
    d.sessions[d._sid_key("cookie-value")] = {"user": {"id": "1", "name": "a", "avatar": ""}, "expires": time.time() + 60}
    d.sessions[d._sid_key("old")] = {"user": {"id": "2", "name": "b", "avatar": ""}, "expires": time.time() - 1}
    d._save_sessions()
    raw = open(path, encoding="utf-8").read()
    assert "cookie-value" not in raw
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"

    again = Dashboard(FakeBot(), "https://example.test", "dummy", 0)  # 再起動
    assert list(again.sessions) == [again._sid_key("cookie-value")]  # 期限切れは読み込まない

    class Req:
        cookies = {server.SESSION_COOKIE: "cookie-value"}
    assert again.session_user(Req())["id"] == "1"


def test_broken_file_is_ignored(tmp_path, monkeypatch):
    path = tmp_path / "dashboard_sessions.json"
    path.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(server, "SESSIONS_PATH", str(path))
    assert Dashboard(FakeBot(), "https://example.test", "dummy", 0).sessions == {}
