"""Update for a copy of the repository: one click instead of pulling it by hand.

With a .git folder the new version is pulled by git, without one (a downloaded ZIP)
its files are replaced. Parts it needs are fetched when their list changed, and it
must load on this computer, or everything is put back. Changes of your own are never
overwritten, and data/ with your progress is not touched."""
import io
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

from .paths import CODE

REPO = "https://github.com/DBrokenAI/gzw-helper"
QUIET = 0x08000000                  # no black window
LOADS = "import gzwhelper.app, gzwhelper.watcher, gzwhelper.capture, gzwhelper.ocr, webview"


class Problem(Exception):
    """Something to tell the user, in plain words."""


def find_git():
    """git itself, or the one that comes with GitHub Desktop."""
    desk = Path(os.environ.get("LOCALAPPDATA", "")) / "GitHubDesktop"
    return shutil.which("git") or next((str(p) for p in sorted(desk.glob("app-*/resources/app/git/cmd/git.exe"), reverse=True)), None)


def download(url):
    import requests
    from .build_data import UA
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    return r.content


class Source:
    def __init__(self, code=CODE, repo=REPO, python=sys.executable, get=download):
        self.code, self.repo, self.get = Path(code), repo, get
        self.python = str(Path(python).with_name("python.exe"))

    def run(self, *args, timeout=900):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_TERMINAL_PROMPT": "0"}
        return subprocess.run(args, cwd=self.code, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=timeout, creationflags=QUIET, env=env, stdin=subprocess.DEVNULL)

    def take(self, version):
        needs = self.code / "requirements.txt"
        before = needs.read_text("utf8").split()
        back = self.pull(version) if (self.code / ".git").exists() else self.unpack(version)
        parts = needs.read_text("utf8").split() != before
        try:
            if parts and self.parts():
                raise Problem("The new version needs parts that could not be fetched. Nothing was changed.")
            if (r := self.run(self.python, "-c", LOADS, timeout=120)).returncode:
                print("update:", r.stderr[-800:])
                raise Problem("The new version does not start on this computer. The old one was put back.")
        except BaseException:
            back()
            if parts:
                self.parts()
            raise

    def parts(self):
        r = self.run(self.python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", "requirements.txt")
        if r.returncode:
            print("update:", r.stderr[-800:])
        return r.returncode

    def pull(self, version):
        git = find_git()
        if not git:
            raise Problem("This copy was made with git, but git is not on this computer.")
        was = self.run(git, "rev-parse", "HEAD").stdout.strip()
        if not was:
            raise Problem("Git does not open this folder.")
        if self.run(git, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            raise Problem("Files in this copy were changed by hand, so it was left as it is.")
        if self.run(git, "fetch", "--quiet", self.repo, f"refs/tags/v{version}").returncode:
            raise Problem("GitHub could not be reached. Try again in a moment.")
        if self.run(git, "merge", "--ff-only", "--quiet", "FETCH_HEAD").returncode:
            raise Problem("This copy has changes of its own, so it was left as it is.")
        return lambda: self.run(git, "reset", "--keep", was)

    def unpack(self, version):
        try:
            z = zipfile.ZipFile(io.BytesIO(self.get(f"{self.repo}/archive/refs/tags/v{version}.zip")))
        except (OSError, zipfile.BadZipFile) as e:
            print("update:", e)
            raise Problem("GitHub could not be reached. Try again in a moment.") from e
        files = {}
        for i in z.infolist():
            p = PurePosixPath(*PurePosixPath(i.filename).parts[1:])         # without the folder GitHub puts around it
            if i.is_dir() or not p.parts:
                continue
            if ".." in p.parts or ":" in str(p) or "\\" in str(p) or p.parts[0] in ("data", ".venv", ".git"):
                raise Problem("The download does not look right. Nothing was changed.")
            files[self.code / p] = z.read(i)
        if self.code / "gzwhelper" / "app.py" not in files or self.code / "requirements.txt" not in files:
            raise Problem("The download does not look right. Nothing was changed.")
        old = {f: f.read_bytes() if f.exists() else None for f in files}

        def back():
            for f, b in old.items():
                f.unlink(missing_ok=True) if b is None else f.write_bytes(b)
        try:
            for f, b in files.items():
                if b != old[f]:
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(b)
        except OSError as e:
            back()
            raise Problem("The files could not be replaced. The old version was put back.") from e
        return back
