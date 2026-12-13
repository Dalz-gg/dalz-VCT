"""GitHub の最新版をダウンロードして、BOT のフォルダのプログラムを入れ替える（Portainer で起動するとき用）。

触らないもの: .env、data/ の中のデータ（データベース・設定・アップロード画像など）、tailscale/state/
入れ替え方:
  ・cogs/ economy/ web/ vctfan/ portainer/ tests/ はフォルダごと入れ替える（GitHub で消したファイルも消える）
  ・data/ と tailscale/ は GitHub にあるファイル（画像・serve.json）だけ上書きする
    UPDATE_DATA=missing のときは data/ に無いファイルだけ足す（サーバーのデータフォルダを上書きしない）
  ・それ以外（main.py・requirements.txt など）は上書きする
  ・書き込みは一時ファイル → 置き換えの順（動いている boot.sh を壊さない）
  ・持ち主はフォルダに合わせる（UPDATE_CHOWN=0 なら変えない）

使い方: python portainer/update.py
  環境変数 UPDATE_REPO / UPDATE_BRANCH / APP_DIR / UPDATE_DATA / UPDATE_CHOWN で変えられる
"""
import errno
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request

REPO = os.environ.get("UPDATE_REPO", "Dalz-gg/dalz-VCT")
BRANCH = os.environ.get("UPDATE_BRANCH", "main")
APP_DIR = os.environ.get("APP_DIR", "/app")
KEEP_DATA = os.environ.get("UPDATE_DATA", "") == "missing"
CHOWN = os.environ.get("UPDATE_CHOWN", "1") != "0"

REPLACE_DIRS = {"cogs", "economy", "web", "vctfan", "portainer", "tests"}
NEVER = {".env", ".git", ".venv"}
NEVER_PATHS = {os.path.join("tailscale", "state")}


def _owner(app_dir):
    st = os.stat(app_dir)
    return st.st_uid, st.st_gid


def _chown(path, owner):
    if owner is None:
        return
    try:
        os.chown(path, *owner)
    except OSError:
        pass


def _put(src, dst, owner):
    """1ファイルを置き換える（一時ファイルに書いてから入れ替える）"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".update-tmp"
    shutil.copyfile(src, tmp)
    shutil.copymode(src, tmp)
    _chown(tmp, owner)
    os.replace(tmp, dst)


def _chown_tree(path, owner):
    _chown(path, owner)
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            _chown(os.path.join(root, name), owner)


def _replace_dir(src, dst, owner):
    """フォルダごと入れ替える"""
    new, old = dst + ".update-new", dst + ".update-old"
    for leftover in (new, old):
        if os.path.exists(leftover):
            shutil.rmtree(leftover)
    shutil.copytree(src, new)
    _chown_tree(new, owner)
    if os.path.exists(dst):
        try:
            os.rename(dst, old)
        except OSError as err:
            # Docker のイメージに入っているフォルダは名前を変えられない（overlayfs の EXDEV）ので、消してから置く
            if err.errno != errno.EXDEV:
                raise
            shutil.rmtree(dst)
    os.rename(new, dst)
    if os.path.exists(old):
        shutil.rmtree(old)


def _merge_dir(src, dst, rel, owner, only_missing=False):
    """GitHub にあるファイルだけ上書きする（ほかのファイルは残す）。only_missing なら無いファイルだけ足す"""
    for root, dirs, files in os.walk(src):
        sub = os.path.relpath(root, src)
        dirs[:] = [d for d in dirs if os.path.normpath(os.path.join(rel, sub, d)) not in NEVER_PATHS]
        for name in files:
            target = os.path.join(dst, sub, name)
            if only_missing and os.path.exists(target):
                continue
            _put(os.path.join(root, name), os.path.normpath(target), owner)
            _chown(os.path.dirname(os.path.normpath(target)), owner)


def apply_tree(src_root, app_dir, keep_data=False, chown=True):
    """展開した最新版（src_root）を app_dir に反映する。反映した項目の名前を返す
    keep_data: data/ は無いファイルだけ足す / chown: 持ち主を app_dir に合わせる"""
    owner = _owner(app_dir) if chown else None
    done = []
    for name in sorted(os.listdir(src_root)):
        if name in NEVER:
            continue
        src = os.path.join(src_root, name)
        dst = os.path.join(app_dir, name)
        if os.path.isdir(src):
            if name in REPLACE_DIRS:
                _replace_dir(src, dst, owner)
            else:
                _merge_dir(src, dst, name, owner, only_missing=keep_data and name == "data")
        else:
            _put(src, dst, owner)
        done.append(name)
    return done


def extract(tar_path, dest):
    """GitHub のアーカイブを展開して、中のフォルダ（dalz-VCT-main/）の場所を返す"""
    with tarfile.open(tar_path, "r:gz") as tar:
        try:
            tar.extractall(dest, filter="data")
        except TypeError:  # 古い Python
            members = [m for m in tar.getmembers() if not (m.name.startswith("/") or ".." in m.name.split("/"))]
            tar.extractall(dest, members=members)
    tops = [d for d in os.listdir(dest) if os.path.isdir(os.path.join(dest, d))]
    if len(tops) != 1:
        raise RuntimeError("アーカイブの形が想定と違います")
    return os.path.join(dest, tops[0])


def main():
    url = f"https://codeload.github.com/{REPO}/tar.gz/refs/heads/{BRANCH}"
    print(f"[update] {REPO} の {BRANCH} をダウンロードしています")
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = os.path.join(tmp, "src.tar.gz")
        req = urllib.request.Request(url, headers={"User-Agent": "dalz-vct-bot-updater"})
        with urllib.request.urlopen(req, timeout=60) as res, open(tar_path, "wb") as out:
            shutil.copyfileobj(res, out)
        src_root = extract(tar_path, os.path.join(tmp, "src"))
        if not os.path.exists(os.path.join(src_root, "main.py")):
            raise RuntimeError("main.py が見つかりません")
        done = apply_tree(src_root, APP_DIR, keep_data=KEEP_DATA, chown=CHOWN)
    print(f"[update] 最新版にしました（{len(done)} 項目）")


if __name__ == "__main__":
    try:
        main()
    except Exception as err:  # noqa: BLE001 — 更新に失敗しても BOT は起動させる
        print(f"[update] 失敗: {err}", file=sys.stderr)
        sys.exit(1)
