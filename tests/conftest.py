import os

import pytest
from playwright.sync_api import Error, sync_playwright

import app as dupes
from fake_emby import API_KEY, FakeEmby, serve


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Every test has its own data folder; the real one is never used."""
    folder = tmp_path / "data"
    monkeypatch.setattr(dupes, "DATA_DIR", str(folder))
    for name, file in [("CONFIG_FILE", "config.json"), ("EXCLUSIONS_FILE", "exclusions.json"),
                       ("HISTORY_FILE", "history.jsonl")]:
        monkeypatch.setattr(dupes, name, str(folder / file))
    return folder


@pytest.fixture
def emby():
    server = FakeEmby()
    yield server
    server.stop()


class Api:
    """Calls the app's API and returns the JSON."""

    def __init__(self, client):
        self.client = client
        self.status = None

    def __call__(self, method, url, body=None):
        response = self.client.open(url, method=method, json=body)
        self.status = response.status_code
        return response.get_json()

    def scan(self, media_type="movies"):
        return self("POST", "/api/scan", {"media_type": media_type})

    def groups(self):
        return {g["name"]: g for g in self.scan()["duplicates"]}

    def delete(self, item_ids, paths, **options):
        return self("POST", "/api/delete", {"item_ids": item_ids, "paths": paths, **options})


@pytest.fixture
def api(data_dir, emby):
    """The app, connected to the fake Emby server."""
    call = Api(dupes.app.test_client())
    call("POST", "/api/config", {"host": "localhost", "port": emby.port, "api_key": API_KEY})
    assert call.status == 200
    return call


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        try:
            chrome = p.chromium.launch(channel="chrome")
        except Error as e:
            if os.environ.get("CI"):
                raise
            pytest.skip(f"Chrome is needed for the browser tests: {e}")
        yield chrome
        chrome.close()


@pytest.fixture(scope="session")
def app_url():
    server, url = serve(dupes.app)
    yield url
    server.shutdown()


@pytest.fixture
def page(api, browser, app_url):
    """The app's page in a clean browser. Fails on JavaScript errors."""
    context = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    context.route(lambda url: not url.startswith(app_url), lambda route: route.abort())   # fonts
    tab = context.new_page()
    errors = []
    tab.on("pageerror", lambda e: errors.append(str(e)))
    tab.goto(app_url)
    tab.wait_for_selector("#status-dot.connected")
    yield tab
    context.close()
    assert errors == []
