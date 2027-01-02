import json
import os
import ssl
import subprocess
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from fake_emby import API_KEY

ROOT = Path(__file__).parent.parent


def saved(data_dir):
    return json.loads((data_dir / "config.json").read_text())


def test_api_key_never_leaves_the_server(api):
    assert set(api("GET", "/api/config")) == {"host", "port", "api_key_masked"}
    for url in ["/", "/api/config", "/api/scoring-config", "/api/export-config", "/api/exclusions", "/api/history"]:
        assert API_KEY not in api.client.get(url).text


def test_connection_test(api, emby):
    server = {"host": "localhost", "port": emby.port}
    assert api("POST", "/api/test", server)["ok"]   # with the saved key
    assert api("POST", "/api/test", {**server, "api_key": API_KEY})["ok"]
    assert "Invalid API key" in api("POST", "/api/test", {**server, "api_key": "wrong"})["error"]


def test_saved_key_is_never_sent_to_another_address(api, emby, data_dir):
    before = len(emby.keys_seen)
    assert not api("POST", "/api/test", {"host": "127.0.0.1", "port": emby.port})["ok"]
    api("POST", "/api/config", {"host": "127.0.0.1", "port": emby.port})
    assert api.status == 400
    assert len(emby.keys_seen) == before and saved(data_dir)["host"] == "localhost"


def test_saving_the_same_address_keeps_the_key(api, emby, data_dir):
    api("POST", "/api/config", {"host": " localhost ", "port": emby.port, "api_key": ""})
    assert api.status == 200 and saved(data_dir)["api_key"] == API_KEY


def test_parallel_saves_lose_nothing(api, data_dir):
    def save(url, body):
        barrier.wait()
        assert api.client.application.test_client().post(url, json=body).status_code == 200

    for i in range(50):
        barrier = threading.Barrier(2)
        threads = [
            threading.Thread(target=save, args=("/api/export-config", {"prefix": f"m{i}", "series": {"prefix": f"s{i}"}})),
            threading.Thread(target=save, args=("/api/scoring-config", {"filename_scores": {"x": i}})),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        config = saved(data_dir)
        assert config["api_key"] == API_KEY
        assert config["export_config"]["prefix"] == f"m{i}" and config["series_export_config"]["prefix"] == f"s{i}"
        assert config["scoring_config"]["filename_scores"] == {"x": i}


def test_damaged_config_is_kept_as_a_backup(api, data_dir):
    (data_dir / "config.json").write_text('{"host": "x"')
    assert api("GET", "/api/config") == {}
    assert [f.read_text() for f in data_dir.glob("config.json.damaged-*")] == ['{"host": "x"']


def test_damaged_exclusions_stop_the_scan_and_are_not_overwritten(api, data_dir):
    file = data_dir / "exclusions.json"
    file.write_text('{"groups": [')
    assert "damaged" in api.scan()["error"]
    api("POST", "/api/exclusions/files", {"media_type": "movies", "files": [{"path": "/x"}]})
    assert api.status == 500 and file.read_text() == '{"groups": ['


def test_certificate_problem_is_named(api, tmp_path):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "k.pem", "-out", "c.pem",
                    "-days", "2", "-subj", "/CN=localhost"], cwd=tmp_path, check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    server = make_server("127.0.0.1", 0, lambda *_: [b""], ssl_context=context)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    result = api("POST", "/api/test", {"host": "https://localhost", "port": server.port, "api_key": "k"})
    server.shutdown()
    assert "certificate is not trusted" in result["error"]


@pytest.mark.parametrize("variables, port", [({}, 5000), ({"PORT": "7001"}, 7001), ({"PORT": "7001", "APP_PORT": "7002"}, 7002)])
def test_container_port(tmp_path, variables, port):
    for command in ["mkdir", "chown"]:
        (tmp_path / command).write_text("#!/bin/sh\n")
    (tmp_path / "su").write_text('#!/bin/sh\necho "$4"\n')
    for command in tmp_path.iterdir():
        command.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", **variables}
    result = subprocess.run(["sh", str(ROOT / "entrypoint.sh")], env=env, capture_output=True, text=True, check=True)
    assert f"--bind 0.0.0.0:{port} " in result.stdout
