"""
The delay kept full: the holding screen sent while the delay's buffer fills behind it, after the plugin's own restart
(_hold), after a short stall (_top_up) and after a stall that used the delay up (_refill), the self-check deciding
when (self_check.py). Part of runner.Stream.
"""
from __future__ import annotations

import threading

from ..store import Store, store
from . import holding, procs
from .buffer import Buffer
from .choices import chosen as settings  # (what the stream sends: Stream control's design while it's followed)


class DelayMixin:
    """The delay kept full with the holding screen (state on runner.Stream)."""

    def _hold(self, db: Store, chosen: dict, ffmpeg: str, buffer: Buffer, player) -> None:
        """After the plugin's own restart: the holding screen to Twitch straight away, while the delay fills again
        behind it (holding.py). Best tried: without it the stream still goes live, as from Go live."""
        proc = self._holding(db, chosen, ffmpeg, player)
        if proc is not None:
            buffer.fill_from(proc)

    def _holding(self, db: Store, chosen: dict, ffmpeg: str, player):
        """The holding screen's ffmpeg started, with the music fed to it (None when it couldn't be)."""
        with self._lock:
            folder = self._cache
        proc = holding.start(db, chosen, ffmpeg, folder)
        if proc is None:
            return None
        threading.Thread(target=self._listen, args=(proc,), name="stream-holding-listen", daemon=True).start()
        if player:
            player.attach(proc.stdin)
        return proc

    def _holding_now(self, player, resolution: str | None):
        """The holding screen started while live (the self-check's top-up and refill), at this time live's size, as
        the picture's: its ffmpeg, or None when it couldn't be."""
        ffmpeg = procs.ffmpeg_path()
        if not ffmpeg:
            return None
        db = store()
        chosen = settings(db)
        chosen["resolution"] = resolution or chosen["resolution"]
        return self._holding(db, chosen, ffmpeg, player)

    def _top_up(self, gen: int) -> float | None:
        """A short stall left the delay partly used (self_check: TOP_UP_SHORT seconds or more missing, for TOP_UP_AFTER):
        the holding screen goes to Twitch for about the seconds missing while they're collected again behind it. The
        seconds that were missing, or None (nothing changed: not short enough, filling already, or the holding screen
        couldn't be shown)."""
        from .self_check import TOP_UP_SHORT

        with self._lock:
            if not self._current(gen):
                return None
            buffer, player, resolution = self._buffer, self._player, self._resolution
        if buffer is None or buffer.delay <= 0 or buffer.filling():
            return None
        missing = buffer.delay - buffer.held()
        if missing < TOP_UP_SHORT:
            return None
        proc = self._holding_now(player, resolution)
        return missing if proc is not None and buffer.top_up(proc) else None

    def _delay_short(self, gen: int) -> float | None:
        """How many seconds short of its delay the stream is now (0: all held), or None while there's nothing to look
        at (no delay, or it's filling)."""
        with self._lock:
            buffer = self._buffer if self._current(gen) else None
        if buffer is None or buffer.delay <= 0 or buffer.filling():
            return None
        return max(0.0, buffer.delay - buffer.held())

    def _refill(self, gen: int) -> bool:
        """The self-check started the picture again after a stall that used the delay up (less than half of it held):
        the holding screen goes to Twitch while the delay is collected afresh behind it, so the next hiccup is hidden
        again. True when it is; False (nothing changed) when the delay wasn't used up, or the holding screen couldn't
        be shown."""
        with self._lock:
            if not self._current(gen):
                return False
            buffer, player, resolution = self._buffer, self._player, self._resolution
        if buffer is None or buffer.delay <= 0 or buffer.filling() or buffer.held() >= buffer.delay / 2:
            return False
        proc = self._holding_now(player, resolution)
        return proc is not None and buffer.refill(proc)
