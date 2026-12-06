"""
The Stream plugin's cameras: from the plugin API (remembered for when Farmhand is down), each read by its own feeder,
the picture fed from steady pipes ("Camera down" squares), and the preview's pictures before going live.
"""
from __future__ import annotations

import importlib

import pytest

from streamer import farm
from streamer.live_stream import camera_decoding, down_square, feeders, pacing, procs, raw_frames
from streamer.live_stream import pump as pumps

# (the module itself: the package's own `sources` is the function of that name)
sources_module = importlib.import_module("streamer.live_stream.sources")

from .conftest import wait_until
from .fake_ffmpeg import jpeg

pytestmark = pytest.mark.usefixtures("stream_fresh")


# ------------------------------------------------------------------ cameras, from the plugin API


def test_cameras_come_from_farmhand_and_are_remembered_for_when_it_is_down(plugin, farmhand):
    known, error = farm.cameras(plugin)
    assert error is None and known["1"]["cameras"][0]["name"] == "Bed"
    srcs = sources_module.sources(plugin, ["1:Bed", "2:Camera"], known)
    assert srcs[0].label == "VT 1190" and srcs[0].input_args[-1] == "http://10.0.6.21/webcam/?action=stream"
    assert srcs[1].label == "Core One · Camera"  # (two cameras: named)
    with pytest.raises(ValueError, match="WebRTC"):
        sources_module.sources(plugin, ["2:Nozzle"], known)
    with pytest.raises(ValueError, match="gone"):
        sources_module.sources(plugin, ["9:Bed"], known)

    # a printer that's off: its cameras as last heard
    farmhand.cameras[1] = {"printer_id": 1, "printer_name": "VT 1190", "error": "Moonraker didn't answer.", "cameras": []}
    known, _ = farm.cameras(plugin)
    assert sources_module.sources(plugin, ["1:Bed"], known)[0].input_args[-1].startswith("http://10.0.6.21")
    # Farmhand down: everything as last heard
    farmhand.down = True
    known, error = farm.cameras(plugin)
    assert error and "Can't reach Farmhand" in error
    assert sources_module.sources(plugin, ["2:Camera"], known)[0].input_args


def test_a_camera_never_heard_of_whose_printer_is_off_is_a_down_square(plugin, farmhand):
    farmhand.cameras[1] = {"printer_id": 1, "printer_name": "VT 1190", "error": "Moonraker didn't answer.", "cameras": []}
    known, _ = farm.cameras(plugin)
    src = sources_module.sources(plugin, ["1:Bed"], known)[0]
    assert src.input_args == [] and src.name == "VT 1190"


# ------------------------------------------------------------------ feeders and pumps


def test_a_camera_is_fitted_in_the_streams_size_at_its_own_shape():
    assert feeders.fit("4:3", 1280, 720) == (960, 720) and feeders.fit("16:9", 1280, 720) == (1280, 720)
    assert feeders.fit("16:9", 1280, 720, turned=True) == (404, 720)


def test_the_camera_down_square_is_drawn_at_the_cameras_size():
    frame = down_square.down_frame((320, 240), "#112233", "/no/such/font.ttf", "#FFFFFF", "VT 1190")
    assert len(frame) == raw_frames.frame_bytes((320, 240))  # (a raw frame, as the cameras' own)
    downs = down_square.DownFrames("#112233", "/no/such/font.ttf", "#FFFFFF", "VT 1190")
    assert downs.at((64, 48)) is downs.at((64, 48))


def test_a_feeder_keeps_the_latest_frame_and_says_when_its_camera_is_down(ffmpeg, monkeypatch):
    monkeypatch.setattr(feeders, "DOWN_AFTER", 0.3)
    monkeypatch.setattr(feeders, "RETRY_FIRST", 0.1)
    monkeypatch.setattr(feeders, "RETRY_MOST", 0.2)
    url = "http://10.0.6.21/webcam/?action=stream"
    f = feeders.Feeder("ffmpeg", "1:Bed", ["-f", "mpjpeg", "-i", url], ["transpose=1"], (1280, 720), ffmpeg, aspect="4:3").start()
    try:
        assert wait_until(lambda: f.state()["state"] == "live")
        assert "transpose=1" in ffmpeg.feeders[0][ffmpeg.feeders[0].index("-vf") + 1]
        assert f.guess == (540, 720)  # (4:3, turned on its side)
        ffmpeg.down.add(url)
        assert wait_until(lambda: f.state()["state"] == "down")
        assert f.latest()[0] is None and f.latest()[1] == f.box  # (its size, for its "Camera down" square)
        tries = len(ffmpeg.feeders)
        assert wait_until(lambda: len(ffmpeg.feeders) > tries + 1)  # started again, and again
        ffmpeg.down.discard(url)
        assert wait_until(lambda: f.state()["state"] == "live")  # back by itself
    finally:
        f.stop()


def test_a_camera_sending_fewer_new_pictures_than_the_stream_is_called_slow(ffmpeg, monkeypatch):
    monkeypatch.setattr(feeders, "RATE_WINDOW", 1)
    monkeypatch.setattr(feeders, "SLOW_FPS", 14.0)
    fast, slow = "http://10.0.6.21/webcam/?action=stream", "rtsp://10.0.6.33:8554/chamber"
    ffmpeg.repeat[slow] = 8  # (a new picture every 8th frame: about 6 a second, the rest repeats)
    a = feeders.Feeder("ffmpeg", "1:Bed", ["-i", fast], [], (1280, 720), ffmpeg).start()
    b = feeders.Feeder("ffmpeg", "2:Chamber", ["-i", slow], [], (1280, 720), ffmpeg).start()
    try:
        assert wait_until(lambda: a.state()["state"] == "live")
        assert a.state()["fps"] is None and a.state()["slow"] is False  # (not known until a whole window has passed)
        assert wait_until(lambda: a.state()["fps"] is not None and b.state()["fps"] is not None, 3)
        assert a.state()["slow"] is False and a.state()["fps"] >= 14
        assert b.state()["slow"] is True and 0 < b.state()["fps"] < 14
    finally:
        a.stop()
        b.stop()


def test_a_feeder_puts_out_each_picture_the_camera_sends_once():
    args = feeders.raw_feeder_command("ffmpeg", ["-i", "rtsp://10.0.6.33:8554/chamber"], ["hflip"], (1280, 720), gpu=False)
    chain = args[args.index("-vf") + 1]
    # (ffmpeg's fps filter would repeat or drop them on a 1/15 s grid; thinning by time would drop one of two that come
    # a millisecond apart, as a Pi's go2rtc camera hands them over)
    assert chain.startswith("hflip,scale=") and "fps=" not in chain and "select=" not in chain
    assert args[args.index("-fps_mode") + 1] == "passthrough" and "-r" not in args
    # (each stamped with its count: two that came at the same moment would otherwise share a stamp, and ffmpeg would
    # throw the second away)
    assert chain.endswith(",settb=1/1000,setpts=N") and args[args.index("-enc_time_base") + 1] == "1/1000"


def test_a_camera_read_on_the_processor_is_handed_over_as_raw_frames_never_as_jpegs(ffmpeg):
    """FARMHAND_STREAM_CAMERAS=cpu: the camera unpacked, turned and fitted on the processor, and put out as raw frames
    (YUV4MPEG) for the picture's raw pipe, as the card's are: nothing made into JPEGs, nor unpacked from them again."""
    url = "rtsp://10.0.6.33:8554/chamber"
    f = feeders.Feeder("ffmpeg", "4:Chamber", ["-rtsp_transport", "tcp", "-i", url], ["hflip"], (1280, 720), ffmpeg,
                       aspect="16:9", decoding=camera_decoding.CPU)
    args = f._command()
    chain = args[args.index("-vf") + 1].split(",")
    assert "-hwaccel" not in args and not any("cuda" in a or "hwdownload" in a for a in args + chain)
    assert chain[:4] == ["hflip", "scale=1280:720:force_original_aspect_ratio=decrease", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                         "format=yuv420p"]
    assert args[-5:] == ["-pix_fmt", "yuv420p", "-f", "yuv4mpegpipe", "pipe:1"]
    assert "mjpeg" not in args and "image2pipe" not in args and "-q:v" not in args
    assert not f.wants_card and not f.on_card  # (nothing to fall back from)
    # the picture reads its pipe as raw frames of its size
    downs = down_square.DownFrames("#000000", "/no/font.ttf", "#FFFFFF", "VT 1190")
    pump = pumps.Pump([(f, downs)], ["/p"])
    assert pump.sizes == [(1280, 720)]
    assert pump.input_args(0) == raw_frames.input_args("/p", (1280, 720))
    f.start()
    try:  # its frames come as the card's do: one raw frame each, the size its first line said
        assert wait_until(lambda: f.state()["state"] == "live")
        assert "decoding" not in f.state()  # (the page's "the card couldn't" is only for a camera that tried it)
        frame, _, size = f.next_after(None)
        assert size == f.box == (1280, 720) and len(frame) == raw_frames.frame_bytes(size)
        preview = f.picture()
        assert preview[:2] == b"\xff\xd8"  # (the page's preview: a JPEG made from the raw frame)
    finally:
        f.stop()


def _writes(feeder, comes, ticks):
    """What a writer takes at each of `ticks` steps, with `comes[i]` pictures arriving just before step i."""
    downs = down_square.DownFrames("#000000", "/no/font.ttf", "#FFFFFF", "VT 1190")
    pump, last, out = pumps.Pump([], []), None, []
    for i in range(ticks):
        for _ in range(comes[i] if i < len(comes) else 0):
            feeder.picture += 1
            feeder._keep(jpeg((feeder.picture % 256, 0, 0)) + feeder.picture.to_bytes(4, "big"))
        frame, last = pump.frame_for(feeder, downs, last)
        out.append(last)
    return out


def _feeder():
    f = feeders.Feeder("ffmpeg", "4:Chamber", ["-i", "rtsp://10.0.6.33:8554/chamber"], [], (1280, 720), None)
    f.picture = 0
    return f


def test_a_camera_at_the_streams_rate_has_every_picture_shown_once_however_unevenly_they_come():
    """A Pi's camera at 15 a second hands its pictures over 60 to 80 ms apart: some steps get two, the next none.
    Taking the latest would lose one and show another twice; taking the next shows them all, in order."""
    comes = [1, 1, 2, 0, 1, 2, 0, 1, 1, 2, 0, 0, 2, 1, 1]  # 15 pictures in 15 steps, unevenly
    shown = _writes(_feeder(), comes, len(comes))
    # (the latest at each step would be 1, 2, 4, 4, 5, 7, 7, 8, 9, 11, 11, 11, 13, 14, 15: five lost, five twice)
    assert shown == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 11, 12, 13, 14]  # (one twice: two steps running got none)


def test_a_faster_camera_has_its_oldest_let_go_and_a_slower_one_its_last_repeated():
    fast = _writes(_feeder(), [2] * 20, 20)  # 30 a second (Prusa's Buddy3D camera sends about 25)
    assert fast[-1] >= 40 - feeders.KEPT_FRAMES  # (kept up: never more than KEPT_FRAMES behind)
    slow = _writes(_feeder(), [1, 0] * 10, 20)  # 7.5 a second
    assert slow == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10]


def test_two_pictures_reading_one_camera_each_get_every_picture():
    """While one layout hands over to the next, two picture ffmpegs read the same feeders: neither takes pictures from
    the other."""
    f = _feeder()
    downs = down_square.DownFrames("#000000", "/no/font.ttf", "#FFFFFF", "VT 1190")
    pump, a, b, seen_a, seen_b = pumps.Pump([], []), None, None, [], []
    for i in range(1, 6):
        f._keep(jpeg((i, 0, 0)) + bytes([i]))
        _, a = pump.frame_for(f, downs, a)
        _, b = pump.frame_for(f, downs, b)
        seen_a.append(a)
        seen_b.append(b)
    assert seen_a == seen_b == [1, 2, 3, 4, 5]


def test_a_pump_writes_the_latest_frame_or_camera_down_steadily(ffmpeg, tmp_path, monkeypatch):
    monkeypatch.setattr(feeders, "DOWN_AFTER", 0.3)
    f = feeders.Feeder("ffmpeg", "1:Bed", [], [], (1280, 720), ffmpeg, aspect="16:9")  # no address: always down
    downs = down_square.DownFrames("#000000", "/no/font.ttf", "#FFFFFF", "VT 1190")
    pump = pumps.Pump([(f, downs)], [str(tmp_path / "cam.yuv")])
    assert len(pump.frame_for(f, downs, None, pump.sizes[0])[0]) == raw_frames.frame_bytes((1280, 720))
    pump.start()
    try:
        assert wait_until(lambda: (tmp_path / "cam.yuv").stat().st_size > 3 * len(downs.at((1280, 720))))
    finally:
        pump.stop()


def test_time_a_writer_was_held_up_is_made_up_once_its_reader_is_reading():
    step, slept = 1 / 15, []
    reading = int(pacing.STEADY_AFTER / step) + 1  # steps written: its reader has been reading
    # early: wait for it
    assert pacing.pace(10.0, reading, step, 9.9, slept.append) == 10.0 and slept == [pytest.approx(0.1)]
    # reading, then held up 5 s: carry on from where it was (no waiting) until caught up
    assert pacing.pace(10.0, reading, step, 15.0, slept.append) == 10.0 and len(slept) == 1
    # held up before it was reading (a new picture opening its inputs): that time is let go
    assert pacing.pace(10.0, 3, step, 15.0, slept.append) == 15.0
    # a moment behind before then is still made up
    assert pacing.pace(10.0, 3, step, 10.5, slept.append) == 10.0
    # held up for longer than is ever made up: a real gap
    assert pacing.pace(10.0, reading, step, 10.0 + pacing.CATCH_UP_MOST + 1, slept.append) == pytest.approx(131.0)


# ------------------------------------------------------------------ the preview before going live


def test_a_camera_without_a_working_snapshot_is_previewed_from_its_video(api, plugin, farmhand, monkeypatch):
    """An RTSP camera has no snapshot address, and one moved to go2rtc can keep a snapshot address that answers 502:
    before going live, the preview takes a frame from its video instead, kept a few seconds so the page's asks (twice a
    second) don't each open a connection to the camera."""
    import streamer.page_routes as app_module

    taken = []

    def take(args):
        taken.append(args)
        return jpeg()

    monkeypatch.setattr(procs, "ffmpeg_path", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(app_module, "take_frame", take)
    monkeypatch.setattr(app_module, "_frames", {})
    farmhand.cameras[1]["cameras"][0]["snapshot_url"] = "http://127.0.0.1:9/webcam/?action=snapshot"  # (nothing there)
    farm.cameras(plugin)

    r = api.get("/api/cameras/1/Bed/picture")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content == jpeg()
    assert taken[0][taken[0].index("-i") + 1] == "http://10.0.6.21/webcam/?action=stream" and "-frames:v" in taken[0]
    assert api.get("/api/cameras/1/Bed/picture").status_code == 200 and len(taken) == 1  # the same frame, kept

    monkeypatch.setattr(app_module, "VIDEO_FRAME_SECONDS", 0)
    def fails(args):
        raise RuntimeError("Connection refused")
    monkeypatch.setattr(app_module, "take_frame", fails)
    r = api.get("/api/cameras/1/Bed/picture")
    assert r.status_code == 502 and "Connection refused" in r.json()["detail"]
    assert api.get("/api/cameras/2/Nobody/picture").status_code == 404  # (two cameras: no guessing which)
    assert api.get("/api/cameras/1/Front/picture").status_code == 502  # a printer's only camera, renamed: followed


def test_preview_pictures_come_turned_as_the_stream_turns_them(api, plugin, farmhand, monkeypatch):
    """The page shows each picture as it comes (a feeder's frame is turned already), so a snapshot or a frame taken
    from the video is turned here the way Mainsail shows the camera: never twice, never not at all."""
    import io as _io

    from PIL import Image

    import streamer.page_routes as app_module

    # a picture red on its left half and blue on its right: flipped both ways, the blue is on the left
    im = Image.new("RGB", (40, 20), (220, 0, 0))
    im.paste((0, 0, 220), (20, 0, 40, 20))
    raw = _io.BytesIO()
    im.save(raw, "JPEG")
    out = Image.open(_io.BytesIO(app_module.turned(raw.getvalue(), ["hflip", "vflip"])))
    assert out.size == (40, 20) and out.getpixel((5, 10))[2] > 150 and out.getpixel((35, 10))[0] > 150
    assert Image.open(_io.BytesIO(app_module.turned(raw.getvalue(), ["transpose=1"]))).size == (20, 40)
    assert app_module.turned(raw.getvalue(), []) == raw.getvalue()
    assert app_module.turned(b"not a picture", ["hflip"]) == b"not a picture"

    taken = []
    monkeypatch.setattr(procs, "ffmpeg_path", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(app_module, "take_frame", lambda args: taken.append(args) or jpeg())
    monkeypatch.setattr(app_module, "_frames", {})
    farmhand.cameras[1]["cameras"][0]["ffmpeg_filters"] = ["hflip", "vflip"]
    farm.cameras(plugin)
    assert api.get("/api/cameras/1/Bed/picture").status_code == 200
    assert taken[0][taken[0].index("-vf") + 1] == "hflip,vflip"
