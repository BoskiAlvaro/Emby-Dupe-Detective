"""A small Emby server for the tests. No real library is ever touched."""
import os
import threading
import time

from flask import Flask, jsonify, request
from werkzeug.serving import make_server

GB = 1024 ** 3
API_KEY = "goodkey1234567890"


def serve(wsgi_app):
    """Runs an app on a free port in the background; returns (server, url)."""
    server = make_server("127.0.0.1", 0, wsgi_app, threaded=True)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return server, f"http://localhost:{server.port}"


def video(codec="h264", width=1920, height=1080, kbps=8000):
    return {"Type": "Video", "Codec": codec, "Width": width, "Height": height, "BitRate": kbps * 1000}


def audio(codec="ac3", channels=6, language="eng", **extra):
    return {"Type": "Audio", "Codec": codec, "Channels": channels, "Language": language, **extra}


def subtitle(language):
    return {"Type": "Subtitle", "Codec": "subrip", "Language": language}


def source(path, *streams, size=8, minutes=120):
    """One file. `size` is in GB."""
    return {
        "Id": path, "Path": path, "Size": int(size * GB), "Container": "mkv",
        "RunTimeTicks": minutes * 60 * 10 ** 7, "MediaStreams": list(streams) or [video(), audio()],
    }


def movie(item_id, name, *sources, year=2010, **provider_ids):
    return {
        "Id": str(item_id), "Type": "Movie", "Name": name, "ProductionYear": year,
        "ProviderIds": provider_ids, "MediaSources": list(sources),
    }


def episode(item_id, series_id, series, season, number, name, *sources):
    return {
        "Id": str(item_id), "Type": "Episode", "Name": name, "SeriesId": series_id, "SeriesName": series,
        "ParentIndexNumber": season, "IndexNumber": number, "MediaSources": list(sources),
    }


SD = video(width=1280, height=720, kbps=3000)


def default_movies():
    hotel = source("/mnt/disk1/movies/Hotel/Hotel.1080p.mkv", size=9)
    return [
        movie(1, "Alpha", source("/mnt/disk1/movies/Alpha (2010)/Alpha.2010.2160p.mkv",
                                 video("hevc", 3840, 2160, 60000), audio("truehd", 8), size=50), Imdb="tt1"),
        movie(2, "Alpha", source("/mnt/disk2/movies/Alpha (2010)/Alpha.2010.1080p.mkv", size=12), Imdb="tt1"),
        movie(3, "Alpha", source("/mnt/disk3/movies/Alpha (2010)/Alpha.2010.720p.mkv", SD, audio(), size=4), Imdb="tt1"),
        # One Emby item with two versions
        movie(10, "Bravo", source("/mnt/disk1/movies/Bravo/Bravo.1080p.mkv", size=10),
              source("/mnt/disk2/old/Bravo/Bravo.480p.mkv", SD, audio(), size=1), Imdb="tt2"),
        # One file reported by two items
        movie(20, "Charlie", source("/mnt/disk1/movies/Charlie/Charlie.mkv"), Imdb="tt3"),
        movie(21, "Charlie", source("/mnt/disk1/movies/Charlie/Charlie.mkv"), Imdb="tt3"),
        # Partly different provider IDs
        movie(30, "Delta", source("/mnt/disk1/movies/Delta/Delta.mkv", size=8), Imdb="tt4", Tmdb="444"),
        movie(31, "Delta", source("/mnt/disk2/movies/Delta/Delta.mkv", SD, audio(), size=7), Tmdb="444"),
        # Cropped 4K HEVC against 1080p H.264
        movie(40, "Echo", source("/mnt/disk1/movies/Echo/Echo.2160p.mkv",
                                 video("hevc", 3840, 1600, 14000), audio("dts", 8), size=14), Imdb="tt5"),
        movie(41, "Echo", source("/mnt/disk2/movies/Echo/Echo.1080p.mkv",
                                 video(kbps=16000), audio("aac", 8), size=15), Imdb="tt5"),
        # Characters that are special in HTML
        movie(50, "Foxtrot", source("/mnt/disk1/movies/Fox &amp; Trot/a &copy b.mkv", size=9), Imdb="tt6"),
        movie(51, "Foxtrot", source("/mnt/disk2/movies/Fox/b.mkv", SD, audio(), size=5), Imdb="tt6"),
        # Item 71 also holds the file of item 70
        movie(70, "Hotel", hotel, Imdb="tt8"),
        movie(71, "Hotel", source("/mnt/disk2/movies/Hotel/Hotel.720p.mkv", SD, audio(), size=4), hotel, Imdb="tt8"),
        # Both worse versions share one item
        movie(80, "India", source("/mnt/disk1/movies/India/I.2160p.mkv",
                                  video("hevc", 3840, 2160, 50000), audio("truehd", 8), size=40), Imdb="tt9"),
        movie(81, "India", source("/mnt/disk2/movies/India/I.1080p.mkv", size=9),
              source("/mnt/disk2/movies/India/I.720p.mkv", SD, audio(), size=3), Imdb="tt9"),
    ]


def default_episodes():
    def file(path, *streams):
        return source(path, *streams, size=2, minutes=45)
    uhd = video("hevc", 3840, 2160, 20000)
    return [
        episode(100, "s1", "Show One", 1, 1, "Pilot", file("/mnt/disk1/tv/Show One/S01E01.1080p.mkv")),
        episode(101, "s1", "Show One", 1, 1, "Pilot", file("/mnt/disk2/tv/Show One/S01E01.720p.mkv", SD, audio())),
        episode(102, "s1", "Show One", 0, 1, "Special", file("/mnt/disk1/tv/Show One/S00E01.1080p.mkv")),
        episode(103, "s1", "Show One", 0, 1, "Special", file("/mnt/disk2/tv/Show One/S00E01.720p.mkv", SD, audio())),
        # The same show in two libraries has two series IDs
        episode(110, "s2", "Show Two", 1, 1, "Start", file("/mnt/disk1/tv/Show Two/S01E01.mkv")),
        episode(111, "s3", "Show Two", 1, 1, "Start", file("/mnt/disk4/tv4k/Show Two/S01E01.mkv", uhd, audio())),
    ]


def default_series():
    return [
        {"Id": "s1", "Name": "Show One", "ProviderIds": {"Tvdb": "1"}},
        {"Id": "s2", "Name": "Show Two", "ProviderIds": {"Tvdb": "2", "Imdb": "tt22"}},
        {"Id": "s3", "Name": "Show Two", "ProviderIds": {"Imdb": "tt22"}},
    ]


class FakeEmby:
    def __init__(self):
        self.movies = default_movies()
        self.episodes = default_episodes()
        self.series = default_series()
        self.locations = ["/mnt/disk1/movies", "/mnt/disk2/movies", "/mnt/disk3/movies"]
        self.page_limit = None      # the server may return fewer items than asked for
        self.deleted = []           # item IDs, in order
        self.fail_delete = set()
        self.fail_lookup = False
        self.delete_delay = 0
        self.delete_files = False   # really delete the files (only for files made by a test)
        self.leave_folders = True
        self.keys_seen = []
        self.server, self.url = serve(self._app())
        self.port = str(self.server.port)

    def stop(self):
        self.server.shutdown()

    def library(self, item_type=None):
        items = {"Movie": self.movies, "Episode": self.episodes, "Series": self.series}
        found = items[item_type] if item_type else self.movies + self.episodes
        return [i for i in found if i["Id"] not in self.deleted]

    def _delete(self, item_id):
        time.sleep(self.delete_delay)
        if self.delete_files:
            for item in self.library():
                if item["Id"] == item_id:
                    for path in {s["Path"] for s in item["MediaSources"]}:
                        os.remove(path)
                        if not self.leave_folders:
                            os.rmdir(os.path.dirname(path))
        self.deleted.append(item_id)

    def _app(self):
        app = Flask("fake_emby")

        @app.before_request
        def check_key():
            key = request.headers.get("X-Emby-Token")
            self.keys_seen.append(key)
            if key != API_KEY and not request.path.endswith("/Public"):
                return "", 401

        @app.get("/System/Info/Public")
        @app.get("/System/Info")
        def info():
            return jsonify(ServerName="FakeEmby", Version="4.9.3.0")

        @app.get("/Library/VirtualFolders/Query")
        def folders():
            return jsonify(Items=[{"Locations": self.locations}])

        @app.get("/Items")
        def items():
            if "Ids" in request.args:
                if self.fail_lookup:
                    return "", 500
                wanted = request.args["Ids"].split(",")
                return jsonify(Items=[i for i in self.library() if i["Id"] in wanted])
            found = self.library(request.args["IncludeItemTypes"])
            start, limit = int(request.args["StartIndex"]), int(request.args["Limit"])
            page = found[start:start + min(limit, self.page_limit or limit)]
            return jsonify(Items=page, TotalRecordCount=len(found))

        @app.delete("/Items/<item_id>")
        def delete(item_id):
            if item_id in self.fail_delete:
                return "", 500
            self._delete(item_id)
            return "", 204

        return app
