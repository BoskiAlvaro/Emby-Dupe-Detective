import itertools

import pytest

import app as dupes
from fake_emby import movie, source


def matched(*provider_ids, providers=("imdb", "tmdb")):
    """Groups of entries (by position) that count as one title, checked in every order."""
    items = [{"Id": str(i), "ProviderIds": ids} for i, ids in enumerate(provider_ids)]
    results = set()
    for order in itertools.permutations(items):
        groups = {}
        for item_id, title in dupes.match_by_ids(order, providers).items():
            groups.setdefault(title, []).append(item_id)
        results.add(tuple(sorted("".join(sorted(g)) for g in groups.values())))
    assert len(results) == 1, "depends on the order"
    return list(results.pop())


def test_titles_are_matched_by_any_shared_id():
    assert matched({"Imdb": "a", "Tmdb": "1"}, {"Tmdb": "1"}) == ["01"]
    assert matched({"Imdb": "a", "Tmdb": "1"}, {"Imdb": "a", "Tmdb": "2"}) == ["01"]
    assert matched({"Tvdb": "1", "Imdb": "a"}, {"Imdb": "a", "Tmdb": "9"}, {"Tmdb": "9"},
                   providers=("tvdb", "imdb", "tmdb")) == ["012"]


def test_contradicting_ids_are_not_joined():
    assert matched({"Imdb": "a", "Tmdb": "1"}, {"Imdb": "b", "Tmdb": "1"}) == ["0", "1"]
    assert matched({"Imdb": "a", "Tmdb": "1"}, {"Imdb": "b", "Tmdb": "1"}, {"Tmdb": "1"}) == ["0", "1", "2"]


@pytest.mark.parametrize("path, year", [
    ("/m/Wonder.Woman.1984.2020.1080p.BluRay.mkv", 2020), ("/m/1917 (2019)/1917.mkv", 2019),
    ("/m/2012/2012.mkv", None), ("D:\\m\\Film (1999)\\film.mkv", 1999),
])
def test_year_from_path(path, year):
    assert dupes.year_from_path(path) == year


@pytest.mark.parametrize("path, tag", [
    ("/tv/Show.S01E08-E09.mkv", "S01E08-E09"), ("/tv/Show.S02E29a.mkv", "S02E29a"), ("/tv/Show.1x05.mkv", "S01E05"),
    ("/tv/Show.mkv", None),
])
def test_episode_tag_from_path(path, tag):
    assert dupes.episode_tag_from_path(path) == tag


def test_movie_scan(api):
    result = api.scan()
    assert result["total_items"] == 16
    # Charlie is one file reported twice, so it is not a duplicate
    assert [g["name"] for g in result["duplicates"]] == ["Alpha", "Bravo", "Delta", "Echo", "Foxtrot", "Hotel", "India"]


def test_files_deleted_together_are_reported(api):
    groups = api.groups()
    assert groups["Bravo"]["files"][0]["also_deletes"] == ["/mnt/disk2/old/Bravo/Bravo.480p.mkv"]
    assert [(f["item_id"], len(f["also_deletes"])) for f in groups["Hotel"]["files"]] == [("70", 0), ("71", 1)]


def test_series_are_matched_across_libraries(api):
    result = api.scan("series")
    assert [(s["series_name"], [x["season_number"] for x in s["seasons"]]) for s in result["duplicates"]] == [
        ("Show One", [0, 1]), ("Show Two", [1])]


def test_different_series_with_the_same_name_stay_apart(api, emby):
    emby.series[1]["ProviderIds"] = {"Tvdb": "2"}
    emby.series[2]["ProviderIds"] = {"Tvdb": "3"}
    assert [s["series_name"] for s in api.scan("series")["duplicates"]] == ["Show One"]


def test_episodes_without_numbers_are_never_grouped(api, emby):
    for episode in emby.episodes:
        episode["IndexNumber"] = None
    assert api.scan("series")["duplicates"] == []


@pytest.mark.parametrize("limit", [1, 4, 5])
def test_small_pages_give_the_same_result(api, emby, limit):
    expected = api.scan()
    emby.page_limit = limit
    assert api.scan() == expected


def test_item_without_a_path_does_not_stop_the_scan(api, emby):
    expected = api.scan()["duplicates"]
    emby.movies.append(movie(99, "No path", source(None), source(None), Imdb="tt99"))
    assert api.scan()["duplicates"] == expected


def paths(group):
    return [f["path"] for f in group["files"]]


def test_excluded_group_comes_back_only_with_a_new_file(api, emby):
    alpha = api.groups()["Alpha"]
    # The key does not matter: exclusions are recognised by their files
    api("POST", "/api/exclusions/group", {"media_type": "movies", "key": "old", "label": "Alpha", "paths": paths(alpha)})
    result = api.scan()
    assert result["exclusions_applied"] == 1 and "Alpha" not in [g["name"] for g in result["duplicates"]]
    emby.movies.append(movie(4, "Alpha", source("/mnt/disk4/new.mkv"), Imdb="tt1"))
    assert len(paths(api.groups()["Alpha"])) == 4


def test_bigger_exclusion_replaces_the_one_it_contains(api):
    for key, files in [("a", ["/1", "/2"]), ("b", ["/1", "/2", "/3"]), ("c", ["/9"])]:
        api("POST", "/api/exclusions/group", {"media_type": "movies", "key": key, "paths": files})
    assert [g["key"] for g in api("GET", "/api/exclusions")["groups"]] == ["b", "c"]


def test_excluded_file_is_left_out(api):
    best, *rest = paths(api.groups()["Alpha"])
    api("POST", "/api/exclusions/files", {"media_type": "movies", "files": [{"path": best}]})
    assert paths(api.groups()["Alpha"]) == rest
