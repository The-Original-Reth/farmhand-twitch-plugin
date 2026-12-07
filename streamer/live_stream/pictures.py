"""
The live stream's picture: an ffmpeg per layout, reading the cameras from its own pipes, kept going for as long as
its layout is the one going out, and handed over to from the one before with no break in what Twitch gets
(relay.py). Part of runner.Stream.
"""
from __future__ import annotations

import shutil
import threading
import time

from . import camera_decoding, encoders, procs
from .constants import RETRY_SECONDS
from .picture import TURNS_FOR

HANDOVER_WAIT = 30  # seconds a new layout's picture ffmpeg has to start going before the old one is kept on instead
SETTLE = 3  # seconds a new layout waits before its picture ffmpeg starts: a burst of saves becomes one hand-over
WARMING_NICE = 10  # a picture ffmpeg warming up runs at this lower priority, so the one going out keeps the processor
# A raw camera whose frames turned out a size other than its pipe's (pump.Pump.stale: its shape learnt only once it came
# up, or changed): after RESHAPE_SETTLE seconds (others coming up meanwhile are taken along), the picture is handed over
# to one made for the sizes now, no more often than every RESHAPE_EVERY seconds
RESHAPE_SETTLE = 2
RESHAPE_EVERY = 20


class PicturesMixin:
    """Each layout's picture ffmpeg, and the hand-over between them (state on runner.Stream)."""

    def _recheck_card(self) -> None:
        """The picture failed: the NVIDIA card is tried again rather than trusted from Go live. One that won't open
        another session (or is gone) leaves the stream to be compressed on the processor from the next picture on (the
        page says why); one that takes it again is used again. Where the cameras are unpacked is tried again at the next
        Go live or new layout (each camera's feeder already leaves the card on its own when the card fails it)."""
        ffmpeg = procs.ffmpeg_path()
        if not ffmpeg:
            return
        camera_decoding.forget(ffmpeg)
        with self._lock:
            was, said = self._encoder, list(self._said)
        if was is None:
            return
        now = encoders.encoder(ffmpeg, fresh=True)
        with self._lock:
            if self._encoder is None:  # (stopped meanwhile)
                return
            self._encoder = now
            if now == "cpu" and was == "nvenc":
                why = "said it had no session free, or isn't in reach" if encoders.nvenc_trouble(said) else "didn't work when tried again"
                self._encoder_note = (f"The NVIDIA card wouldn't compress the stream (it {why}), so it's compressed on the "
                                      "processor until the card takes it again.")
            elif now == "nvenc":
                self._encoder_note = None
        if now != was:
            print(f"stream: compressing on the {'NVIDIA card' if now == 'nvenc' else 'processor'} from the next picture "
                  f"(tried again after the picture failed)", flush=True)

    def _start_picture(self, gen: int, picture: int, make, handover: bool, folder: str | None = None):
        """A picture ffmpeg for this layout, started and going out: handed over to from the one going out when `handover`
        (warming up at a lower priority until it takes over; the old one is then stopped), or straight away. It reads
        the cameras from its own pump's pipes, so it never connects to a camera itself. The new one, or None when it
        didn't take over (dropped for a newer layout, failed, or too slow: the old one stays on)."""
        with self._lock:
            relay, player, since = self._relay, self._player, self._live_since or time.monotonic()
        # its times carry on from the last frame passed on, a little behind: after a break, a jump ahead would have the
        # sender (playing to the times) wait it out; a step back is just closed up (mpegts starts ~1.4 s after its offset)
        last = relay.last_time() if relay else None
        offset = max(0.0, last - 2.0) if last is not None else time.monotonic() - since
        args, pump = make(time.time(), offset)
        pump.start()
        try:
            proc = procs.popen(args, feed=True, out=True)
        except OSError:
            pump.stop()
            raise
        pump.watch(proc)
        with self._lock:
            self._pumps[proc] = pump  # (its pipes' sizes: see _keep_picture)
            for p in [p for p in self._pumps if p.poll() is not None]:
                del self._pumps[p]
        threading.Thread(target=self._listen, args=(proc,), name="stream-listen", daemon=True).start()
        if player:
            player.attach(proc.stdin)
        with self._lock:
            old = self._proc
        if handover and old is not None and old.poll() is None:
            procs.nice(proc, WARMING_NICE)
            with self._lock:
                dropped = not self._current(gen, picture)
                if not dropped:
                    self._warming = proc
            if dropped:
                procs.end(proc)  # (ended outside the lock: it may take a few seconds, and the page waits on the lock)
                return None
            took = relay.switch_to(proc, HANDOVER_WAIT)
            with self._lock:
                if self._warming is proc:
                    self._warming = None
            if not took:
                procs.end(proc)
                return None
            procs.nice(proc, 0)
        else:
            relay.start(proc)
        with self._lock:
            dropped = not self._current(gen, picture)
            if not dropped:
                old, self._proc = self._proc, proc
                old_dir = self._dir
                if folder:
                    self._dir = folder
                self._run_started = time.monotonic()
                self._error = None
                self._changing = False
        if dropped:
            procs.end(proc)
            return None
        if old is not None and old is not proc:
            procs.end(old)  # the one it took over from
        if folder and old_dir and old_dir != folder:
            # the old layout's folder (its words, pictures and camera pipes): its picture is ended, so nothing reads it
            # any more (its pump is stopped now rather than once it notices). Its own thread left the folder, as it was
            # still going out when that thread was handed over from.
            with self._lock:
                old_pump = self._pumps.get(old)
            if old_pump is not None:
                old_pump.stop()
            shutil.rmtree(old_dir, ignore_errors=True)
        return proc

    def _going_out(self, gen: int, picture: int, make, folder: str, proc, started: float):
        """The picture `proc` going out (since `started`): until it stops, or the layout is handed over from; handed over
        to a new picture of its own when a raw camera's frames turn out a size its pipe wasn't made for (see
        RESHAPE_SETTLE). (the picture going out at the end, when it started), or None when the layout was handed over
        from while a reshape settled."""
        reshaped = 0.0
        while self._current(gen, picture) and proc.poll() is None:
            time.sleep(0.5)
            with self._lock:
                pump = self._pumps.get(proc)
            if pump is None or not pump.stale() or time.monotonic() - reshaped < RESHAPE_EVERY:
                continue
            reshaped = time.monotonic()
            if not self._wait(gen, RESHAPE_SETTLE, picture):
                return None
            print("stream: a camera's size isn't what its pipe was made for: handing over to a picture made for it", flush=True)
            try:
                new = self._start_picture(gen, picture, make, True, folder)
            except OSError:
                new = None
            if new is not None:
                proc, started = new, time.monotonic()
        return proc, started

    def _keep_picture(self, gen: int, picture: int, make, folder: str, handover: bool, keys: set[str]) -> None:
        """This layout's picture, for as long as it's the layout and the stream is live: after settling (a newer layout
        within SETTLE seconds takes its place), handed over to from the one going out, or started straight away. Its
        camera inputs never end (a camera that stops is a "Camera down" square), so it only needs starting again when
        it stops itself. Once it's going out, cameras no layout shows are let go (`keys`: this layout's). Its folder is
        deleted once it's done with."""
        try:
            if handover and not self._wait(gen, SETTLE, picture):
                return
            proc, dropping = None, False
            while self._current(gen, picture):
                if proc is None:
                    try:
                        proc = self._start_picture(gen, picture, make, handover, folder)
                    except OSError as e:  # (said on the page, and tried again: the stream never stays live with no picture)
                        with self._lock:
                            self._error = f"ffmpeg couldn't be started: {e.strerror or e}. Trying again in {RETRY_SECONDS} s."
                        if not self._wait(gen, RETRY_SECONDS, picture):
                            return
                        continue
                    if proc is None:  # it couldn't start beside the one going out (unless a newer layout came)
                        if not self._current(gen, picture):
                            return
                        with self._lock:
                            self._error = f"The new layout's picture didn't start. Trying again in {RETRY_SECONDS} s."
                        self._recheck_card()
                        if not self._wait(gen, RETRY_SECONDS, picture):
                            return
                        continue
                    started = time.monotonic()
                    if not dropping:
                        dropping = True
                        threading.Thread(target=self._drop_feeders, args=(gen, picture, keys), name="stream-feeders", daemon=True).start()
                # going out: until it stops, or the layout is handed over from; handed over to a new picture of its own
                # when a raw camera's frames turn out a size its pipe wasn't made for
                going = self._going_out(gen, picture, make, folder, proc, started)
                if going is None:
                    return
                proc, started = going
                if not self._current(gen, picture):
                    return
                code = proc.wait()
                proc, handover = None, False  # (from here, one started again just takes over)
                if code == 0 and time.monotonic() - started >= TURNS_FOR - 60:
                    continue  # the day's timetable and lists are done: started again at once, from the top
                with self._lock:
                    last = self._last_said()
                    self._error = f"The picture stopped (ffmpeg exit {code}): {last or 'no reason given'}. Trying again in {RETRY_SECONDS} s."
                self._recheck_card()
                if not self._wait(gen, RETRY_SECONDS, picture):
                    return
        finally:
            with self._lock:
                mine = self._dir == folder
                if self._current(gen) and self._picture == picture:
                    self._changing = False
            if not mine:
                shutil.rmtree(folder, ignore_errors=True)
