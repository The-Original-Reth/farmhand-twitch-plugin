"""
Farmhand's Stream control: while the plugin is ticked in it, its design is sent in place of the plugin's own layout
(which is kept, and comes back as soon as Stream control lets go), its files copied from Farmhand; and Farmhand starts
and stops the stream through /api/stream-control.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from streamer import config, store, stream_control, stream_media
from streamer.live_stream import chosen, settings

from .conftest import KEY, grid, wait_until

pytestmark = pytest.mark.usefixtures("stream_fresh")

OWN = [{"camera": "1:Bed"}, {"camera": "2:Camera"}]


def design(revision: int = 1, **changes) -> dict:
    """A design as Farmhand's GET /stream/design gives it."""
    return {
        "cols": 2, "rows": 1,
        "cells": [{"camera": "2:Camera"}, {"background": "#1F3A5F", "image": "logo.png", "text": "Live"}],
        "cameras": ["2:Camera"], "show_status": True, "layout": "grid", "seconds_all": 30, "seconds_each": 20,
        "resolution": "720p", "border_color": "#000000", "background": "#000000", "font": "play", "color": "#FFFFFF",
        "music": True, "music_volume": 50, "music_shuffle": True, "delay": 0,
        "holding": {"text": "Back soon", "image": None, "background": None, "color": None, "font": None},
        "title": "The print farm, live", "description": "", "revision": revision, "saved_at": "2026-11-17T18:00:00Z",
        **changes,
    }


@pytest.fixture()
def controlled(farmhand):
    """Stream control on, with this plugin ticked: a design with a picture, a slideshow (and a blank screen) and a track."""
    farmhand.design = design()
    farmhand.media = {"images": ["logo.png"], "slideshows": [{"name": "Finished prints", "images": ["blank:1", "frog.jpg"]}],
                      "music": ["beat.mp3"], "error": None,
                      "stamps": {"images/logo.png": "4-1", "slideshows/Finished prints/frog.jpg": "4-1", "music/beat.mp3": "4-1"}}
    farmhand.files = {"pictures/logo.png": b"logo", "slideshows/Finished prints/pictures/frog.jpg": b"frog",
                      "music/beat.mp3": b"beat"}
    return farmhand


# (the stream's own tests fake ffmpeg: a card's picture would look like the holding screen to it, so live, a card of words)
WORDS = [{"camera": "2:Camera"}, {"background": "#1F3A5F", "text": "Live"}]


def pictures_of(command: list[str]) -> int:
    """How many cameras a picture ffmpeg reads."""
    return command.count("rawvideo")


def test_stream_controls_layout_takes_over_and_the_plugins_own_is_kept(api, controlled, plugin):
    grid(api, OWN)
    own = settings(plugin)
    stream_control.follower.check()

    sent = chosen(plugin)
    assert sent["following"] and sent["cameras"] == ["2:Camera"] and sent["cells"][1]["image"] == "logo.png"
    assert sent["title"] == "The print farm, live" and sent["delay"] == 0
    assert settings(plugin) == own  # the plugin's own layout, as it was
    assert api.get("/api/stream").json()["settings"]["cameras"] == ["1:Bed", "2:Camera"]

    # its files, copied from Farmhand where the stream reads them while following (the stream folder left alone)
    folder = config.settings.data_dir / stream_control.MEDIA_DIR
    assert stream_media.sent_picture_path(plugin, "logo.png").read_bytes() == b"logo"
    assert stream_media.sent_picture_path(plugin, "logo.png").parent == folder / "images"
    shown = stream_media.sent_slideshow_paths(plugin, "Finished prints")
    assert shown[0] == "blank:1" and shown[1].read_bytes() == b"frog"
    assert [p.name for p in stream_media.sent_track_paths(plugin)] == ["beat.mp3"]
    assert not list((config.settings.media_dir).rglob("logo.png"))

    page = api.get("/api/stream").json()
    assert page["stream_control"]["following"] is True and page["stream_control"]["revision"] == 1

    # a picture no longer listed is taken out of the copy
    controlled.media = {**controlled.media, "images": []}
    controlled.design = design(2)
    stream_control.follower.check()
    assert not (folder / "images" / "logo.png").exists()

    # Stream control switched off (or the plugin unticked): the plugin's own layout again
    controlled.design = None
    stream_control.follower.check()
    assert chosen(plugin)["following"] is False and chosen(plugin)["cameras"] == ["1:Bed", "2:Camera"]
    assert api.get("/api/stream").json()["stream_control"]["following"] is False


def test_not_following_without_the_permission_and_carrying_on_while_farmhand_is_down(api, controlled, plugin):
    stream_control.follower.check()
    assert stream_control.follower.following()
    controlled.down = True  # Farmhand restarting: carry on as it was
    stream_control.follower.check()
    assert stream_control.follower.following() and "Farmhand" in stream_control.follower.error()
    controlled.down = False
    stream_control.follower.check()  # Farmhand back, the design as it was: the note goes (on CT 202 it stayed)
    assert stream_control.follower.following() and stream_control.follower.error() is None
    controlled.permissions.discard("stream:read")  # 403: stream:read not granted
    stream_control.follower.check()
    assert not stream_control.follower.following()


def test_a_long_title_is_cut_to_twitchs(controlled, plugin):
    controlled.design = design(title="x" * 300)
    stream_control.follower.check()
    assert len(chosen(plugin)["title"]) == 140


def test_the_stream_follows_while_live(api, ffmpeg, controlled, plugin):
    grid(api, OWN)
    controlled.design = None
    stream_control.follower.check()
    r = api.post("/api/stream-control/start")
    assert r.status_code == 200 and r.json()["live"] is True and r.json()["following"] is False
    assert wait_until(lambda: len(ffmpeg.commands) == 1)
    assert pictures_of(ffmpeg.commands[0]) == 2

    # Stream control takes over: a new picture, with its one camera, handed over to with no new connection to Twitch
    controlled.design = design(1, cells=WORDS)
    stream_control.follower.check()
    assert wait_until(lambda: len(ffmpeg.commands) == 2)
    assert pictures_of(ffmpeg.commands[1]) == 1 and len(ffmpeg.senders) == 1
    assert api.get("/api/stream-control").json()["following"] is True

    # a new revision that changes the picture: the stream changes as a saved change does
    controlled.design = design(2, cells=WORDS, border_color="#FF0000")
    stream_control.follower.check()
    assert wait_until(lambda: len(ffmpeg.commands) == 3)

    # one that changes only the music: the music follows, the picture isn't made again
    controlled.design = design(3, cells=WORDS, border_color="#FF0000", music_volume=20)
    stream_control.follower.check()
    assert chosen(plugin)["music_volume"] == 20
    assert not wait_until(lambda: len(ffmpeg.commands) > 3, timeout=0.5)

    # a change saved on the plugin's own page while following: nothing sent changes
    assert api.put("/api/stream", json={"cols": 1, "rows": 1, "cells": [{"camera": "1:Bed"}]}).status_code == 200
    assert not wait_until(lambda: len(ffmpeg.commands) > 3, timeout=0.5)

    # let go: back to the plugin's own layout (as saved on its page meanwhile)
    controlled.design = None
    stream_control.follower.check()
    assert wait_until(lambda: len(ffmpeg.commands) == 4)
    assert pictures_of(ffmpeg.commands[3]) == 1 and "1:Bed" in chosen(plugin)["cameras"]

    r = api.post("/api/stream-control/stop")
    assert r.status_code == 200 and r.json()["live"] is False


def test_the_status_start_and_stop_routes(api, ffmpeg, controlled, plugin):
    controlled.design = design(cells=WORDS)
    r = api.get("/api/stream-control")
    assert r.json() == {"live": False, "following": False, "error": None, "watch_url": None}

    # no stream key yet: why not, in plain words
    r = api.post("/api/stream-control/start")
    assert r.status_code == 422 and "stream key" in r.json()["detail"]
    assert r.json()["detail"] and api.get("/api/stream-control").json()["following"] is True  # (asked on the way)

    api.put("/api/stream", json={"stream_key": KEY, "channel": "twitch.tv/PrintFarm"})
    r = api.post("/api/stream-control/start")
    assert r.status_code == 200, r.text
    assert r.json() == {"live": True, "following": True, "error": None, "watch_url": "https://www.twitch.tv/printfarm"}
    assert wait_until(lambda: len(ffmpeg.commands) == 1)
    assert pictures_of(ffmpeg.commands[0]) == 1
    assert store.store().get("live_wanted") == "1"

    r = api.post("/api/stream-control/stop")
    assert r.json()["live"] is False and store.store().get("live_wanted") is None


def downloads(farmhand) -> list[str]:
    """The files the plugin asked Farmhand for."""
    return [c for c in farmhand.calls if c.startswith("/plugin-api/v1/stream/") and c != "/plugin-api/v1/stream/design"]


def test_only_files_missing_or_changed_are_fetched(controlled, plugin):
    stream_control.follower.check()
    assert len(downloads(controlled)) == 3

    # saved again in Stream control, its files as they were: nothing fetched again
    controlled.calls.clear()
    controlled.design = design(2, border_color="#FF0000")
    stream_control.follower.check()
    assert stream_control.follower.design()["revision"] == 2 and downloads(controlled) == []

    # one picture replaced under its own name (its stamp changed): just that one
    controlled.files["pictures/logo.png"] = b"new logo"
    controlled.media = {**controlled.media, "stamps": {**controlled.media["stamps"], "images/logo.png": "8-2"}}
    stream_control.follower.check()
    assert downloads(controlled) == ["/plugin-api/v1/stream/pictures/logo.png"]
    assert stream_media.sent_picture_path(plugin, "logo.png").read_bytes() == b"new logo"

    # one gone from the copy (deleted by hand, say): fetched again
    controlled.calls.clear()
    stream_media.sent_picture_path(plugin, "logo.png").unlink()
    controlled.design = design(3)
    stream_control.follower.check()
    assert downloads(controlled) == ["/plugin-api/v1/stream/pictures/logo.png"]


def test_farmhand_asking_to_slow_down_is_waited_out(controlled, plugin, monkeypatch):
    monkeypatch.setattr(stream_control, "BUSY_WAIT_MOST", 0.01)
    controlled.files_busy_for = 3
    stream_control.follower.check()
    assert stream_control.follower.error() is None
    assert stream_media.sent_picture_path(plugin, "logo.png").read_bytes() == b"logo"
    assert [p.name for p in stream_media.sent_track_paths(plugin)] == ["beat.mp3"]


def test_files_that_cant_be_copied_are_said_in_a_few_words_and_tried_again(controlled, plugin):
    many = [f"sponsor {i}.png" for i in range(10)]
    controlled.media = {**controlled.media, "images": ["logo.png", *many]}
    stream_control.follower.check()
    said = stream_control.follower.error()
    assert said.startswith("10 of Stream control's files couldn't be copied from Farmhand (sponsor 0.png, sponsor 1.png …)")
    assert "sponsor 2.png" not in said and len(said) < 200
    assert stream_control.follower.following()  # (the design is followed all the same)

    # the next ask fetches only what's still missing
    controlled.calls.clear()
    controlled.files.update({f"pictures/{n}": b"x" for n in many})
    stream_control.follower.check()
    assert stream_control.follower.error() is None
    assert sorted(downloads(controlled)) == sorted(f"/plugin-api/v1/stream/pictures/sponsor%20{i}.png" for i in range(10))
    controlled.calls.clear()
    stream_control.follower.check()
    assert downloads(controlled) == []


def test_the_plugins_own_switch_is_set_aside_while_following(api, ffmpeg, controlled, plugin):
    controlled.design = design(cells=WORDS)
    api.put("/api/stream", json={"stream_key": KEY, "enabled": False})
    stream_control.follower.check()
    r = api.post("/api/stream-control/start")
    assert r.status_code == 200, r.text
    assert r.json()["live"] is True
    controlled.design = None  # let go: the plugin's own switch again (off: stopped as a switch turned off is)
    stream_control.follower.check()
    assert chosen(plugin)["enabled"] is False
    assert api.get("/api/stream-control").json()["live"] is False


def test_copying_runs_on_its_own_and_never_holds_up_the_asking(api, controlled, plugin, monkeypatch):
    """On CT 202 copying fifty tracks held the asking up for a quarter of an hour, so "Couldn't ask Farmhand" stayed on
    screen long after Farmhand answered. Now the copier copies on its own: the design is followed at once, the asking
    goes on (its note gone on the next good answer), and how far the copying has got is shown apart from what's wrong."""
    import threading

    follower = stream_control.follower
    real = follower._copy_media
    let_go, started = threading.Event(), threading.Event()

    def slow(media, progress=None):  # (a long round: one file done, then held until let go)
        progress(1, 3)
        started.set()
        let_go.wait(10)
        return real(media, progress)

    monkeypatch.setattr(follower, "_copy_media", slow)
    follower.copy_in_background()
    try:
        follower.check()  # (returns at once: the copier copies)
        assert follower.following() and wait_until(started.is_set, timeout=3)
        assert follower.copying() == "Copying Stream control's pictures and music from Farmhand: 1 of 3 files"
        assert api.get("/api/stream").json()["stream_control"]["copying"] == follower.copying()

        controlled.down = True  # Farmhand away for a moment, while the copying goes on
        follower.check()
        assert "Couldn't ask Farmhand" in follower.error()
        controlled.down = False
        follower.check()  # (answered at once, the copying still under way)
        assert follower.error() is None and follower.copying() is not None

        controlled.design = design(2)  # a new revision saved meanwhile: followed at once
        follower.check()
        assert follower.design()["revision"] == 2

        let_go.set()
        assert wait_until(lambda: follower.copying() is None and not downloads_missing(controlled), timeout=5)
        assert follower.error() is None
        assert (config.settings.data_dir / stream_control.MEDIA_DIR / "images" / "logo.png").is_file()
    finally:
        let_go.set()
        follower.stop()
        follower._background = False


def downloads_missing(farmhand) -> bool:
    """Not every file the design names has been asked for yet."""
    return not downloads(farmhand)


def test_a_stream_folder_that_couldnt_be_read_is_read_again_by_itself(plugin, monkeypatch):
    """Started while the NAS was away, the stream folder was read as empty (with why). That isn't kept: after
    FAILED_FOR it's read again, so the music and pictures come back without a Scan (and at once with one)."""
    now = [1000.0]
    monkeypatch.setattr(stream_media, "_clock", lambda: now[0])
    media = Path(config.settings.media_dir)
    away = media.with_name("media-away")
    media.rename(away)
    first = stream_media.media(plugin)
    assert first["error"] and first["music"] == []

    away.rename(media)
    (media / "music").mkdir(parents=True, exist_ok=True)
    (media / "music" / "beat.mp3").write_bytes(b"ID3")
    assert stream_media.media(plugin)["music"] == []  # (not read on every look)
    now[0] += stream_media.FAILED_FOR + 1
    again = stream_media.media(plugin)
    assert again["error"] is None and again["music"] == ["beat.mp3"]

    (media / "music" / "drums.mp3").write_bytes(b"ID3")
    now[0] += stream_media.FAILED_FOR + 1
    assert stream_media.media(plugin)["music"] == ["beat.mp3"]  # a folder read well is kept until Scan
    assert stream_media.media(plugin, scan=True)["music"] == ["beat.mp3", "drums.mp3"]
