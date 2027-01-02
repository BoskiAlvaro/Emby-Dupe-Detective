# Emby Dupe Finder

A web application for finding and managing duplicate movies in your Emby media server library. Scans your entire movie collection, identifies duplicates using provider IDs (IMDb/TMDb) or title+year matching, and scores each file to help you decide which copies to keep.

<img width="1451" height="752" alt="emby-dupe-detective" src="https://github.com/user-attachments/assets/c65c5f6a-1bf9-4af5-8da2-ac3785aa8b31" />

## Features

- **Duplicate Detection** - scans your Emby library and groups duplicate movies by IMDb/TMDb ID (falls back to title + year matching)
- **Quality Scoring** - automatically scores each file based on video/audio codecs, resolution, bitrate, dimensions, audio channels, file size, and filename patterns
- **Configurable Scoring** - fully customizable scoring weights via an in-app modal (codec scores, resolution scores, filename pattern bonuses/penalties)
- **Mismatch Detection** - flags groups whose files look like different movies or episodes wrongly identified by Emby, based on release year, length and episode numbering
- **Auto-Select Losers** - optional setting to automatically select all lower-scored duplicates for removal
- **Detailed File Info** - view path, file size, resolution, video codec & bitrate, audio tracks (codec, channels, bitrate, language), and container format
- **Result Filters** - narrow results by title and/or path, e.g. only duplicates with a version on `/mnt/disk1/`
- **Size by Drive** - see how much of the selected size sits on each drive and Emby library folder, also from a docked tab while you scroll through the results
- **Export Paths** - export selected file paths to a `.txt` file for use with your preferred deletion tool
- **Delete via API** - optionally delete selected items directly through the Emby API; this also permanently deletes their files from disk. The app warns before deleting the last copy, or other versions stored in the same Emby item
- **Path Mapping** - configure export path transformations (prefix, suffix, path replacements) for different OS/mount configurations
- **Exclusions** - mark false positives as "not a duplicate" (a whole group or a single file) so future scans skip them; manage or undo them from the Exclusions modal
- **Space to Recover** - see how much space each group and the whole library could free up, and sort the results by it
- **Language Warning** - warns before you delete the only copy with audio or subtitles in [your languages](#my-languages)
- **Empty Folder Cleanup** - optionally removes the folder of a deleted movie or episode when Emby leaves it behind empty ([setup](#removing-empty-folders))
- **Deletion History** - a searchable list of all files deleted with the app, with their size and date
- **Persistent Configuration** - all settings saved to `config.json` and persist across restarts
- **Dark Theme UI** - modern, responsive single-page application

## Quick Start

### Docker Compose (recommended)

```bash
git clone <repo-url>
cd emby-dupe-finder
docker compose up -d
```

Open **http://localhost:5000** in your browser.

### Docker

```bash
docker build -t emby-dupe-finder .
docker run -d \
  --name emby-dupe-finder \
  -p 5000:5000 \
  -v emby_dupes_data:/app/data \
  emby-dupe-finder
```

### Local Development

```bash
pip install -r requirements.txt
python app.py
```

The app runs at **http://localhost:5000** by default in local mode.

## Docker Compose Configuration

The included `docker-compose.yml` provides a production-ready setup:

```yaml
services:
  emby-dupe-detective:
    build: .
    container_name: emby-dupe-detective
    ports:
      - "5000:5000"
    volumes:
      - emby_dupes_data:/app/data
    environment:
      - PORT=5000
      - DEBUG=false
      # - SECRET_KEY=your-random-secret-here
    restart: unless-stopped

volumes:
  emby_dupes_data:
    driver: local
```

The `emby_dupes_data` named volume persists your `config.json` (connection settings, scoring config, export config), `exclusions.json` (skipped duplicates) and `history.jsonl` (deleted files) between container restarts and upgrades.

## Environment Variables

| Variable     | Default               | Description                              |
|--------------|-----------------------|------------------------------------------|
| `PORT`       | `5000`                | Port the app listens on                  |
| `DEBUG`      | `false`               | Enable Flask debug mode                  |
| `DATA_DIR`   | `/app/data`           | Directory for settings, exclusions and deletion history |
| `SECRET_KEY` | *(built-in default)*  | Flask session secret key (change in production) |

## Configuration

### Emby Server Connection

1. Open the app in your browser
2. Enter your Emby server **host** (IP or domain), **port** (default 8096), and **API key**
3. Click **Test Connection** to verify, then **Save**

#### Getting Your Emby API Key

1. Log into your Emby server dashboard as an admin
2. Go to **Advanced -> API Keys**
3. Click **+ New API Key**, give it a name (e.g. `dupe-finder`)
4. Copy the generated key and paste it into the app

### Scoring Configuration

Click the **Scoring Settings** button in the toolbar to open the scoring configuration modal. All scores are summed to produce a total quality score per file.

#### Score Components

| Component | How It's Calculated |
|-----------|-------------------|
| **Audio Codec** | Lookup score by codec name (e.g. TrueHD = 4500, DTS-HD MA = 4000, AAC = 1000). The track with the highest score counts |
| **Video Codec** | Lookup score by codec name (e.g. H.264 = 10000, HEVC = 5000, AV1 = 5000) |
| **Video Resolution** | Lookup score by resolution class: 4K = 20000, 1080p = 10000, 720p = 5000, 480p = 3000, SD = 1000. Based on width or height, so cropped wide-screen movies (e.g. 3840x1600) count as 4K |
| **Filename Patterns** | Glob patterns matched against filename (e.g. `*Remux*` = +20000, `*HDTV*` = -1000) |
| **Video Bitrate** | `bitrate_kbps * 2`, multiplied by 1.5 for HEVC and VP9 and by 2 for AV1, which need less bitrate for the same quality |
| **Video Dimensions** | `width * 2 + height * 2` |
| **Audio Channels** | `channels * 1000` |
| **File Size** | `size_bytes / 100000` (optional, enabled by default) |

You can add, remove, or modify any codec/resolution score and add filename glob patterns with positive (bonus) or negative (penalty) values.

#### Auto-Select Losers

When enabled, scanning will automatically select all duplicate files except the highest-scored one in each group, making it easy to quickly export or delete lower-quality copies. Groups flagged as a possible mismatch are never auto-selected, and neither are files stored in the same Emby item as a version you are keeping, because Emby deletes the whole item. The **Select All Except Best** button does the same for the results matching the current filters.

#### My Languages

Enter the codes of the languages you need, e.g. `pl, en`. The app then warns you before you delete a file with audio or subtitles in one of them that no kept copy of the movie has. A missing subtitle is not reported if a kept copy has audio in that language.

If the field is empty, the app warns about any audio language and ignores subtitles. The warning depends on the languages Emby knows: tracks without a language are ignored.

### Export Path Configuration

Configure how file paths are transformed when exporting:

- **Prefix** - prepend text to each path
- **Suffix** - append text to each path
- **Strip Filename** - export directory paths only. The app asks first if a folder also holds files you did not select
- **Quote paths for the shell** - put each path in single quotes for Linux and macOS shells. Turn it on when the prefix is a command
- **Path Mappings** - find/replace rules to transform paths (e.g. map Emby's `/media/movies/` to your local `/mnt/movies/`). Only whole folder names match

### Removing Empty Folders

Emby decides what to remove from disk, and sometimes it leaves the movie's folder behind. The app can remove it, but it needs access to your media:

1. Mount your media folders in the app's container, writable and **under the same paths as in Emby**:

   ```yaml
   volumes:
     - emby_dupes_data:/app/data
     - /mnt/disk1:/mnt/disk1
   ```

2. Recreate the container (`docker compose up -d`) and scan the library.
3. Tick **Also remove folders that are left empty** in the delete dialog. The choice is remembered in your browser.

Good to know:

- Only completely empty folders are removed. If anything is left, e.g. a subtitle or `.nfo` file, the folder stays and the app tells you.
- Library folders are never removed. For TV series, the app removes the season folder and then the show's folder, if they are empty.
- The app runs as user ID 1000, which needs write access to the folders.

## How Duplicate Detection Works

1. The app fetches all movies from your Emby library via the `/Items` API endpoint
2. Movies are grouped by **IMDb ID**, **TMDb ID**, or **normalized title + year** (in that priority order). A movie with only a TMDb ID joins the movie that has the same TMDb ID and an IMDb ID. Episodes are grouped by series, season and episode number; the series is recognised by its TVDb, IMDb or TMDb ID, also across libraries
3. Any group with 2+ files (across separate items or multiple media sources within one item) is flagged as a duplicate
4. Each file is scored using the configured scoring algorithm
5. Files within each group are sorted by score (highest first) - the top file is marked as "BEST"
6. Exclusions are applied: excluded files (matched by path) are ignored, and excluded groups are hidden as long as they contain only the files they had when excluded - if a new copy appears, the group is reported again

### Possible Mismatches

Emby sometimes identifies a file as the wrong movie, so two unrelated movies end up in one group. A movie group is flagged as a **possible mismatch** when either:

- the **release years** in the file names (or parent folder names) differ by more than 1 year - Emby's own year is not used for comparison, as it comes from the wrong match; it only stands in for files with no year in their name
- the **lengths** differ by more than 10% of the longest file and by more than 5 minutes

Use the **Possible mismatches** button above the results to show only flagged groups. Extended cuts can be flagged too; if a flagged group really is the same movie, select files in it manually.

An episode group is flagged when either:

- the **episode numbers in the file names** differ, e.g. `S02E29a` and `S02E29b`, or `S01E08` and `S01E08-E09`
- the **lengths** differ by more than 10% of the longest file and by more than 2 minutes

## Running the Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use a small fake Emby server and their own data folder, so your real server and settings are not touched. The browser tests need Google Chrome and are skipped without it.

## Tech Stack

- **Backend**: Python 3.14, Flask, Gunicorn
- **Frontend**: Vanilla JavaScript (single-page application, no build step)
- **Container**: Docker with non-root user

## Notes

- The app has **no login**: anyone who can open it can delete files. Use it only in a trusted network and do not expose it to the internet
- The app **reads** from your Emby server by default - deletion requires explicit action via the Delete button
- Exported `.txt` files contain one file path per line
- Settings are stored in `data/config.json`; exclusions are stored separately in `data/exclusions.json`, and the deletion history in `data/history.jsonl`
- The app was tested with Emby 4.9.3.0
