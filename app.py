import errno
import fnmatch as fnmod
import os
import json
import re
import threading
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import requests
from flask import Flask, render_template, request, jsonify, send_file
from io import BytesIO

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "emby-dupes-secret-key-change-me")

DATA_DIR = os.environ.get("DATA_DIR", "/app/data" if os.path.exists("/app") else "data")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
EXCLUSIONS_FILE = os.path.join(DATA_DIR, "exclusions.json")
HISTORY_FILE = os.path.join(DATA_DIR, "history.jsonl")
HISTORY_SHOWN = 5000  # newest entries sent to the browser
MEDIA_TYPES = ("movies", "series")

_exclusions_lock = threading.Lock()
_config_lock = threading.RLock()
_history_lock = threading.Lock()


# ─── STORAGE ─────────────────────────────────────────

class StorageError(Exception):
    """A data file exists but can't be used. Never treat this as "no data":
    the next save would then overwrite the real contents."""


class DamagedFileError(StorageError):
    pass


@app.errorhandler(StorageError)
def handle_storage_error(e):
    return jsonify({"error": str(e)}), 500


def read_json(path):
    """Contents of a JSON object file, or {} only if it doesn't exist yet."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise DamagedFileError(f"{path} is damaged: {e}") from e
    except OSError as e:
        raise StorageError(f"Cannot read {path}: {e.strerror}") from e
    if not isinstance(data, dict):
        raise DamagedFileError(f"{path} is damaged: not a JSON object")
    return data


def write_json(path, data, indent=None):
    """Replaces the file in one step, so readers never see it half-written."""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent)
    os.replace(tmp, path)


def load_config():
    try:
        return read_json(CONFIG_FILE)
    except DamagedFileError:
        pass
    # Settings can be entered again, so start over, but keep the damaged file
    with _config_lock:
        try:
            return read_json(CONFIG_FILE)
        except DamagedFileError as e:
            backup = f"{CONFIG_FILE}.damaged-{datetime.now():%Y%m%d-%H%M%S}"
            os.replace(CONFIG_FILE, backup)
            print(f"{e}. Kept as {backup}, starting with empty settings.")
            return {}


@contextmanager
def edit_config():
    """Load, change and save the config with no other request in between."""
    with _config_lock:
        cfg = load_config()
        yield cfg
        write_json(CONFIG_FILE, cfg)


# ─── EXCLUSIONS ──────────────────────────────────────
# Stored separately from config.json: it's user data that grows over time,
# not settings, and keeping it apart means it can be backed up / reset
# independently and never touches the API key.
#
# Group exclusion: a duplicate group is hidden as long as all of its files were
# part of the group when it was excluded. If a new file shows up in that group,
# the group is reported again. Groups are recognised by their files, so an
# exclusion keeps working when Emby's IDs or the way of grouping change.
# File exclusion: the file (by path) is ignored entirely when grouping.

def load_exclusions():
    # A damaged file must stop the scan: without exclusions, files marked as
    # "not a duplicate" could be auto-selected for deletion
    data = read_json(EXCLUSIONS_FILE)
    data.setdefault("groups", [])
    data.setdefault("files", [])
    return data


def save_exclusions(data):
    write_json(EXCLUSIONS_FILE, data, indent=2)


def get_active_exclusions(media_type):
    """Returns (path → file sets of the excluded groups it is in, excluded files)."""
    data = load_exclusions()
    groups = {}
    for g in data["groups"]:
        if g.get("media_type") == media_type:
            paths = set(g.get("paths", []))
            for path in paths:
                groups.setdefault(path, []).append(paths)
    files = {f["path"] for f in data["files"] if f.get("media_type") == media_type}
    return groups, files


def group_key_str(key):
    return f"{key[0]}:{key[1]}"


def is_group_excluded(group, excluded_groups):
    paths = {f["path"] for f in group["files"]}
    return any(paths <= excluded for excluded in excluded_groups.get(group["files"][0]["path"], []))


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ─── DELETION HISTORY ────────────────────────────────
# One JSON object per line and per deleted file, so adding an entry never
# rewrites the earlier ones.

def item_label(item):
    name = item.get("Name") or "Unknown"
    if not item.get("SeriesName"):
        year = item.get("ProductionYear")
        return f"{name} ({year})" if year else name
    season, episode = (f"{n:02d}" if n is not None else "??"
                       for n in (item.get("ParentIndexNumber"), item.get("IndexNumber")))
    return f"{item['SeriesName']} S{season}E{episode} — {name}"


def add_to_history(item):
    """Records the files of a deleted item. The files are already gone, so a
    problem here must not turn the deletion into a failed one."""
    sizes = {s["Path"]: s.get("Size") or 0 for s in item.get("MediaSources") or [] if s.get("Path")}
    lines = [
        json.dumps({"time": now_iso(), "label": item_label(item), "path": path, "size": size}, ensure_ascii=False)
        for path, size in sizes.items()
    ]
    try:
        with _history_lock:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(HISTORY_FILE, "a", encoding="utf-8") as f:
                f.write("".join(line + "\n" for line in lines))
    except OSError as e:
        print(f"Could not write {HISTORY_FILE}: {e}. Deleted: {', '.join(sizes)}")


def load_history():
    """All entries, oldest first. Lines cut short by a crash are skipped."""
    entries = []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    entries.append(entry)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise StorageError(f"Cannot read {HISTORY_FILE}: {e.strerror}") from e
    return entries


def format_size(size_bytes):
    if not size_bytes:
        return "Unknown"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} PB"


def format_bitrate(bps):
    if not bps:
        return None
    if bps >= 1_000_000:
        return f"{bps / 1_000_000:.1f} Mbps"
    elif bps >= 1_000:
        return f"{bps / 1_000:.0f} Kbps"
    return f"{bps} bps"


def format_runtime(ticks):
    if not ticks:
        return None
    total_seconds = ticks // 10_000_000
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def classify_resolution(width, height):
    # Width counts too: cropping the black bars makes a 4K movie 3840x1600.
    # The widths leave some room for copies cropped at the sides.
    if not width and not height:
        return "Unknown"
    if width >= 3600 or height >= 2160:
        return "4k"
    if width >= 1800 or height >= 1080:
        return "1080"
    if width >= 1200 or height >= 720:
        return "720"
    if width >= 700 or height >= 480:
        return "480"
    return "sd"


DEFAULT_SCORING_CONFIG = {
    "audio_codec_scores": {
        "unknown": 0,
        "aac": 1000,
        "ac3": 1000,
        "dts": 2000,
        "dts-hd ma": 4000,
        "eac3": 1250,
        "flac": 2500,
        "mp2": 500,
        "mp3": 1000,
        "opus": 1000,
        "pcm": 2500,
        "truehd": 4500,
        "vorbis": 1000,
        "wmapro": 200,
    },
    "video_codec_scores": {
        "unknown": 0,
        "av1": 5000,
        "h264": 10000,
        "h265": 5000,
        "hevc": 5000,
        "mpeg1video": 250,
        "mpeg2video": 250,
        "mpeg4": 500,
        "msmpeg4": 100,
        "msmpeg4v2": 100,
        "msmpeg4v3": 100,
        "vc1": 3000,
        "vp9": 1000,
        "wmv2": 250,
        "wmv3": 250,
    },
    "video_resolution_scores": {
        "4k": 20000,
        "1080": 10000,
        "720": 5000,
        "480": 3000,
        "sd": 1000,
        "unknown": 0,
    },
    "filename_scores": {},
    "score_filesize": True,
    "auto_select_losers": False,
    "languages": [],  # warn about these when a deleted file is the only one that has them
}


# Marks scoring settings saved with the codecs below already in the tables
SCORING_VERSION = 2
CODECS_ADDED_IN_V2 = {
    "audio_codec_scores": ("opus", "vorbis"),
    "video_codec_scores": ("av1",),
}
SCORE_TABLES = ("audio_codec_scores", "video_codec_scores", "video_resolution_scores")

# Newer codecs need less bitrate than H.264 for the same quality
BITRATE_EFFICIENCY = {"hevc": 1.5, "h265": 1.5, "vp9": 1.5, "av1": 2}


def lowercase_keys(table):
    # Built-in names are lowercase, so for "hevc" and "HEVC" the user's own entry wins
    return {k.lower(): table[k] for k in sorted(table, key=lambda k: k != k.lower())}


def get_scoring_config():
    saved = load_config().get("scoring_config") or {}
    merged = {**DEFAULT_SCORING_CONFIG, **saved}
    for name in SCORE_TABLES:
        merged[name] = lowercase_keys(merged[name])
    if saved and saved.get("version", 1) < SCORING_VERSION:
        for name, codecs in CODECS_ADDED_IN_V2.items():
            for codec in codecs:
                merged[name].setdefault(codec, DEFAULT_SCORING_CONFIG[name][codec])
    return merged


def audio_codec_names(stream):
    """Names to look up in the audio score table; the first one found counts."""
    codec = (stream.get("Codec") or "").lower()
    if codec in ("dts", "dca"):
        # "dca" and "dca-ma" are the names used in settings saved before 1.5.2
        if (stream.get("Profile") or "").lower().startswith("dts-hd ma"):
            return ["dts-hd ma", "dts", "dca-ma", "dca"]
        return ["dts", "dca"]
    if codec.startswith("pcm_"):
        return [codec, "pcm"]
    return [codec or "unknown"]


def codec_score(table, names):
    return int(next((table[n] for n in names if n in table), 0))


def get_score(file_info, scoring_cfg):
    score = 0
    # Audio codec score: the best track counts, whatever the track order
    audio_scores = scoring_cfg.get("audio_codec_scores", {})
    tracks = file_info.get("audio_codecs") or [["unknown"]]
    score += max(codec_score(audio_scores, names) for names in tracks)

    # Video codec score
    video_codec = file_info.get("video_codec_raw") or "unknown"
    score += codec_score(scoring_cfg.get("video_codec_scores", {}), [video_codec])

    # Video resolution score
    res_scores = scoring_cfg.get("video_resolution_scores", {})
    res = file_info.get("video_resolution_label", "Unknown")
    score += int(res_scores.get(res.lower(), 0))

    # Filename pattern scores
    filename_scores = scoring_cfg.get("filename_scores", {})
    path = file_info.get("path", "")
    basename = os.path.basename(path).lower()
    for pattern, pattern_score in filename_scores.items():
        # "[" is an ordinary character here: names often have tags like [x265]
        if fnmod.fnmatch(basename, pattern.lower().replace("[", "[[]")):
            score += int(pattern_score)

    # Video bitrate (bps → kbps, adjusted for the codec, then *2)
    bitrate_kbps = (file_info.get("video_bitrate_raw", 0) or 0) / 1000
    score += int(bitrate_kbps * BITRATE_EFFICIENCY.get(video_codec, 1)) * 2

    # Video dimensions
    score += (file_info.get("video_width", 0) or 0) * 2
    score += (file_info.get("video_height", 0) or 0) * 2

    # Audio channels
    score += (file_info.get("audio_channels", 0) or 0) * 1000

    # File size
    if scoring_cfg.get("score_filesize", True):
        score += int((file_info.get("size", 0) or 0) / 100000)

    return int(score)


def get_emby_headers(api_key):
    return {
        "X-Emby-Token": api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def build_base_url(host, port):
    host = host.strip().rstrip("/")
    if not host.startswith("http://") and not host.startswith("https://"):
        host = f"http://{host}"
    if port and str(port).strip():
        return f"{host}:{port}"
    return host



def saved_api_key_for(cfg, host, port):
    """The saved key, but only for the saved address: any other one could be
    someone trying to have the key sent to them."""
    if cfg.get("api_key") and build_base_url(host, port) == build_base_url(cfg.get("host", ""), cfg.get("port", "8096")):
        return cfg["api_key"]
    return None


def connection_error_message(e):
    if isinstance(e, requests.exceptions.SSLError):
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            return "The server's HTTPS certificate is not trusted. It may be self-signed, expired or issued for another address."
        return "HTTPS connection failed. The server may accept only http:// on this port."
    return "Cannot connect to server. Check host and port."


def fetch_all_items(host, port, api_key, item_type="Movie"):
    base_url = build_base_url(host, port)
    headers = get_emby_headers(api_key)
    fields = "MediaSources,Path,ProductionYear,OriginalTitle,SortName,ProviderIds,SeriesName,ParentIndexNumber,IndexNumber,RunTimeTicks"

    all_items = {}  # by ID: an item can move to the next page during the scan
    start_index = 0
    limit = 5000 # Safer batch size

    while True:
        params = {
            "IncludeItemTypes": item_type,
            "Recursive": "true",
            # Pages only fit together when the order is always the same
            "SortBy": "SortName,DateCreated",
            "SortOrder": "Ascending",
            "Fields": fields,
            "EnableTotalRecordCount": "true",
            "StartIndex": start_index,
            "Limit": limit,
        }
        resp = requests.get(f"{base_url}/Items", headers=headers, params=params, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("Items") or []
        new_items = {i.get("Id"): i for i in items if i.get("Id") not in all_items}
        if not new_items:
            break

        all_items.update(new_items)
        # The server may return fewer items than asked for
        start_index += len(items)
        if start_index >= (data.get("TotalRecordCount") or float("inf")):
            break

    return list(all_items.values())


def fetch_library_locations(host, port, api_key):
    """Folders configured in Emby libraries. Only used to break down the
    selection size, so a failure here must never fail the scan."""
    try:
        resp = requests.get(
            f"{build_base_url(host, port)}/Library/VirtualFolders/Query",
            headers=get_emby_headers(api_key),
            timeout=15,
        )
        resp.raise_for_status()
        libraries = resp.json().get("Items") or []
        return sorted({loc for lib in libraries for loc in (lib.get("Locations") or []) if loc})
    except Exception as e:
        print(f"Could not fetch library locations: {e}")
        return []


def source_paths(item):
    return [s["Path"] for s in item.get("MediaSources") or [] if s.get("Path")]


def fetch_items_by_id(base_url, headers, item_ids):
    """Item ID → the item as it is in Emby right now."""
    found = {}
    for i in range(0, len(item_ids), 100):
        resp = requests.get(
            f"{base_url}/Items",
            headers=headers,
            params={"Ids": ",".join(item_ids[i:i + 100]), "Recursive": "true", "Fields": "MediaSources,Path,ProductionYear"},
            timeout=60,
        )
        resp.raise_for_status()
        for item in resp.json().get("Items") or []:
            found[str(item.get("Id"))] = item
    return found


def add_entry(files, entry):
    """Adds a file to its group, once per path: Emby can report the same file
    under several items, and a file is not a duplicate of itself."""
    for i, other in enumerate(files):
        if entry["path"] and other["path"] == entry["path"]:
            # Keep the item whose deletion affects the fewest other files
            if len(entry["also_deletes"]) < len(other["also_deletes"]):
                files[i] = entry
            return
    files.append(entry)


# ─── EMPTY FOLDERS ───────────────────────────────────
# Emby sometimes leaves the folder of a deleted movie behind. The app can remove
# it if it has access to the media under the same paths as Emby. Only os.rmdir
# is used, which refuses to remove anything that isn't empty.

VIDEO_EXTENSIONS = {
    ".3gp", ".asf", ".avi", ".divx", ".flv", ".iso", ".m2ts", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg",
    ".mpg", ".mts", ".ogm", ".ogv", ".rmvb", ".strm", ".ts", ".vob", ".webm", ".wmv", ".wtv",
}


def can_remove_folders(library_locations):
    return any(os.path.isdir(loc) and os.access(loc, os.W_OK | os.X_OK) for loc in library_locations)


def holds_video(folder):
    return any(
        os.path.splitext(name)[1].lower() in VIDEO_EXTENSIONS
        for _, _, names in os.walk(folder) for name in names
    )


def remove_folder_if_empty(folder, library_locations):
    """Returns (result, detail). Only folders inside a library are touched,
    never a library folder itself or one that contains another library."""
    if not library_locations:
        return "no_access", "Emby did not return the library folders"
    roots = [loc.rstrip("\\/") for loc in library_locations]
    root = next((r for r in roots if folder.startswith(r + os.sep)), None)
    contains_library = any(r == folder or r.startswith(folder + os.sep) for r in roots)
    if not root or contains_library or os.path.normpath(folder) != folder:
        return "skipped", ""
    if not os.path.isdir(root):
        return "no_access", root
    try:
        os.rmdir(folder)
        return "removed", ""
    except FileNotFoundError:
        return "gone", ""  # Emby removed it
    except OSError as e:
        if e.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            return "no_access", e.strerror or str(e)
    try:
        if holds_video(folder):
            return "in_use", ""
        return "leftovers", ", ".join(sorted(os.listdir(folder))[:3])
    except OSError as e:
        return "no_access", e.strerror or str(e)


def remove_empty_folders(item, library_locations):
    """Cleans up after a deleted item. Returns the removed folders, and those
    that were kept for a reason the user should know about."""
    removed, kept = [], []
    paths = source_paths(item)

    # Emby may still be busy with the files when it answers
    deadline = time.monotonic() + 3
    while any(os.path.lexists(p) for p in paths) and time.monotonic() < deadline:
        time.sleep(0.2)

    levels = 2 if item.get("SeriesName") else 1  # season folder, then the show's folder
    for folder in sorted({parent_folders(p)[0] for p in paths if parent_folders(p)}):
        if any(os.path.lexists(p) for p in paths if parent_folders(p)[:1] == [folder]):
            kept.append({"path": folder, "reason": "file_exists", "detail": ""})
            continue
        for _ in range(levels):
            result, detail = remove_folder_if_empty(folder, library_locations)
            if result == "removed":
                print(f"Removed empty folder: {folder}")
                removed.append(folder)
            elif result in ("leftovers", "no_access"):
                kept.append({"path": folder, "reason": result, "detail": detail})
            if result not in ("removed", "gone"):
                break
            folder = os.path.dirname(folder)
    return removed, kept


def stream_languages(streams, stream_type):
    return sorted({s["Language"].lower() for s in streams if s.get("Type") == stream_type and s.get("Language")})


def parse_movie_entry(item, source):
    streams = source.get("MediaStreams") or []
    video_stream = next((s for s in streams if s.get("Type") == "Video"), None)
    audio_streams = [s for s in streams if s.get("Type") == "Audio"]

    resolution = "Unknown"
    video_codec = "Unknown"
    video_bitrate = "Unknown"

    if video_stream:
        w = video_stream.get("Width")
        h = video_stream.get("Height")
        if w and h:
            resolution = f"{w}×{h}"
        vc = video_stream.get("Codec", "")
        video_codec = vc.upper() if vc else "Unknown"
        vbr = video_stream.get("BitRate") or source.get("Bitrate")
        video_bitrate = format_bitrate(vbr) or "Unknown"

    audio_info = []
    audio_channels_total = 0
    for a in audio_streams:
        codec = (a.get("Codec") or "").upper()
        abr = format_bitrate(a.get("BitRate"))
        lang = a.get("Language") or ""
        channels = a.get("Channels") or 0
        if channels > audio_channels_total:
            audio_channels_total = channels
        label = codec
        if channels:
            label += f" {channels}ch"
        if abr:
            label += f" @ {abr}"
        if lang and lang.lower() not in ("und", ""):
            label += f" [{lang.upper()}]"
        if label:
            audio_info.append(label)

    video_width = video_stream.get("Width", 0) or 0 if video_stream else 0
    video_height = video_stream.get("Height", 0) or 0 if video_stream else 0
    video_bitrate_raw = (video_stream.get("BitRate") or source.get("Bitrate") or 0) if video_stream else 0
    video_codec_raw = (video_stream.get("Codec") or "").lower() if video_stream else ""
    video_resolution_label = classify_resolution(video_width, video_height)

    runtime_ticks = source.get("RunTimeTicks") or item.get("RunTimeTicks")
    runtime_display = format_runtime(runtime_ticks)

    return {
        "item_id": item.get("Id"),
        "source_id": source.get("Id"),
        "name": item.get("Name") or "Unknown",
        "year": item.get("ProductionYear"),
        "path": source.get("Path", ""),
        # Emby deletes whole items, so the item's other versions go with this file
        "also_deletes": sorted({p for p in source_paths(item) if p != source.get("Path")}),
        "size": source.get("Size") or 0,
        "size_display": format_size(source.get("Size")),
        "resolution": resolution,
        "video_codec": video_codec,
        "video_bitrate": video_bitrate,
        "audio_info": audio_info,
        "audio_languages": stream_languages(streams, "Audio"),
        "subtitle_languages": stream_languages(streams, "Subtitle"),
        "container": (source.get("Container") or "").upper(),
        "runtime_display": runtime_display,
        # This file's own length only: the item-level fallback may belong to another version
        "runtime_ticks": source.get("RunTimeTicks"),
        # Raw fields for scoring
        "video_width": video_width,
        "video_height": video_height,
        "video_bitrate_raw": video_bitrate_raw,
        "video_codec_raw": video_codec_raw,
        "video_resolution_label": video_resolution_label,
        "audio_codecs": [audio_codec_names(a) for a in audio_streams],
        "audio_channels": audio_channels_total,
    }


_YEAR_RE = re.compile(r"(?<![0-9A-Za-z])(?:19|20)\d{2}(?![0-9A-Za-z])")
_BRACKETED_YEAR_RE = re.compile(r"[(\[]((?:19|20)\d{2})[)\]]")
_RELEASE_TAG_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:\d{3,4}[pi]|4k|uhd|blu-?ray|b[dr]rip|web(?:-?dl|-?rip)?|hdtv|dvd(?:rip)?|remux)(?![0-9A-Za-z])",
    re.IGNORECASE,
)


def year_from_name(name):
    max_year = datetime.now().year + 1

    bracketed = [int(y) for y in _BRACKETED_YEAR_RE.findall(name) if int(y) <= max_year]
    if bracketed:
        return bracketed[-1]

    # A number opening the name is a title ("1917", "2012"), not a release year
    years = [m for m in _YEAR_RE.finditer(name) if m.start() > 0 and int(m.group()) <= max_year]
    if not years:
        return None
    # The release year is the last one before the quality tags:
    # "Wonder.Woman.1984.2020.1080p.BluRay" → 2020
    tag = _RELEASE_TAG_RE.search(name)
    before_tag = [m for m in years if tag and m.start() < tag.start()]
    return int((before_tag or years)[-1].group())


def year_from_path(path):
    """Release year according to the file name, or else its parent folder.

    Emby's ProductionYear can't reveal a wrongly identified movie, because it
    comes from the wrong match itself."""
    parts = [p for p in re.split(r"[\\/]", path or "") if p]
    for name in reversed(parts[-2:]):
        year = year_from_name(name)
        if year:
            return year
    return None


_EPISODE_RE = re.compile(
    r"(?<![0-9a-z])(?:s(\d{1,4})[ ._-]*e(\d{1,4})|(\d{1,2})x(\d{2,3}))"
    r"((?:-?e\d{1,4}|-\d{1,4}(?![0-9a-z]))*)"  # further episodes: E08-E09, E08E09, E08-09
    r"([a-d](?![0-9a-z]))?",                   # part of an episode: E29a
    re.IGNORECASE,
)


def episode_tag_from_path(path):
    """Episode numbering according to the file name ("S01E08-E09", "S02E29a"),
    or None. Reveals different videos that Emby gave the same episode number."""
    m = _EPISODE_RE.search(re.split(r"[\\/]", path or "")[-1])
    if not m:
        return None
    season, first = int(m.group(1) or m.group(3)), int(m.group(2) or m.group(4))
    last = max([first] + [n for n in map(int, re.findall(r"\d+", m.group(5))) if n - first < 10])
    tag = f"S{season:02d}E{first:02d}"
    if last > first:
        tag += f"-E{last:02d}"
    return tag + (m.group(6) or "").lower()


def provider_ids(item):
    return {name.lower(): str(value).strip() for name, value in (item.get("ProviderIds") or {}).items() if value}


def match_by_ids(items, providers):
    """Item ID → (provider, ID) shared by all entries of the same title.

    Providers are listed from the most to the least important one. An entry
    without the most important ID joins the title that shares another ID with
    it, unless that ID leads to several titles: then one of them is wrongly
    identified, and it's safer not to join them."""
    ids = {item.get("Id"): {p: v for p, v in provider_ids(item).items() if p in providers} for item in items}
    titles = {}
    known = {}  # (provider, ID) → titles that have it

    def assign(found):
        titles.update(found)
        for item_id, title in found.items():
            for pair in ids[item_id].items():
                known.setdefault(pair, set()).add(title)

    for provider in providers:
        assign({i: (provider, v[provider]) for i, v in ids.items() if i not in titles and provider in v})
        while True:
            found = {}
            for item_id, pairs in ids.items():
                if item_id not in titles:
                    candidates = set().union(*(known.get(pair, ()) for pair in pairs.items()))
                    if len(candidates) == 1:
                        found[item_id] = candidates.pop()
            if not found:
                break
            assign(found)
    return titles


def get_movie_key(item, titles):
    if item.get("Id") in titles:
        return titles[item.get("Id")]
    # Fall back to normalized name + year only when no provider ID available
    name = (item.get("Name") or "").strip().lower()
    year = item.get("ProductionYear")
    return ("name_year", f"{name}|{year}")


def get_series_key(item, titles):
    """The series of an episode. The same show in two libraries has two Emby
    IDs, so the show's own provider IDs come first."""
    series_id = item.get("SeriesId")
    if series_id in titles:
        return ":".join(titles[series_id])
    return series_id or (item.get("SeriesName") or "").strip().lower()


def get_episode_key(item, series_key):
    season = item.get("ParentIndexNumber")
    episode = item.get("IndexNumber")

    # Without full numbering, episodes can't be told apart: never group different items
    if not series_key or season is None or episode is None:
        return ("item", str(item.get("Id")))

    return ("series_season_ep", f"{series_key}|{season}|{episode}")


def parent_folders(path):
    """All folders above the file, the nearest one first."""
    # On Linux, a backslash can be part of a name
    separator = "/" if path.startswith("/") else r"[\\/]"
    return [path[:m.start()] for m in re.finditer(separator, path)][::-1]


def count_folder_files(items):
    """Folder → number of scanned files in it, including its subfolders."""
    paths = {path for item in items for path in source_paths(item)}
    return Counter(folder for path in paths for folder in parent_folders(path))


def find_duplicates(movies):
    scoring_cfg = get_scoring_config()
    excluded_groups, excluded_files = get_active_exclusions("movies")
    excluded_files_hit = set()
    titles = match_by_ids(movies, ("imdb", "tmdb"))
    folder_files = count_folder_files(movies)

    groups = {}
    for item in movies:
        sources = item.get("MediaSources") or []
        if not sources:
            continue
        key = get_movie_key(item, titles)
        if key not in groups:
            groups[key] = {
                "key": group_key_str(key),
                "name": item.get("Name") or "Unknown",
                "year": item.get("ProductionYear"),
                "files": [],
            }
        for source in sources:
            path = source.get("Path")
            if not path:
                continue  # nothing to compare, export or delete
            if path in excluded_files:
                excluded_files_hit.add(path)
                continue
            entry = parse_movie_entry(item, source)
            entry["score"] = get_score(entry, scoring_cfg)
            entry["path_year"] = year_from_path(path)
            entry["folder_files"] = folder_files[parent_folders(path)[0]] if parent_folders(path) else 1
            add_entry(groups[key]["files"], entry)

    duplicates = []
    excluded_groups_hit = 0
    for group in groups.values():
        if len(group["files"]) >= 2:
            if is_group_excluded(group, excluded_groups):
                excluded_groups_hit += 1
                continue
            group["files"].sort(key=lambda x: x.get("score", 0), reverse=True)
            duplicates.append(group)

    duplicates.sort(key=lambda x: x["name"].lower())
    exclusions_applied = excluded_groups_hit + len(excluded_files_hit)
    return duplicates, scoring_cfg.get("auto_select_losers", False), exclusions_applied


def find_series_duplicates(episodes, series):
    scoring_cfg = get_scoring_config()
    excluded_groups, excluded_files = get_active_exclusions("series")
    excluded_files_hit = set()
    titles = match_by_ids(series, ("tvdb", "imdb", "tmdb"))
    folder_files = count_folder_files(episodes)

    # Group by episode identity
    ep_groups = {}
    for item in episodes:
        sources = item.get("MediaSources") or []
        if not sources:
            continue
        series_key = get_series_key(item, titles)
        key = get_episode_key(item, series_key)
        if key not in ep_groups:
            ep_groups[key] = {
                "key": group_key_str(key),
                "series_key": series_key,
                "series_name": item.get("SeriesName") or "Unknown",
                "season": item.get("ParentIndexNumber"),
                "episode": item.get("IndexNumber"),
                "name": item.get("Name") or "Unknown",
                "files": [],
            }
        for source in sources:
            path = source.get("Path")
            if not path:
                continue  # nothing to compare, export or delete
            if path in excluded_files:
                excluded_files_hit.add(path)
                continue
            entry = parse_movie_entry(item, source)
            entry["score"] = get_score(entry, scoring_cfg)
            entry["episode_tag"] = episode_tag_from_path(path)
            entry["folder_files"] = folder_files[parent_folders(path)[0]] if parent_folders(path) else 1
            add_entry(ep_groups[key]["files"], entry)

    # Only keep episodes with 2+ files that aren't excluded
    dup_episodes = {}
    excluded_groups_hit = 0
    for k, v in ep_groups.items():
        if len(v["files"]) < 2:
            continue
        if is_group_excluded(v, excluded_groups):
            excluded_groups_hit += 1
            continue
        dup_episodes[k] = v
    for ep in dup_episodes.values():
        ep["files"].sort(key=lambda x: x.get("score", 0), reverse=True)

    # Build hierarchical structure: series → seasons → episodes
    series_map = {}
    for ep in dup_episodes.values():
        # By key: different series can have the same name
        show = series_map.setdefault(ep["series_key"], {"name": ep["series_name"], "seasons": {}})
        show["seasons"].setdefault(ep["season"], []).append(ep)

    # Sort and build result
    result = []
    for series_key, show in sorted(series_map.items(), key=lambda s: s[1]["name"].lower()):
        seasons = []
        for snum in sorted(show["seasons"], key=lambda x: x if x is not None else -1):
            eps = sorted(show["seasons"][snum], key=lambda e: e["episode"] if e["episode"] is not None else -1)
            seasons.append({"season_number": snum, "episodes": eps})
        result.append({"key": series_key, "series_name": show["name"], "seasons": seasons})

    exclusions_applied = excluded_groups_hit + len(excluded_files_hit)
    return result, scoring_cfg.get("auto_select_losers", False), exclusions_applied


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config", methods=["GET"])
def get_config():
    # The API key itself must never leave the server: the app has no login
    cfg = load_config()
    display = {k: cfg[k] for k in ("host", "port") if k in cfg}
    if cfg.get("api_key"):
        k = cfg["api_key"]
        display["api_key_masked"] = k[:4] + "••••••••" + k[-4:] if len(k) > 8 else "••••••••"
    return jsonify(display)


@app.route("/api/config", methods=["POST"])
def set_config():
    data = request.json
    host = (data.get("host") or "").strip()
    port = str(data.get("port", "8096")).strip()
    if not host:
        return jsonify({"error": "Host is required"}), 400
    with edit_config() as cfg:
        api_key = (data.get("api_key") or "").strip() or saved_api_key_for(cfg, host, port)
        if api_key:
            cfg.update(host=host, port=port, api_key=api_key)
    if not api_key:
        return jsonify({"error": "API key is required"}), 400
    return jsonify({"ok": True})


@app.route("/api/test", methods=["POST"])
def test_connection():
    data = request.json
    try:
        base_url = build_base_url(data["host"], data.get("port", "8096"))
        api_key = data.get("api_key") or saved_api_key_for(load_config(), data["host"], data.get("port", "8096"))
        if not api_key:
            return jsonify({"ok": False, "error": "Enter the API key for this server."}), 400
        # Unlike /System/Info/Public, this one fails when the key is wrong
        resp = requests.get(f"{base_url}/System/Info", headers=get_emby_headers(api_key), timeout=10)
        resp.raise_for_status()
        info = resp.json()
        return jsonify({
            "ok": True,
            "server_name": info.get("ServerName", "Emby Server"),
            "version": info.get("Version", ""),
        })
    except requests.exceptions.ConnectionError as e:
        return jsonify({"ok": False, "error": connection_error_message(e)}), 400
    except requests.exceptions.Timeout:
        return jsonify({"ok": False, "error": "Connection timed out."}), 400
    except requests.exceptions.HTTPError as e:
        if e.response.status_code in (401, 403):
            return jsonify({"ok": False, "error": "Invalid API key. Check your Emby API key."}), 401
        return jsonify({"ok": False, "error": f"HTTP {e.response.status_code} from server."}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/scan", methods=["POST"])
def scan():
    config = load_config()
    if not config.get("host") or not config.get("api_key"):
        return jsonify({"error": "Server not configured. Please configure connection first."}), 400

    data = request.json or {}
    media_type = data.get("media_type", "movies")

    try:
        library_locations = fetch_library_locations(config["host"], config.get("port", "8096"), config["api_key"])
        if media_type == "series":
            episodes = fetch_all_items(config["host"], config.get("port", "8096"), config["api_key"], "Episode")
            series = fetch_all_items(config["host"], config.get("port", "8096"), config["api_key"], "Series")
            duplicates, auto_select_losers, exclusions_applied = find_series_duplicates(episodes, series)
            total_episodes = len(episodes)
            dup_episode_count = sum(
                len(ep["files"])
                for s in duplicates
                for season in s["seasons"]
                for ep in season["episodes"]
            )
            dup_group_count = sum(
                len(season["episodes"])
                for s in duplicates
                for season in s["seasons"]
            )
            return jsonify({
                "media_type": "series",
                "duplicates": duplicates,
                "total_items": total_episodes,
                "duplicate_groups": dup_group_count,
                "duplicate_files": dup_episode_count,
                "auto_select_losers": auto_select_losers,
                "exclusions_applied": exclusions_applied,
                "library_locations": library_locations,
                "can_remove_folders": can_remove_folders(library_locations),
            })
        else:
            movies = fetch_all_items(config["host"], config.get("port", "8096"), config["api_key"], "Movie")
            duplicates, auto_select_losers, exclusions_applied = find_duplicates(movies)
            return jsonify({
                "media_type": "movies",
                "duplicates": duplicates,
                "total_items": len(movies),
                "duplicate_groups": len(duplicates),
                "duplicate_files": sum(len(g["files"]) for g in duplicates),
                "auto_select_losers": auto_select_losers,
                "exclusions_applied": exclusions_applied,
                "library_locations": library_locations,
                "can_remove_folders": can_remove_folders(library_locations),
            })
    except requests.exceptions.ConnectionError as e:
        return jsonify({"error": connection_error_message(e)}), 400
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 401:
            return jsonify({"error": "Invalid API key."}), 401
        return jsonify({"error": f"Emby API error: {e.response.status_code}"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/delete", methods=["POST"])
def delete_items():
    """Deletes Emby items. `paths` lists every file the user agreed to lose;
    an item holding any other file is refused. With `remove_empty_folders`,
    folders left empty are removed too."""
    data = request.json
    item_ids = list(dict.fromkeys(str(i) for i in data.get("item_ids", [])))
    approved = set(data.get("paths") or [])
    if not item_ids or not approved:
        return jsonify({"error": "Item IDs and file paths are required"}), 400

    cfg = load_config()
    if not cfg.get("host") or not cfg.get("api_key"):
        return jsonify({"error": "Not configured"}), 400

    base_url = build_base_url(cfg["host"], cfg.get("port", "8096"))
    headers = get_emby_headers(cfg["api_key"])

    # The library may have changed since the scan, so ask Emby again
    try:
        current = fetch_items_by_id(base_url, headers, item_ids)
    except Exception as e:
        return jsonify({"error": f"Nothing was deleted. Could not check the files with Emby: {e}"}), 502

    library_locations = []
    if data.get("remove_empty_folders"):
        library_locations = fetch_library_locations(cfg["host"], cfg.get("port", "8096"), cfg["api_key"])

    deleted, errors, removed_folders, kept_folders = [], [], [], []
    for item_id in item_ids:
        item = current.get(item_id) or {}
        item_paths = source_paths(item)
        if not item_paths:
            errors.append({"id": item_id, "error": "Not deleted: Emby did not return the files of this item. Re-scan and try again."})
            continue
        unexpected = [p for p in item_paths if p not in approved]
        if unexpected:
            errors.append({"id": item_id, "error": f"Not deleted: this would also delete {unexpected[0]}. Re-scan and try again."})
            continue
        try:
            # Emby always deletes the files from disk too; it has no option to keep them
            resp = requests.delete(
                f"{base_url}/Items/{item_id}",
                headers=headers,
                timeout=60,
            )
            resp.raise_for_status()
        except requests.exceptions.Timeout:
            errors.append({"id": item_id, "error": "Emby did not confirm the deletion in time. Re-scan to see if the file is gone."})
            continue
        except Exception as e:
            errors.append({"id": item_id, "error": str(e)})
            continue
        deleted.append(item_id)
        add_to_history(item)
        if data.get("remove_empty_folders"):
            removed, kept = remove_empty_folders(item, library_locations)
            removed_folders += removed
            kept_folders += kept

    return jsonify({
        "deleted": deleted,
        "errors": errors,
        "removed_folders": removed_folders,
        "kept_folders": kept_folders,
    })


def clean_export_settings(data):
    return {
        "prefix": data.get("prefix", ""),
        "suffix": data.get("suffix", ""),
        "stripFilename": bool(data.get("stripFilename", False)),
        "quotePaths": bool(data.get("quotePaths", False)),
    }


@app.route("/api/export-config", methods=["GET"])
def get_export_config():
    cfg = load_config()
    return jsonify(cfg.get("export_config", {}))


@app.route("/api/export-config", methods=["POST"])
def set_export_config():
    """Saves the movie settings (with the shared path mappings) and, under
    "series", the TV series settings."""
    data = request.json
    if data is None:
        return jsonify({"error": "Invalid JSON"}), 400
    series = data.get("series")
    with edit_config() as cfg:
        cfg["export_config"] = {
            **clean_export_settings(data),
            "pathMappings": [
                {"from": m.get("from", ""), "to": m.get("to", "")}
                for m in data.get("pathMappings", [])
                if m.get("from", "").strip()
            ],
        }
        if series is not None:
            cfg["series_export_config"] = clean_export_settings(series)
    return jsonify({"ok": True})


@app.route("/api/export-config/series", methods=["GET"])
def get_series_export_config():
    cfg = load_config()
    return jsonify(cfg.get("series_export_config", {}))


@app.route("/api/scoring-config", methods=["GET"])
def get_scoring_config_api():
    return jsonify(get_scoring_config())


@app.route("/api/scoring-config/defaults", methods=["GET"])
def get_default_scoring_config_api():
    return jsonify(DEFAULT_SCORING_CONFIG)


@app.route("/api/scoring-config", methods=["POST"])
def set_scoring_config_api():
    data = request.json
    if data is None:
        return jsonify({"error": "Invalid JSON"}), 400
    scoring = {"version": SCORING_VERSION}
    try:
        for name in SCORE_TABLES:
            table = lowercase_keys(data.get(name, DEFAULT_SCORING_CONFIG[name]))
            scoring[name] = {k: int(v) for k, v in table.items()}
        scoring["filename_scores"] = {k: int(v) for k, v in data.get("filename_scores", {}).items()}
    except (AttributeError, TypeError, ValueError):
        return jsonify({"error": "Scores must be whole numbers"}), 400
    scoring["score_filesize"] = bool(data.get("score_filesize", True))
    scoring["auto_select_losers"] = bool(data.get("auto_select_losers", False))
    scoring["languages"] = [str(code) for code in data.get("languages") or []]
    with edit_config() as cfg:
        cfg["scoring_config"] = scoring
    return jsonify({"ok": True})


@app.route("/api/exclusions", methods=["GET"])
def get_exclusions():
    return jsonify(load_exclusions())


@app.route("/api/exclusions/group", methods=["POST"])
def add_group_exclusion():
    data = request.json or {}
    media_type = data.get("media_type")
    key = (data.get("key") or "").strip()
    paths = [p for p in data.get("paths", []) if isinstance(p, str) and p]
    if media_type not in MEDIA_TYPES:
        return jsonify({"error": "Invalid media type"}), 400
    if not key or not paths:
        return jsonify({"error": "Group key and paths are required"}), 400

    entry = {
        "id": uuid.uuid4().hex,
        "media_type": media_type,
        "key": key,
        "label": data.get("label") or key,
        "paths": sorted(set(paths)),
        "added": now_iso(),
    }
    with _exclusions_lock:
        excl = load_exclusions()
        # Re-excluding the same group replaces its file snapshot, and a group
        # that has grown replaces the smaller ones it was made of
        excl["groups"] = [
            g for g in excl["groups"]
            if g.get("media_type") != media_type
            or (g.get("key") != key and not set(g.get("paths", [])) <= set(paths))
        ]
        excl["groups"].append(entry)
        save_exclusions(excl)
    return jsonify({"ok": True, "entry": entry})


@app.route("/api/exclusions/files", methods=["POST"])
def add_file_exclusions():
    data = request.json or {}
    media_type = data.get("media_type")
    files = data.get("files", [])
    if media_type not in MEDIA_TYPES:
        return jsonify({"error": "Invalid media type"}), 400

    added = []
    with _exclusions_lock:
        excl = load_exclusions()
        existing = {f["path"] for f in excl["files"] if f.get("media_type") == media_type}
        for f in files:
            path = (f.get("path") or "") if isinstance(f, dict) else ""
            if not path or path in existing:
                continue
            entry = {
                "id": uuid.uuid4().hex,
                "media_type": media_type,
                "path": path,
                "label": f.get("label") or os.path.basename(path),
                "added": now_iso(),
            }
            excl["files"].append(entry)
            existing.add(path)
            added.append(entry)
        if added:
            save_exclusions(excl)
    if not added and not files:
        return jsonify({"error": "No files given"}), 400
    return jsonify({"ok": True, "added": added})


@app.route("/api/exclusions/<entry_id>", methods=["DELETE"])
def remove_exclusion(entry_id):
    with _exclusions_lock:
        excl = load_exclusions()
        before = len(excl["groups"]) + len(excl["files"])
        excl["groups"] = [g for g in excl["groups"] if g.get("id") != entry_id]
        excl["files"] = [f for f in excl["files"] if f.get("id") != entry_id]
        if len(excl["groups"]) + len(excl["files"]) == before:
            return jsonify({"error": "Exclusion not found"}), 404
        save_exclusions(excl)
    return jsonify({"ok": True})


@app.route("/api/exclusions/remove", methods=["POST"])
def remove_exclusions_bulk():
    ids = set((request.json or {}).get("ids", []))
    if not ids:
        return jsonify({"error": "No ids given"}), 400
    with _exclusions_lock:
        excl = load_exclusions()
        before = len(excl["groups"]) + len(excl["files"])
        excl["groups"] = [g for g in excl["groups"] if g.get("id") not in ids]
        excl["files"] = [f for f in excl["files"] if f.get("id") not in ids]
        removed = before - len(excl["groups"]) - len(excl["files"])
        if removed:
            save_exclusions(excl)
    return jsonify({"ok": True, "removed": removed})


@app.route("/api/exclusions", methods=["DELETE"])
def clear_exclusions():
    media_type = request.args.get("media_type")
    if media_type not in MEDIA_TYPES:
        return jsonify({"error": "Invalid media type"}), 400
    with _exclusions_lock:
        excl = load_exclusions()
        excl["groups"] = [g for g in excl["groups"] if g.get("media_type") != media_type]
        excl["files"] = [f for f in excl["files"] if f.get("media_type") != media_type]
        save_exclusions(excl)
    return jsonify({"ok": True})


@app.route("/api/history", methods=["GET"])
def get_history():
    entries = load_history()
    return jsonify({
        "entries": entries[:-HISTORY_SHOWN - 1:-1],
        "count": len(entries),
        "size": sum(e.get("size") or 0 for e in entries),
    })


@app.route("/api/history", methods=["DELETE"])
def clear_history():
    with _history_lock:
        try:
            os.remove(HISTORY_FILE)
        except FileNotFoundError:
            pass
    return jsonify({"ok": True})


@app.route("/api/export", methods=["POST"])
def export_paths():
    data = request.json
    paths = data.get("paths", [])
    if not paths:
        return jsonify({"error": "No paths selected"}), 400
    content = "\n".join(paths) + "\n"
    buf = BytesIO(content.encode("utf-8"))
    buf.seek(0)
    return send_file(
        buf,
        mimetype="text/plain",
        as_attachment=True,
        download_name="duplicate_movie_paths.txt",
    )


if __name__ == "__main__":
    port = int(os.environ.get("APP_PORT") or os.environ.get("PORT") or 5000)
    debug = os.environ.get("DEBUG", "false").lower() == "true"
    print(f"Starting server on port {port}...")
    app.run(host="0.0.0.0", port=port, debug=debug)
