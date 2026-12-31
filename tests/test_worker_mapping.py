import copy
import inspect
import io
import json
import locale
import os
import socket
import subprocess
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from ytmusicapi.mixins import browsing
from ytmusicapi.navigation import nav
from ytmusicapi.parsers.browsing import parse_mixed_content
from ytmusicapi.parsers.search import parse_search_results

from eca_bot.youtube import worker
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import classify
from eca_bot.youtube.worker import (
    Unplayable,
    accepted_format,
    artist_of,
    candidates,
    card_from_music,
    clean_cookies,
    error_text,
    expires_at,
    first_playable,
    stream_answer,
    thumbnail_of,
    track_from_entry,
    track_from_music,
)


def audio(name, **changes):
    return {
        "format_id": name,
        "url": f"https://a/{name}",
        "protocol": "https",
        "vcodec": "none",
        "acodec": "opus",
        "http_headers": {"User-Agent": name},
    } | changes


def video(name, height, **changes):
    return audio(name, vcodec="avc1", height=height, **changes)


def info(*formats, **changes):
    return {"id": "x", "title": "T", "formats": list(formats)} | changes


def names(formats):
    return [item["format_id"] for item in formats]


def always(status):
    return lambda url, headers: status


# --- Choosing a format ---


def test_audio_formats_come_best_first():
    # yt-dlp sorts formats from worst to best.
    found = candidates(
        info(audio("low"), video("v", 360), audio("high"), audio("hls", protocol="m3u8_native"))
    )
    assert names(found) == ["high", "low"]


def test_fallbacks_when_there_is_no_plain_audio():
    hls = audio("hls", protocol="m3u8_native")
    small, big = video("small", 360), video("big", 720)
    mute = video("mute", 144, acodec="none")
    live = video("live", 240, protocol="m3u8_native")
    assert names(candidates(info(mute, small, hls, big))) == ["hls"]
    assert names(candidates(info(mute, live, big, small))) == ["small", "big"]
    assert names(candidates(info(mute, live))) == ["live"]


def test_unusable_formats_are_left_out():
    drm = audio("drm", has_drm=True)
    dash = audio("dash", protocol="http_dash_segments")
    images = audio("sb", protocol="mhtml", acodec="none")
    assert candidates(info(drm, dash, images)) == []


def test_rejected_address_falls_through():
    asked = []

    def probe(url, headers):
        asked.append((url, headers))
        return 206 if url.endswith("low") else 403

    found = info(audio("low"), audio("high"))
    assert first_playable([lambda: found], probe) == (found, found["formats"][0])
    assert asked == [
        ("https://a/high", {"User-Agent": "high"}),
        ("https://a/low", {"User-Agent": "low"}),
    ]

    second = info(audio("other"))
    probe = lambda url, headers: 200 if url.endswith("other") else 403  # noqa: E731
    assert first_playable([lambda: found, lambda: second], probe)[0] is second

    with pytest.raises(Unplayable, match="HTTP Error 403: Forbidden"):
        first_playable([lambda: found, lambda: second], always(403))


def test_first_attempt_success_skips_second():
    found = info(audio("a"))
    assert first_playable([lambda: found, lambda: pytest.fail("tried")], always(206))[0] is found


def fail_with(message):
    def attempt():
        raise RuntimeError(message)

    return attempt


def test_unavailable_on_first_attempt_tries_second():
    age = fail_with("Sign in to confirm your age")
    found = info(audio("a"))
    assert first_playable([age, lambda: found], always(206))[0] is found
    with pytest.raises(RuntimeError, match="second"):
        first_playable([age, fail_with("second")], always(206))


@pytest.mark.parametrize("message", ["<urlopen error x>", "Read timed out."])
def test_network_failure_is_not_tried_again(message):
    second = lambda: pytest.fail("tried")  # noqa: E731
    with pytest.raises(RuntimeError):
        first_playable([fail_with(message), second], always(206))

    def probe(url, headers):
        raise RuntimeError(message)

    with pytest.raises(RuntimeError):
        first_playable([lambda: info(audio("a")), second], probe)


def test_refused_address_is_asked_for_again():
    asked = []

    def ask():
        asked.append(len(asked))
        return info(audio(f"try{len(asked)}"))

    probe = lambda url, headers: 206 if url.endswith("try3") else 403  # noqa: E731
    other = lambda: pytest.fail("tried")  # noqa: E731
    assert first_playable([ask, ask, ask, other], probe)[1]["format_id"] == "try3"


def test_only_a_refused_address_is_asked_for_again():
    asked = []

    def ask():
        asked.append("ask")
        raise RuntimeError("Video unavailable")

    found = info(audio("a"))
    assert first_playable([ask, ask, ask, lambda: found], always(206))[0] is found
    assert asked == ["ask"]


@pytest.fixture
def clock(monkeypatch):
    """The worker's clock. Only its own waiting moves it."""

    class Clock:
        now = 1000.0

        def time(self):
            return self.now

        def sleep(self, seconds):
            self.now += seconds

    clock = Clock()
    monkeypatch.setattr(worker, "time", clock)
    return clock


def test_waits_for_an_address_that_opens_soon(clock):
    found = info({**audio("a"), "available_at": 1005})
    assert accepted_format(found, lambda *_: 206 if clock.now >= 1003 else 403)["format_id"] == "a"
    assert clock.now == 1003


def test_gives_up_when_the_address_should_be_open(clock):
    with pytest.raises(Unplayable, match="403"):
        accepted_format(info({**audio("a"), "available_at": 1005}), always(403))
    assert 1005 <= clock.now <= 1007


@pytest.mark.parametrize("opens", [None, 999])
def test_does_not_wait_for_an_address_that_should_be_open(clock, opens):
    with pytest.raises(Unplayable, match="403"):
        accepted_format(info({**audio("a"), "available_at": opens}), always(403))
    assert clock.now == 1000


def test_does_not_wait_long(clock):
    with pytest.raises(Unplayable, match="403"):
        accepted_format(info({**audio("a"), "available_at": 9000}), always(403))
    assert clock.now <= 1010


def refused_first(*others):
    """An attempt that is refused, then the others. Each of those can wait for an event."""
    return [lambda: info(audio("bad")), *others]


def good_only(url, headers):
    return 403 if url.endswith("bad") else 206


def test_in_a_hurry_a_slow_attempt_does_not_hold_up_a_quick_one():
    release = threading.Event()

    def slow():
        release.wait(10)
        return info(audio("slow"))

    try:
        attempts = refused_first(slow, lambda: info(audio("quick")))
        assert first_playable(attempts, good_only, hurry=True)[1]["format_id"] == "quick"
    finally:
        release.set()


def test_in_a_hurry_a_failure_does_not_beat_a_later_success():
    failed = threading.Event()

    def fails():
        failed.set()
        raise RuntimeError("Video unavailable")

    def works():
        assert failed.wait(10)
        return info(audio("good"))

    attempts = refused_first(fails, works)
    assert first_playable(attempts, good_only, hurry=True)[1]["format_id"] == "good"


def test_in_a_hurry_the_last_attempt_tells_the_reason():
    attempts = refused_first(fail_with("Private video"), fail_with("Sign in to confirm your age"))
    with pytest.raises(Exception, match="confirm your age"):
        first_playable(attempts, good_only, hurry=True)


def test_in_a_hurry_only_the_first_attempt_is_made_if_it_works():
    other = lambda: pytest.fail("tried")  # noqa: E731
    good = lambda: info(audio("good"))  # noqa: E731
    assert first_playable([good, other], good_only, hurry=True)[1]["format_id"] == "good"


def test_in_a_hurry_hopeless_attempts_are_not_repeated():
    asked = []

    def ask():
        asked.append("ask")
        raise RuntimeError("Video unavailable")

    good = info(audio("good"))
    assert first_playable([ask, ask, lambda: good], good_only, hurry=True)[0] is good
    assert asked == ["ask"]


def test_no_format_at_all():
    with pytest.raises(Unplayable, match="format is not available"):
        first_playable([lambda: info()], always(206))


# --- Fields ---


def test_artist_sources():
    both = {"artists": ["A", "B"], "artist": "C", "channel": "D"}
    assert artist_of(both) == "A, B"
    assert artist_of({"artists": [], "artist": "C", "channel": "D"}) == "C"
    assert artist_of({"channel": "Rick Astley - Topic"}) == "Rick Astley"
    assert artist_of({"uploader": "U"}) == "U"
    assert artist_of({}) == ""


def test_expiry_from_url():
    assert expires_at("https://a/v?x=1&expire=1800000000&y=2") == 1800000000.0
    assert expires_at("https://a/hls/expire/1800000000/ei/x/index.m3u8") == 1800000000.0
    assert expires_at("https://a/v") is None
    assert expires_at("https://a/v?expire=soon") is None


def test_known_fields_win_and_the_placeholder_title_does_not():
    found = info(
        title="From yt-dlp", artist="Channel", duration=61.6, webpage_url="https://page"
    ) | {"thumbnails": [{"url": "https://t/480", "width": 480}]}
    placeholder = {"key": "yt:x", "title": "https://u", "url": "https://u"}
    stream = stream_answer(placeholder, found, audio("a", url="https://a/v?expire=5"))
    assert stream == {
        "url": "https://a/v?expire=5",
        "headers": {"User-Agent": "a"},
        "expires_at": 5.0,
        "track": {
            "key": "yt:x",
            "title": "From yt-dlp",
            "artist": "Channel",
            "duration": 62,
            "url": "https://u",
            "thumbnail": "https://t/480",
        },
    }

    known = {"key": "yt:x", "title": "Song", "artist": "Artist", "thumbnail": "https://mine"}
    track = stream_answer(known, found, audio("a"))["track"]
    assert track == known | {"duration": 62, "url": "https://page"}


def test_live_or_unknown_length_has_no_duration():
    track = {"key": "yt:x", "title": "T", "duration": 5}
    live = info(is_live=True, duration=100, title="Radio 2026-12-26 10:00", fulltitle="Radio")
    found = stream_answer(track | {"title": ""}, live, audio("a"))["track"]
    assert (found["title"], found["duration"]) == ("Radio", None)
    unknown = stream_answer(track | {"duration": None}, info(), audio("a"))["track"]
    assert unknown["duration"] is None


def test_thumbnail_is_about_500_pixels():
    cover = [{"url": "https://lh3.googleusercontent.com/a=w120-h120-l90-rj", "width": 120}]
    assert thumbnail_of(cover) == "https://lh3.googleusercontent.com/a=w544-h544-l90-rj"
    sizes = [{"url": f"https://t/{width}", "width": width} for width in (120, 640, 400, 1920)]
    assert thumbnail_of(sizes, "x") == "https://t/640"
    assert thumbnail_of(sizes[:1], "x") == "https://i.ytimg.com/vi/x/hqdefault.jpg"
    assert thumbnail_of(sizes[:1]) == "https://t/120"
    assert thumbnail_of(None) == ""


def test_track_from_music():
    item = {
        "videoId": "abc",
        "title": "Song",
        "artists": [{"name": "A"}, {"name": "B"}, {"name": None}],
        "duration_seconds": 200,
        "thumbnails": [{"url": "https://t/400", "width": 400}],
    }
    assert track_from_music(item) == {
        "key": "yt:abc",
        "title": "Song",
        "artist": "A, B",
        "duration": 200,
        "url": "https://music.youtube.com/watch?v=abc",
        "thumbnail": "https://t/400",
    }
    # Radio entries name some fields differently.
    radio = {"videoId": "abc", "title": "S", "length": "1:02:03", "thumbnail": item["thumbnails"]}
    assert track_from_music(radio)["duration"] == 3723
    assert track_from_music(radio)["thumbnail"] == "https://t/400"
    # Songs of an album have no picture of their own.
    bare = {"videoId": "abc", "title": "S", "thumbnails": None}
    assert track_from_music(bare, item["thumbnails"])["thumbnail"] == "https://t/400"
    assert track_from_music(bare)["duration"] is None

    assert track_from_music(item | {"videoId": None}) is None
    assert track_from_music(item | {"isAvailable": False}) is None


def test_track_from_entry():
    entry = {"id": "abc", "title": "V", "channel": "C", "duration": 10.0}
    assert track_from_entry(entry) == {
        "key": "yt:abc",
        "title": "V",
        "artist": "C",
        "duration": 10,
        "url": "https://www.youtube.com/watch?v=abc",
        "thumbnail": "https://i.ytimg.com/vi/abc/hqdefault.jpg",
    }
    assert track_from_entry({"title": "V"}) is None
    assert track_from_entry(entry | {"title": "[Deleted video]"}) is None
    assert track_from_entry(None) is None


# --- Collections, with stand-ins for both libraries ---


class Library:
    """Stands in for ytmusicapi; unknown calls fail like the real one."""

    def __init__(self, **answers):
        self.answers = answers
        self.calls = []

    def __getattr__(self, name):
        def call(*args, **options):
            self.calls.append((name, args, options))
            return self.answers[name]

        return call


SONGS = [{"videoId": "a", "title": "A"}, {"videoId": None, "title": "gone"}, {"videoId": "b"}]


def build(entries=(), **answers):
    service = worker.Service(worker.Settings())
    service.music = lambda language="en": library
    library = Library(**answers)
    service.asked = []

    def extract(url, log, **options):
        service.asked.append((url, options))
        return {"title": "From yt-dlp", "entries": list(entries)}

    service.extract = extract
    return service, library


def keys(answer):
    return [track["key"] for track in answer["tracks"]]


@pytest.mark.parametrize("ref", ["PLx", "VLPLx", "OLAK5uy_x", "RDCLAK5uy_x"])
def test_playlist(ref):
    service, library = build(get_playlist={"title": "List", "tracks": SONGS})
    answer = service.collection(None, ref=ref, limit=500)
    assert (answer["title"], keys(answer)) == ("List", ["yt:a", "yt:b"])
    assert library.calls == [("get_playlist", (ref.removeprefix("VL"),), {"limit": 500})]
    assert keys(service.collection(None, ref=ref, limit=1)) == ["yt:a"]
    assert not service.asked


def test_album_and_mix():
    cover = [{"url": "https://t/500", "width": 500}]
    album = {"title": "Album", "tracks": SONGS, "thumbnails": cover}
    service, _ = build(get_album=album, get_watch_playlist={"tracks": SONGS})
    answer = service.collection(None, ref="MPREb_x", limit=500)
    assert (answer["title"], answer["tracks"][0]["thumbnail"]) == ("Album", "https://t/500")
    answer = service.collection(None, ref="RDAMVMdQw4w9WgXcQ", limit=500)
    assert (answer["title"], keys(answer)) == ("Mix - A", ["yt:a", "yt:b"])


def test_mix_is_cut_because_it_never_ends():
    endless = [{"videoId": f"v{n}", "title": "S"} for n in range(80)]
    service, library = build(get_watch_playlist={"tracks": endless})
    assert len(keys(service.collection(None, ref="RDAMVMdQw4w9WgXcQ", limit=500))) == 50
    assert library.calls[0][2]["limit"] == 50
    assert len(keys(service.collection(None, ref="RDAMVMdQw4w9WgXcQ", limit=7))) == 7

    entries = [{"id": f"v{n}", "title": "S"} for n in range(80)]
    service, _ = build(entries)
    assert len(keys(service.collection(None, ref="RDAMVMdQw4w9WgXcQ", limit=500))) == 50
    assert service.asked[0][1]["playlist_items"] == "1:50"


def test_yt_dlp_is_the_fallback():
    entry = {"id": "z", "title": "Z"}
    service, _ = build([entry])
    assert keys(service.collection(None, ref="PLx", limit=500)) == ["yt:z"]
    url, options = service.asked[-1]
    assert url == "https://www.youtube.com/playlist?list=PLx"
    assert options["cookies"] is True

    assert keys(service.search(None, query="q", limit=3)) == ["yt:z"]
    assert service.asked[-1][0] == "ytsearch3:q"

    assert keys(service.related(None, video_id="dQw4w9WgXcQ", limit=3)) == ["yt:z"]
    assert service.asked[-1][0].endswith("watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ")


def test_related_leaves_out_the_song_itself():
    service, _ = build(get_watch_playlist={"tracks": SONGS})
    assert keys(service.related(None, video_id="a", limit=5)) == ["yt:b"]


# --- Browsing YouTube Music ---


def runs(*texts, **first):
    """Texts as YouTube sends them; `first` has more about the first one."""
    found = [{"text": text} for text in texts]
    return {"runs": [found[0] | first, *found[1:]]}


def browse(browse_id, page_type):
    page = {"browseEndpointContextMusicConfig": {"pageType": f"MUSIC_PAGE_TYPE_{page_type}"}}
    endpoint = {"browseId": browse_id, "browseEndpointContextSupportedConfigs": page}
    return {"navigationEndpoint": {"browseEndpoint": endpoint}}


def picture(name, renderer):
    sizes = [{"url": f"https://lh3.googleusercontent.com/{name}=w226-h226-l90-rj", "width": 226}]
    return {renderer: {"musicThumbnailRenderer": {"thumbnail": {"thumbnails": sizes}}}}


def tile(title, subtitle, page=None, **more):
    """A card of a row on the home page."""
    found = {"title": runs(title, **(page or {})), "subtitle": subtitle}
    return {"musicTwoRowItemRenderer": found | picture(title, "thumbnailRenderer") | more}


def shown_picture(name):
    return f"https://lh3.googleusercontent.com/{name}=w544-h544-l90-rj"


def carousel(title, *contents):
    header = {"musicCarouselShelfBasicHeaderRenderer": {"title": runs(title)}}
    return {"musicCarouselShelfRenderer": {"header": header, "contents": list(contents)}}


# Put together by hand from what the parser of ytmusicapi looks for, not saved from YouTube.
HOME = [
    carousel(
        "Quick <b>picks</b>",
        tile(
            "Song",
            runs("Singer", " • ", "10M views", **browse("UCx", "ARTIST")),
            navigationEndpoint={"watchEndpoint": {"videoId": "dQw4w9WgXcQ"}},
        ),
        tile("Album", runs("Album", " • ", "Singer"), browse("MPREb_x", "ALBUM")),
        tile("List", runs("Someone", " • ", "161 songs"), browse("VLPLx", "PLAYLIST")),
        tile("Singer", runs("374 subscribers"), browse("UCx", "ARTIST")),
        tile(
            "Mix",
            runs("Singer"),
            navigationEndpoint={"watchPlaylistEndpoint": {"playlistId": "RDAMPLx"}},
        ),
    ),
    carousel("Only singers", tile("Singer", runs("1 subscriber"), browse("UCx", "ARTIST"))),
    {"musicDescriptionShelfRenderer": {"header": runs("About"), "description": runs("Text")}},
]
SONG_CARD = {
    "kind": "song",
    "track": {
        "key": "yt:dQw4w9WgXcQ",
        "title": "Song",
        "artist": "Singer",
        "duration": None,
        "url": "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "thumbnail": shown_picture("Song"),
    },
}


def other_card(kind, ref, title, subtitle):
    return {
        "kind": kind,
        "ref": ref,
        "title": title,
        "subtitle": subtitle,
        "thumbnail": shown_picture(title),
    }


def test_cards_of_the_home_page(capsys):
    service, library = build(get_home=parse_mixed_content(HOME))
    assert service.home(None) == {
        "sections": [
            {
                "title": "Quick <b>picks</b>",
                "cards": [
                    SONG_CARD,
                    other_card("album", "MPREb_x", "Album", "Album"),
                    other_card("playlist", "PLx", "List", "Someone • 161 songs"),
                    other_card("playlist", "RDAMPLx", "Mix", ""),
                ],
            }
        ]
    }
    assert library.calls == [("get_home", (), {"limit": worker.HOME_ROWS})]
    assert capsys.readouterr().err == "" and not service.asked


def row(title, details, **more):
    """A search result."""
    columns = [
        {"musicResponsiveListItemFlexColumnRenderer": {"text": text}}
        for text in (runs(title), details)
    ]
    found = {"flexColumns": columns} | picture(title, "thumbnail") | more
    return {"musicResponsiveListItemRenderer": found}


def test_cards_of_search_results():
    play = {"playNavigationEndpoint": {"watchEndpoint": {"videoId": "dQw4w9WgXcQ"}}}
    overlay = {"musicItemThumbnailOverlayRenderer": {"content": {"musicPlayButtonRenderer": play}}}
    song = row("Song", runs("Singer", " • ", "3:20", **browse("UCx", "ARTIST")), overlay=overlay)
    album = row("Album", runs("EP", " • ", "Singer", " • ", "2020"), **browse("MPREb_x", "ALBUM"))
    playlist = row("List", runs("Someone", " • ", "50 songs"), **browse("VLPLx", "PLAYLIST"))
    service, library = build()

    def found(raw, kind):
        library.answers["search"] = parse_search_results([raw], kind.removesuffix("s"))
        return service.find(None, query="q", kind=kind, limit=20)["cards"]

    assert found(song, "songs") == [
        SONG_CARD | {"track": SONG_CARD["track"] | {"duration": 200}},
    ]
    assert found(album, "albums") == [other_card("album", "MPREb_x", "Album", "EP · Singer · 2020")]
    assert found(playlist, "playlists") == [
        other_card("playlist", "PLx", "List", "Someone · 50 şarkı")
    ]


ALBUM = {"title": "Album", "browseId": "MPREb_x", "thumbnails": None}
FOUND_SONG = {"title": "Song", "videoId": "a", "artists": [{"name": "A"}], "duration_seconds": 9}


def test_details_of_cards():
    album = ALBUM | {"type": "Single", "artists": [{"name": "A"}, {"name": "B"}], "year": "2020"}
    assert card_from_music(album) == {
        "kind": "album",
        "ref": "MPREb_x",
        "title": "Album",
        "subtitle": "Single · A, B · 2020",
        "thumbnail": "",
    }
    # On the home page the name of the artist can be where the type is expected.
    assert card_from_music(album | {"type": "A, B"})["subtitle"] == "A, B · 2020"
    # An album also has a list of its songs.
    assert card_from_music(album | {"playlistId": "OLAK5uy_x"})["kind"] == "album"
    found = {"title": "List", "browseId": "VLPLx", "itemCount": 50, "author": "Someone"}
    card = card_from_music(found)
    assert (card["kind"], card["ref"]) == ("playlist", "PLx")
    assert card["subtitle"] == "Someone · 50 şarkı"
    assert card_from_music(found | {"itemCount": None, "author": None})["subtitle"] == ""


@pytest.mark.parametrize(
    "item",
    [
        None,
        "text",
        {},
        ALBUM | {"title": None},
        ALBUM | {"title": " "},
        ALBUM | {"title": {"runs": []}},
        ALBUM | {"browseId": "UCx"},
        ALBUM | {"browseId": "MPSPPLx"},  # a podcast
        ALBUM | {"browseId": None},
        ALBUM | {"browseId": 5},
        ALBUM | {"browseId": "MPRE/../x"},
        ALBUM | {"browseId": "MPRE" + "x" * 100},
        ALBUM | {"artists": [None]},
        ALBUM | {"artists": 5},
        ALBUM | {"year": {}, "type": ["x"]},
        ALBUM | {"thumbnails": [5]},
        ALBUM | {"browseId": "VL"},
        {"title": "List", "playlistId": "PL?x=1"},
        {"title": "List", "playlistId": ["PLx"]},
        FOUND_SONG | {"isAvailable": False},
        FOUND_SONG | {"title": None},
        FOUND_SONG | {"artists": [{"name": 5}]},
        FOUND_SONG | {"duration_seconds": [9]},
    ],
)
def test_unknown_cards_are_left_out(item):
    """Whatever is odd about one card, the others are shown."""
    page = [{"title": None, "contents": [item, ALBUM, item]}, {"title": "Odd", "contents": [item]}]
    service, _ = build(get_home=page, search=[item, ALBUM])
    (section,) = service.home(None)["sections"]
    assert (section["title"], [card["ref"] for card in section["cards"]]) == ("", ["MPREb_x"])
    found = service.find(None, query="q", kind="albums", limit=20)
    assert [card["ref"] for card in found["cards"]] == ["MPREb_x"]


def test_home_page_without_a_card_is_a_failure():
    """YouTube has changed something then: it must not be shown as an empty page."""
    for page in ([], [{"title": "Odd", "contents": [{"title": "Singer", "browseId": "UCx"}]}]):
        service, _ = build(get_home=page)
        with pytest.raises(LookupError, match="no card"):
            service.home(None)


def test_find_gives_one_kind():
    playlist = {"title": "List", "browseId": "VLPLx"}
    everything = [ALBUM, FOUND_SONG, playlist, FOUND_SONG | {"videoId": "b"}]
    service, library = build(search=everything)

    def found(kind, limit=20):
        cards = service.find(None, query="q", kind=kind, limit=limit)["cards"]
        return [card.get("ref") or card["track"]["key"] for card in cards]

    assert found("songs") == ["yt:a", "yt:b"]
    assert found("songs", limit=1) == ["yt:a"]
    assert (found("albums"), found("playlists")) == (["MPREb_x"], ["PLx"])
    assert library.calls[0] == ("search", ("q",), {"filter": "songs", "limit": 20})
    assert [call[2]["filter"] for call in library.calls[2:]] == ["albums", "playlists"]


def test_failure_of_browsing_quotes_no_page():
    """A title in it could be taken for a problem with YouTube."""

    def broken(*args, **options):
        nav({"title": "Please sign in"}, ["contents", 0])

    service, _ = build()
    service.music = lambda language="en": SimpleNamespace(get_home=broken, search=broken)
    for ask in (service.home, lambda log: service.find(log, query="q", kind="songs", limit=20)):
        with pytest.raises(LookupError) as caught:
            ask(None)
        text = error_text(caught.value)
        assert "'contents'" in text and "sign in" not in text
        assert classify(text) == "other"
    assert not service.asked  # yt-dlp cannot browse


def without(card, *names):
    """A card of the home page that lacks something."""
    ((kind, content),) = card.items()
    return {kind: {name: value for name, value in content.items() if name not in names}}


GOOD_TILES = HOME[0]["musicCarouselShelfRenderer"]["contents"]
SONG_TILE, ALBUM_TILE, LIST_TILE = GOOD_TILES[:3]
ODD_TILES = [
    without(SONG_TILE, "subtitle"),
    without(LIST_TILE, "subtitle"),
    without(ALBUM_TILE, "title"),
    {"musicTwoRowItemRenderer": ALBUM_TILE["musicTwoRowItemRenderer"] | {"title": {"runs": []}}},
    None,
]
GOOD_ROW = row("Album", runs("EP", " • ", "Singer", " • ", "2020"), **browse("MPREb_x", "ALBUM"))
ODD_ROWS = [
    {"musicResponsiveListItemRenderer": {"flexColumns": []}},
    without(GOOD_ROW, "flexColumns"),
    {},
    None,
]


@pytest.fixture
def raw(monkeypatch):
    """A service with the real ytmusicapi. `answers` are what YouTube sends, one per request."""
    monkeypatch.setattr(locale, "setlocale", lambda *_: None)  # it would change this process
    service, answers = worker.Service(worker.Settings()), []
    for music in (service.music(), service.music("tr")):
        music._session.request = lambda *_, **__: pytest.fail("asked YouTube")
        music._send_request = lambda *_: answers.pop(0)
    service.answers = answers
    return service


def home_answer(*rows):
    tab = {"tabRenderer": {"content": {"sectionListRenderer": {"contents": list(rows)}}}}
    return {"contents": {"singleColumnBrowseResultsRenderer": {"tabs": [tab]}}}


def more_of_home(answer, token="next"):
    """The same answer, with more to ask for."""
    tab = answer["contents"]["singleColumnBrowseResultsRenderer"]["tabs"][0]["tabRenderer"]
    following = {"nextContinuationData": {"continuation": token}}
    tab["content"]["sectionListRenderer"]["continuations"] = [following]
    return answer


def search_answer(*rows):
    shelf = {"musicShelfRenderer": {"contents": list(rows)}}
    return {"contents": {"sectionListRenderer": {"contents": [shelf]}}}


def test_odd_cards_do_not_cost_the_home_page(raw, capsys):
    """If a newer ytmusicapi no longer calls the parser that worker.py replaces, this fails."""
    odd = [*ODD_TILES[:2], SONG_TILE, *ODD_TILES[2:], ALBUM_TILE, ODD_TILES[0]]
    grid = {"gridRenderer": {"items": [ODD_TILES[1], LIST_TILE]}}
    broken = {"musicCarouselShelfRenderer": {"contents": 5}}
    first = home_answer(carousel("Mixed", *odd), carousel("Odd", *ODD_TILES), broken, None)
    rest = [carousel("Later", ODD_TILES[0], LIST_TILE), grid]
    following = {"continuationContents": {"sectionListContinuation": {"contents": rest}}}
    raw.answers += [more_of_home(first), following]
    sections = raw.home(None)["sections"]
    assert [
        (section["title"], [card.get("ref", "song") for card in section["cards"]])
        for section in sections
    ] == [("Mixed", ["song", "MPREb_x"]), ("Later", ["PLx"]), ("", ["PLx"])]
    assert sections[0]["cards"][0] == SONG_CARD  # nothing of it was lost
    assert "left out" in capsys.readouterr().err


def test_home_in_turkish_has_cards(raw, capsys):
    """Written by hand in the shape of a real answer in Turkish."""
    listen = {"navigationEndpoint": {"watchEndpoint": {"videoId": "dQw4w9WgXcQ"}}}
    singer = runs("Şarkıcı", **browse("UCx", "ARTIST"))["runs"]
    dot = {"text": " • "}
    raw.answers.append(
        home_answer(
            carousel(
                "Sizin için seçilen trend şarkılar",
                tile("İzle", {"runs": [*singer, dot, {"text": "8,1\xa0Mn görüntüleme"}]}, **listen),
                tile("Sayı", {"runs": [*singer, dot, {"text": "3:20"}]}, **listen),
                tile(
                    "Albüm",
                    {"runs": [{"text": "Albüm"}, dot, *singer]},
                    browse("MPREb_x", "ALBUM"),
                ),
                tile(
                    "Liste",
                    {"runs": [*singer, dot, {"text": "161 şarkı"}]},
                    browse("VLPLx", "PLAYLIST"),
                ),
                tile("Şarkıcı", runs("374 abone"), browse("UCx", "ARTIST")),
            )
        )
    )
    (section,) = raw.home(None)["sections"]
    assert section["title"] == "Sizin için seçilen trend şarkılar"
    watched, timed, album, playlist = section["cards"]
    assert (watched["track"]["artist"], timed["track"]["artist"]) == ("Şarkıcı", "Şarkıcı")
    assert timed["track"]["duration"] == 200
    assert album == other_card("album", "MPREb_x", "Albüm", "Albüm · Şarkıcı")
    assert playlist == other_card("playlist", "PLx", "Liste", "Şarkıcı • 161 şarkı")
    assert capsys.readouterr().err == ""


def test_only_the_home_page_is_in_turkish(raw):
    """What is read from the other pages is written for English, like the source of lyrics."""
    assert raw.music("tr").context["context"]["client"]["hl"] == "tr"
    assert raw.music().context["context"]["client"]["hl"] == "en"
    assert {raw.music(name).context["context"]["client"]["gl"] for name in ("en", "tr")} == {"TR"}
    assert raw.music("tr") is raw.music("tr")
    asked = []
    raw.music = lambda language="en": asked.append(language) or {}["enough"]
    for ask in (
        lambda: raw.home(None),
        lambda: raw.find(None, query="q", kind="songs", limit=5),
        lambda: raw.lyrics(None, video_id="x"),
    ):
        with pytest.raises(LookupError):
            ask()
    assert asked == ["tr", "en", "en"]


def test_home_page_of_odd_cards_only_is_a_failure(raw):
    raw.answers.append(home_answer(carousel("Odd", *ODD_TILES)))
    with pytest.raises(LookupError, match="no card"):
        raw.home(None)


def test_odd_results_do_not_cost_the_search(raw, capsys):
    """If a newer ytmusicapi no longer calls the parser that worker.py replaces, this fails."""
    raw.answers.append(search_answer(ODD_ROWS[0], GOOD_ROW, *ODD_ROWS, copy.deepcopy(GOOD_ROW)))
    cards = raw.find(None, query="q", kind="albums", limit=20)["cards"]
    assert cards == [other_card("album", "MPREb_x", "Album", "EP · Singer · 2020")] * 2
    assert "left out" in capsys.readouterr().err


def test_what_is_logged_about_an_odd_card_quotes_nothing(raw, capsys):
    raw.answers.append(home_answer(carousel("Mixed", without(SONG_TILE, "subtitle"), ALBUM_TILE)))
    raw.home(None)
    logged = capsys.readouterr().err
    assert "'subtitle'" in logged and "dQw4w9WgXcQ" not in logged


def test_only_browsing_leaves_out_odd_cards(raw):
    """All others ask yt-dlp then: the first result of /play must not be the second one."""
    songs = [{"id": "z", "title": "Z"}]
    raw.extract = lambda *_, **__: {"entries": songs}
    raw.answers += [home_answer(carousel("Mixed", *GOOD_TILES))]
    raw.home(None)
    raw.answers.append(search_answer(ODD_ROWS[0], GOOD_ROW))
    assert keys(raw.search(None, query="q", limit=5)) == ["yt:z"]
    with pytest.raises(KeyError):
        browsing.parse_mixed_content([carousel("Mixed", ODD_TILES[0], SONG_TILE)])


def test_browsing_ends_before_the_client_ends_the_worker(monkeypatch):
    job_limit = inspect.signature(YouTube).parameters["timeout"].default
    assert worker.BROWSE_LIMIT <= job_limit / 2

    monkeypatch.setattr(worker, "BROWSE_LIMIT", 0.05)
    release = threading.Event()
    service, _ = build()
    service.music = lambda language="en": SimpleNamespace(get_home=lambda limit: release.wait(10))
    try:
        with pytest.raises(TimeoutError) as caught:
            service.home(None)
        assert classify(error_text(caught.value)) == "timeout"
    finally:
        release.set()


def test_lyrics_of_a_song():
    service, library = build(
        get_watch_playlist={"tracks": [], "lyrics": "MPLYt_x"},
        get_lyrics={
            "lyrics": "satır\nsatır",
            "source": "Source: LyricFind",
            "hasTimestamps": False,
        },
    )
    assert service.lyrics(None, "a") == {"text": "satır\nsatır", "source": "LyricFind"}
    assert library.calls == [
        ("get_watch_playlist", (), {"videoId": "a", "limit": 1}),
        ("get_lyrics", ("MPLYt_x",), {}),
    ]


@pytest.mark.parametrize(
    "answers",
    [
        {"get_watch_playlist": {"lyrics": None}},
        {"get_watch_playlist": {"lyrics": "MPLYt_x"}, "get_lyrics": None},
        {
            "get_watch_playlist": {"lyrics": "MPLYt_x"},
            "get_lyrics": {"lyrics": " ", "source": None},
        },
    ],
)
def test_lyrics_of_a_song_without_any(answers):
    service, _ = build(**answers)
    assert service.lyrics(None, "a") == {"text": None, "source": ""}


def test_lyrics_without_a_source():
    found = {"lyrics": "satır", "source": None}
    service, _ = build(get_watch_playlist={"lyrics": "MPLYt_x"}, get_lyrics=found)
    assert service.lyrics(None, "a") == {"text": "satır", "source": ""}


def test_browsing_is_part_of_the_protocol():
    assert {"home", "find", "lyrics"} <= {*worker.OPERATIONS}


PUBLIC = "93.184.216.34"


def other_site(found="https://cdn.example.com/a.mp3", pasted="https://example.com/p", **names):
    """A service for a page with `found` on it, and the pasted track. `names` are the addresses
    of hosts, all others are public. Notes what is looked up and opened in `service.steps`."""
    service = worker.Service(worker.Settings(), lookup=lambda host: lookup(host))
    service.steps = []
    names = {name.replace("_", "."): addresses for name, addresses in names.items()}

    def lookup(host):
        service.steps.append(host)
        result = names.get(host, [PUBLIC])
        if isinstance(result, Exception):
            raise result
        return result

    def extract(url, log, **options):
        service.steps.append("extract")
        return {"entries": [{"title": "P", "url": found, "http_headers": {"A": "b"}}]}

    service.extract = extract
    service.probe = lambda *_: pytest.fail("probed")
    return service, {"key": f"url:{pasted}", "title": pasted, "url": pasted}


def test_other_sites_are_not_probed():
    service, track = other_site()
    answer = service.resolve(None, track=track)
    found = "https://cdn.example.com/a.mp3"
    assert (answer["url"], answer["headers"]) == (found, {"A": "b"})
    assert answer["track"]["title"] == "P"
    assert service.steps == ["example.com", "extract", "cdn.example.com"]


@pytest.mark.parametrize(
    "found",
    [
        "file:///app/cookies/cookies.txt",
        "rtmp://127.0.0.1/x",
        "rtmp://example.com/x",
        "/app/cookies/cookies.txt",
        "concat:https://example.com/a",
        "http://127.0.0.1:8080/x",
        "http://[::1]/x",
        "http://2130706433/x",
        "http://localhost/x",
        "http://[broken",
        "",
        None,
    ],
)
def test_addresses_found_on_a_page_must_be_public_web_addresses(found):
    service, track = other_site(found)
    with pytest.raises(Unplayable) as caught:
        service.resolve(None, track=track)
    assert classify(error_text(caught.value)) == "unavailable"
    assert "cookies.txt" not in str(caught.value)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd00::1"])
def test_names_must_not_point_into_the_own_network(address):
    service, track = other_site(example_com=[PUBLIC, address])
    with pytest.raises(Unplayable) as caught:
        service.resolve(None, track=track)
    assert service.steps == ["example.com"]  # the page was not even opened
    assert address not in str(caught.value)

    service, track = other_site(cdn_example_com=[address, PUBLIC])
    with pytest.raises(Unplayable):
        service.resolve(None, track=track)
    assert service.steps[-1] == "cdn.example.com"


def test_name_that_cannot_be_looked_up_is_a_network_problem():
    service, track = other_site(example_com=socket.gaierror(-2, "Name or service not known"))
    with pytest.raises(urllib.error.URLError) as caught:
        service.resolve(None, track=track)
    assert classify(error_text(caught.value)) == "network"


def test_youtube_is_not_looked_up():
    service, _ = other_site()
    service.probe = lambda *_: 200
    service._formats = lambda *_, **__: {"formats": [{"url": "https://a/v", "protocol": "https"}]}
    track = {"key": "yt:dQw4w9WgXcQ", "title": "x", "url": ""}
    assert service.resolve(None, track=track)["url"] == "https://a/v"
    assert service.steps == []


def test_youtube_is_asked_again_for_a_refused_address():
    service, _ = other_site()
    clients = []

    def formats(url, log, *, extractor_args, **_):
        clients.append(extractor_args.get("youtube"))
        return {"formats": [{"url": f"https://a/{len(clients)}", "protocol": "https"}]}

    service._formats = formats
    track = {"key": "yt:dQw4w9WgXcQ", "title": "x", "url": ""}
    service.probe = lambda url, _: 206 if url.endswith("3") else 403
    assert service.resolve(None, track=track)["url"] == "https://a/3"
    assert clients == [{"player_client": ["visionos"]}] * 3

    clients.clear()
    service.probe = lambda *_: 403
    with pytest.raises(Unplayable, match="403"):
        service.resolve(None, track=track)
    assert clients == [{"player_client": ["visionos"]}] * 4 + [None]


def test_in_a_hurry_youtube_is_asked_in_every_way_at_once(capsys):
    others = set(threading.enumerate())
    service, _ = other_site()
    clients, all_asked = [], threading.Barrier(4, timeout=10)

    def formats(url, log, *, extractor_args, **_):
        first, client = not clients, extractor_args.get("youtube")
        clients.append(client)
        if not first:
            all_asked.wait()
        return {"formats": [{"url": f"https://a/{client is None}", "protocol": "https"}]}

    service._formats = formats
    service.probe = lambda url, _: 206 if url.endswith("True") else 403
    track = {"key": "yt:dQw4w9WgXcQ", "title": "x", "url": ""}
    assert service.resolve(None, track=track, hurry=True)["url"] == "https://a/True"
    assert len(clients) == 5 and clients.count(None) == 1
    # The refused ones may still be busy with telling about it.
    for thread in set(threading.enumerate()) - others:
        thread.join(10)
    assert capsys.readouterr().err.count("attempt failed: HTTP Error 403") == 4


@pytest.fixture
def partly_refused():
    """YouTube hands out addresses that give their first bytes and refuse everything else."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            end = self.headers.get("Range", "").removeprefix("bytes=0-")
            allowed = end.isdigit() and int(end) < 256 * 1024
            self.send_response(206 if allowed else 403)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}/"
        server.shutdown()
        thread.join()


def test_probe_asks_for_the_whole_song(partly_refused):
    assert worker.Service(worker.Settings()).probe(partly_refused, {}) == 403


def test_lookup_gives_every_address(monkeypatch):
    found = [(2, 1, 6, "", ("10.0.0.1", 0)), (23, 1, 6, "", ("::1", 0, 0, 0))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: found)
    assert sorted(worker.addresses_of("example.com")) == ["10.0.0.1", "::1"]


# --- Checking our access ---


def checking(outcome, *warnings):
    """check() with a YouTube that answers like this."""
    service = worker.Service(worker.Settings(pot_url="http://pot"))
    service.asked = []
    service.probe = lambda *_: pytest.fail("probed")

    def extract(url, log, **options):
        service.asked.append((url, options))
        for text in warnings:
            log.warning(text)
        if outcome is not None:
            raise RuntimeError(outcome)
        return info(audio("a"))

    service.extract = extract
    return service


BAD_COOKIES = "[youtube] The provided YouTube account cookies are no longer valid. They have"
BOT_CHECK = "[youtube] x: Sign in to confirm you’re not a bot."


@pytest.mark.parametrize(
    ("outcome", "warnings", "problem"),
    [
        (None, [], None),
        (None, ["something else"], None),
        (None, [BAD_COOKIES], "cookies"),  # YouTube opens the video all the same
        (BOT_CHECK, [], "bot_check"),
        (BOT_CHECK, ["something else", BAD_COOKIES], "cookies"),
        ("HTTP Error 429: Too Many Requests", [], "blocked"),
        ("<urlopen error x>", [BAD_COOKIES], "cookies"),
    ],
)
def test_check_finds_the_problem(outcome, warnings, problem):
    service = checking(outcome, *warnings)
    assert service.check(worker.Log()) == {"problem": problem, "login": False}
    ((url, options),) = service.asked  # a single request
    assert url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert options["cookies"] is True
    assert options["extractor_args"] == {"youtubepot-bgutilhttp": {"base_url": ["http://pot"]}}


@pytest.mark.parametrize("outcome", ["<urlopen error x>", "Read timed out.", "Video unavailable"])
def test_check_without_a_result_is_an_error(outcome):
    with pytest.raises(RuntimeError, match=outcome):
        checking(outcome).check(worker.Log())


def cookie(name, value="SECRET", domain=".youtube.com", expires=4000000000, path="/"):
    everywhere = "TRUE" if domain.startswith(".") else "FALSE"
    return f"{domain}\t{everywhere}\t{path}\tTRUE\t{expires}\t{name}\t{value}\n"


LOGINS = [
    ([cookie("LOGIN_INFO"), cookie("SAPISID")], True),
    ([cookie("LOGIN_INFO"), cookie("__Secure-1PAPISID")], True),
    (["#HttpOnly_" + cookie("LOGIN_INFO"), cookie("__Secure-3PAPISID")], True),
    ([cookie("LOGIN_INFO", expires=0), cookie("SAPISID", expires="")], True),
    ([cookie("LOGIN_INFO", expires="4000000000.5"), cookie("SAPISID")], True),
    ([cookie("LOGIN_INFO", domain="www.youtube.com"), cookie("SAPISID")], True),
    ([cookie("LOGIN_INFO", domain="youtube.com"), cookie("SAPISID")], True),
    ([cookie("LOGIN_INFO"), cookie("PREF")], False),
    ([cookie("SAPISID"), cookie("PREF")], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID", domain=".google.com")], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID", domain=".music.youtube.com")], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID", domain=".notyoutube.com")], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID", path="/account")], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID", expires=1000000000)], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID"), cookie("SAPISID", expires=1000000000)], False),
    ([cookie("LOGIN_INFO"), cookie("SAPISID", "")], False),
    ([], False),
]


@pytest.mark.parametrize(("lines", "login"), LOGINS)
def test_check_sees_whether_there_is_a_login(tmp_path, lines, login):
    path = tmp_path / "cookies.txt"
    path.write_text(f"{worker.COOKIE_HEADER}\n{''.join(lines)}", "utf-8")
    service = checking(None)
    service._settings = worker.Settings.from_env({"ECA_YOUTUBE_COOKIES": str(path)})
    assert service.check(worker.Log()) == {"problem": None, "login": login}


@pytest.mark.parametrize(("lines", "login"), LOGINS)
def test_yt_dlp_sees_the_same_login(lines, login):
    from yt_dlp.cookies import YoutubeDLCookieJar

    jar = YoutubeDLCookieJar(io.StringIO(f"{worker.COOKIE_HEADER}\n{''.join(lines)}"))
    jar.load()
    found = jar.get_cookies_for_url("https://www.youtube.com")
    names = {cookie.name for cookie in found if cookie.value}
    assert ("LOGIN_INFO" in names and bool(names & {*worker.LOGIN_COOKIES})) == login


def test_check_is_part_of_the_protocol():
    assert "check" in worker.OPERATIONS


# --- Cookies, error text, protocol ---


def test_bad_cookie_lines_never_reach_yt_dlp():
    good = ".youtube.com\tTRUE\t/\tTRUE\t1800000000\tSID\tx"
    http_only = "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t0\tHSID\ty"
    text = "\n".join(["# comment", good, "SID SECRET", http_only, good.replace("18", "a", 1)])
    lines = clean_cookies(text).splitlines()
    assert lines == ["# Netscape HTTP Cookie File", good, http_only]
    assert clean_cookies('{"SID": "x"}') is None


@pytest.mark.parametrize(
    "bad",
    [
        cookie("SID", domain="youtube.com").replace("FALSE", "TRUE", 1),
        cookie("SID", expires="٣"),
        cookie("SID", expires="9" * 400),
        cookie(" SID"),
        cookie("SID", "SECRET\N{REPLACEMENT CHARACTER}"),
        cookie("SID", "SECRET\0"),
    ],
)
def test_line_that_yt_dlp_would_quote_in_an_error_is_left_out(bad):
    assert clean_cookies(bad) is None
    assert clean_cookies(bad + cookie("HSID")) == f"{worker.COOKIE_HEADER}\n{cookie('HSID')}"


def test_yt_dlp_accepts_the_cookies_and_changes_no_file(tmp_path, monkeypatch):
    path = tmp_path / "cookies.txt"
    text = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t4000000000\tSID\tx\n"
    path.write_text(text, "utf-8")
    settings = worker.Settings.from_env({"ECA_YOUTUBE_COOKIES": str(path)})
    import yt_dlp

    seen = []

    def extract_info(ydl, url, download):
        seen.append([cookie.name for cookie in ydl.cookiejar])
        return {}

    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", extract_info)
    service = worker.Service(settings)
    service.extract("https://a", worker.Log(), cookies=True)
    service.extract("https://a", worker.Log())
    assert seen == [["SID"], []]
    assert path.read_text("utf-8") == text
    assert [*tmp_path.iterdir()] == [path]


PLUGINS = """
import sys, threading
from eca_bot.youtube import worker
import yt_dlp

yt_dlp.YoutubeDL.extract_info = lambda self, url, download: {}
sys.setswitchinterval(1e-5)
service = worker.Service(worker.Settings())
jobs = [
    threading.Thread(target=service.extract, args=("https://a", worker.Log())) for _ in range(4)
]
for job in jobs:
    job.start()
for job in jobs:
    job.join()
from yt_dlp.extractor.youtube.pot._registry import _pot_providers
print(sorted(_pot_providers.value))
"""


@pytest.mark.parametrize("switch", ["", "1"])
def test_simultaneous_first_jobs_load_the_plugins_once(switch):
    done = subprocess.run(
        [sys.executable, "-c", PLUGINS],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        env=os.environ | {"YTDLP_NO_PLUGINS": switch},
    )
    # With the switch, which the client sets if there is no provider, nobody looks for one.
    assert ("BgUtilHTTP" in done.stdout) == (not switch)
    assert done.stdout.startswith("[") and done.stderr == ""


def test_cookie_file_is_never_written(tmp_path, monkeypatch):
    """yt-dlp saves its cookies at the end; the real file is mounted read-only."""
    import yt_dlp

    seen = []

    def set_a_cookie(self, url, download):
        cookie = next(iter(self.cookiejar))
        seen.append(cookie.value)
        cookie.value = "changed"
        return {}

    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", set_a_cookie)
    path = tmp_path / "cookies.txt"
    path.write_text(
        f"{worker.COOKIE_HEADER}\n.youtube.com\tTRUE\t/\tTRUE\t4000000000\tSID\tmine\n", "utf-8"
    )
    before = path.read_bytes()
    service = worker.Service(worker.Settings.from_env({"ECA_YOUTUBE_COOKIES": str(path)}))
    for _ in range(2):
        service.extract("https://a", worker.Log(), cookies=True)
    assert seen == ["mine", "mine"]
    assert path.read_bytes() == before and [*tmp_path.iterdir()] == [path]


def test_missing_cookie_file_is_no_cookies(tmp_path):
    assert worker.Settings.from_env({"ECA_YOUTUBE_COOKIES": str(tmp_path / "no")}).cookies is None


def test_error_text_is_redacted_and_short():
    assert error_text(Unplayable("ERROR: a https://a/v?sig=SECRET\n b")) == "a https://a/v b"
    assert error_text(KeyError("contents")) == "KeyError: 'contents'"
    assert len(error_text(Unplayable("x" * 1000))) == 500


def test_only_answers_reach_the_protocol():
    code = """
import subprocess, sys
from eca_bot.youtube import worker

def noisy(self, log, query, limit):
    print("printed")
    child = "import sys; print('child'); print(sys.stdin.read())"
    subprocess.run([sys.executable, "-c", child])
    log.warning("w https://a/v?sig=SECRET")
    return {"tracks": []}

worker.Service.search = noisy
worker.main()
"""
    request = {"id": 1, "op": "search", "args": {"query": "ş", "limit": 1}}
    unknown = {"id": 2, "op": "nonsense", "args": {}}
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
    )
    with process:
        process.stdin.write(json.dumps(request) + "\nnot json\n" + json.dumps(unknown) + "\n")
        process.stdin.flush()
        answers = [json.loads(process.stdout.readline()) for _ in range(2)]
        rest, errors = process.communicate(timeout=10)
    assert process.returncode == 0 and rest == ""
    first, second = sorted(answers, key=lambda answer: answer["id"])
    assert first == {"id": 1, "ok": {"tracks": []}, "warnings": ["w https://a/v"]}
    assert "nonsense" in second["error"]
    assert "printed" in errors and "child" in errors
