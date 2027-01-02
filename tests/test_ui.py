"""The page in a real browser."""
import subprocess

import pytest

from fake_emby import API_KEY

LOSERS = ["Alpha.2010.1080p.mkv", "Alpha.2010.720p.mkv", "Delta.mkv", "Echo.1080p.mkv", "I.1080p.mkv", "I.720p.mkv", "b.mkv"]


def scan(page, media_type="movies"):
    page.evaluate("type => { selectMediaType(type); return startScan(); }", media_type)


def selected(page):
    return page.evaluate("[...selectedPaths].map(p => p.split('/').pop()).sort()")


def ticked(page, name):
    """Checkbox states of a group, best file first."""
    return page.evaluate("""name => [...document.querySelectorAll('.file-checkbox')]
        .filter(c => c.dataset.label.startsWith(name)).map(c => c.checked)""", name)


def tick(page, *names):
    page.evaluate("""names => [...document.querySelectorAll('.file-checkbox')]
        .filter(c => names.some(n => c.dataset.path.includes(n))).forEach(c => c.click())""", list(names))


def exclude(page, name):
    page.evaluate("""name => excludeFile([...document.querySelectorAll('.file-exclude-btn')]
        .find(b => b.dataset.path.includes(name)), { stopPropagation() {} })""", name)


def group_names(page):
    return page.locator(".group-name").all_text_contents()


def toast(page):
    return page.locator("#toast").text_content()


# ─── Selecting ───

def test_auto_select_keeps_the_best_and_everything_deleted_with_it(page, api):
    api("POST", "/api/scoring-config", {"auto_select_losers": True})
    scan(page)
    assert selected(page) == LOSERS


def test_select_all_except_best_follows_the_filter(page):
    scan(page)
    page.click("text=Select All Except Best")
    assert selected(page) == LOSERS
    page.click("text=Clear Selection")
    page.fill("#inp-search", "alpha")
    page.wait_for_function("document.querySelectorAll('.dupe-group').length === 1")
    page.click("text=Select All Except Best")
    assert selected(page) == LOSERS[:2]


def test_possible_mismatches_are_not_selected(page, emby):
    emby.movies[1]["MediaSources"][0]["Path"] = "/mnt/disk2/movies/Other (1990)/Other.1990.mkv"
    scan(page)
    page.click("text=Select All Except Best")
    assert ticked(page, "Alpha") == [False, False, False]


def test_excluding_the_best_file_leaves_one_unselected(page):
    scan(page)
    page.click("text=Select All Except Best")
    exclude(page, "Alpha.2010.2160p")
    assert ticked(page, "Alpha") == [False, True]
    exclude(page, "I.2160p")    # the other two are deleted together
    assert ticked(page, "India") == [False, False]


# ─── Deleting ───

def test_ordinary_files_need_no_extra_confirmation(page, emby):
    scan(page)
    tick(page, "Alpha.2010.720p")
    page.click("#btn-delete")
    assert not page.is_visible("#delete-ack-row")
    assert page.inner_text("#btn-confirm-delete").upper() == "DELETE 1 FILE(S), 4 GB"
    page.click("#btn-confirm-delete")
    page.wait_for_selector("#toast.success >> text=Deleted 1 item(s)")
    assert emby.deleted == ["3"] and ticked(page, "Alpha") == [False, False]


def test_files_deleted_together_need_confirmation(page, emby):
    scan(page)
    tick(page, "Bravo.480p")
    page.click("#btn-delete")
    assert page.is_visible("#delete-linked-warning") and page.is_visible("#delete-last-copy-warning")
    assert "Bravo.1080p.mkv" in page.inner_text("#delete-list")
    assert page.is_disabled("#btn-confirm-delete")
    page.check("#delete-ack")
    page.click("#btn-confirm-delete")
    page.wait_for_selector("#delete-confirm-modal", state="hidden")
    assert emby.deleted == ["10"] and "Bravo" not in group_names(page)


def test_warning_when_no_copy_is_left(page):
    scan(page)
    tick(page, "Alpha.2010", "b.mkv")   # all of Alpha and Foxtrot
    page.click("#btn-delete")
    assert ": 2." in page.inner_text("#delete-last-copy-warning")
    assert page.is_disabled("#btn-confirm-delete")


def test_file_emby_refuses_stays_selected(page, emby):
    emby.fail_delete = {"2"}
    scan(page)
    tick(page, "Alpha.2010.1080p", "Alpha.2010.720p")
    page.click("#btn-delete")
    page.click("#btn-confirm-delete")
    page.wait_for_selector("#toast.error")
    assert emby.deleted == ["3"] and selected(page) == ["Alpha.2010.1080p.mkv"]


def test_deleting_can_be_stopped(page, emby):
    emby.delete_delay = 0.4
    scan(page)
    page.click("text=Select All Except Best")
    page.click("#btn-delete")
    page.click("#btn-confirm-delete")
    page.wait_for_function("document.getElementById('btn-confirm-delete').textContent.startsWith('Deleting 1 of 6')")
    page.click("#btn-cancel-delete")
    page.wait_for_selector("#delete-confirm-modal", state="hidden")
    assert emby.deleted == ["2"] and toast(page) == "Deleted 1 of 6 item(s)."
    assert selected(page) == LOSERS[1:]


def test_lost_connection_keeps_the_list_correct(page, emby):
    scan(page)
    tick(page, "Alpha.2010.1080p", "Alpha.2010.720p")
    requests = []
    page.route("**/api/delete", lambda route: (requests.append(1), route.continue_() if len(requests) == 1 else route.abort()))
    page.click("#btn-delete")
    page.click("#btn-confirm-delete")
    page.wait_for_selector("#toast.error >> text=Deleted 1 of 2 item(s). Re-scan")
    assert emby.deleted == ["2"] and selected(page) == ["Alpha.2010.720p.mkv"]


def test_history(page):
    scan(page)
    tick(page, "Alpha.2010.720p", "Delta/Delta.mkv")
    page.evaluate("openDeleteConfirm()")
    page.check("#delete-ack")
    page.click("#btn-confirm-delete")
    page.wait_for_selector("#delete-confirm-modal", state="hidden")
    page.click("text=History")
    page.wait_for_selector("#history-modal.open")
    assert page.locator("#history-list .excl-item").count() == 3
    page.fill("#inp-history-search", "alpha")
    assert page.locator("#history-list .excl-label").all_inner_texts()[0].startswith("Alpha (2010)")
    assert page.locator("#history-list .excl-item").count() == 1


def test_folder_option_needs_access(page, emby, tmp_path):
    scan(page)
    tick(page, "Alpha.2010.720p")
    page.click("#btn-delete")
    assert page.is_disabled("#delete-folders") and page.is_visible("#delete-folders-hint")
    page.click("#btn-cancel-delete")
    emby.locations = [str(tmp_path)]
    scan(page)
    tick(page, "Alpha.2010.720p")
    page.click("#btn-delete")
    assert page.is_enabled("#delete-folders") and not page.is_checked("#delete-folders")


# ─── Exporting ───

def export(page, settings, answer=True):
    """Returns (file name, text, questions asked); the first two are None if nothing was exported."""
    questions = []
    page.evaluate("s => { Object.assign(exportConfig, s); Object.assign(seriesExportConfig, s); }", {
        "prefix": "", "suffix": "", "stripFilename": False, "quotePaths": False, **settings})
    page.evaluate("answer => { window.asked = []; window.confirm = q => { asked.push(q); return answer; }; }", answer)
    if answer:
        with page.expect_download() as download:
            page.evaluate("exportPaths()")
        result = download.value.suggested_filename, download.value.path().read_text()
    else:
        page.evaluate("exportPaths()")
        result = None, None
    questions = page.evaluate("asked")
    return *result, questions


def test_export_uses_the_type_of_the_results(page):
    scan(page)
    tick(page, "Alpha.2010.720p")
    page.evaluate("selectMediaType('series')")   # picked in the scan dialog, then cancelled
    name, text, questions = export(page, {})
    assert (name, questions) == ("duplicate_movie_paths.txt", [])
    assert text == "/mnt/disk3/movies/Alpha (2010)/Alpha.2010.720p.mkv\n"


def test_quoted_export_is_safe_in_a_shell(page, tmp_path):
    names = ["/m/It's a (2010)/a b.mkv", '/m/$HOME `id` "q" \\ ; & *.mkv', "/m/''/x.mkv"]
    page.evaluate("names => { selectedPaths = new Set(names); }", names)
    _, text, questions = export(page, {"prefix": "printf '%s\\n' ", "quotePaths": True})
    assert subprocess.run(["sh", "-c", text], capture_output=True, text=True).stdout.splitlines() == names
    assert questions == []


def test_unquoted_command_asks_first(page):
    scan(page)
    tick(page, "Alpha.2010.720p")
    name, _, questions = export(page, {"prefix": "rm -rf "}, answer=False)
    assert name is None and "not quoted" in questions[0]


def test_exporting_folders_with_other_files_asks_first(page):
    scan(page, "series")
    tick(page, "disk1/tv/Show One/S00E01")
    _, text, questions = export(page, {"stripFilename": True})
    assert text == "/mnt/disk1/tv/Show One\n" and len(questions) == 1
    tick(page, "disk1/tv/Show One/S01E01")
    _, text, questions = export(page, {"stripFilename": True})
    assert text == "/mnt/disk1/tv/Show One\n" and questions == []


@pytest.mark.parametrize("path, strip, expected", [
    ("D:\\Movies\\X (2010)\\X.mkv", True, "D:\\Movies\\X (2010)"), ("D:\\X.mkv", True, "D:\\"),
    ("/mnt/media/X/X.mkv", True, "/data/X"), ("/mnt/media2/X/X.mkv", True, "/mnt/media2/X"), ("/a/b\\c.mkv", True, "/a"),
])
def test_exported_path(page, path, strip, expected):
    assert page.evaluate("([path, strip]) => exportedPath(path, {stripFilename: strip}, [{from: '/mnt/media', to: '/data'}])",
                         [path, strip]) == expected


# ─── Results and settings ───

def test_special_characters_in_paths(page):
    scan(page)
    tick(page, "&copy")
    assert page.evaluate("[...selectedPaths]") == ["/mnt/disk1/movies/Fox &amp; Trot/a &copy b.mkv"]


def test_open_groups_stay_open_while_filtering(page):
    scan(page)
    page.click(".group-header >> text=Alpha")
    page.click(".group-header >> text=Echo")
    page.fill("#inp-search", "alpha")
    page.wait_for_function("document.querySelectorAll('.dupe-group').length === 1")
    assert page.locator(".group-body.open").count() == 1
    page.fill("#inp-search", "")
    page.wait_for_function("document.querySelectorAll('.dupe-group').length === 7")
    assert page.locator(".group-body.open").count() == 2


def test_sorting_by_space_is_remembered(page):
    scan(page)
    assert group_names(page) == sorted(group_names(page))
    page.select_option("#sort-results", "size")
    assert group_names(page)[:3] == ["Alpha", "Echo", "India"]   # 16, 15 and 12 GB
    page.reload()
    page.wait_for_selector("#status-dot.connected")
    scan(page)
    assert group_names(page)[:3] == ["Alpha", "Echo", "India"]


def test_specials(page):
    scan(page, "series")
    page.click("text=Expand All")
    assert page.locator(".season-header").first.inner_text().upper().startswith("SPECIALS")


def test_language_change_keeps_the_status(page):
    page.select_option("#lang-select", "pl")
    assert page.inner_text("#status-text") == "FakeEmby"


def test_reset_defaults_is_saved_only_with_apply(page, api):
    api("POST", "/api/scoring-config", {"video_codec_scores": {"h264": 1}})
    page.reload()
    page.click("text=Scoring")
    page.click("text=Reset Defaults")
    page.wait_for_selector("#scfg-video-codecs [data-key=hevc]")
    assert api("GET", "/api/scoring-config")["video_codec_scores"] == {"h264": 1}
    page.click("#scoring-config-modal >> text=Apply")
    page.wait_for_selector("#scoring-config-modal", state="hidden")
    assert api("GET", "/api/scoring-config")["video_codec_scores"]["h264"] == 10000


def test_dialog_closes_only_on_a_click_outside(page):
    page.click("#btn-header-setup")
    field = page.locator("#inp-host").bounding_box()
    page.mouse.move(field["x"] + 20, field["y"] + 10)
    page.mouse.down()
    page.mouse.move(40, field["y"] + 10)
    page.mouse.up()
    assert page.is_visible("#setup-modal")
    page.mouse.click(40, 400)
    assert not page.is_visible("#setup-modal")


def test_new_address_needs_the_key(page):
    page.click("#btn-header-setup")
    page.click("#btn-save")
    page.wait_for_selector("#setup-modal", state="hidden")
    page.click("#btn-header-setup")
    page.fill("#inp-port", "1")
    page.click("#btn-save")
    assert "address has changed" in toast(page) and page.is_visible("#setup-modal")
    assert API_KEY not in page.content()


@pytest.mark.parametrize("language", ["en", "pl", "de"])
def test_page_fits_the_screen(page, language):
    # Without the web fonts, the browser may use much wider ones
    page.add_style_tag(content=":root { --display: Verdana, 'DejaVu Sans', sans-serif; --serif: Verdana, 'DejaVu Sans', sans-serif; }")
    scan(page)
    page.select_option("#lang-select", language)
    page.evaluate("selectAllExceptBest(); expandAllGroups()")
    for width in [360, 390, 650, 768, 1100, 1280]:
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth") <= width, f"{width}px"
        assert page.locator(".stats-bar").bounding_box()["x"] >= 16


def test_every_text_is_translated(page):
    assert page.evaluate("""() => {
        const keys = lang => Object.keys(TRANSLATIONS[lang]).sort().join();
        return keys('en') === keys('pl') && keys('en') === keys('de');
    }""")
