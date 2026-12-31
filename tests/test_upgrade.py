"""The program replacing itself, with small stand-in files."""
import hashlib

import pytest

from gzwhelper import upgrade
from gzwhelper.upgrade import FILES, Upgrade

NEW = b"new version " * 100000


class Web:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        return (self.data[i:i + n] for i in range(0, len(self.data), n))


def asset(**more):
    return {"browser_download_url": FILES + "v1.8/Gray-Zone-helper.exe", "size": len(NEW), "digest": "sha256:" + hashlib.sha256(NEW).hexdigest()} | more


@pytest.fixture
def up(tmp_path):
    exe = tmp_path / "somewhere" / "My helper.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"old version")
    return Upgrade("1.7", exe, tmp_path / "home", True)


def test_it_swaps_itself_and_cleans_up(up):
    assert not up.install() and up.fetch("1.8", asset(), lambda u: Web(NEW), lambda p: True)
    assert up.ready()["version"] == "1.8" and up.exe.read_bytes() == b"old version"         # nothing changes while you play
    assert up.fetch("1.8", asset(), lambda u: 1 / 0)                                        # not fetched twice
    started = []
    assert up.install(lambda: started.append(1)) and started == [1]
    assert up.exe.read_bytes() == NEW and up.old.read_bytes() == b"old version" and not up.ready()
    up.opened()
    assert [f.name for f in up.exe.parent.iterdir()] == ["My helper.exe"]


@pytest.mark.parametrize("a, data, runs", [(asset(), NEW[:-5], True), (asset(), NEW[:-1] + b"x", True), (asset(), NEW, False), (asset(digest=None), NEW, True),
                                           (asset(browser_download_url="https://example.com/x.exe"), NEW, True)])
def test_a_bad_file_never_gets_in(up, a, data, runs):
    with pytest.raises(ValueError):
        up.fetch("1.8", a, lambda u: Web(data), lambda p: runs)
    assert not up.ready() and not up.install() and up.exe.read_bytes() == b"old version" and not list(up.dir.glob("*.exe") if up.dir.exists() else [])


def test_a_failed_swap_leaves_the_old_one(up, monkeypatch):
    up.fetch("1.8", asset(), lambda u: Web(NEW), lambda p: True)
    real = upgrade.os.replace
    monkeypatch.setattr(upgrade.os, "replace", lambda a, b: real(a, b) if ".new" not in str(a) else (_ for _ in ()).throw(PermissionError()))
    assert not up.install(lambda: 1 / 0) and up.exe.read_bytes() == b"old version" and up.ready()
    up.new.write_bytes(b"z" * len(NEW))                 # changed on the disk
    assert not up.install(lambda: 1 / 0) and not up.ready()


def test_running_from_source_never_swaps(tmp_path):
    u = Upgrade("1.7", tmp_path / "python.exe", tmp_path, False)
    assert not u.fetch("1.8", asset(), lambda u: 1 / 0) and not u.install()
