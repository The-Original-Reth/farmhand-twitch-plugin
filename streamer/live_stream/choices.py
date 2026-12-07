"""
What's chosen for the stream (kept in the plugin's store), checked on the way in: where to, the grid and its squares, taking turns, the resolution, the colours, the music and the Twitch extras.
"""
from __future__ import annotations

import json
import math
import re

from ..store import Store

from .. import app_settings
from .fonts import DEFAULT_FONT, FONTS
from . import twitch_choices
from .constants import (CAMERA_KEY, COLOR, DEFAULT_BACKGROUND, DEFAULT_BORDER, DEFAULT_DESTINATION, DEFAULT_MUSIC_VOLUME,
                        DEFAULT_RESOLUTION, CHANNEL, DEFAULT_TEXT_COLOR, DELAY, DESTINATIONS, HOLDING_DEFAULTS,
                        HOLDING_TEXT_MAX, KEY_SHAPE, LAYOUTS, MAX_CAMERAS, MAX_SIDE, RESOLUTIONS, SAVED, SECONDS,
                        SETTINGS_KEY, STREAM_KEY_KEY)
from .squares import MAX_LAYERS, SLIDE_SECONDS, TEXT_MAX, _cell, _color, _named

# the stream's own colours, as a refusal names them
COLOURS = {"border_color": "the border's colour", "color": "the colour of the stream's words", "background": "the stream's background colour"}


def _seconds(raw: dict, name: str) -> int:
    least, most, default = SECONDS[name]
    v = raw.get(name)
    return v if isinstance(v, int) and not isinstance(v, bool) and least <= v <= most else default


def auto_grid(n: int) -> tuple[int, int]:
    """(columns, rows) of the smallest near-square grid that holds n squares (1x1 for none)."""
    cols = min(MAX_SIDE, max(1, math.ceil(math.sqrt(n))))
    return cols, min(MAX_SIDE, max(1, math.ceil(n / cols)))


def _holding(raw) -> dict:
    """The holding screen as kept (anything missing or not usable: its default). See HOLDING_DEFAULTS."""
    raw = raw if isinstance(raw, dict) else {}
    text = raw.get("text") if isinstance(raw.get("text"), str) else HOLDING_DEFAULTS["text"]
    return {
        "text": text[:HOLDING_TEXT_MAX],
        "image": _named(raw.get("image")),
        "background": _color(raw.get("background"), None),
        "color": _color(raw.get("color"), None),
        "font": raw.get("font") if raw.get("font") in FONTS else None,
    }


def _check_holding(sent, now: dict) -> dict:
    """The holding screen as sent (only what's sent changes; null colours and font: the stream's own), checked."""
    if not isinstance(sent, dict):
        raise ValueError("The holding screen's settings didn't come through.")
    out = dict(now)
    if "text" in sent:
        if not isinstance(sent["text"], str) or len(sent["text"].strip()) > HOLDING_TEXT_MAX:
            raise ValueError(f"The holding screen's words can be up to {HOLDING_TEXT_MAX} characters.")
        out["text"] = sent["text"].strip()
    if "image" in sent:
        if sent["image"] is not None and _named(sent["image"]) is None:
            raise ValueError("Choose one of the stream folder's pictures for the holding screen.")
        out["image"] = sent["image"]
    for name, what in (("background", "background"), ("color", "words' colour")):
        if name in sent:
            if sent[name] is not None and not (isinstance(sent[name], str) and COLOR.match(sent[name])):
                raise ValueError(f"Choose the holding screen's {what} with the colour picker (#RRGGBB).")
            out[name] = sent[name].upper() if sent[name] else None
    if "font" in sent:
        if sent["font"] is not None and sent["font"] not in FONTS:
            raise ValueError("Choose one of the fonts listed for the holding screen's words.")
        out["font"] = sent["font"]
    return out


def _volume(v) -> bool:
    return type(v) is int and 0 <= v <= 100


def _side(v) -> int | None:
    return v if type(v) is int and 1 <= v <= MAX_SIDE else None


def _saved(db: Store) -> dict:
    """The settings as kept, unchecked ({} when there are none, or they can't be read)."""
    try:
        raw = json.loads(app_settings.get(db, SETTINGS_KEY) or "{}")
    except ValueError:
        return {}
    return raw if isinstance(raw, dict) else {}


def settings(db: Store) -> dict:
    """
    {destination, cols, rows, cells: [one per square, row by row, see _cell], cameras (the
    cameras' keys in the grid, square by square), show_status, layout: "grid" | "cycle", seconds_all, seconds_each,
    resolution, border_color: "#RRGGBB", background: the stream's colour "#RRGGBB", font and color: the
    stream's words' (every square's and camera's unless it has its own), enabled: the Stream page's switch (off: nothing
    streams), music: the stream folder's music played, starting with the stream (on unless turned off; False: a silent
    sound track), music_volume (0 to 100), music_shuffle: each round in a new order (False: in name order), key_set,
    delay: seconds the stream is held before Twitch gets it (0 to 120), so a stall shorter than that never reaches it,
    twitch: the Twitch extras (twitch_choices.kept), twitch_extras_ready: whether they can all be turned on yet, twitch_ready: each one's, channel:
    the Twitch channel's name for the page's links, or None}.
    The key itself is never given. Settings from before the grid (a list of cameras) come back as the grid they made.
    These are the plugin's own (its page's); what the stream sends is chosen() (Stream control's design, while it's followed).
    """
    return _normalised(db, _saved(db))


# What Stream control's design (Farmhand's GET /stream/design) brings in, in place of the plugin's own: the picture,
# the music, the holding screen. Not the stream key, the channel or the Twitch extras (and the plugin's own on/off switch is
# set aside: while following, Stream control starts and stops the stream).
DESIGNED = ("cols", "rows", "cells", "show_status", "layout", "seconds_all", "seconds_each", "resolution", "border_color",
            "background", "font", "color", "music", "music_volume", "music_shuffle", "delay", "holding")
TITLE_MAX = 140  # Twitch's stream title


def chosen(db: Store) -> dict:
    """What the stream sends: settings(), with Stream control's design in place of the plugin's own layout while it's
    followed (stream_control.py), plus following (bool), title and description (Stream control's; None while not
    following). The plugin's own settings are never changed by it."""
    from .. import stream_control  # (not at the top: it imports the engine)

    design = stream_control.follower.design()
    if design is None:
        return {**settings(db), "following": False, "title": None, "description": None}
    raw = {**_saved(db), **{k: design[k] for k in DESIGNED if k in design}}
    raw.pop("cameras", None)
    out = _normalised(db, raw)
    title = design.get("title") if isinstance(design.get("title"), str) else ""
    description = design.get("description") if isinstance(design.get("description"), str) else ""
    # (the plugin's own on/off switch isn't shown while following: Stream control starts and stops it from Farmhand)
    return {**out, "enabled": True, "following": True, "title": title.strip()[:TITLE_MAX], "description": description}


def _normalised(db: Store, raw: dict) -> dict:
    """The settings as kept (see settings()), anything missing or unusable given its default."""
    destination = raw.get("destination") if raw.get("destination") in DESTINATIONS else DEFAULT_DESTINATION
    if isinstance(raw.get("cells"), list) and _side(raw.get("cols")) and _side(raw.get("rows")):
        cols, rows = raw["cols"], raw["rows"]
        cells = [_cell(c) for c in raw["cells"][: cols * rows]]
    else:  # before the grid: the cameras, in a grid just big enough
        old = [k for k in raw.get("cameras") or [] if isinstance(k, str) and CAMERA_KEY.match(k)][:MAX_CAMERAS]
        cols, rows = auto_grid(len(old))
        cells = [{"camera": k} for k in old]
    cells += [None] * (cols * rows - len(cells))
    return {
        "destination": destination,
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "cameras": [c["camera"] for c in cells if c and "camera" in c],
        "show_status": raw.get("show_status", True) is not False,
        "layout": raw.get("layout") if raw.get("layout") in LAYOUTS else "grid",
        "resolution": raw.get("resolution") if raw.get("resolution") in RESOLUTIONS else DEFAULT_RESOLUTION,
        "seconds_all": _seconds(raw, "seconds_all"),
        "seconds_each": _seconds(raw, "seconds_each"),
        "border_color": _color(raw.get("border_color"), DEFAULT_BORDER),
        "background": _color(raw.get("background"), DEFAULT_BACKGROUND),
        "enabled": raw.get("enabled") is not False,  # the Stream page's switch: off, nothing streams
        "font": raw.get("font") if raw.get("font") in FONTS else DEFAULT_FONT,
        "color": _color(raw.get("color"), DEFAULT_TEXT_COLOR),
        "music": raw.get("music") is not False,
        "music_volume": raw["music_volume"] if _volume(raw.get("music_volume")) else DEFAULT_MUSIC_VOLUME,
        "music_shuffle": raw.get("music_shuffle", True) is not False,
        "delay": raw["delay"] if type(raw.get("delay")) is int and DELAY[0] <= raw["delay"] <= DELAY[1] else DELAY[2],
        "twitch": twitch_choices.kept(raw.get("twitch")),
        "twitch_extras_ready": twitch_choices.EXTRAS_READY,
        "twitch_ready": dict(twitch_choices.READY),
        "channel": raw.get("channel") if isinstance(raw.get("channel"), str) and CHANNEL.match(raw["channel"]) else None,
        "holding": _holding(raw.get("holding")),
        "key_set": bool(app_settings.get(db, STREAM_KEY_KEY)),
    }


def check_cells(db: Store, cols, rows, cells) -> list[dict | None]:
    """
    The squares as sent, made sure of: one per square of a cols x rows grid, each camera once, a card's text that fits,
    pictures and slideshows by names a file can have, a picture or a slideshow but not both, seconds in range. (A
    picture or slideshow not in the stream folder (yet) is allowed: the square shows its colour until it's there.)
    """
    if _side(cols) is None or _side(rows) is None:
        raise ValueError(f"The grid can be 1 to {MAX_SIDE} squares across and 1 to {MAX_SIDE} down.")
    if not isinstance(cells, list) or len(cells) != cols * rows:
        raise ValueError(f"Say what's in each of the grid's {cols * rows} squares.")
    out, seen = [], set()
    for raw in cells:
        if raw is None:
            out.append(None)
            continue
        cell = _cell(raw)
        if cell is None:
            raise ValueError("A square can hold a camera, a colour, a picture or a slideshow with words over it, or nothing.")
        if "camera" in cell:
            if cell["camera"] in seen:
                raise ValueError("A camera can only be in one square.")
            seen.add(cell["camera"])
            layers = cell.get("layers") or []
            if len(layers) > MAX_LAYERS:
                raise ValueError(f"Up to {MAX_LAYERS} pieces of text can go on a camera; there are {len(layers)}.")
            for layer in layers:
                layer["text"] = layer["text"].strip()
                if len(layer["text"]) > TEXT_MAX:
                    raise ValueError(f"A piece of text on a camera can be up to {TEXT_MAX} characters; one has {len(layer['text'])}.")
        else:
            if raw.get("image") and raw.get("slideshow"):
                raise ValueError("A square shows a picture or a slideshow, not both.")
            for key in ("image", "slideshow"):
                if raw.get(key) and not cell[key]:
                    raise ValueError(f"That isn't a name a {'picture' if key == 'image' else 'slideshow'} can have.")
            cell["text"] = cell["text"].strip()
            if len(cell["text"]) > TEXT_MAX:
                raise ValueError(f"A square's text can be up to {TEXT_MAX} characters; this one has {len(cell['text'])}.")
            for name, cap in cell["captions"].items():
                cap["text"] = cap["text"].strip()
                if len(cap["text"]) > TEXT_MAX:
                    raise ValueError(f"The text on “{name}” can be up to {TEXT_MAX} characters; it has {len(cap['text'])}.")
            for where, layers in [("the square", cell["layers"]), *((f"“{n}”", ls) for n, ls in cell["slide_layers"].items())]:
                if len(layers) > MAX_LAYERS:
                    raise ValueError(f"Up to {MAX_LAYERS} more pictures and pieces of text can go on {where}; there are {len(layers)}.")
                for layer in layers:
                    if layer["type"] == "text":
                        layer["text"] = layer["text"].strip()
                        if len(layer["text"]) > TEXT_MAX:
                            raise ValueError(f"A piece of text on {where} can be up to {TEXT_MAX} characters; one has {len(layer['text'])}.")
            least, most, _ = SLIDE_SECONDS
            if raw.get("seconds") is not None and not (type(raw.get("seconds")) is int and least <= raw["seconds"] <= most):
                raise ValueError(f"A slideshow shows each picture for {least} to {most} seconds.")
        out.append(cell)
    return out


def save(db: Store, *, destination=None, chosen=None, show_status=None, stream_key=None, clear_key=False, layout=None,
         resolution=None, border_color=None, background=None, font=None, color=None, enabled=None, cols=None, rows=None, cells=None,
         seconds_all=None, seconds_each=None, music=None, music_volume=None, music_shuffle=None,
         delay=None, twitch=None, channel=None, holding=None) -> dict:
    """
    Change what's given (None: left as it is). The grid comes as cols, rows and cells together; or `chosen`, a list of
    cameras, which makes a grid just big enough for them, in that order. Anything that can't be
    used is refused with why.
    """
    now = settings(db)
    if destination is not None:
        if destination not in DESTINATIONS:
            raise ValueError("This plugin streams to Twitch only.")
        now["destination"] = destination
    _set_grid(db, now, cols, rows, cells, chosen)
    for name, value in (("border_color", border_color), ("color", color), ("background", background)):
        if value is not None:
            if not isinstance(value, str) or not COLOR.match(value):
                raise ValueError(f"Choose {COLOURS[name]} with the colour picker (#RRGGBB).")
            now[name] = value.upper()
    for name, value in (("show_status", show_status), ("enabled", enabled), ("music", music), ("music_shuffle", music_shuffle)):
        if value is not None:
            now[name] = bool(value)
    if twitch is not None:
        now["twitch"] = twitch_choices.checked(twitch, now["twitch"])
    if channel is not None:
        now["channel"] = channel_name(channel)
    if holding is not None:
        now["holding"] = _check_holding(holding, now["holding"])
    if delay is not None:
        if type(delay) is not int or not DELAY[0] <= delay <= DELAY[1]:
            raise ValueError(f"The stream's delay has to be from {DELAY[0]} to {DELAY[1]} seconds.")
        now["delay"] = delay
    if music_volume is not None:
        if not _volume(music_volume):
            raise ValueError("The music's volume has to be from 0 to 100%.")
        now["music_volume"] = music_volume
    if font is not None:
        if font not in FONTS:
            raise ValueError("Choose one of the fonts listed for the stream's words.")
        now["font"] = font
    if resolution is not None:
        if resolution not in RESOLUTIONS:
            raise ValueError("Choose 720p or 1080p.")
        now["resolution"] = resolution
    if layout is not None:
        if layout not in LAYOUTS:
            raise ValueError("Choose the whole grid, or taking turns.")
        now["layout"] = layout
    for name, value in (("seconds_all", seconds_all), ("seconds_each", seconds_each)):
        if value is not None:
            least, most, _ = SECONDS[name]
            if not isinstance(value, int) or not least <= value <= most:
                what = "showing the whole grid" if name == "seconds_all" else "each camera"
                raise ValueError(f"The time for {what} has to be from {least} to {most} seconds.")
            now[name] = value
    _set_key(db, stream_key, clear_key)
    app_settings.put(db, SETTINGS_KEY, json.dumps({k: now[k] for k in SAVED}))
    db.commit()
    return settings(db)



def _set_grid(db: Store, now: dict, cols, rows, cells, chosen) -> None:
    """The grid in `now` changed, when asked: cols, rows and cells together (each falling back on what's there), or
    `chosen`, a list of cameras, in a grid just big enough for them. ValueError says why it can't be."""
    if cells is not None or cols is not None or rows is not None:
        now["cells"] = check_cells(db, cols if cols is not None else now["cols"], rows if rows is not None else now["rows"],
                                   cells if cells is not None else now["cells"])
        now["cols"], now["rows"] = (cols or now["cols"]), (rows or now["rows"])
    elif chosen is not None:
        keys = []
        for k in chosen:
            if not isinstance(k, str) or not CAMERA_KEY.match(k):
                raise ValueError(f"That isn't a camera Farmhand knows: {str(k)[:60]}")
            if k not in keys:
                keys.append(k)
        if len(keys) > MAX_CAMERAS:
            raise ValueError(f"A stream can show up to {MAX_CAMERAS} cameras at once.")
        now["cols"], now["rows"] = auto_grid(len(keys))
        now["cells"] = [{"camera": k} for k in keys] + [None] * (now["cols"] * now["rows"] - len(keys))


def _set_key(db: Store, stream_key: str | None, clear_key: bool) -> None:
    """The stream key forgotten (`clear_key`), or set when one is given (not blank); ValueError when it doesn't
    look like one."""
    if clear_key:
        app_settings.put(db, STREAM_KEY_KEY, None)
    elif stream_key is not None and stream_key.strip():
        key = stream_key.strip()
        if not KEY_SHAPE.match(key):
            raise ValueError("That doesn't look like a stream key. Copy it again from Twitch (Creator Dashboard → Settings → Stream → Primary Stream key).")
        app_settings.put(db, STREAM_KEY_KEY, key)


def rename_slideshow(db: Store, old: str, new: str) -> int:
    """A slideshow's folder was renamed: every square showing it, on the Stream page and in each saved layout, shows it
    by its new name. How many squares changed."""
    from .. import layouts as saved_layouts  # (it reads these settings itself)

    def follow(cells) -> int:
        n = 0
        for c in cells:
            if isinstance(c, dict) and "camera" not in c and c.get("slideshow") == old:
                c["slideshow"] = new
                n += 1
        return n

    raw = _saved(db)
    changed = follow(raw.get("cells") or [])
    if changed:
        app_settings.put(db, SETTINGS_KEY, json.dumps(raw))
        db.commit()
    layouts = saved_layouts.layouts(db)
    in_layouts = sum(follow(lay["cells"]) for lay in layouts)
    if in_layouts:
        saved_layouts.save(db, layouts)
    return changed + in_layouts


def channel_name(text: str) -> str | None:
    """The Twitch channel as typed or pasted: its name, or its address (twitch.tv/name), in any case. "" clears it.
    ValueError when it can't be a Twitch name."""
    name = re.sub(r"^(https?://)?(www\.|m\.)?twitch\.tv/", "", text.strip(), flags=re.I).strip("/").split("/")[0].lstrip("@").lower()
    if not name:
        return None
    if not CHANNEL.match(name):
        raise ValueError("That isn't a Twitch channel name: it's the name in your channel's address, twitch.tv/<name> "
                         "(letters, numbers and _ only).")
    return name
