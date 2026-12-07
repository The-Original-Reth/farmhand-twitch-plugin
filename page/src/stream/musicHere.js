import { useEffect, useRef, useState } from "react";
import { streamTrackUrl, tryMusicVolume } from "../api.js";

// The stream's music as heard on the page (MusicPanel.jsx): the tracks played here in this browser, and, while live,
// the volume slider heard on Twitch before it's saved.

// the volume as the server plays it: the slider squared, so its middle sounds about half as loud
export const musicGain = (volume) => (Math.max(0, Math.min(100, Number(volume) || 0)) / 100) ** 2;
const SAY_AGAIN = 8000; // ms between saying a tried volume again (the server lets one go after 20 s without)

// While live, the volume slider is heard on Twitch straight away, not saved: a volume other than the saved one is sent
// (and said again while it stays), and the saved one is put back when the slider's back on it, the change is undone,
// saved, or the page is left.
export function useVolumeHeardLive(live, volume, saved) {
  const trying = useRef(false);
  useEffect(() => {
    if (!live || saved == null) return undefined;
    if (volume === saved) {
      if (trying.current) tryMusicVolume(null);
      trying.current = false;
      return undefined;
    }
    const say = () => tryMusicVolume(volume);
    const soon = setTimeout(say, 150); // (as the slider moves: the volume it rests on)
    const again = setInterval(say, SAY_AGAIN);
    trying.current = true;
    return () => {
      clearTimeout(soon);
      clearInterval(again);
    };
  }, [live, volume, saved]);
  useEffect(() => {
    const leave = () => {
      if (trying.current) tryMusicVolume(null, true);
      trying.current = false;
    };
    window.addEventListener("pagehide", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      leave(); // (the page's music part closed: Farmhand moved to another page)
    };
  }, []);
}

// The tracks played here, in this browser. Not live: with the stream on and the music ticked, round and round as on
// the stream, and Back, Play/Pause, Next and each track's own ▶ play them here. Live: the page plays along with the
// stream (the track the server is sending, from where it is, paused when it is), so you hear what viewers hear; Mute
// silences it here only. `tracks`: the music folder's; `onAir`, `heardAt`: the music going out and when that was heard;
// `control`: the stream switch's own start and stop, filled in here. Answers { here, playing, player, playHere,
// pauseHere, resume, advance, stopHere }: `here` is the track played here, { name, paused, waiting (for a click: the
// browser's rule) }, or null.
export function usePlayedHere({ tracks, shown, live, enabled, onAir, heardAt, muted, control, onWaiting }) {
  const player = useRef(null);
  const paused = useRef(false); // paused here by hand: it stays so until played again (or the switch turned on again)
  const latest = useRef({}); // (what a track ending goes on with: the list and shuffling as they are now)
  const requests = useRef(0); // (each track asked for: only the latest's answer counts)
  const [here, setHere] = useState(null);
  const playing = here && !here.paused ? here.name : null;
  // the browser holding the music back until the page is clicked: the page says so by the switch, where it's seen
  useEffect(() => onWaiting?.(!!here?.waiting), [!!here?.waiting]);

  const stopHere = () => {
    player.current?.pause();
    setHere(null);
  };
  useEffect(() => {
    if (player.current) {
      player.current.volume = musicGain(shown.musicVolume);
      player.current.muted = muted;
    }
  }, [shown.musicVolume, here, muted]);
  useEffect(() => {
    if (here && !tracks.includes(here.name)) stopHere(); // deleted, or gone from the folder
  }, [tracks, here]);
  useEffect(() => () => player.current?.pause(), []);
  // live: in step with the stream's music (each look at the server brings it back in step)
  useEffect(() => {
    if (!live) return;
    if (!enabled || !onAir?.on || !onAir.track) {
      stopHere();
      return;
    }
    const at = onAir.at + (onAir.playing ? Math.max(0, (Date.now() - heardAt) / 1000) : 0);
    if (here?.name !== onAir.track) {
      playHere(onAir.track, at, onAir.playing);
      return;
    }
    const a = player.current;
    if (!a || here.waiting) return;
    if (!onAir.playing) {
      a.pause();
      if (!here.paused) setHere({ name: here.name, paused: true });
      return;
    }
    if (Math.abs(a.currentTime - at) > 2) a.currentTime = at; // drifted: back in step
    if (here.paused) {
      a.play().catch(() => {});
      setHere({ name: here.name, paused: false });
    }
  }, [live, enabled, onAir?.on, onAir?.track, onAir?.playing, heardAt]);
  // not live, with the stream on: the music plays here all the time, as the slideshows do (live, the stream plays it
  // instead). The switch off, or the music unticked, stops it.
  const wanted = enabled && !live && shown.music && tracks.length > 0;
  useEffect(() => {
    if (!enabled) paused.current = false; // (turned on again: it starts again)
    if (!wanted) {
      if (!live) stopHere();
      return;
    }
    if (!here && !paused.current) advance(null, 1);
  }, [wanted, enabled]);
  latest.current = { tracks, shuffle: shown.musicShuffle, live };
  // the switch's own: start (turned on, from within its click) and stop (it couldn't be turned on)
  if (control) {
    control.current = {
      start: () => {
        paused.current = false;
        if (!live && shown.music && tracks.length && !here) advance(null, 1);
      },
      stop: () => stopHere(),
    };
  }

  // the track `step` along from `name` in the list (round again at either end; shuffled, going on: any other one),
  // played here
  const advance = (name, step) => {
    const { tracks: list, shuffle } = latest.current;
    if (!list.length) return;
    const i = list.indexOf(name);
    if (shuffle && step > 0 && list.length > 1) {
      const others = list.filter((x) => x !== name);
      return playHere(others[Math.floor(Math.random() * others.length)]);
    }
    return playHere(list[(((i < 0 ? 0 : i + step) % list.length) + list.length) % list.length]);
  };
  // `at`: from that far in (playing along with the stream); `go`: false, loaded but held paused
  const playHere = (name, at = 0, go = true) => {
    const a = player.current || (player.current = new Audio());
    a.onended = () => !latest.current.live && advance(name, 1); // on to the next, as the stream does (live: as it says)
    a.onloadedmetadata = at ? () => (a.currentTime = Math.min(at, a.duration || at)) : null;
    a.src = streamTrackUrl(name);
    a.volume = musicGain(shown.musicVolume);
    a.muted = muted;
    paused.current = false;
    const asked = ++requests.current;
    if (!go) return setHere({ name, paused: true });
    setHere({ name, paused: false });
    return a.play().catch((e) => {
      if (asked !== requests.current) return undefined; // another track asked for since: it's that one's
      if (e?.name !== "NotAllowedError") return setHere(null);
      // the browser plays sound only once the page has been clicked: it starts with the first click or key
      setHere({ name, paused: true, waiting: true });
      const go = () => {
        document.removeEventListener("pointerdown", go, true);
        document.removeEventListener("keydown", go, true);
        if (player.current === a && !paused.current) {
          a.play().then(() => setHere({ name, paused: false })).catch(() => setHere(null));
        }
      };
      document.addEventListener("pointerdown", go, true);
      document.addEventListener("keydown", go, true);
      return undefined;
    });
  };
  const pauseHere = () => {
    player.current?.pause();
    paused.current = true;
    setHere((h) => h && { name: h.name, paused: true });
  };
  // the paused track played on from where it is
  const resume = () => {
    paused.current = false;
    player.current.play().catch(() => setHere(null));
    setHere({ name: here.name, paused: false });
  };
  return { here, playing, player, playHere, pauseHere, resume, advance, stopHere };
}
