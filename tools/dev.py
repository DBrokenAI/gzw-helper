"""Dev mode: a second window that shows the helper while it is being built.

    .venv/Scripts/python.exe tools/dev.py <folder with a copy of data>

It runs beside the real helper on its own copy of your progress, without looking at the game and outside your
team. Saving the page reloads it, saving the code starts it again. The bar on top says what is being built:
the last line of <folder>/doing.txt. While <folder>/mock/show exists, it shows the drafts in <folder>/mock instead.
With <folder>/mate (another copy of data, same team key) a pretend teammate runs along, and stops with the window.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import webview

CODE, HOME, PORT = Path(__file__).resolve().parent.parent, Path(sys.argv[1]).resolve(), 8831
URL = f"http://127.0.0.1:{PORT}/"
BAR = """(t=>{let b=document.getElementById('devbar');if(!b){b=document.createElement('div');b.id='devbar';
b.style.cssText='position:fixed;left:0;right:0;bottom:0;z-index:99;padding:8px 16px;background:#5b3df5;color:#fff;font:600 15px "Segoe UI"';document.body.append(b);document.body.style.height='calc(100vh - 38px)'}
b.textContent='DEV VERSION   '+t})(TEXT)"""


def serve(home=HOME, port=PORT):
    p = subprocess.Popen([sys.executable, "-m", "gzwhelper.app", "--no-window", "--no-watch", "--port", str(port)], cwd=CODE,
                         env=os.environ | {"GZW_HELPER_HOME": str(home)}, creationflags=subprocess.CREATE_NO_WINDOW,
                         stdout=(log := open(home / "dev.log", "w")), stderr=log)
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=5).read()
            break
        except OSError:
            if p.poll() is not None:
                break
            time.sleep(.25)
    return p


def stamp(*files):
    return max(f.stat().st_mtime for f in files)


def watch(window, run):
    page, doing = CODE / "gzwhelper" / "ui.html", HOME / "doing.txt"
    code = lambda: stamp(*(CODE / "gzwhelper").glob("*.py"))
    mock = HOME / "mock" / "index.html"
    address = lambda: mock.as_uri() if (mock.parent / "show").exists() else URL
    if (HOME / "mate").exists():
        run.append(serve(HOME / "mate", PORT + 1))
    run.append(serve())
    window.load_url(at := address())
    was, old = stamp(page), code()
    while not window.events.closed.is_set():
        time.sleep(.5)
        try:
            if address() != at:
                window.load_url(at := address())
                time.sleep(1)
            if code() != old or run[-1].poll() is not None:
                time.sleep(.5)
                old = code()
                for p in run:
                    p.kill()
                if (HOME / "mate").exists():
                    run.append(serve(HOME / "mate", PORT + 1))
                run.append(serve())
                window.evaluate_js("location.reload()")
                time.sleep(1)
            elif stamp(page) != was:
                was = stamp(page)
                window.evaluate_js("location.reload()")     # loading the same address again does nothing
                time.sleep(1)
            text = doing.read_text("utf8").strip().splitlines()[-1] if doing.exists() else ""
            window.evaluate_js(BAR.replace("TEXT", json.dumps(text)))
        except Exception as e:          # a half-saved file, or the window is going away
            print(type(e).__name__, e)


if __name__ == "__main__":
    run = []
    w = webview.create_window("Helper in dev mode", html="<body style='background:#0c0e0f;color:#fff;font:20px Segoe UI'>Starting", screen=(webview.screens + webview.screens)[1], width=1700, height=1050)
    try:
        webview.start(watch, (w, run))
    finally:
        for p in run:
            p.kill()
