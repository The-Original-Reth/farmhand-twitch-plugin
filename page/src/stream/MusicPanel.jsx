import { useEffect, useRef, useState } from "react";
import { Music, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { c } from "../theme.js";
import { headerButton, linkButton, uiText } from "../styles.js";
import { musicControl, removeStreamTrack, scanStreamFolder, uploadStreamMusic } from "../api.js";
import { heading, help, label12, panel } from "./streamStyles.js";
import { OpenFolder } from "./MediaChoices.jsx";
import { usePlayedHere, useVolumeHeardLive } from "./musicHere.js";

// The stream's music: MP3s in the stream folder's music folder (StreamBeats, say), played one after another and round
// again (shuffled each round, if chosen), in place of the silent sound track, starting with the stream. On or off, its
// volume and shuffling are saved with the page's Save (and followed straight away while live; the volume is heard on
// Twitch as the slider moves, before Save, and the saved one comes back when the page is left); tracks are uploaded and
// deleted straight away. Back, Play/Pause and Next, beside "Play music on the stream": while live, the music going out
// (the server's music player); not live, the tracks played here in this browser, at the volume chosen, to hear how they
// sound (each track's own ▶ too). `shown`/`change`: the page's choices; `media`: the stream folder (media.music: the
// tracks' file names); `ask`, `busy`: the page's own way of asking the server; `live`: the stream is meant to be going
// out; `onAir`: the music going out (status.music: { on, playing, track, at }) and `heardAt`, when that was heard.

const BACK_RESTARTS = 3; // seconds into a track after which Back starts it again, as on the stream
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const small = { ...headerButton(), padding: "0 6px" };

export function MusicPanel({ shown, change, media, ask, busy, live, onAir = null, heardAt = 0, enabled = true, control = null, onWaiting = null, muted = false, savedVolume = null }) {
  const input = useRef(null);
  const [opening, setOpening] = useState(false); // showing where the music folder is, for File Explorer
  const [, tick] = useState(0); // (live: the time into the track goes on between the page's looks)
  const tracks = media.music || [];
  useVolumeHeardLive(live, shown.musicVolume, savedVolume);
  const music = usePlayedHere({ tracks, shown, live, enabled, onAir, heardAt, muted, control, onWaiting });
  const { here, playing, advance, playHere, pauseHere } = music;
  const off = !!busy || !!media.error;
  useEffect(() => {
    if (!live || !onAir?.playing) return undefined;
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [live, onAir?.playing]);

  // Back, Play/Pause, Next: the stream's music while live, otherwise here
  const server = (action) => ask("music", () => musicControl(action));
  const isPlaying = live ? !!onAir?.playing : !!playing || !!here?.waiting; // (waiting for a click: going, as far as you're concerned)
  const back = () => {
    if (live) return server("back");
    if (!here) return advance(tracks[0], 0);
    if ((music.player.current?.currentTime || 0) > BACK_RESTARTS) return playHere(here.name);
    return advance(here.name, -1);
  };
  const next = () => (live ? server("next") : advance(here ? here.name : tracks[0], here ? 1 : 0));
  const playPause = () => {
    if (live) return server(onAir?.playing ? "pause" : "play");
    if (!here) return advance(tracks[0], 0);
    if (playing) return pauseHere();
    return music.resume();
  };
  const liveOff = live && !onAir?.on; // live with the music off (as saved): nothing to control
  const controlsOff = !!busy || liveOff || (!live && !tracks.length);
  const nowText = nowPlaying({ live, onAir, heardAt, here, tracks });

  const upload = async (files) => {
    if (files.length) await ask("music", () => uploadStreamMusic(files));
    input.current.value = "";
  };

  return (
    <div data-testid="stream-music-panel" style={panel()}>
      <div style={{ ...heading, display: "flex", alignItems: "center", gap: 6 }}>
        <Music size={15} /> Music
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <label style={label12}>
          <input type="checkbox" data-testid="stream-music-on" checked={shown.music} onChange={(e) => change({ music: e.target.checked })} />
          Play music on the stream
        </label>
        <div style={{ display: "flex", gap: 4 }}>
          <button
            type="button" data-testid="stream-music-back" onClick={back} disabled={controlsOff} style={small} aria-label="Back"
            title={live ? "Back, on the stream: this track from its start (in its first seconds, the one before)" : "Back (here)"}
          >
            <SkipBack size={13} />
          </button>
          <button
            type="button" data-testid="stream-music-play" onClick={playPause} disabled={controlsOff} style={small} aria-label={isPlaying ? "Pause" : "Play"}
            title={live ? (isPlaying ? "Pause the stream's music (silence until Play)" : "Play the stream's music") : isPlaying ? "Pause (here)" : "Play (here)"}
          >
            {isPlaying ? <Pause size={13} /> : <Play size={13} />}
          </button>
          <button
            type="button" data-testid="stream-music-next" onClick={next} disabled={controlsOff} style={small} aria-label="Next"
            title={live ? "Next track, on the stream" : "Next track (here)"}
          >
            <SkipForward size={13} />
          </button>
        </div>
      </div>
      {nowText && (
        <div data-testid="stream-music-now" style={uiText(12, live && onAir?.track ? c.heading : c.textMuted, { marginTop: -4 })}>
          {nowText}
        </div>
      )}
      <div style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", opacity: shown.music ? 1 : 0.6 }}>
        <label style={label12}>
          Volume
          <input
            type="range" data-testid="stream-music-volume" min={0} max={100} step={1} value={shown.musicVolume}
            onChange={(e) => change({ musicVolume: Number(e.target.value) })} style={{ width: 140 }}
          />
          <span style={{ minWidth: 34 }}>{shown.musicVolume}%</span>
        </label>
        <label style={label12}>
          <input type="checkbox" data-testid="stream-music-shuffle" checked={shown.musicShuffle} onChange={(e) => change({ musicShuffle: e.target.checked })} />
          Shuffle
        </label>
      </div>

      <TrackList tracks={tracks} media={media} live={live} onAir={onAir} music={music} ask={ask} busy={busy} />

      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <input ref={input} data-testid="stream-music-file" type="file" multiple accept=".mp3,audio/mpeg" style={{ display: "none" }} onChange={(e) => upload([...e.target.files])} />
        <button type="button" data-testid="stream-music-upload" onClick={() => input.current.click()} disabled={off} style={headerButton()}>
          {busy === "music" ? "Working…" : "Add tracks"}
        </button>
        <button
          type="button" onClick={() => ask("music", scanStreamFolder)} disabled={!!busy} style={headerButton()}
          title="Look in the stream folder again, for tracks copied in or taken out by hand"
        >
          Scan folder
        </button>
        <button
          type="button" data-testid="stream-music-open-folder" onClick={() => setOpening(!opening)} style={{ ...headerButton(), color: opening ? c.amber : c.textMuted }}
          title="Where the music folder is, to open in File Explorer"
        >
          Open folder
        </button>
        <span style={uiText(11, c.textFaint)}>{tracks.length ? `${tracks.length} track${tracks.length === 1 ? "" : "s"}` : ""}</span>
      </div>
      {opening && <OpenFolder media={media} rest="music" what="Tracks" testid="stream-music" />}
      <div style={help}>
        MP3s, played one after another and round again{shown.musicShuffle ? ", in a new order each round" : ", in name order"}. Free music
        for streams, such as{" "}
        <a href="https://www.streambeats.com/" target="_blank" rel="noreferrer" style={linkButton(12)}>
          StreamBeats
        </a>
        , can be downloaded and added here (under 50 MB each), or copied into the stream folder's music folder (Open folder) and found with Scan folder.
        {shown.music && !tracks.length ? " With no tracks, the stream stays silent." : ""}
        {" "}The music starts with the stream{live ? "; tracks added while live join its next round" : ""}.
      </div>
    </div>
  );
}


// What's playing, in words under the buttons ("" when there's nothing to say).
function nowPlaying({ live, onAir, heardAt, here, tracks }) {
  const at = onAir ? onAir.at + (onAir.playing ? Math.max(0, (Date.now() - heardAt) / 1000) : 0) : 0;
  if (live && !onAir?.on) return "The music is off on the stream (tick Play music on the stream and Save)";
  if (live && onAir.track) return `On the stream: ${onAir.track} · ${clock(at)}${onAir.playing ? "" : " (paused)"}`;
  if (live) return tracks.length ? "On the stream: starting…" : "On the stream: no tracks, so silence";
  if (here?.waiting) return `Playing: ${here.name} · starts with your first click on the page (the browser waits for one)`;
  if (here) return `Playing: ${here.name}${here.paused ? " (paused)" : ""}`;
  if (tracks.length) return "Not live: the buttons play the tracks here, in this browser";
  return "";
}

// The music folder's tracks: each with its own ▶ (played here, in this browser) and Delete (asking first). The one
// playing is marked (live: the stream's).
function TrackList({ tracks, media, live, onAir, music, ask, busy }) {
  const [removing, setRemoving] = useState(null); // the track asking "Delete?"
  const { here, playing, playHere, pauseHere, stopHere } = music;
  const toggleTrack = (name) => (playing === name ? pauseHere() : playHere(name));
  const remove = async (name) => {
    if (here?.name === name) stopHere();
    if (await ask("music", () => removeStreamTrack(name))) setRemoving(null);
  };
  return (
    <div data-testid="stream-music-tracks" style={{ display: "flex", flexDirection: "column", gap: 4, maxHeight: 220, overflowY: "auto" }}>
      {!tracks.length && <div style={uiText(12, c.textFaint)}>{media.error ? `The stream folder can't be used now: ${media.error}` : "No tracks yet."}</div>}
      {tracks.map((name) => {
        const on = name === (live ? onAir?.track : here?.name); // the one playing (live: the stream's)
        return (
        <div
          key={name} data-testid="stream-music-track" data-playing={on || undefined}
          style={{
            display: "flex", alignItems: "center", gap: 6, minHeight: 26, padding: "1px 4px", borderRadius: 3,
            background: on ? c.amberDim : "transparent", border: `1px solid ${on ? c.amberBorder : "transparent"}`,
          }}
        >
          <button
            type="button" onClick={() => toggleTrack(name)} title={playing === name ? "Pause" : "Play it here, in this browser, at the volume chosen"}
            aria-label={playing === name ? `Pause ${name}` : `Play ${name}`} style={small}
          >
            {playing === name ? <Pause size={13} /> : <Play size={13} />}
          </button>
          <span style={uiText(12, on ? c.heading : c.textMuted, { fontWeight: on ? 600 : 400, flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" })} title={name}>
            {name}
          </span>
          {removing === name ? (
            <>
              <button type="button" onClick={() => remove(name)} disabled={!!busy} style={{ ...headerButton(), color: c.danger, borderColor: c.danger }}>
                Delete
              </button>
              <button type="button" onClick={() => setRemoving(null)} style={headerButton()}>
                Keep
              </button>
            </>
          ) : (
            <button type="button" data-testid="stream-music-delete" onClick={() => setRemoving(name)} disabled={!!busy} style={headerButton()}>
              Delete
            </button>
          )}
        </div>
        );
      })}
    </div>
  );
}
