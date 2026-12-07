"""
The ffmpeg command that makes the picture: the squares laid out (a card's square is cards.py's, the words on the
cameras words.py's), taking turns, the sound (the music, or silence), and how it's compressed (encoders.py) and where
it's sent.
"""
from __future__ import annotations

import math
import os

from dataclasses import dataclass

from .constants import DEFAULT_BACKGROUND, DEFAULT_BORDER, DEFAULT_RESOLUTION, FPS, HEIGHT, WIDTH
from . import music, slides
from .cards import card_square
from .choices import auto_grid
from .encoders import compress_args
from .frame import Frame
from .sources import Source
from .words import camera_words, filter_path, full_words, placed_words

TURNS_FOR = 24 * 3600  # the timetable of turns covers a day; ffmpeg then ends and is started again at once
# Frames ffmpeg holds for each camera's pipe before it stops reading it (pump.py). The picture goes at the pace of its
# latest camera, so every other camera's queue fills up: a camera this many frames behind the latest, and as many raw
# frames (1.38 MB at 720p) held for it. Small: under 0.3 s behind and about 5.5 MB a camera; a camera's pump simply
# waits while it's full. (64 was about 4 s behind and about 88 MB a camera.)
CAMERA_QUEUE = 4
MUSIC_QUEUE = 64


def grid(n: int, width: int = WIDTH, height: int = HEIGHT) -> tuple[int, int, int, int]:
    """(columns, rows, square width, square height) of the near-square grid for n squares, sizes even."""
    cols, rows = auto_grid(n)
    return cols, rows, (width // cols) // 2 * 2, (height // rows) // 2 * 2


def windows(n: int, seconds_all: int, seconds_each: int) -> tuple[int, list[tuple[int, int]]]:
    """
    Taking turns: (the whole round in seconds, each camera's [from, to) within it). All the cameras come first, for
    seconds_all, then each camera on its own for seconds_each. With seconds_all 0 the first camera's turn starts it.
    """
    period = seconds_all + n * seconds_each
    return period, [(seconds_all + i * seconds_each, seconds_all + (i + 1) * seconds_each) for i in range(n)]


def timetable(n: int, seconds_all: int, seconds_each: int, horizon: int = TURNS_FOR, clock: float = 0) -> str:
    """
    Taking turns, as ffmpeg's sendcmd reads it: at each turn, which view (0: all the cameras, 1: one on its own) and
    which camera. Covers `horizon` seconds of stream. `clock`: the time of day (seconds) the stream starts at: the
    rounds are counted from midnight 1970, as the page counts them, so the stream starts on the turn the page shows.
    """
    period, turns = windows(n, seconds_all, seconds_each)
    phase = round(clock % period, 3)
    events = ([(0, "streamselect@view map 0;")] if seconds_all else []) + [
        (start, f"{'streamselect@view map 1, ' if seconds_all else ''}streamselect@pick map {i};") for i, (start, _) in enumerate(turns)]
    lines = []
    if phase:  # partway through a round: the turn already under way, at once
        lines.append(f"0 {max((e for e in events if e[0] <= phase), key=lambda e: e[0])[1]}")
    for r in range(math.ceil((horizon + phase) / period) + 1):
        for start, cmd in events:
            at = round(r * period + start - phase, 3)
            if (0 < at or (at == 0 and not phase)) and at < horizon:
                lines.append(f"{at:g} {cmd}")
    return "\n".join(lines) + "\n"


@dataclass
class Look:
    """
    How the picture is put together.

    cells: the grid's squares row by row, cols x rows of them (None: the cameras, in a grid just big enough), each one of
      ("camera", its place in srcs[, its square's own choices (_camera_cell), or just its background colour]),
      ("card", {background, pictures: [files] (none, one picture, or a slideshow's), seconds, words: its words' file
      | None, picture_words: {place in the slideshow: {words, text_box}}, color, font, band, picture_box,
      picture_boxes, text_box}), or None (empty).
    status_files: the words under each camera, a file per camera (None: no words).
    cycle: taking turns, (seconds on the whole grid, on each camera) (None: the grid all the time); turns_file: its
      timetable (timetable()).
    music: the sound comes in on stdin, raw, as Farmhand's music player feeds it (music.Player: the music, or silence)
      (False: a silent sound track of ffmpeg's own).
    relay_offset: the picture goes to the relay instead of straight to `url` (relay.py): MPEG-TS on stdout, its times
      counted from this many seconds (the stream's age when this ffmpeg starts), so they carry on across a hand-over.
    """

    status_files: list[str] | None = None
    cycle: tuple[int, int] | None = None
    turns_file: str | None = None
    resolution: str = DEFAULT_RESOLUTION  # one of RESOLUTIONS
    border_color: str = DEFAULT_BORDER  # round each square
    background: str = DEFAULT_BACKGROUND  # the stream's colour, behind everything
    clock: float = 0  # the time of day (seconds since 1970) at the stream's start: slideshows and turns count from it
    encoder: str = "cpu"  # "cpu" (libx264) or "nvenc" (an NVIDIA card's own encoder; see encoders.encoder)
    font: str | None = None  # the stream's words, unless a square has its own (None: DEFAULT_FONT)
    color: str | None = None  # (None: DEFAULT_TEXT_COLOR)
    cols: int | None = None
    rows: int | None = None
    cells: list | None = None
    music: bool = False
    relay_offset: float | None = None
    lists_dir: str | None = None  # where the slideshows' lists are written (None: beside their screens)


def command(ffmpeg: str, srcs: list[Source], url: str, look: Look | None = None) -> list[str]:
    """
    The whole ffmpeg command: the grid's squares laid out, each camera turned as Mainsail shows it and fitted into its
    square with the printer and its print written along its foot; each card its colour, its picture (or slideshow,
    each picture over the first in its own seconds) fitted over it and its words over that; an empty square the stream's
    background colour; every square with a border round it; the sound (Farmhand's music player's, or a silent sound
    track: Twitch wants sound); sent as FLV to `url`.

    Taking turns works the way Monitor's enlarging does: only the camera on screen is made full size. Every camera's
    picture goes to a switch (streamselect "pick") that lets through only the one whose turn it is, and only that one
    is enlarged; a second switch ("view") chooses between it and the grid. The timetable (look.turns_file, see
    timetable()) moves both switches. It covers a day, so the command then ends (-t) and the stream starts it again.
    """
    look = look or Look()
    n = len(srcs)
    if look.cells is None:
        cols, rows = auto_grid(n)
        cells = [("camera", i) for i in range(n)] + [None] * (cols * rows - n)
    else:
        cols, rows, cells = look.cols, look.rows, list(look.cells)
    cycle = look.cycle if n > 1 else None
    need_grid = cycle is None or cycle[0] > 0
    frame = Frame.of(look.resolution, cols, rows, look.background, look.border_color)

    inputs = _Inputs(ffmpeg, srcs, look)
    own = _cameras_own(cells, look)
    stream_words = _stream_words(look)
    parts = []
    for i, s in enumerate(srcs):  # each camera turned, then to the grid, to taking turns, or both
        base = ",".join([*s.turn, "setpts=PTS-STARTPTS", f"fps={FPS}", "setsar=1"])
        outs = ([f"[g{i}]"] if need_grid else []) + ([f"[s{i}]"] if cycle else [])
        parts.append(f"[{i}:v]{base}" + (f",split=2{''.join(outs)}" if len(outs) == 2 else outs[0]))
    if need_grid:
        parts += _grid_parts(cells, cols, frame, look, inputs, lambda i: own.get(i, stream_words))
    video = "[grid]"
    if cycle is not None:
        parts += _turns(n, need_grid, frame, look.status_files, lambda i: own.get(i, stream_words), look.font, look.color)
        video = "[turns]"
    if look.turns_file:  # the timetable moves the switches of taking turns
        parts.append(f"{video}sendcmd=f={filter_path(look.turns_file)}[timed]")
        video = "[timed]"
    args = inputs.args + ["-filter_complex", ";".join(parts), "-map", video, "-map", f"{n}:a"]
    return args + _output_args(look, frame.kbps, bool(inputs.lists), url)


class _Inputs:
    """The command's inputs, in order: the cameras, the sound (Farmhand's music player's, fed as it plays, or
    silence), then each picture a card shows (read once a second) and each slideshow (one input each, its list
    covering a day), numbered as they're added. `args`: the command so far."""

    def __init__(self, ffmpeg: str, srcs: list[Source], look: Look):
        self.look = look
        self.args = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin"]
        for s in srcs:
            self.args += ["-thread_queue_size", str(CAMERA_QUEUE), *s.input_args]
        if look.music:  # fed as it plays: the music, or silence
            self.args += ["-thread_queue_size", str(MUSIC_QUEUE), *music.INPUT, "-i", "pipe:0"]
        else:
            self.args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        self.next = len(srcs) + 1  # the next input's number
        self.lists: list[str] = []  # the slideshows' lists (they cover a day: then the command ends and starts again)

    def picture(self, path: str) -> int:
        """A picture shown, as an input of its own read once a second: its number."""
        self.args.extend(["-loop", "1", "-framerate", "1", "-i", path])
        self.next += 1
        return self.next - 1

    def slideshow(self, frames: list, seconds: int) -> int:
        """A slideshow made ready (each screen one picture, `seconds` each), as one input: its number."""
        # (each in this picture's own folder: the screens may be shared with other layouts, their lists never are)
        path = slides.playlist(frames, seconds, self.look.clock,
                               os.path.join(self.look.lists_dir or os.path.dirname(frames[0]), f"list-{len(self.lists)}.txt"))
        self.args.extend(["-f", "concat", "-safe", "0", "-i", path])
        self.lists.append(path)
        self.next += 1
        return self.next - 1


def _grid_parts(cells: list, cols: int, frame: Frame, look: Look, inputs: _Inputs, words_of) -> list[str]:
    """The grid's squares, each ending in [c<n>] (a camera's, a card's, or an empty one the background colour, each
    with its border), then laid out into [grid]. `words_of(i)`: camera i's words."""
    parts = []
    for c, cell in enumerate(cells):
        if cell and cell[0] == "camera":
            parts.append(_camera_square(c, cell[1], words_of(cell[1]), frame, look.status_files, look.font, look.color))
        elif cell and cell[0] == "card":
            parts.append(card_square(c, cell[1], frame, inputs.picture, clock=look.clock, font=look.font, color=look.color,
                                     slideshow=inputs.slideshow))
        else:
            parts.append(f"{frame.plain()},{frame.border}[c{c}]")
    parts.append(_laid_out(len(cells), cols, frame))
    return parts


def _output_args(look: Look, kbps: int, slideshows: bool, url: str) -> list[str]:
    """How the picture is compressed and where it goes: to the relay as MPEG-TS (its times carried on from
    look.relay_offset), or as FLV to `url`; ended after a day when a timetable or a slideshow's list covers one."""
    args = compress_args(look.encoder, kbps)
    if look.turns_file or slideshows:  # the timetable and the slideshows' lists cover a day
        args += ["-t", str(TURNS_FOR)]
    if look.relay_offset is not None:
        args += ["-output_ts_offset", f"{look.relay_offset:.3f}", "-f", "mpegts", "pipe:1"]
    else:
        args += ["-f", "flv", url]
    return args


SENDER_IO_TIMEOUT = 15  # seconds the connection to Twitch may take nothing before the sender gives up (and is started again)


def sender_command(ffmpeg: str, url: str) -> list[str]:
    """The sender: the stream as the relay passes it on (MPEG-TS on stdin), played out at real time (-re: the delay's
    buffer is taken from the front at the pace it plays) and sent to `url` as it is (-c copy: no work of its own). A
    connection that silently stops taking anything (the network gone, no word from Twitch) ends it after
    SENDER_IO_TIMEOUT seconds (-rw_timeout), so it's started again rather than hanging for a quarter of an hour."""
    # (-dts_delta_threshold 0.2: a jump of over a fifth of a second in the times, where a picture ffmpeg stalled or was started
    # again, is taken as a break and closed up, so the buffer plays straight on instead of waiting out the jump)
    return [ffmpeg, "-hide_banner", "-loglevel", "warning", "-re", "-dts_delta_threshold", "0.2", "-f", "mpegts", "-i", "pipe:0",
            "-map", "0", "-c", "copy", "-bsf:a", "aac_adtstoasc", "-rw_timeout", str(SENDER_IO_TIMEOUT * 1_000_000),
            "-f", "flv", url]


def _stream_words(look: Look) -> dict:
    """The stream's own font and colour for the cameras' words, as a camera square's choices name them."""
    return {k: v for k, v in (("words_font", look.font), ("words_color", look.color)) if v}


def _cameras_own(cells: list, look: Look) -> dict[int, dict]:
    """Each camera's own square choices, by its place in srcs ("camera", place, its cell or just its colour (tests)),
    over the stream's words' font and colour."""
    own = {}
    for cell in cells or []:
        if cell and cell[0] == "camera" and len(cell) > 2 and cell[2]:
            own[cell[1]] = cell[2] if isinstance(cell[2], dict) else {"background": cell[2]}
    stream_words = _stream_words(look)
    return {i: {**stream_words, **{k: v for k, v in mine.items() if v is not None}} for i, mine in own.items()}


def _camera_square(c: int, i: int, mine: dict, frame: Frame, status_files: list[str] | None,
                   font: str | None = None, color: str | None = None) -> str:
    """Square c, camera i (from [g{i}]): fitted inside its border (so the border never covers its top and bottom, or
    its sides), its own colour round it, its words along its foot (sized to its square, 20 px in a quarter of a 720p
    picture, unless it has its own size), its pieces of text over it (mine["text_layers"], placed on the square as a
    card's are; `font`, `color`: the stream's, unless a piece has its own), its border."""
    tw, th, edge = frame.tw, frame.th, frame.edge
    colour = (mine.get("background") or "#" + frame.back).lstrip("#")
    iw, ih = (tw - 2 * edge) // 2 * 2, (th - 2 * edge) // 2 * 2
    chain = [f"scale={iw}:{ih}:force_original_aspect_ratio=decrease", f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:color=0x{colour}"]
    if status_files and mine.get("show_words", True):
        if mine.get("words_size"):
            size = max(frame.px(8), round(mine["words_size"] * th))
            chain.append(camera_words(status_files[i], size, size * 2 // 3 + edge, max(2, size // 3), size // 2 + edge, mine, (tw, th)))
        else:
            small = max(frame.px(11), min(th // 18, tw // 32))
            chain.append(camera_words(status_files[i], small, small * 2 // 3 + edge, frame.px(6), small // 2 + edge, mine, (tw, th)))
    chain += [placed_words(layer, tw, th, font, color, frame.px(10), frame.px(4)) for layer in mine.get("text_layers") or []]
    return f"[g{i}]{','.join(chain)},{frame.border}[c{c}]"


def _laid_out(count: int, cols: int, frame: Frame) -> str:
    """The squares [c0]... laid out in their grid and fitted to the stream: [grid]."""
    tiles = "".join(f"[c{c}]" for c in range(count))
    if count == 1:
        return f"{tiles}{frame.full_size}[grid]"
    layout = "|".join(f"{(c % cols) * frame.tw}_{(c // cols) * frame.th}" for c in range(count))
    return f"{tiles}xstack=inputs={count}:layout={layout}:fill=0x{frame.back},{frame.full_size}[grid]"


def _turns(n: int, need_grid: bool, frame: Frame, status_files: list[str] | None, own_of,
           font: str | None = None, color: str | None = None) -> list[str]:
    """Taking turns: each camera (from [s{i}]) with its words and its pieces of text written on its own picture, the
    switch that lets the one whose turn it is through, enlarged ([full]), and the switch between it and the grid: [turns]."""
    parts, picked = [], ""
    for i in range(n):
        mine = own_of(i)
        steps = [camera_words(status_files[i], **full_words(mine), own=mine)] if status_files and mine.get("show_words", True) else []
        steps += [placed_words(layer, font=font, color=color) for layer in mine.get("text_layers") or []]
        if not steps:
            picked += f"[s{i}]"
            continue
        parts.append(f"[s{i}]{','.join(steps)}[w{i}]")
        picked += f"[w{i}]"
    parts.append(f"{picked}streamselect@pick=inputs={n}:map=0,{frame.full_size}[full]")
    parts.append("[grid][full]streamselect@view=inputs=2:map=0[turns]" if need_grid else "[full]null[turns]")
    return parts
