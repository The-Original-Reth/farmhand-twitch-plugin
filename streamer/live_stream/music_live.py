"""
The music going out while live, from the page: its choices followed as they're saved, a volume tried on the slider
before it's saved (back to the saved one when the page stops saying it), and play, pause, next and back. Part of
runner.Stream.
"""
from __future__ import annotations

import threading
import time

from ..store import store
from .choices import chosen as settings  # (what the stream sends: Stream control's design while it's followed)

TRYING_FOR = 20  # seconds a volume tried on the page (try_volume) lasts without the page saying it again


class MusicMixin:
    """The music going out, from the page (state on runner.Stream)."""

    def music_settings(self, chosen: dict) -> None:
        """The music's choices changed while live: the music follows straight away, no new ffmpeg. (A volume being tried
        on the page gives way to the one saved.)"""
        with self._lock:
            player = self._player
            self._trying = None
        if player:
            player.settings(on=chosen["music"], shuffle=chosen["music_shuffle"], volume=chosen["music_volume"])

    def try_volume(self, volume: int | None) -> None:
        """The volume slider moved on the page, not saved: the music going out follows it straight away. None: back to
        the saved volume (the page is left, or its change undone). The page says it again every few seconds while it
        stays; a tried volume not said again for TRYING_FOR seconds (the page closed without a word) goes back to the
        saved one by itself. Nothing is saved either way."""
        with self._lock:
            player = self._player
            self._trying = None if volume is None else (max(0, min(100, int(volume))), time.monotonic() + TRYING_FOR)
            trying = self._trying
        if not player:
            return
        if trying is None:
            _saved_volume(player)
            return
        player.settings(on=player.on, shuffle=player.shuffle, volume=trying[0])
        threading.Timer(TRYING_FOR + 0.5, self._tried_long_enough).start()

    def _tried_long_enough(self) -> None:
        """A tried volume the page stopped saying goes back to the saved one."""
        with self._lock:
            if self._trying is None or time.monotonic() < self._trying[1]:
                return
            self._trying = None
            player = self._player
        if player:
            _saved_volume(player)

    def music_control(self, action: str) -> None:
        """"play", "pause", "next" or "back" on the music going out. ValueError when there's none to control."""
        with self._lock:
            player = self._player if self._wanted.is_set() else None
        if player is None:
            raise ValueError("The stream isn't live: the music plays on the stream once it is.")
        if not player.on:
            raise ValueError("The music is off: tick Play music on the stream, and Save.")
        getattr(player, action)()


def _saved_volume(player) -> None:
    """The music back at the volume saved (a volume tried on the page let go)."""
    player.settings(on=player.on, shuffle=player.shuffle, volume=settings(store())["music_volume"])
