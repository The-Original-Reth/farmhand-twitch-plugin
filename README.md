# FarmHand - Twitch Plugin

The farm's live stream to **Twitch**, as a plugin for [Farmhand](https://github.com/The-Original-Reth/farmhand), in its
own repository and its own Docker container, talking to Farmhand only through Farmhand's plugin API.

**Installing it:** [INSTALL.md](INSTALL.md) takes you from a machine with Docker to going live, step by step: the NAS
folders, the compose file, adding it on Farmhand's Plugins page and where its token comes from.

The Twitch Stream plugin (id `twitch`) sends printers' cameras live to Twitch, no OBS needed, from a container of its
own, so a Farmhand update, restart or crash never stops the stream. It began as a copy of the
[YouTube plugin](https://github.com/The-Original-Reth/farmhand-youtube-plugin) and works the same way: the grid of
squares, cards with pictures, slideshows and words, the music, the words under the cameras, taking turns, the
resolution, the delay, saved layouts and clips.

**It's independent of the YouTube plugin.** Each reads the printers' cameras itself (the cameras' go2rtc or MJPEG
streamer hands every reader the same copy, so a second plugin costs a printer's Pi next to nothing), and each has its
own layout, cameras, pictures, music, saved layouts and clips. Both can run on the same machine (Twitch on port 8081,
YouTube on 8080) and stream at the same time: they use different keys on different sites. The page's browser storage
(Mute, the cameras last seen) is its own too, though both pages are shown at Farmhand's address.

Once it's added, **Twitch** is in Farmhand's menu and opens the plugin's page inside Farmhand (`/plugin/twitch`), in
Farmhand's colours.

What it does:

- **Text over a camera.** A camera's square can carry pieces of text (Add text in its square's editor, or in
  Farmhand's Stream control), each dragged into place with its own size, font, colour and dark band. They're drawn
  over the camera whenever it's on the stream, in the grid or on its own turn.
- **Each camera is read on its own.** A camera that stops shows **Camera down** with the printer's name, and goes back
  to live video by itself; the other cameras and the connection to Twitch carry on.
- **Cameras at different frame rates** all play at the stream's 15 a second; a slow camera just changes less often in
  its square. The page shows each live camera's frame rate and warns about one under 14 a second.
- **It goes live again by itself** after its own restart (a reboot, a power cut, a new image), if it was live. While its
  delay fills again, Twitch is shown a **holding screen** (its words, picture, colours and font are set on the page), so
  the channel stays live; then it switches to the cameras with the whole delay in place.
- **It mends itself.** When next to nothing reaches Twitch for a minute, it starts the picture again (and, if that
  doesn't help, the connection to Twitch). A stall that long has used the delay up, so the holding screen goes out
  again for about a minute while the delay fills. A shorter stall uses up part of the delay, which doesn't come back by
  itself: once it's been 10 s or more short for a minute, the holding screen goes out for about the seconds missing
  while they're collected again (at most once every 10 minutes), and the page says so.
- **Farmhand going down doesn't stop it.** The cameras are read at the addresses last heard of, and the words under
  them become just the printers' names until Farmhand is back.
- **It reads only what it needs**: the cameras' addresses (`cameras:read`) and what each printer is printing
  (`prints:read`). Its settings, Twitch stream key and saved layouts are in its own volume (`/data/settings.json`,
  readable only by the plugin), and its API never answers the key.
- **Farmhand's Stream control** (Farmhand's built-in plugin for designing one stream and sending it everywhere): tick
  Twitch under its Streams and **Stream control's layout takes over**. The plugin sends Farmhand's design (the grid, its
  squares, the music, the holding screen) in place of its own layout, which it keeps as it is and goes back to
  as soon as Stream control is switched off or Twitch is unticked. Its page then shows only **Controlled by Stream control**
  (it all comes back when Stream control lets go); the stream key, the channel and the Twitch settings stay the plugin's,
  in its Twitch settings window, which Stream control opens from Farmhand (`?view=twitch-settings`). Farmhand's **Go live** and
  **Stop** start and stop it (`/api/stream-control`, `stream:read`). Changes saved in Stream control reach the stream
  within a few seconds, as a change saved here does. Its pictures and music are copied in the background (only new or
  changed ones); the layout is followed at once with the files already there, the page says how far the copying has
  got, and the stream takes the new files up once they're in.
- **Clips**: **Save clip** saves the last 1 second to 5 minutes of what went to Twitch as an MP4 in the NAS's Twitch
  clips folder (see [Clips](#clips)).
- **A copy of its settings in Farmhand**: with `stream:backup`, Farmhand keeps a copy of the plugin's settings in its
  own settings folder on the NAS, so a plugin rebuilt from scratch can be given them back (see
  [Settings backup in Farmhand](#settings-backup-in-farmhand)).

**Twitch settings** (a window of its own, opened from the page) hold the stream key and your **channel's name**. The
name gives the live panel its links, as the YouTube plugin has Watch and YouTube Studio: **Watch** (the channel),
**Chat** (its chat in a window of its own), **Stream Manager** (Twitch's dashboard) and **Analytics**. The stream key
doesn't say whose channel it is, so the name is asked for. The stream's category and tags are set on Twitch itself
(Creator Dashboard → Stream Manager → Edit Stream Info).

**The stream's title is Stream control's**: while Farmhand's Stream control sends Twitch its layout, the title written in
Stream control is set as the Twitch stream's title, and set again within seconds whenever it's changed there (it's
looked at every 10 seconds and sent only when it changed). With Stream control off, or Twitch unticked in it, the title
is left as it is on Twitch.

Changing the title takes Twitch's own API, so the plugin signs in to Twitch as your channel, once (Twitch settings →
Stream title from Stream control):

1. On [dev.twitch.tv](https://dev.twitch.tv/console/apps), Register Your Application: any name, OAuth Redirect URL
   `http://localhost` (not used), any category, Client Type **Confidential**.
2. In Twitch settings, paste its **Client ID** and (with New Secret) its **Client Secret**, and Save application. Without a
   secret it works too, but Twitch may ask you to sign in again after 30 days.
3. **Sign in to Twitch**: a code shows; type it on [twitch.tv/activate](https://www.twitch.tv/activate) as your channel.

It's Twitch's device sign-in, so nothing has to reach the plugin from outside. The secret and the sign-in stay in the
plugin's settings file and are never shown again; the sign-in is checked with Twitch every hour. Three Twitch extras
have their place in the settings already, greyed out until they're built: the **stream title from what's printing**,
**chat commands** (a bot answering `!printers`, `!eta`…) and **chat on the stream**.

The stream goes to Twitch's global ingest over RTMPS (`rtmps://ingest.global-contribute.live-video.net:443/app/`), which
picks the nearest Twitch server, at 720p (2500 kbit/s) or 1080p (3500 kbit/s), 15 frames a second, a keyframe every 2
seconds, with AAC sound.

| Path | What it is |
|---|---|
| `farmhand-plugin.json` | The manifest: id `twitch`, port 8080 in the container, a page in Farmhand's menu, its permissions |
| `streamer/live_stream/` | The engine; `constants.py` says where the stream goes, `twitch_choices.py` keeps the Twitch extras, `feeders.py` reads each camera |
| `streamer/stream_media.py`, `routes.py` | The stream folder and the page's API |
| `streamer/store.py`, `farm.py`, `layouts.py`, `app.py` | The plugin's own: its settings file, reading Farmhand, saved layouts, the web server |
| `streamer/live_stream/clips.py`, `streamer/clip_routes.py` | Clips: what went to Twitch kept five minutes, and saved as MP4s |
| `streamer/backup.py`, `streamer/backup_routes.py` | The copy of its settings kept in Farmhand, and Restore |
| `page/` | The page, a small Vite build of its own (`npm run build` puts it in `streamer/web/`); `src/stream/TwitchSettings.jsx` the Twitch settings window |
| `tests/` | Tests against stand-ins for Farmhand's plugin API and ffmpeg (`python -m pytest -q`) |

## Build it

On the machine that will run it (Docker installed), from a copy of this repository:

```bash
git clone https://github.com/The-Original-Reth/farmhand-twitch-plugin.git && cd farmhand-twitch-plugin
docker build -t farmhand-twitch .
```

## Where it saves

Like Farmhand, the plugin keeps everything in one **save location** on the NAS, set on its settings (Farmhand's
**Settings** page, under its name): the share's address as `\\server\share\folder` with its login. The plugin mounts it
itself (its container has `SYS_ADMIN` and `DAC_READ_SEARCH` for that, as Farmhand's has) and uses a folder inside it
for each thing it keeps, made if it isn't there:

- **Stream folder** (`Twitch stream`): the stream's pictures (`images/`), slideshows (`slideshows/<name>/`) and music
  (`music/`). Pictures can be PNG, JPEG, WebP or SVG. It isn't the YouTube plugin's `stream` folder, so the two streams
  never share pictures or music by accident; choose the same folder with **Change…** if you want them to.
- **Twitch clips** (`Twitch clips`): where **Save clip** puts its MP4s.

Each is shown as people reach it on the network, with a **Change…** to put it in another folder of the save location.
The password is kept in the plugin's own volume and never comes back out. Until a save location is set, the plugin uses
the folders its container is given, `/media` and `/clips` (`./media` and `./clips` beside its compose file).

## Settings backup in Farmhand

Farmhand keeps a copy of everything set up on the plugin, in Farmhand's own settings folder on the NAS: the stream's
settings and channel name, **the stream key**, **the Twitch sign-in** (the application's Client ID and secret, and the
sign-in itself), the Twitch extras, the saved layouts, the clip length and the save location (its share and login
name). Every 30 seconds the plugin looks whether any of it changed and, when it has, gives Farmhand the new copy (once
after every start, too, and every few hours as Twitch renews the sign-in). The copy only ever travels over Farmhand's
plugin API, with the plugin's token, and the plugin never prints it.

Left out, and never overwritten by a restore: whether the stream is live now (a rebuilt plugin doesn't go live by
itself), the save location's **password** (Farmhand never keeps a share's password, so type it again on the plugin's
settings after restoring) and the cameras last heard of from Farmhand (it's asked for them again within a minute).

It needs the `stream:backup` permission, **Allow**ed for the plugin on Farmhand's **Plugins** page; until then the
plugin's page says Farmhand isn't keeping a copy. To give a rebuilt plugin its settings back, press **Restore** by it on
Farmhand's **Plugins** page: the plugin fetches the copy from Farmhand itself (`POST /api/farmhand-backup/restore`). A
stream that's live keeps going as it is; what was restored is used from the next **Go live**.

## Clips

The **Clip** drop-down on the page says what to clip: **Stream**, or any camera Farmhand can see.

- **Stream:** **Save clip** saves the last stretch of what went to Twitch, at once: from 1 second to 5 minutes (3
  seconds unless changed), copied as it is with no compressing again. It starts on the whole frame at or just before
  the time asked for (one comes every 2 seconds), so a clip can be up to 2 seconds longer than asked.
- **A camera:** **Record clip** records the next stretch from that camera, straight from it, in the background.

Clips are named for when they were taken, e.g. `2026-11-12 18-26-03 (30 s).mp4`, and the page lists the newest ten.

## Run it

The whole install, step by step, is in [INSTALL.md](INSTALL.md); this is the short version. It runs on any machine on
the farm's network that reaches Farmhand's API port (4545) and the cameras, the YouTube plugin's machine included.

```bash
sudo mkdir -p /opt/farmhand-twitch && cd /opt/farmhand-twitch
sudo curl -fsSLo docker-compose.yml https://raw.githubusercontent.com/The-Original-Reth/farmhand-twitch-plugin/main/docker-compose.yml
sudo curl -fsSLo update.sh https://raw.githubusercontent.com/The-Original-Reth/farmhand-twitch-plugin/main/update.sh
sudo docker compose up -d --build
```

Update it later with `sudo sh update.sh` in that folder: it builds the new version while the stream keeps going, then
swaps the container, trying again until the new one is up (INSTALL.md, "Updating").

It answers at `http://<that machine>:8081`. Built from a copy of the repository instead (`docker build -t
farmhand-twitch .`), remove the compose file's `build:` line.

### An NVIDIA card

As in the YouTube plugin: ffmpeg compresses the stream on an NVIDIA card (NVENC) when the container can reach it, and
unpacks and fits each camera's video on it too (NVDEC and CUDA's scaler), handing the cameras to the picture as raw
frames, so the processor only lays out the grid; on the processor otherwise (the page says which while live, and why the
cameras aren't on the card when it tried and couldn't). A camera the card can't unpack is read on the processor on its
own. The compose file has the `devices:` and library lines to uncomment (`libnvidia-ptxjitcompiler.so.1` is what lets
the cameras be fitted on the card), and the YouTube plugin's README
(["An NVIDIA card"](https://github.com/The-Original-Reth/farmhand-youtube-plugin#an-nvidia-card)) has the driver set-up
for a Proxmox container. `FARMHAND_STREAM_CAMERAS` (`auto` or `cpu`) says where the cameras are unpacked; either way they
reach the picture as raw frames, never as JPEGs. Two plugins on
one card each compress their own picture: a GeForce card with driver 550 or later allows 8 at once (each plugin uses
one, two for a moment while a new layout takes over), and the cameras don't count against it. The card is shared with
anything else given it, so it isn't trusted from Go live on: whenever the picture fails, the card is tried again. One
that won't open another session (or is gone) leaves the stream to be compressed on the processor from the next picture
on, and the page and Farmhand's Stream control say so; once it takes it again, the next picture is back on the card. A
camera that left the card tries it again the next time it's read, and where the cameras are unpacked is tried again at
the next Go live or new layout.

## Add it to Farmhand

1. In Farmhand, open the **Plugins** page (in the menu, under Settings).
2. Under **Add a plugin**, type its address, e.g. `http://192.168.10.215:8081`.
3. Farmhand shows what it wants: your printers' cameras and what they're printing. Say yes.
4. Farmhand shows `FARMHAND_URL` and `FARMHAND_TOKEN` **once**. Put them in `twitch.env` beside the compose file, and
   start it again: `sudo docker compose up -d --force-recreate`.

**Twitch** appears in Farmhand's menu. There, open **Twitch settings** and paste the stream key (on Twitch: Creator
Dashboard → Settings → Stream → Primary Stream key → Copy).

## Trying it out without Twitch

Set `STREAM_TEST_DESTINATION` to an RTMP receiver, e.g. [MediaMTX](https://github.com/bluenviron/mediamtx)
(`docker run -d --name mediamtx -p 1935:1935 -p 8554:8554 bluenviron/mediamtx:1.9.3`):

```
STREAM_TEST_DESTINATION=rtmp://192.168.10.215:1935/live
```

Paste any stream key in Twitch settings (e.g. `farmtest`): the stream goes to `rtmp://192.168.10.215:1935/live/farmtest`,
and Twitch is never sent anything. Watch it with `ffplay rtsp://192.168.10.215:8554/live/farmtest`.

## Settings (environment variables)

| Variable | What it is |
|---|---|
| `FARMHAND_URL`, `FARMHAND_TOKEN` | Where Farmhand's plugin API is, and this plugin's token (from the Plugins page) |
| `PORT` | Where it listens inside the container (8080; the compose file publishes it on 8081) |
| `STREAM_DATA` | Its settings folder (`/data`: a volume) |
| `STREAM_FOLDER` | The stream folder until a save location is set (`/media`: a mount) |
| `STREAM_FOLDER_SHOWN_AS` | Optional: the stream folder as people reach it over the network, shown on the page |
| `STREAM_CLIPS` | The clips folder until a save location is set (`/clips`: a mount) |
| `STREAM_CLIPS_SHOWN_AS` | Optional: the clips folder as people reach it over the network, shown on the page |
| `STREAM_TEST_DESTINATION` | Optional: an `rtmp://` address the stream goes to instead of Twitch |
| `FARMHAND_STREAM_ENCODER` | `auto` (default), `nvenc` or `cpu` |
| `FARMHAND_STREAM_CAMERAS` | `auto` (default: unpacked and fitted on an NVIDIA card when it works) or `cpu` |

## Developing

```bash
pip install -r requirements-dev.txt && python -m pytest -q
cd page && npm install && npm run build                      # the page, into streamer/web
STREAM_DATA=./data STREAM_FOLDER=./media python -m streamer  # the plugin on :8080 (ffmpeg on the PATH to go live)
cd page && npm run dev                                       # the page on :3638, its API passed to :8080
```

The history before the first Twitch commit is the YouTube plugin's, which this began as a copy of.

### Its twin, the YouTube plugin

The YouTube plugin (farmhand-youtube-plugin) is the same code with a different destination: most files differ only in
the word "Twitch" or "YouTube". A fix to the shared engine (live_stream/, clips, mounts, backup, the page's stream
components) belongs in both; compare the file side by side first, with the names swapped.

These differences are on purpose, and stay:

- What's only here: the Twitch sign-in that keeps the channel's title (twitch_title.py, twitch_routes.py), the channel name for the page's links, and the Twitch extras switches (live_stream/twitch_choices.py).
- Where the stream goes, and its sizes (live_stream/constants.py): YouTube Live with 720p, 1080p and 2K; Twitch's
  global ingest with 720p and 1080p.
- When a sender ffmpeg can't be started at all, the YouTube plugin stops the stream, as if Stop were pressed, rather
  than leave a YouTube broadcast with nothing going to it. The Twitch plugin says so and tries again every few seconds.
- Following Farmhand's Stream control (stream_control.py, choices.py, runner.py): the YouTube plugin downloads
  Stream control's files and sends its design together with the YouTube title, description and broadcast; the Twitch
  plugin follows it with its own `follower`, and its title goes to Twitch through twitch_title.py. Going live and
  Stop are kept in order by different code in each (runner.py).
- A stalled connection to the platform is caught by different code: `Buffer.sender_stuck` and `_restart_sender` in
  the YouTube plugin, `Buffer.stuck` and `_check_sender` in the Twitch plugin. Both give up after 30 s.
- The stream folder's default name is "stream" in the YouTube plugin and "Twitch stream" in the Twitch plugin, so
  the two never share pictures or music unless the operator chooses to.
