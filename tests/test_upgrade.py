"""The program replacing itself, with small stand-in files."""
import hashlib

import pytest

from gzwhelper import upgrade
from gzwhelper.updates import Updates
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


def test_full_speed_only_while_the_game_is_closed(up, monkeypatch):
    naps, clock = [], [0.0]
    monkeypatch.setattr(upgrade.time, "time", lambda: clock[0])
    monkeypatch.setattr(upgrade.time, "sleep", lambda s: (naps.append(s), clock.__setitem__(0, clock[0] + s)))
    assert up.fetch("1.8", asset(), lambda u: Web(NEW), lambda p: True, lambda: False) and not naps
    assert up.fetch("1.9", asset(), lambda u: Web(NEW), lambda p: True, lambda: True)
    assert abs(sum(naps) - len(NEW) / upgrade.SPEED) < .01


def watch(tmp_path, tags, newer):
    u = Updates(None, "1.14", home=tmp_path, newer=newer, latest=lambda: tags[0]() if callable(tags[0]) else tags[0])
    u.got = []
    u.upgrade.fetch = lambda *a: u.got.append(a[0])
    return u


def test_a_new_version_is_noticed_within_a_minute_and_read_once(tmp_path):
    tags, asked = ["1.14"], []
    u = watch(tmp_path, tags, lambda mine: asked.append(mine) or ("1.15", {"x": 1}))
    for i in range(30):
        assert u.program(i * 60) == 60
    assert not asked and u.offer is None                # the small question is all it costs
    tags[0] = "1.15"
    for i in range(30, 60):
        u.program(i * 60)
    assert len(asked) == 1 and u.got == ["1.15"] and u.offer == "1.15"


def test_trouble_never_means_asking_or_fetching_all_the_time(tmp_path):
    asked, tags = [], ["1.15"]
    u = watch(tmp_path, tags, lambda mine: asked.append(1) or ("1.15", {"x": 1}))
    def bad(*a):
        u.got.append(1)
        raise ValueError("does not start here")
    u.upgrade.fetch = bad
    for i in range(120):
        u.program(i * 60)
    assert len(u.got) == 2                              # once an hour, as before
    tags[0] = lambda: 1 / 0                             # offline
    waits = [u.program(9999) for _ in range(6)]
    assert waits == [120, 240, 480, 900, 900, 900]
    tags[0] = "1.14"
    assert u.program(9999) == 60
    tags[0], asked[:] = None, []                        # the short link changed: the long way, once an hour
    u.again = 0
    for i in range(120):
        u.program(10000 + i * 60)
    assert len(asked) == 2


def test_a_file_that_is_still_uploading_is_asked_for_again_soon(tmp_path):
    files = [None, None, {"x": 1}]
    u = watch(tmp_path, ["1.15"], lambda mine: ("1.15", files.pop(0)))
    for i in range(12):
        u.program(i * 60)
    assert u.got == ["1.15"] and not files
