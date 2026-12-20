# Telegram pipeline: downloader + publisher

Two separate processes and one queue folder between them:

```
You ──link──▶ downloader_bot ──file──▶ downloads/ ──▶ publisher_bot ──post──▶ channel
                                   (.part → final name)        (file deleted after success)
```

- **downloader_bot** accepts `http(s)://` links, downloads direct files (httpx) or page videos (yt-dlp), and replies `File downloaded: <name>`.
- **publisher_bot** checks `downloads/` every few seconds, waits until the file size stops changing, posts the file to the channel, and deletes it. Files it cannot send go to `downloads/_failed/` with a `<name>.error.txt` reason.

No database, Redis, Docker, or web server. Python and a folder.

## Requirements

- Windows 10/11, Python 3.10+ ([python.org](https://www.python.org/downloads/), check “Add python.exe to PATH” during setup).
- Two bots from [@BotFather](https://t.me/BotFather): one to download, one to publish.
- A channel where the publisher bot is an admin with permission to post messages.
- Optional: [ffmpeg](https://ffmpeg.org/). Not needed by default. Needed only if you set `YTDLP_FORMAT` to merge video and audio.

## Setup

1. Copy the project somewhere your user can write, for example `C:\telegram_pipeline`.
2. Run `scripts\setup.bat`. It creates `.venv`, installs dependencies, and copies `.env.example` to `.env`.
3. Open `.env` and fill in:
   - `DOWNLOADER_BOT_TOKEN`, `PUBLISHER_BOT_TOKEN` — tokens from BotFather;
   - `PUBLISH_CHAT_ID` — `@channel_name` or a numeric id `-100…`;
   - `ALLOWED_USER_IDS` — your Telegram id (ask the downloader bot with `/id`). Empty means anyone can use the bot. Do not leave it empty;
   - `ALLOW_PRIVATE_URLS=false` — blocks localhost and LAN links by default;
   - `ADMIN_CHAT_ID` — optional. Where to report quarantined files (your id). Send `/start` to the publisher bot first, or it cannot message you.
4. Try it: `scripts\start_all.bat` opens two minimized windows. Send the downloader a link and check that the post shows up in the channel.

## Run all the time

Each `.bat` restarts its bot 10 seconds after a crash. A bad config does not restart. See `logs\`.

To start the bots with Task Scheduler:

```powershell
# At Windows sign-in, in a console, no admin:
powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1

# At boot, no windows and no sign-in (PowerShell as administrator):
powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -Background

# Remove the tasks:
powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -Uninstall
```

Check status with `Get-ScheduledTask TelegramPipeline-*`. Also turn off sleep (Settings → System → Power).

## Logs and quarantine

- `logs\downloader.log`, `logs\publisher.log` — 5 files, 5 MB each.
- `downloads\_failed\` — files that were not published: over the size limit, empty, rejected by Telegram, or past `MAX_UPLOAD_ATTEMPTS` network failures. `<name>.error.txt` next to the file says why. Move the file back to `downloads\` to retry.

## 50 MB limit

The regular Bot API accepts uploads up to 50 MB. So:

- the downloader refuses files larger than `MAX_FILE_MB` (from `Content-Length`, or from the bytes if the server does not say), and yt-dlp picks a video format that fits the limit;
- the publisher does not send files over the limit. It moves them straight to `_failed\`;
- images over 10 MB go as documents (Telegram’s photo limit). If Telegram rejects a photo, video, or audio, the publisher tries again as a document.

## How it is built

| What | Where |
| --- | --- |
| Downloader: Telegram handlers | `downloader_bot/bot.py` |
| Downloader: httpx + yt-dlp | `downloader_bot/fetch.py` |
| Publisher: loop, send, quarantine | `publisher_bot/publisher.py` |
| Publisher: wait for a stable size | `publisher_bot/watcher.py` |
| Queue folder rules, file names | `shared/files.py` |
| Settings from `.env` | `shared/config.py` |

Queue rules:

- A direct download writes `<name>.part` and renames it to `<name>` only after success.
- yt-dlp downloads into `downloads\.staging\<id>\`, then the finished file moves to `<name>.part` and is renamed to `<name>`. A rename on the same disk is atomic, so the publisher never sees a half-downloaded file.
- The publisher takes only top-level files in `downloads\`. It skips `*.part`, `*.tmp`, `*.crdownload`, `*.ytdl`, hidden files, names starting with `.` or `~`, `desktop.ini`, and `Thumbs.db`. It does not walk subfolders.
- On startup the downloader deletes leftover `*.part` files and `.staging\`.
- Files are published oldest first (by modification time).

Delivery is at-least-once. If the network dies after Telegram has accepted the file, or the process dies between send and delete, the post can be duplicated. The publisher cannot lose a file without a record in `_failed\`.

## Tests

```bat
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest tests
```

## Common problems

- **No access to PUBLISH_CHAT_ID** — the publisher bot is not a channel admin, or the id is wrong. Files stay in the queue and go out once the rights are fixed.
- **YouTube or Instagram asks you to sign in** — export browser cookies to `cookies.txt` (Netscape format) and set `YTDLP_COOKIES_FILE`. Update yt-dlp regularly: `.venv\Scripts\python.exe -m pip install -U yt-dlp`.
- **yt-dlp downloaded nothing** — every video format is over the limit. The Bot API does not accept more than 50 MB.
