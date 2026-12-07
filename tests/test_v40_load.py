"""v1.7.4 (2026-12-06): the page always arrives whole, and says so when it didn't.

Python's listen queue defaults to 5 connections. The page asks for 20-odd scripts at once, so while a fit or a drape
kept the server's accept loop waiting a few seconds, the rest were refused and the page started without one
("GL is not defined", "DS is not defined": the failures under load in the full test run of 2026-11-28)."""
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_browser import server  # noqa: F401,E402  (fixture)


def test_the_server_queues_a_page_load_while_busy():
    from drape.studio import server as S
    assert S.StudioHTTPServer.request_queue_size >= 64
    srv = S.StudioHTTPServer(("127.0.0.1", 0), S.Handler)
    port = srv.server_address[1]

    def serve():
        time.sleep(3.0)                       # busy: nothing accepted for 3 s
        srv.serve_forever()
    threading.Thread(target=serve, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(i):
        try:
            return opener.open(f"http://127.0.0.1:{port}/js/01_core.js?{i}", timeout=20).status
        except Exception as e:
            return type(e).__name__
    try:
        with ThreadPoolExecutor(30) as ex:
            res = list(ex.map(get, range(30)))
    finally:
        srv.shutdown()
    assert res == [200] * 30, res


def test_serve_uses_it():
    import inspect
    from drape.studio import server as S
    src = inspect.getsource(S.serve)
    assert "StudioHTTPServer" in src and "ThreadingHTTPServer(" not in src


@pytest.mark.slow
def test_the_page_says_when_a_script_is_missing(server):
    pw = pytest.importorskip("playwright.sync_api")
    from test_browser import _chrome
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=_chrome(), args=["--use-gl=swiftshader", "--enable-webgl"])
        except Exception as e:
            pytest.skip(f"no browser: {e}")
        pg = b.new_page(viewport={"width": 1400, "height": 900})
        pg.route("**/js/07_viewer.js*", lambda r: r.abort())
        pg.goto(server)
        pg.wait_for_timeout(1500)
        assert pg.evaluate("document.body.dataset.loadfail") == "1"
        assert "Reload the page" in pg.inner_text("#toast")
        b.close()
