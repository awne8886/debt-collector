<div align="center">

# 💸 Debt Collector

**A moderation, community and music bot for Discord — with a sense of humour and a very long memory.**

![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)
![discord.py](https://img.shields.io/badge/discord.py-2.7%2B-5865F2?logo=discord&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-Atlas-47A248?logo=mongodb&logoColor=white)
![yt-dlp](https://img.shields.io/badge/music-yt--dlp%20%2B%20ffmpeg-FF0000?logo=youtube&logoColor=white)
![Hosted on Render](https://img.shields.io/badge/hosted%20on-Render-46E3B7?logo=render&logoColor=black)

*Slash commands **and** prefix commands. Per-server settings. Zero bill collectors required.*

</div>

---

## ✨ What it does

| | Feature | Highlights |
| --- | --- | --- |
| 🛡️ | **Moderation** | `ban`, `kick`, `softban`, `tempban`, `massban` (with preview), `timeout`, warnings, numbered case book, `purge` filters, `lock`, `slowmode`, `quarantine` |
| 🚨 | **Protection** | Raid mode (auto-arms on join spikes), join screening for alts / ban evasion, automod for invites, links, spam, caps and mass mentions |
| 🎶 | **Music** | YouTube & YouTube Music in voice: queue, loop, seek, volume, vote-skip, auto-leave |
| 🤖 | **AI chat** | Configurable assistant with personas, per-channel / per-user behaviour and provider fallback (OpenRouter, Gemini, Groq) |
| 🎫 | **Tickets** | Button-panel private tickets with staff roles, logs and transcripts |
| 🏷️ | **Roles** | Reaction roles, join roles, bulk role tools |
| 📣 | **Community** | Welcomer / leaver messages, starboard, polls, sticky messages, reminders, AFK, tags |
| 🔧 | **Admin tooling** | Settings export / import, modlog and message log, `/diagnose` health check, `/errors` runtime error browser |

Everything is a **hybrid command**: use `/ban` or `!ban`. The prefix is per-server (`!` by default) and changes with `/set prefix`.

---

## 🚀 Quick start

### 1. Requirements

* **Python 3.11**
* A **Discord bot token** ([Developer Portal](https://discord.com/developers/applications)). Under **Bot → Privileged Gateway Intents**, enable **Server Members Intent** and **Message Content Intent** before starting the bot, otherwise it exits at startup with `PrivilegedIntentsRequired`
* A **MongoDB** database (a free Atlas cluster is plenty) — all per-server settings live there
* For music: **ffmpeg** (bundled via `imageio-ffmpeg`) and a **JavaScript runtime** (`deno`, `node` or `bun`) on `PATH`

### 2. Install

```bash
git clone https://github.com/awne8886/debt-collector.git
cd debt-collector
pip install -r requirements.txt
```

### 3. Configure

Set these environment variables (a `.env` loader is not used, so export them or set them in your host's dashboard):

```bash
export DISCORD_TOKEN="your-bot-token"
export MONGO_URI="mongodb+srv://user:pass@cluster/db"
```

### 4. Add the bot to a server

In the [Developer Portal](https://discord.com/developers/applications), open your application and use its **Installation** (or **OAuth2**) page to generate an invite link. Include the `bot` and `applications.commands` scopes, grant the permissions the bot needs in your server (for music: **Connect** and **Speak** in the voice channel), and open the link to add it to your server.

### 5. Run

```bash
python main.py
```

Slash commands sync automatically whenever the command set changes (set `SYNC_COMMANDS=1` to force a sync on the next start).

---

## 🔑 Environment variables

### Required

| Variable | Meaning |
| --- | --- |
| `DISCORD_TOKEN` | Your bot token |
| `MONGO_URI` | MongoDB connection string. Client defaults: `timeoutMS=8000`, `connectTimeoutMS=5000`, `serverSelectionTimeoutMS=5000`; options written in the URI win |

### Optional

| Variable | Meaning |
| --- | --- |
| `DEFAULT_PREFIX` | Fallback prefix used in DMs and when a server's stored prefix is missing. New servers are saved with `!` (change it per server with the prefix command) |
| `SUPERUSER_IDS` | Comma/space separated user IDs that bypass every permission check, rate limit and owner check in every server (and see all servers' errors). When set, exactly these IDs are used; when unset a built-in list applies |
| `SYNC_COMMANDS` | Set to `1` to force a slash-command sync on start (otherwise it only syncs when commands change) |
| `MONGO_DB_NAME`, `MONGO_SETTINGS_COLLECTION`, `MONGO_AI_COLLECTION` | Override database / collection names |
| `OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY` | AI providers; any subset works, the rest are skipped |
| `OPENROUTER_MODEL`, `GEMINI_MODEL`, `GROQ_MODEL` | Pick the model each provider uses |
| `LOG_LEVEL` | Logging verbosity |
| `ERROR_BUFFER_SIZE` | How many distinct errors `/errors` remembers |
| `ERROR_PERSIST` | Also store errors in MongoDB |
| `AFK_GRACE_SECONDS` | Grace period before a message cancels AFK |
| `PORT` | Starts the keep-alive / health HTTP server on this port (Render sets it); see [Health checks](#health-checks-and-diagnostics) |
| `ATTACHMENT_CACHE_MB` | Memory budget for the message-log attachment cache (default `24`) |
| `ATTACHMENT_CACHE_TTL_S` | Seconds a cached attachment is kept (default `21600`) |
| `MEMORY_LIMIT_MB` | Instance memory limit `/diagnose` compares against (`512` on Render) |

### Music

| Variable | Default | Meaning |
| --- | --- | --- |
| `YTDL_PROXY` | unset | Proxy for all YouTube traffic, e.g. `http://user:pass@host:port`. Use `http://`: ffmpeg can't fetch audio through `socks5://` |
| `YTDL_PLAYER_CLIENTS` | yt-dlp's choice | YouTube clients for the first attempt, e.g. `tv_simply,web_embedded` |
| `YTDL_CLIENT_ROTATION` | `on` | `off` uses only the first attempt (see [How YouTube playback works](#how-youtube-playback-works)) |
| `YTDL_ATTEMPT_BUDGET` | `75` | Seconds after which no further client groups are tried for one request |
| `YTDL_COOKIES_FILE` | unset | Cookies file passed to yt-dlp |
| `YTDL_CACHE_DIR` | temp folder | Where yt-dlp caches YouTube's player code between plays |
| `YTDL_WARP` | `auto` | Cloudflare WARP for YouTube: `auto` when YouTube blocks the host's IP, `on` always, `off` never (see below) |
| `WARP_IPV6` | off | `1` also sends IPv6 through WARP. Off by default: YouTube treats WARP's IPv6 exits as region-locked and bot-checks them more |
| `WARP_DIR` | temp folder | Where the WARP registration and the `wireproxy` binary are kept on disk |
| `WIREPROXY_PATH` | download | Use this `wireproxy` binary instead of downloading the pinned release (see `scripts/fetch_wireproxy.py`) |
| `MUSIC_WARMUP` | `on` | `off` skips the YouTube check the bot runs once at startup |
| `PREVIEW_RUN_BOT` | unset | `1` lets a Render pull-request preview log in to Discord (see below) |
| `FFMPEG_PATH` | auto | Path to an ffmpeg binary |
| `MUSIC_DEFAULT_VOLUME` | `50` | Starting volume, 0-150 |
| `MUSIC_MAX_DURATION` | `10800` | Longest single track in seconds |
| `MUSIC_MAX_PLAYLIST` | `50` | Most tracks taken from one playlist link |

---

## 🎶 Music

Play YouTube and YouTube Music in a voice channel. The bot joins the channel you are in, so just run `/play` (or `!play`) with a link or a search.

| Command | What it does |
| --- | --- |
| `/play <link or search>` (`!p`) | Play a YouTube / YouTube Music video or playlist link, or the top search result |
| `/playnext <link or search>` (`!pn`) | Same, but queued to play right after the current track |
| `/pause`, `/resume` | Pause / resume |
| `/skip` (`!s`) | Skip. The requester and staff skip instantly, everyone else votes (majority of listeners) |
| `/stop` | Stop and clear the queue, staying in the channel |
| `/leave` (`!dc`) | Disconnect and clear the queue |
| `/nowplaying` (`!np`) | Current track with a progress bar |
| `/queue` (`!q`) | Show the queue |
| `/queue shuffle`, `/queue move <from> <to>` | Reorder waiting tracks |
| `/queue remove <n>` | Remove a track (its requester, or staff) |
| `/queue clear`, `/queue skipto <n>` | Staff, or the only listener |
| `/volume [0-150]` (`!vol`) | Show or set the volume (default 50) |
| `/loop [off\|track\|queue]` | Loop the track or the queue; no argument cycles through the modes |
| `/seek <time>` | Jump within the track: `1:30`, `90` or `1m30s` |

"Staff" means Manage Channels, Move Members or Administrator. The bot leaves 3 minutes after the queue finishes, or 2 minutes after everyone else has left. The queue holds up to 100 tracks per server. Only YouTube links are accepted (`youtube.com`, `music.youtube.com`, `youtu.be`); anything else is treated as a search or rejected.

### Music hosting requirements

* **Bot permissions:** *Connect* and *Speak* in the voice channels it should use (and it must not be server-muted).
* **PyNaCl**, **davey** (voice end-to-end encryption) and **yt-dlp** come from `requirements.txt`. `davey` is pinned below 0.2: with 0.2 and discord.py 2.7.1 the bot shows as speaking but nobody hears it. The bot logs a warning at startup if that combination comes back, and logs `DAVE ... ready=` for each track it plays.
* **ffmpeg** is used from `FFMPEG_PATH`, then `PATH`, then the static build bundled by `imageio-ffmpeg`, so a plain `pip install -r requirements.txt` is enough.
* **A JavaScript runtime** (`deno`, `node` or `bun`): current yt-dlp needs one to read YouTube. `requirements.txt` installs deno through `yt-dlp[deno]`, so nothing extra is needed. The bot also looks in `/opt/render/project/.deno/bin`, `~/.deno/bin` and `~/.bun/bin` and adds them to `PATH` itself, so a Deno installed during a Render build is found even though Render doesn't put it on `PATH`.
* **libopus** is optional. Without it the bot falls back to ffmpeg's Opus output and a volume change restarts the current track from where it was.
* **YouTube bot checks:** many datacenter IPs get *"Sign in to confirm you're not a bot"*. YouTube decides this by the host's IP address, so a fix needs one of the options under [Getting past YouTube's bot check](#getting-past-youtubes-bot-check).
* Keep `yt-dlp` current (`pip install -U yt-dlp`); YouTube changes break old versions.
  Hosts that cache packages between builds (Render) keep an old copy until the minimum
  version in `requirements.txt` is raised or the build cache is cleared. The bot logs
  the yt-dlp version it is running the first time it uses YouTube.

### 🩺 Music troubleshooting

When something goes wrong, ask the bot first. Admins can run:

| Command | Shows |
| --- | --- |
| `/errors music [lines]` | The music player's recent log: voice state, yt-dlp, the stream host, every ffmpeg message and whether audio actually flowed |
| `/errors` | Deduplicated runtime errors (music warnings and ffmpeg output land here too) |
| `/errors detail <id>` | Full traceback for one error |
| `/diagnose` | Gateway latency, database, background loops and missing permissions |

The same lines are printed to the host's logs (Render → **Logs**), tagged `[g:<server id>]`, with ffmpeg's own output prefixed `[ffmpeg pcm]` / `[ffmpeg opus]`.

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Says "Now playing" but silent, log has `NO JavaScript runtime` | yt-dlp can't solve YouTube's challenge, so the stream is refused or throttled | Install Deno in the build step (below); check the `music env:` lines at startup |
| `/errors music` shows `ffmpeg delivered NO data` | YouTube blocked or stalled the stream | Refresh `YTDL_COOKIES_FILE`, update yt-dlp |
| `ffmpeg: ... 403 Forbidden` | Expired or refused stream URL | Same as above; URLs are resolved right before playback, so it's the runtime or cookies |
| `I might not be heard: missing the Speak permission` | Channel permission | Grant *Speak*, un-mute the bot; in Stage channels invite it to speak |
| `DAVE session still not ready` | Voice encryption handshake slow | Usually clears on the next track; make sure `davey` is installed |
| Sign in to confirm you're not a bot | YouTube flags the host's IP | See [Getting past YouTube's bot check](#getting-past-youtubes-bot-check): player clients, a proxy, or cookies |
| Memory near 512 MB on Render | yt-dlp + ffmpeg at once | Only one yt-dlp run happens at a time; check the `Memory:` log lines |

---

### How YouTube playback works

YouTube answers its different apps ("clients": web, TV, iOS, Vision Pro, Android VR, ...)
differently, and which ones work depends on the host's IP address, on whether cookies
are sent, and on YouTube's changes from week to week. Like the Lavalink YouTube plugin
most large music bots use, the bot doesn't rely on one client:

1. It first asks with `visionos, ios_producer, android_vr` without cookies: they need no
   JavaScript, so yt-dlp doesn't start deno, which is fast and keeps memory low (deno
   can push a 512 MB Render instance over its limit). `YTDL_PLAYER_CLIENTS`, if set,
   goes first instead.
2. If that gives no playable audio, it tries yt-dlp's own choice (with your cookies),
   then with cookies `tv_samsung, tv, web_embedded, mweb, web_music`, then without
   cookies `tv_samsung, web_embedded, mweb, tv_simply, web_music`. Cookie-less clients
   only work in a request without cookies, so those attempts drop them.
3. Whichever group worked is tried first from then on, and the log says
   `YouTube is answering through ...` when that changes.
4. If a track stops within seconds of starting (YouTube refused the stream), that group
   is set aside and the track is restarted once with the next one.

At startup the bot resolves one known video in the background (switching to WARP if
YouTube blocks the host) and settles on a group that plays quickly, so the first `/play`
doesn't wait through failing clients. Each failed attempt is logged with yt-dlp's
reasons (`yt-dlp failed for ... via ...`), which is the first place to look when music
stops working.

**Render pull-request previews** copy the production environment, bot token included.
A preview therefore doesn't log in to Discord (two copies of the bot would answer every
command and keep kicking each other out of voice). Instead it tests every YouTube client
from Render's network, including fetching a few seconds of audio with ffmpeg, and logs
lines starting with `probe OK` / `probe FAIL` and a `YouTube probe finished` summary. Set
`PREVIEW_RUN_BOT=1` on a preview to run the bot there anyway.

### Built-in Cloudflare WARP (free)

Many hosts, Render included, have IP addresses YouTube refuses outright (`HTTP Error 403`
on its API, or "Sign in to confirm you're not a bot" for every client). When the bot
sees that, it routes YouTube through [Cloudflare WARP](https://one.one.one.one/), a free
VPN, by itself:

1. It registers a free WARP device with Cloudflare (a new WireGuard key, made locally).
2. It downloads [`wireproxy`](https://github.com/windtf/wireproxy) v1.1.3, a userspace
   WireGuard client that needs no root, and checks it against the release's SHA-256.
3. It runs it as an HTTP proxy on `127.0.0.1` and confirms through Cloudflare's trace page
   that traffic really leaves through WARP.

yt-dlp and ffmpeg then both use the tunnel, so the audio comes from the same IP as the
lookup. The log shows `WARP is up` with the exit location.

The bot remembers both decisions in the database, so a redeploy is fast:

* `music:warp_needed`: when YouTube refuses the host, the time is saved. For 7 days after
  that, with `YTDL_WARP=auto`, the bot starts WARP at boot before its first YouTube
  request instead of spending ~30 s on refused direct attempts. A later successful direct
  request clears it.
* `music:warp_account`: the WARP registration (including its WireGuard private key, so
  treat the database as sensitive). It is reused on every boot; a new device is only
  registered when none is stored or Cloudflare stops accepting the stored one.

`python scripts/fetch_wireproxy.py` downloads the pinned `wireproxy` into `./bin/` at
build time (checking its SHA-256); set `WIREPROXY_PATH` to the printed path to skip the
10 MB download at every boot.

Nothing needs configuring; set
`YTDL_WARP=off` to disable it, or `on` to use it from the start. `YTDL_PROXY` always takes
precedence. YouTube blocks some WARP addresses too; if it does, a residential proxy
(below) is the next step.

### Getting past YouTube's bot check

"Sign in to confirm you're not a bot" means YouTube has flagged the IP address the bot
runs on. Most cloud and free hosts share flagged addresses. Try these in order:

1. **Update yt-dlp** (`pip install -U yt-dlp`) and restart. Old versions fail more often.
2. **Let the client rotation work.** The bot already tries the clients listed under
   [How YouTube playback works](#how-youtube-playback-works). To put a specific group
   first, set `YTDL_PLAYER_CLIENTS`.
3. **Use a proxy (no cookies needed).** Set `YTDL_PROXY` and the bot sends all YouTube
   traffic, audio included, through it. The bot check then sees the proxy's IP. YouTube
   ties each audio URL to the IP that asked for it, and ffmpeg (which fetches the audio)
   only supports HTTP proxies, so give an `http://` proxy URL:
   * A **residential proxy** is the most reliable. Use its `http://user:pass@host:port` URL.
   * **Cloudflare WARP** is free. Run [`wgcf`](https://github.com/ViRb3/wgcf) to make a
     WireGuard profile, then [`wireproxy`](https://github.com/whyvl/wireproxy) to expose
     it as a local HTTP proxy (an `[http]` section), and set
     `YTDL_PROXY=http://127.0.0.1:<port>`. YouTube flags some WARP addresses too, so
     results vary.
   * A home PC or Raspberry Pi running a small proxy (for example `microsocks`) also works,
     because home IPs are rarely flagged.
4. **Proof-of-origin tokens.** Install the
   [`bgutil-ytdlp-pot-provider`](https://github.com/Brainicism/bgutil-ytdlp-pot-provider)
   yt-dlp plugin and run its token server. yt-dlp picks the plugin up on its own. This helps
   with YouTube 403 errors and on lightly flagged IPs, but it won't clear a hard IP block.
5. **Cookies** (`YTDL_COOKIES_FILE`, Netscape format). Use a throwaway Google account:
   YouTube can ban accounts it sees used this way. yt-dlp updates the file as it goes;
   if the file is read-only, the bot copies it to the temp folder and uses the copy.
   * **Export:** sign in to YouTube in a private window, export the youtube.com cookies
     in Netscape format (for example with the Cookie-Editor extension), then close the
     window without signing out, so the browser doesn't rotate the exported cookies.
   * **Render:** add the file under the service's Environment > Secret Files as
     `cookies.txt`, and set `YTDL_COOKIES_FILE=/etc/secrets/cookies.txt`.
   * Cookies expire. When the bot check comes back, export a fresh file.
   * Cookies can also make things worse: with them, yt-dlp can't use the clients that
     don't take cookies, and YouTube may restrict a flagged account. The rotation also
     tries without cookies, so playback can still work when the cookies don't.

Running the bot on a home connection instead of a datacenter also avoids the check.

The bot is at 94 of Discord's 100 global slash commands, so there are 6 left before new
commands need to be grouped.

---

## 🛠️ Operations

### Health checks and diagnostics

With `PORT` set the bot serves:

* `GET /` (and `HEAD /`): always `200 OK`. Point keep-alive pingers (UptimeRobot,
  Pulsetic) here.
* `GET /health`: JSON `{status, ready, latency_ms, guilds, uptime_s, rss_mb, ...}` plus
  peak memory, event-loop lag, cache and buffer sizes, task counts and the deployed
  commit. It returns `200` while the Discord gateway is ready with a finite latency, and
  during the first 3 minutes after start (previews included); otherwise, and while
  shutting down, `503`. It never touches the database. Point alerting monitors here and
  alert on non-200.

Requests are not written to the access log. Every 30 minutes the bot logs one
`Memory: rss_mb=... guilds=... settings_cache=... attachment_cache_bytes=...` line.

`/diagnose` (administrators) shows the same numbers and more: gateway latency and
uptime, database ping and cache hit rate, memory against the instance limit, event-loop
lag over the last 5 minutes (high values mean something blocked the bot), Python and
library versions, voice connections and the YouTube/WARP route, the state of every
background loop, the features enabled in the server and any missing permissions.

### Clean shutdown

On `SIGTERM` (Render sends it on every deploy and restart) or `SIGINT` the bot logs
`Shutting down (SIGTERM)`, stops reconnecting, and within 20 seconds: saves the AI
conversation buffer, leaves voice channels, closes its HTTP session and the MongoDB
client, stops Cloudflare WARP, and closes the gateway connection.

### Counting

Counting messages may be a plain number, a spelled-out number (`twenty two`) or a small
calculation. The calculator is restricted on purpose (nothing is evaluated as Python):
numbers (including `1e2` and `0x10`), `+ - * / // %`, `**` or `^` for powers, brackets,
and `sqrt(x)` / `abs(x)`. Exponents go up to 64, every intermediate value must stay
within ±10^15, and only the first 12 words of a message are looked at. Saves
(`/counting set_saves`) are counted per member, per server, per day, and the "Save
Streak" button keeps working after a restart.

## ☁️ Deploying on Render

1. Create a **Web Service** (or Background Worker) from this repo, runtime **Python 3**.
2. **Build command** — installs dependencies and Deno:

   ```bash
   pip install -r requirements.txt && curl -fsSL -o /tmp/deno-install.sh https://deno.land/install.sh && DENO_INSTALL=/opt/render/project/.deno sh /tmp/deno-install.sh
   ```

3. **Start command:** `python main.py`
4. Add `DISCORD_TOKEN` and `MONGO_URI` (plus any optional variables) under **Environment**.
5. For YouTube cookies, add a **Secret File** and set `YTDL_COOKIES_FILE` to its path.

The bot runs a small keep-alive web server on `$PORT`, so Render's health checks pass.

---

## 🗂️ Project layout

`main.py` only imports modules, in a fixed order: importing `core.bot` creates the bot,
and importing each `features.*` package registers its commands, listeners, loops and
views (`core/registry.py` collects the loops and views; `setup_hook` starts them in
that order). `features.pipeline` comes last because it overrides `on_message`. A
feature that is a package imports its submodules from its `__init__.py` in the same
order the code used to have, and loggers are children of `debt-collector`
(`debt-collector.ai.handler`, `debt-collector.music.player`, ...), so a log line names
the module that wrote it. Dependencies point one way: `utils` -> `core` ->
`features` / `cogs`.

| Path | What it owns |
| --- | --- |
| `main.py` | The ordered import list, then `core.runner.run()` |
| `core/bot.py` | `DebtCollectorBot`, the `bot` / `settings_manager` singletons, `setup_hook`, the AI history flush, clean `close()` |
| `core/settings.py` | MongoDB settings manager: per-guild cache, `fetch_settings` / `push_fields` / `drop_fields`, cache warm-up |
| `core/config.py` | Logging setup, environment constants, superusers, `DEFAULT_SETTINGS` |
| `core/registry.py` | `STARTUP_LOOPS`, `PERSISTENT_VIEWS`, `DYNAMIC_ITEMS` (filled on import) |
| `core/runner.py`, `core/lifecycle.py` | Process entry, SIGTERM/SIGINT shutdown, the reconnecting gateway supervisor |
| `core/checks.py`, `core/permissions.py` | Global rate limit / staff gate; permission predicates and superusers |
| `core/modlog.py` | Mod-log posts, mod case records, the after-invoke mod-log hook |
| `core/errors.py`, `core/stats.py`, `core/web.py`, `core/helpers.py` | Error recorder; runtime stats; `/` and `/health` HTTP server; shared helpers |
| `features/ai/` | The AI chat: `config` (ai_config, models, presets), `abuse` (spam filters), `history` (channel memory + flush loop), `quota`, `prompt` (system prompt, personas, transcript), `providers` (OpenRouter / Gemini / Groq), `handler` (`_handle_ai`) |
| `features/ai_commands/` | `/ai` group (`group`, `personas`, `tuning`, `models`, `admin`), `/ask` and `/aiopt` (`public`) |
| `features/moderation/` | `actions` (ban/kick/timeout), `warns`, `channels` (lock/slowmode/nickname), `cases` (/case, /tempban + tempban_loop), `massban` |
| `features/modmail/` | Tickets: `config`, `transcript`, `tickets` (panel/close views, open/close flow), `commands` (`/ticket`) |
| `features/help/` | `catalog` (categories, summaries), `describe`, `commands` (`/help`, `/commands`) |
| `features/counting/` | `state` (Mongo state, saves), `saves` (save button), `game` (parsing, `handle_counting`), `commands` (`/counting`) |
| `features/automod/` | `filters` (`_handle_automod`), `commands` (`/automod`) |
| `features/automations/` | `autoreact_rules`, `autorespond` (`_apply_guild_automations`, `/autorespond`), `autoreact` (`/autoreact`) |
| `features/starboard/`, `features/greeter/`, `features/roles/` | Starboard (`render`, `listener`, `commands`); welcome/goodbye (`render`, `handlers`, `commands`); join role, reaction roles, role commands |
| `features/info/`, `features/utility/`, `features/server_clone/` | `/ping` & co, `/diagnose`, `/permcheck`; snipe/echo/afk/emojis/tags/poll; server backup/clone/rollback |
| `features/reminders.py`, `features/remindme.py` | Server reminders (`/remind`, reminder_loop); personal reminders (`/remindme`, personal_reminder_loop) |
| `features/messagelog.py`, `features/sticky.py`, `features/purge.py`, `features/autopurge.py` | Edit/delete log and attachment cache; sticky messages; `/purge`; `/autopurge` |
| `features/raid.py`, `features/quarantine.py`, `features/screening.py` | Raid lockdown; quarantine; join screening |
| `features/server_settings.py`, `features/errors.py`, `features/reactions.py` | `/set` and settings export/import; command error handlers and `/errors`; reaction GIFs |
| `features/maintenance.py`, `features/pipeline.py` | Janitor and memory-log loops; gateway events and the ordered `on_message` pipeline (imported last) |
| `cogs/music/` | The Music cog (loaded as an extension): `helpers`, `trace` (`MusicTrace` log buffer behind `/errors music`, ffmpeg stderr capture), `player` (`GuildPlayer`: ffmpeg source, voice checks, audio watchdog), `cog_commands` (the commands, a mixin), `cog` (`MusicCog`: one-at-a-time extraction, startup report, `setup`) |
| `utils/ytdl/` | Blocking yt-dlp helpers: `options` (yt-dlp options, PATH/Deno fix-ups, cookie handling, log redaction), `models`, `streams`, `routing` (client rotation, WARP route, warm-up), `resolve` (stream URL checks and logging), `diagnostics` (environment report, memory snapshot) |
| `utils/warp.py` | Cloudflare WARP proxy (wireproxy). Kept as one module: its state is module globals that most functions rebind |
| `utils/music.py`, `utils/pagination.py`, `utils/attachment_cache.py`, `utils/runtime_stats.py`, `utils/safe_math.py` | Queue/URL/timing helpers; embed paging; attachment LRU; memory and loop-lag numbers; the counting calculator |

## Where to look when something breaks

| Symptom | Start here | Log logger / notes |
| --- | --- | --- |
| AI doesn't reply | `features/ai/handler.py` (`_handle_ai`), then `features/ai/abuse.py` | `debt-collector.ai.handler`: "AI skipped a message in guild ... settings could not be loaded" means Mongo was unreachable |
| AI ignores personas / per-user instructions | `features/ai/prompt.py` (`build_system_prompt`), `features/ai/config.py` (`ai_config`) | Personas are stored at `ai.personas.<user_id>` / `ai.channel_personas.<channel_id>`; edits in `features/ai_commands/personas.py` |
| AI replies are empty, slow or "all providers failed" | `features/ai/providers.py` | `/ai providers`, `/ai stats` |
| AI forgets the conversation | `features/ai/history.py`, `core/bot.py` (`ai_flush`) | `ai_history` collection, 30-day TTL |
| Settings lost / reset, "database temporarily unreachable" | `core/settings.py` | WARNING "Settings read failed for guild ..." (not cached, retried on next access) |
| Music won't play, skips or stops | `cogs/music/player.py`, then `utils/ytdl/routing.py` | `/errors music` (last 250 music log lines), `debt-collector.music.*`; `/diagnose` shows the YouTube/WARP route |
| Music command errors | `cogs/music/cog_commands.py`, `cogs/music/cog.py` | |
| YouTube "sign in / not a bot" | `utils/ytdl/routing.py`, `utils/warp.py` | See "Getting past YouTube's bot check" below |
| Modmail tickets | `features/modmail/tickets.py` (open/close, buttons), `features/modmail/commands.py` | `debt-collector.modmail.*` |
| Reminders don't fire | `features/reminders.py` (server), `features/remindme.py` (personal) | Both loops appear in `/diagnose` |
| Automod false positives / misses | `features/automod/filters.py` | `/automod` status |
| Counting | `features/counting/game.py`, `features/counting/state.py` | Save button: `features/counting/saves.py` |
| Bans, timeouts, cases, tempbans | `features/moderation/` | `core/modlog.py` for mod-log posts |
| `/help` missing a command | `features/help/catalog.py` (`COMMAND_CATEGORY`) | on_ready logs uncategorised commands |
| Bot won't start, a loop isn't running | `core/runner.py`, `core/bot.py` (`setup_hook`), `core/registry.py` | `/diagnose` lists every loop; `/health` for liveness |
| Slow bot, heartbeat warnings | `/diagnose` event-loop lag, `tests/test_no_blocking_db.py` | A synchronous Mongo call on the event loop is the usual cause |
| Shutdown / restarts on Render | `core/lifecycle.py`, `core/bot.py` (`close`) | |

---

## 🧪 Tests

```bash
MONGO_URI="mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=200" python -m pytest -q
```

The Mongo client connects lazily, so no database is needed. CI runs the same suite and
`ruff check --select F,E9,B,S102,S307,ASYNC .` on every push and pull request. The music
tests alone: `python -m unittest tests.test_music`.

---

<div align="center">

Built with [discord.py](https://github.com/Rapptz/discord.py), [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg).

</div>
