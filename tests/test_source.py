"""Update in a copy of the repository: one click, and nothing lost when it cannot work."""
import io
import subprocess
import zipfile

import pytest

from gzwhelper import source
from gzwhelper.source import Problem, Source
from gzwhelper.updates import Updates


def git(at, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", "-C", str(at), *a], check=True, capture_output=True, text=True).stdout.strip()


def put(at, number, needs="a==1\n", good=True):
    (at / "gzwhelper").mkdir(parents=True, exist_ok=True)
    (at / "gzwhelper" / "app.py").write_text(f"VERSION = {number!r}\n" if good else "broken(\n")
    (at / "requirements.txt").write_text(needs)


@pytest.fixture
def copies(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "LOADS", "import gzwhelper.app")
    hub, mine = tmp_path / "hub", tmp_path / "mine"
    put(hub, "1")
    git(tmp_path, "init", "-q", "-b", "main", str(hub))
    git(hub, "add", "."), git(hub, "commit", "-qm", "1"), git(tmp_path, "clone", "-q", str(hub), str(mine))
    (mine / "data").mkdir()
    (mine / "data" / "state.json").write_text("progress")

    def release(number, **k):
        put(hub, number, **k)
        git(hub, "commit", "-qam", number), git(hub, "tag", "v" + number)
    return mine, release, Source(mine, str(hub)), lambda: (mine / "gzwhelper" / "app.py").read_text()


def test_git_copy(copies):
    mine, release, s, now = copies
    release("1.2")
    s.take("1.2")
    assert "1.2" in now() and (mine / "data" / "state.json").read_text() == "progress" and not git(mine, "status", "--porcelain", "--untracked-files=no")
    release("1.3", good=False)
    with pytest.raises(Problem, match="does not start"):
        s.take("1.3")
    assert "1.2" in now() and not git(mine, "status", "--porcelain", "--untracked-files=no")


def test_own_changes_stay(copies):
    mine, release, s, now = copies
    release("1.2")
    (mine / "gzwhelper" / "app.py").write_text("mine = 1\n")
    with pytest.raises(Problem, match="by hand"):
        s.take("1.2")
    git(mine, "commit", "-qam", "own")
    with pytest.raises(Problem, match="of its own"):
        s.take("1.2")
    assert now() == "mine = 1\n"


def test_new_parts(copies, monkeypatch):
    mine, release, s, now = copies
    asked, ok = [], [1]
    monkeypatch.setattr(s, "parts", lambda: asked.append((mine / "requirements.txt").read_text()) or ok[0])
    release("1.2", needs="a==2\n")
    with pytest.raises(Problem, match="parts"):
        s.take("1.2")
    assert asked == ["a==2\n", "a==1\n"] and "'1'" in now()             # and the parts of the old version again
    ok[0] = 0
    s.take("1.2")
    assert "1.2" in now()


def packed(**files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in files.items():
            z.writestr("gzw-helper-1.2/" + n, t)
    return b.getvalue()


def test_zip_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "LOADS", "import gzwhelper.app")
    put(tmp_path, "1")
    app, rest = tmp_path / "gzwhelper" / "app.py", {"requirements.txt": "a==1\n"}
    take = lambda f: Source(tmp_path, get=lambda url: f).take("1.2")
    for bad in ({"data/state.json": "x"}, {"../out.py": "x"}, {"C:/x.py": "x"}):
        with pytest.raises(Problem, match="look right"):
            take(packed(**{"gzwhelper/app.py": "VERSION = '1.2'\n"}, **rest, **bad))
    with pytest.raises(Problem, match="reached"):
        take(b"no zip")
    with pytest.raises(Problem, match="does not start"):
        take(packed(**{"gzwhelper/app.py": "broken(\n", "gzwhelper/new.py": ""}, **rest))
    assert app.read_text() == "VERSION = '1'\n" and not (tmp_path / "gzwhelper" / "new.py").exists()
    take(packed(**{"gzwhelper/app.py": "VERSION = '1.2'\n", "gzwhelper/new.py": ""}, **rest))
    assert "1.2" in app.read_text() and (tmp_path / "gzwhelper" / "new.py").exists()


def test_the_button(tmp_path):
    u, took = Updates(None, "1.0", home=tmp_path, newer=lambda v: ("1.1", None)), []

    class S:
        take = staticmethod(took.append)
    with pytest.raises(Problem, match="newest"):
        u.take(S)
    u.offer = "1.1"
    u.take(S)
    assert took == ["1.1"]
    u.upgrade.on = True                                                 # the .exe, its file still on the way to GitHub
    with pytest.raises(Problem, match="not on GitHub yet"):
        u.take()
    got = []
    u.newer = lambda v: ("1.1", {"a": 1})
    u.upgrade.fetch = lambda *a: got.append((a, u.upgrade.hurry))
    u.take()
    assert got == [(("1.1", {"a": 1}), True)] and not u.upgrade.hurry
