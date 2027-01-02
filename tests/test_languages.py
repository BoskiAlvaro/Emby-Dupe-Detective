"""Warnings about languages that would be lost."""
import pytest

from fake_emby import audio, movie, source, subtitle, video
from test_ui import scan, tick, toast


def set_languages(api, page, *codes):
    api("POST", "/api/scoring-config", {"languages": list(codes)})
    page.reload()
    page.wait_for_selector("#status-dot.connected")


def film(emby, *copies):
    """One film; each copy is a list of audio and subtitle streams. The first copy is the best."""
    emby.movies = [
        movie(i, "Film", source(f"/mnt/disk1/movies/Film {i}/film{i}.mkv", video(kbps=9000 - i * 1000), *streams, size=20 - i), Imdb="tt1")
        for i, streams in enumerate(copies, 1)
    ]


def warnings(page, *names):
    """Ticks the files and returns the language lines from the delete dialog."""
    scan(page)
    tick(page, *names)
    page.evaluate("openDeleteConfirm()")
    lines = [x for x in page.locator("#delete-list .dli-kept").all_text_contents() if "No kept copy has" in x]
    assert page.is_visible("#delete-language-warning") == bool(lines)
    return [x.split("has: ")[1] for x in lines]


def test_languages_are_reported_by_the_scan(api, emby):
    film(emby, [audio(language="POL"), audio(language="eng"), subtitle("ger")], [audio(language=None)])
    files = api.groups()["Film"]["files"]
    assert [(f["audio_languages"], f["subtitle_languages"]) for f in files] == [(["eng", "pol"], ["ger"]), ([], [])]


def test_unique_audio(page, emby):
    film(emby, [audio()], [audio(), audio(language="pol")])
    assert warnings(page, "film2") == ["audio: Polish"]
    page.evaluate("closeDeleteConfirm(); expandAllGroups()")
    assert page.locator(".file-linked").all_inner_texts() == ["⚠ The best copy does not have: audio: Polish"]


def test_language_kept_in_any_other_copy(page, emby):
    film(emby, [audio()], [audio(language="pol")], [audio(language="pl")])
    assert warnings(page, "film2") == []          # copy 3 stays and has it


def test_every_deleted_copy_with_the_language_is_listed(page, emby):
    film(emby, [audio()], [audio(language="pol")], [audio(language="pl")])
    assert warnings(page, "film2", "film3") == ["audio: Polish", "audio: Polish"]


@pytest.mark.parametrize("best, other", [("ger", "deu"), ("de", "ger"), ("cze", "ces"), ("por", "pob")])
def test_different_codes_of_one_language(page, emby, best, other):
    film(emby, [audio(language=best)], [audio(language=other)])
    assert warnings(page, "film2") == []


@pytest.mark.parametrize("code", ["und", "mul", "zxx", "xyz", "", None, "???"])
def test_unknown_languages_are_ignored(page, emby, code):
    film(emby, [audio()], [audio(), audio(language=code)])
    assert warnings(page, "film2") == []


def test_subtitles_only_in_my_languages(page, api, emby):
    film(emby, [audio()], [audio(), audio(language="ita"), subtitle("pol"), subtitle("fre")])
    assert warnings(page, "film2") == ["audio: Italian"]
    set_languages(api, page, "pl", "en")
    assert warnings(page, "film2") == ["subtitles: Polish"]


def test_subtitles_do_not_matter_if_the_audio_is_kept(page, api, emby):
    film(emby, [audio(language="pol")], [audio(language="pol"), subtitle("pol")])
    set_languages(api, page, "pl")
    assert warnings(page, "film2") == []


def test_no_language_warning_without_a_kept_copy_or_for_mismatches(page, emby):
    film(emby, [audio()], [audio(language="pol")])
    assert warnings(page, "film1", "film2") == []  # the last copy warning says it all
    page.evaluate("closeDeleteConfirm()")
    emby.movies[0]["MediaSources"][0]["Path"] = "/mnt/disk1/movies/Other (1990)/other.mkv"
    assert warnings(page, "film2") == []


def test_setting_my_languages(page, api, emby):
    film(emby, [audio()], [audio(), audio(language="ita")])
    scan(page)
    page.click("text=Expand All")
    assert page.locator(".file-linked").count() == 1
    page.click("text=Scoring")
    page.fill("#scfg-languages", "POL, en; cz")
    assert page.inner_text("#scfg-language-names") == "Polish, English, cz?."
    page.click("#scoring-config-modal >> text=Apply")
    assert "Unknown language code: cz" in toast(page) and page.is_visible("#scoring-config-modal")
    page.fill("#scfg-languages", "POL, en pl")
    page.click("#scoring-config-modal >> text=Apply")
    page.wait_for_selector("#scoring-config-modal", state="hidden")
    assert api("GET", "/api/scoring-config")["languages"] == ["pl", "en"]
    assert page.locator(".file-linked").count() == 0   # applied without a new scan


def test_names_follow_the_language_of_the_page(page, emby):
    film(emby, [audio()], [audio(language="ger")])
    page.select_option("#lang-select", "pl")
    scan(page)
    page.evaluate("expandAllGroups()")
    assert page.locator(".file-linked").all_inner_texts() == ["⚠ Najlepsza kopia nie ma: dźwięk: niemiecki"]
