import json
import os
import threading

import pytest

import app as dupes
from fake_emby import GB, source

BRAVO = ["/mnt/disk1/movies/Bravo/Bravo.1080p.mkv", "/mnt/disk2/old/Bravo/Bravo.480p.mkv"]
ALPHA_2 = "/mnt/disk2/movies/Alpha (2010)/Alpha.2010.1080p.mkv"


def test_item_with_an_unconfirmed_file_is_refused(api, emby):
    result = api.delete(["10"], BRAVO[1:])
    assert result["deleted"] == [] and BRAVO[0] in result["errors"][0]["error"]
    assert emby.deleted == []
    assert api.delete(["10"], BRAVO)["deleted"] == ["10"]


def test_library_changed_after_the_scan(api, emby):
    emby.movies[1]["MediaSources"].append(source("/mnt/disk9/Alpha.extended.mkv"))
    assert "Alpha.extended" in api.delete(["2"], [ALPHA_2])["errors"][0]["error"]
    assert emby.deleted == []


def test_nothing_is_deleted_when_the_check_fails(api, emby):
    emby.fail_lookup = True
    api.delete(["2"], [ALPHA_2])
    assert api.status == 502 and emby.deleted == []


@pytest.mark.parametrize("body", [{"item_ids": ["2"]}, {"paths": ["/x"]}, {}])
def test_incomplete_requests_are_refused(api, emby, body):
    api("POST", "/api/delete", body)
    assert api.status == 400 and emby.deleted == []


def test_history_lists_only_deleted_files(api, emby):
    emby.fail_delete = {"3"}
    api.delete(["3"], ["/mnt/disk3/movies/Alpha (2010)/Alpha.2010.720p.mkv"])
    api.delete(["2"], ["/wrong"])
    api.delete(["10"], BRAVO)
    api.delete(["101"], ["/mnt/disk2/tv/Show One/S01E01.720p.mkv"])
    history = api("GET", "/api/history")
    assert [e["label"] for e in history["entries"]] == ["Show One S01E01 — Pilot", "Bravo (2010)", "Bravo (2010)"]
    assert (history["count"], history["size"]) == (3, 13 * GB)
    api("DELETE", "/api/history")
    assert api("GET", "/api/history")["count"] == 0


def test_damaged_history_line_is_skipped(api, data_dir):
    (data_dir / "history.jsonl").write_text('{"time": "2027-01\n' + json.dumps({"label": "ok", "size": 1}) + "\n")
    assert [e["label"] for e in api("GET", "/api/history")["entries"]] == ["ok"]


# ─── Empty folders ───

@pytest.fixture
def library(tmp_path):
    """library(files and folders) creates them in tmp_path; cleanup(path) returns (removed, reasons)."""
    def create(*names):
        for name in names:
            path = tmp_path / name
            (path if name.endswith("/") else path.parent).mkdir(parents=True, exist_ok=True)
            if not name.endswith("/"):
                path.touch()

        def cleanup(deleted, libraries=("lib",), series=None):
            item = {"MediaSources": [{"Path": str(tmp_path / deleted)}], "SeriesName": series}
            removed, kept = dupes.remove_empty_folders(item, [str(tmp_path / name) for name in libraries])
            return [os.path.relpath(f, tmp_path) for f in removed], [(k["reason"], k["detail"]) for k in kept]
        return cleanup
    return create


@pytest.mark.parametrize("names, deleted, expected", [
    (["lib/M/", "lib/Other/x.mkv"], "lib/M/m.mkv", (["lib/M"], [])),
    (["lib/M/a.nfo", "lib/M/en.srt"], "lib/M/m.mkv", ([], [("leftovers", "a.nfo, en.srt")])),
    (["lib/M/.hidden"], "lib/M/m.mkv", ([], [("leftovers", ".hidden")])),
    (["lib/M/other.MKV", "lib/M/a.nfo"], "lib/M/m.mkv", ([], [])),       # still in use
    (["lib/M/Extras/a.mp4"], "lib/M/m.mkv", ([], [])),
    (["lib/"], "lib/m.mkv", ([], [])),                                    # the library folder itself
    (["lib/category/M/"], "lib/category/M/m.mkv", (["lib/category/M"], [])),
    (["lib/", "library2/M/"], "library2/M/m.mkv", ([], [])),             # similar name, other folder
    (["lib/", "out/M/"], "lib/../out/M/m.mkv", ([], [])),
    (["lib/"], "lib/M/m.mkv", ([], [])),                                  # Emby removed it already
])
def test_only_empty_movie_folders_are_removed(library, tmp_path, names, deleted, expected):
    cleanup = library(*names)
    before = set(tmp_path.rglob("*"))
    assert cleanup(deleted) == expected
    assert before - set(tmp_path.rglob("*")) == {tmp_path / f for f in expected[0]}


def test_season_and_show_folders(library, tmp_path):
    cleanup = library("lib/Show/S01/", "lib/Show/S02/e.mkv", "lib/Done/S01/")
    assert cleanup("lib/Show/S01/e.mkv", series="Show") == (["lib/Show/S01"], [])
    assert cleanup("lib/Done/S01/e.mkv", series="Done") == (["lib/Done/S01", "lib/Done"], [])
    assert (tmp_path / "lib").is_dir()


def test_folder_holding_another_library_stays(library, tmp_path):
    cleanup = library("lib/M/inner/")
    assert cleanup("lib/M/m.mkv", libraries=("lib", "lib/M/inner")) == ([], [])


def test_link_to_a_folder_is_not_followed(library, tmp_path):
    cleanup = library("lib/", "out/M/")
    (tmp_path / "lib/link").symlink_to(tmp_path / "out/M")
    assert cleanup("lib/link/m.mkv")[0] == [] and (tmp_path / "out/M").is_dir()


def test_no_access_is_reported(library):
    assert library("x/")("lib/M/m.mkv")[1][0][0] == "no_access"
    assert library("lib/M/")("lib/M/m.mkv", libraries=())[1][0][0] == "no_access"


def test_waits_until_emby_has_deleted_the_file(library, tmp_path):
    cleanup = library("lib/M/m.mkv")
    threading.Timer(0.5, (tmp_path / "lib/M/m.mkv").unlink).start()
    assert cleanup("lib/M/m.mkv") == (["lib/M"], [])


def test_folders_are_removed_only_on_request(api, emby, tmp_path):
    files = [tmp_path / "lib" / name / "film.mkv" for name in ("One", "Two")]
    for file in files:
        file.parent.mkdir(parents=True)
        file.touch()
    emby.locations, emby.delete_files = [str(tmp_path / "lib")], True
    for item, file in zip(emby.movies, files):
        item["MediaSources"] = [source(str(file))]
    assert api.delete(["1"], [str(files[0])])["removed_folders"] == []
    assert files[0].parent.is_dir()
    assert api.delete(["2"], [str(files[1])], remove_empty_folders=True)["removed_folders"] == [str(files[1].parent)]
    assert not files[1].parent.exists()
