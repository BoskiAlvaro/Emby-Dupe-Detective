# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.8.0] - 2027-01-02

### Added

- **Warning about lost languages.** The delete dialog warns when a file you are deleting has audio or subtitles in a language that no kept copy has, and lists such files near the top. The results show what the best copy lacks.
- **My languages** in the scoring settings (e.g. `pl, en`) limits the warning to the languages you need. Without it, the app warns about any audio language and ignores subtitles.
- Automated tests. They run on every change and before every release.

### Fixed

- On phones, the page was wider than the screen when the web fonts could not be loaded.

## [1.7.1] - 2027-01-02

### Changed

- **Square brackets in filename patterns are now ordinary characters**, so `*[x265]*` matches only names that contain `[x265]`. Before, it matched any name with one of these characters. If you have such a pattern, scores change after the next scan.

### Fixed

- Specials were shown as "Season 0".
- Problems with an HTTPS certificate, e.g. a self-signed one, were reported as a wrong host or port.
- Saving the server settings asked for the API key even when the address had not changed. When it has changed, the message now says so.

## [1.7.0] - 2027-01-02

### Added

- **Removing empty folders.** Emby sometimes deletes only the file and leaves the movie's folder behind. A new option in the delete dialog removes folders that are left empty, also season and show folders. It is off by default and needs access to the media folders; the README explains how to set it up. Folders that still hold any file are never removed.

### Changed

- Error messages stay on the screen longer.

## [1.6.0] - 2027-01-02

**If you run the app in Docker with the `PORT` variable set:** it had no effect before, but now it changes the port inside the container. Make sure it matches your port mapping, or remove it.

### Added

- **Deletion history.** The new **History** button lists every file deleted with the app: title, path, size and date, with search and the total size. It is stored in `data/history.jsonl`.
- **Space to recover.** Shown for each group and in total. The results can be sorted by it, and the choice is remembered. Possible mismatches are not counted.
- The Delete button in the dialog shows the number of files and their size.
- Deleting shows its progress and can be stopped.

### Changed

- Items are deleted one by one in separate requests. If the connection is lost, the files already deleted are removed from the results.
- The results wait for a pause in typing before they are filtered.
- The Docker image has its own health check, which follows the configured port.

### Fixed

- Expanded groups no longer close while you type in a filter.
- The `PORT` variable did nothing. `APP_PORT` still works and takes priority.
- The results page had no side margins on windows narrower than 1200 px, and did not fit on phones.
- Dialogs closed and lost changes when you selected text and released the mouse outside of them.
- Changing the language showed "Not connected" although the app was connected.

## [1.5.3] - 2027-01-02

This release finds duplicates that were missed before. If you keep the same show in two libraries on purpose (e.g. HD and 4K), its episodes are now reported. With auto-select losers turned on, they are also selected, so check the selection before deleting.

### Added

- **Quote paths for the shell** in the export settings. Turn it on when the prefix is a command, so that spaces and special characters in names are safe (Linux and macOS).
- The app asks before exporting when the prefix looks like a command but paths are not quoted, and when **Strip filename** is on and an exported folder also holds files you did not select.

### Changed

- Excluded groups are recognised by their files. Existing exclusions keep working, also for groups that are now matched differently.
- Path mappings match whole folder names only: `/mnt/media` no longer changes `/mnt/media2`. If you used one rule for several folders (e.g. `/mnt/disk` for `/mnt/disk1` and `/mnt/disk2`), add a rule for each.
- Items without a file path are left out of the results.

### Fixed

- **The same show in two libraries was never matched.** Series are now compared by their TVDb, IMDb or TMDb ID.
- **Movies with partly different IDs were missed**, e.g. when one copy has IMDb and TMDb IDs and the other only TMDb.
- Different series with the same name were shown as one.
- **A scan could skip items** when Emby returned them in smaller pages than requested.
- One item without a file path stopped the whole scan.
- Movies could be exported with the TV series settings after opening the scan dialog and cancelling it.
- **Strip filename** did nothing for Windows paths, and could export the same folder several times.

## [1.5.2] - 2027-01-02

Scores change in this release, so a different file may now be marked as BEST. Re-scan and check the selection before deleting.

### Security

- **The API key could be read by anyone who can open the app**, through `/api/config`. It now never leaves the server. If others had access to the app, create a new key in Emby and remove the old one.
- Removed the unused `/api/debug` endpoint.

### Changed

- Video bitrate counts 1.5x for HEVC and VP9 and 2x for AV1, because they need less bitrate than H.264 for the same quality.
- The audio codec score uses the best audio track instead of the first one.

### Fixed

- **Wide-screen movies were scored in a lower resolution class**, e.g. 3840x1600 as 1080p and 1920x800 as 720p. The width now counts too.
- **DTS, DTS-HD MA, AV1, Opus, Vorbis and most PCM audio got 0 points.** Your own scores are kept; the missing codecs are added to them.
- Codec scores entered in capital letters (e.g. `HEVC`) and the `Unknown` scores had no effect.
- **Reset Defaults** in the scoring settings did not restore the default scores.
- **Test Connection** accepted a wrong API key.
- An empty port was shown as 8096 after a page reload, and the connection test failed.

## [1.5.1] - 2027-01-02

This release fixes several ways to lose files or settings by accident. Updating is recommended for everyone.

### Added

- **Warning when no copy will be left.** The delete dialog now warns when every file of a group would be deleted, and the Delete button stays locked until you confirm it.
- **Warning about versions deleted together.** Emby deletes a whole item, including all of its versions. The results and the delete dialog now list the files that would go together with the selected one, and deleting them needs a confirmation.

### Changed

- **Select All Visible** is now **Select All Except Best**. It no longer selects the best file of each group, and it skips possible mismatches.
- Auto-select losers skips files that Emby would delete together with a version you are keeping. You can still select them by hand, e.g. to export their paths.
- Before deleting, the app checks with Emby which files each item holds. An item that holds a file you did not confirm is not deleted.

### Fixed

- **A file could be listed as a duplicate of itself** when Emby reported it under two items, and its only copy could be auto-selected.
- **Excluding the best file left all other copies selected.** One copy now always stays unselected.
- **Saving export settings could lose settings**, damage `config.json` or erase the server address and API key.
- A damaged `config.json` is now kept as a backup copy instead of being overwritten. A damaged `exclusions.json` stops the scan, so that excluded files are not reported as duplicates.
- Files with `&` in their path could be handled under a wrong path.
- When deleting fails, the message now shows the reason.

## [1.5.0] - 2027-01-02

### Added

- **Docked selection summary.** When you scroll past the size by drive table, a tab on the right edge shows the number and size of selected files. Click it to open the same table in a side panel, which stays open and updates while you select files. The panel also has the export and delete buttons.

### Fixed

- Hidden notifications no longer block clicks in the bottom-right corner of the page.

## [1.4.0] - 2027-01-01

### Added

- **Selected size by drive.** Below the results toolbar, the size and number of selected files are broken down by drive, and by library folder within each drive. Folders are read from the Emby libraries on every scan.
- **Shared folder warning.** The delete dialog warns when a selected file is in the same folder as a version you are keeping, because Emby may delete the whole folder.
- **Possible mismatch detection for TV series.** Episode groups are flagged when their files differ in length or in the episode number in the file name (e.g. `S02E29a` and `S02E29b`). Flagged episodes are never auto-selected, and the **Possible mismatches** button now works for TV series too.

### Removed

- **"Also delete source files from disk" checkbox.** It had no effect: Emby's API always deletes the files together with the item. The delete dialog now says so.

### Fixed

- **False duplicates in TV series.** Episodes without a season or episode number in Emby were all grouped together as duplicates of each other, and could be auto-selected for deletion. Different items are no longer grouped unless both numbers are known.

## [1.3.1] - 2026-12-30

### Changed

- Docker image now uses Python 3.14 (was 3.12).
- Updated gunicorn to 27.0.1 and requests to 2.34.2.
- Updated the GitHub Actions used to build the image.

## [1.3.0] - 2026-12-30

### Added

- **Possible mismatch detection for movies.** Emby sometimes identifies a file as the wrong movie, which groups unrelated movies together. Groups are now flagged when the release years in the file or folder names differ by more than 1 year, or when the lengths differ by more than 10% (and more than 5 minutes). Extended cuts can be flagged too.
- A **Possible mismatches** button above the results shows only the flagged groups.
- Movie files now show the year found in their path.

### Changed

- Auto-select losers skips groups flagged as a possible mismatch.

## [1.2.0] - 2026-12-30

### Added

- **Filter results by path.** A second filter box on the results page shows only duplicates with at least one version whose path contains the given text (e.g. `/mnt/disk1/`). Matching groups keep all their versions visible; for TV series the filter works per episode. It combines with the title filter.

### Changed

- The title and path filters are cleared on every new scan.
- When filters hide every result, the page now says nothing matches instead of reporting a clean library.

## [1.1.0] - 2026-10-27

### Added

- **Exclusions for false-positive duplicates.** Mark results as "not a duplicate" so future scans skip them:
  - **Exclude group** — hides a whole duplicate group (a movie, or a single TV episode). The group stays hidden only while it contains the same files it had when excluded; if a new copy appears later, the group is reported again.
  - **Exclude file** — a per-file button that leaves that file (matched by path) out of all future scans. If fewer than two files remain, the group disappears.
  - Excluding updates the current results immediately, with no re-scan needed; open groups stay open.
- **Exclusions manager.** A new **⊘ Exclusions** header button opens a modal with Movies / TV Series tabs listing excluded groups and files with the date each was added. Remove a single entry, or use **Remove All** for the current tab.
- **Search in the Exclusions manager.** Filter long exclusion lists by title or file path. Search ignores case and accents (e.g. `amelie` finds *Amélie*), every word must match, and section headers show how many entries match (e.g. *2 of 43*). While a search is active, **Remove All** becomes **Remove Shown (N)** and removes only the matching entries.
- **"Exclusions Applied" stat** on the results page shows how many exclusions hid something in the last scan. Click it to open the Exclusions manager.
- Translations (EN / PL / DE) for all new UI.

### Changed

- Exclusions are stored in a new file, `data/exclusions.json`, separate from `config.json`, so they can be backed up or reset without touching connection settings or the API key. It lives in the same Docker volume and persists across restarts and upgrades.
- After deleting items from Emby, the results list is rebuilt from the remaining data: duplicate counts update and open groups stay open.
- Switching language while results or the Exclusions modal are on screen now re-renders them in the new language.

### Fixed

- **TV series selection:** ticking an episode checkbox threw a JavaScript error, and the "Select all in group" / "Clear group" links did nothing for episodes. The "N selected" badge on each series now updates correctly.
- **"Clear group" left files queued for deletion:** cleared files still appeared in the delete confirmation and could be deleted. Clearing a group now removes them from the delete list too.
- **Delete in TV results:** after deleting, episodes left with a single file (and series with no episodes left) stayed on screen until the next scan. They are now removed.
- **Failed deletes disappeared from the list:** files were removed from the results even when Emby refused to delete them. Only successfully deleted items are removed now; failed ones stay listed and selected so you can retry.
- **Multi-version items:** deleting an Emby item that has several versions now removes all of its files from the results, not just the ticked one.
- The "N selected" badge is now translated.

## [1.0.0] - 2026-04-22

- Initial release.

[1.8.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.7.1...v1.8.0
[1.7.1]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.5.3...v1.6.0
[1.5.3]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.5.2...v1.5.3
[1.5.2]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.5.1...v1.5.2
[1.5.1]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.3.1...v1.4.0
[1.3.1]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/BoskiAlvaro/Emby-Dupe-Detective/releases/tag/v1.0.0
