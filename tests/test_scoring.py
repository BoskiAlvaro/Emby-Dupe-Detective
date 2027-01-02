import json

import pytest

import app as dupes
from fake_emby import GB


@pytest.mark.parametrize("width, height, expected", [
    (3840, 2160, "4k"), (3840, 1600, "4k"), (1920, 1080, "1080"), (1920, 800, "1080"), (1440, 1080, "1080"),
    (1280, 720, "720"), (1280, 534, "720"), (960, 720, "720"), (720, 304, "480"), (640, 480, "480"),
    (624, 352, "sd"), (0, 0, "Unknown"),
])
def test_resolution_class_uses_width_and_height(width, height, expected):
    assert dupes.classify_resolution(width, height) == expected


def scoring(data_dir, settings=None):
    data_dir.mkdir(exist_ok=True)
    (data_dir / "config.json").write_text(json.dumps({"scoring_config": settings} if settings else {}))
    return dupes.get_scoring_config()


def audio_score(config, *tracks):
    names = [dupes.audio_codec_names({"Codec": codec, "Profile": profile}) for codec, profile in tracks]
    return dupes.get_score({"audio_codecs": names}, {**config, "video_codec_scores": {}, "video_resolution_scores": {}})


@pytest.mark.parametrize("codec, profile, expected", [
    ("dts", None, 2000), ("DTS", "DTS-HD MA", 4000), ("dts", "DTS-HD MA + DTS:X", 4000), ("dts", "DTS-HD HRA", 2000),
    ("opus", None, 1000), ("pcm_s24le", None, 2500), ("truehd", None, 4500), ("strange", None, 0),
])
def test_default_audio_scores(data_dir, codec, profile, expected):
    assert audio_score(scoring(data_dir), (codec, profile)) == expected


def test_best_audio_track_counts_in_any_order(data_dir):
    tracks = [("aac", None), ("truehd", None)]
    assert audio_score(scoring(data_dir), *tracks) == audio_score(scoring(data_dir), *tracks[::-1]) == 4500


def test_settings_saved_before_1_5_2_still_work(data_dir):
    config = scoring(data_dir, {
        "audio_codec_scores": {"Unknown": 7, "dca": 2222, "dca-ma": 4444},
        "video_codec_scores": {"HEVC": 99, "hevc": 5},
    })
    assert [audio_score(config, ("dts", None)), audio_score(config, ("dts", "DTS-HD MA")), audio_score(config)] == [2222, 4444, 7]
    assert config["video_codec_scores"] == {"hevc": 99, "av1": 5000}


def test_codec_removed_by_the_user_stays_removed(data_dir):
    config = scoring(data_dir, {"version": 2, "video_codec_scores": {"h264": 1}})
    assert config["video_codec_scores"] == {"h264": 1}


@pytest.mark.parametrize("name, pattern, matches", [
    ("Film.[x265].mkv", "*[x265]*", True), ("Film.x264.mkv", "*[x265]*", False),
    ("Film.Remux.mkv", "*remux*", True), ("ab.mkv", "a?.mkv", True), ("abc.mkv", "a?.mkv", False),
])
def test_filename_patterns(name, pattern, matches):
    score = dupes.get_score({"path": f"/Remux [x265]/{name}"}, {"filename_scores": {pattern: 5}})
    assert score == (5 if matches else 0)


def test_cropped_4k_hevc_beats_1080p_h264(api):
    files = api.groups()["Echo"]["files"]
    assert [f["item_id"] for f in files] == ["40", "41"]


def test_file_size_can_be_left_out():
    big = {"size": 10 * GB}
    assert dupes.get_score(big, {"score_filesize": True}) > dupes.get_score(big, {"score_filesize": False}) == 0


def test_bad_scores_are_refused(api):
    api("POST", "/api/scoring-config", {"video_codec_scores": {"h264": "abc"}})
    assert api.status == 400
    assert api("GET", "/api/scoring-config")["video_codec_scores"]["h264"] == 10000


def test_defaults_do_not_depend_on_saved_settings(api):
    api("POST", "/api/scoring-config", {"video_codec_scores": {"h264": 1}})
    assert api("GET", "/api/scoring-config")["video_codec_scores"] == {"h264": 1}
    assert api("GET", "/api/scoring-config/defaults")["video_codec_scores"]["h264"] == 10000
