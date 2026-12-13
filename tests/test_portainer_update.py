"""portainer/update.py: GitHub の最新版を反映するときに、データ・.env・Tailscale の状態を壊さないこと。"""
import io
import os
import sys
import tarfile

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(__file__)), "portainer"))

import update  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def make_tar(tmp_path, files):
    path = tmp_path / "src.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"dalz-VCT-main/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def test_update_keeps_data_and_secrets(tmp_path):
    app = tmp_path / "app"
    write(app / ".env", "DISCORD_TOKEN=secret")
    write(app / "main.py", "old")
    write(app / "cogs" / "old_cog.py", "removed on GitHub")
    write(app / "cogs" / "vct.py", "old vct")
    write(app / "data" / "economy.db", "members")
    write(app / "data" / "images" / "a.png", "old image")
    write(app / "tailscale" / "state" / "tailscaled.state", "login")
    write(app / "tailscale" / "serve.json", "old serve")

    tar = make_tar(tmp_path, {
        "main.py": "new",
        "requirements.txt": "discord.py",
        "cogs/vct.py": "new vct",
        "cogs/blackjack.py": "new cog",
        "data/images/a.png": "new image",
        "tailscale/serve.json": "new serve",
        "tailscale/state/evil": "must not be written",
        ".env": "must not be written",
    })
    src = update.extract(str(tar), str(tmp_path / "x"))
    update.apply_tree(src, str(app))

    assert read(app / "main.py") == "new"
    assert read(app / "requirements.txt") == "discord.py"
    # cogs/ は入れ替え（GitHub で消したファイルも消える）
    assert sorted(os.listdir(app / "cogs")) == ["blackjack.py", "vct.py"]
    assert read(app / "cogs" / "vct.py") == "new vct"
    # データ・秘密・Tailscale の状態はそのまま
    assert read(app / ".env") == "DISCORD_TOKEN=secret"
    assert read(app / "data" / "economy.db") == "members"
    assert read(app / "tailscale" / "state" / "tailscaled.state") == "login"
    assert not (app / "tailscale" / "state" / "evil").exists()
    # GitHub にあるファイルは上書き
    assert read(app / "data" / "images" / "a.png") == "new image"
    assert read(app / "tailscale" / "serve.json") == "new serve"
    # 一時ファイルが残らない
    leftovers = [p for p in app.rglob("*") if ".update-" in p.name]
    assert leftovers == []


def test_keep_data_only_adds_missing_files(tmp_path):
    """Portainer（イメージ）で動かすとき：データフォルダの既存ファイルは上書きしない・持ち主も変えない"""
    app = tmp_path / "app"
    write(app / "main.py", "old")
    write(app / "data" / "economy.db", "members")
    write(app / "data" / "welcome_bg.png", "custom background")
    write(app / "data" / "images" / "a.png", "edited on server")

    tar = make_tar(tmp_path, {
        "main.py": "new",
        "data/welcome_bg.png": "default background",
        "data/images/a.png": "default image",
        "data/images/b.png": "new image",
    })
    src = update.extract(str(tar), str(tmp_path / "x"))

    calls = []
    original = os.chown
    os.chown = lambda *a, **k: calls.append(a)
    try:
        update.apply_tree(src, str(app), keep_data=True, chown=False)
    finally:
        os.chown = original

    assert read(app / "main.py") == "new"
    assert read(app / "data" / "economy.db") == "members"
    assert read(app / "data" / "welcome_bg.png") == "custom background"
    assert read(app / "data" / "images" / "a.png") == "edited on server"
    assert read(app / "data" / "images" / "b.png") == "new image"
    assert calls == []


def test_replace_dir_when_rename_is_cross_device(tmp_path, monkeypatch):
    """Docker のイメージのフォルダは rename できない（EXDEV）。そのときも入れ替えられること"""
    import errno

    app = tmp_path / "app"
    write(app / "cogs" / "old.py", "old")
    tar = make_tar(tmp_path, {"main.py": "new", "cogs/new.py": "new"})
    src = update.extract(str(tar), str(tmp_path / "x"))

    real_rename = os.rename

    def rename(a, b):
        if str(b).endswith(".update-old"):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_rename(a, b)

    monkeypatch.setattr(update.os, "rename", rename)
    update.apply_tree(src, str(app), keep_data=True, chown=False)

    assert sorted(os.listdir(app / "cogs")) == ["new.py"]
    assert [p for p in app.rglob("*") if ".update-" in p.name] == []
