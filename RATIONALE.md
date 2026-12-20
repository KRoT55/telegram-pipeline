# Rationale (candidate 3)

Goal: the smallest design that a non-developer can run 24/7 on a home Windows PC
without babysitting. Every decision below favours "fewer moving parts" and
"a failure is visible and never loops forever".

## Key decisions

1. **Folder as the only queue, two independent processes.** The processes share
   nothing except `downloads/` and `shared/` conventions. Either can crash or be
   restarted without affecting the other; the publisher picks up whatever is
   waiting when it comes back.

2. **Uniform `.part` → final rename for both download paths.** A direct download
   streams into `<name>.part`. A yt-dlp download goes into
   `downloads/.staging/<uuid>/` (yt-dlp creates several temp files, and their
   names can't be predicted), then the finished file is moved to `<name>.part` and
   renamed. Everything happens on one volume, so `os.replace` is atomic. The
   `.part` file is created exclusively (`open("xb")`), which also reserves the name
   so two parallel downloads can't pick the same final name.

3. **Polling + stability window instead of filesystem events.** Every
   `POLL_INTERVAL_SECONDS` the publisher lists top-level files, and it acts only once
   `(size, mtime)` hasn't changed for `STABLE_SECONDS`. This also covers files
   that a user copies in by hand through Explorer, not only files from the downloader.

4. **Explicit error taxonomy in the publisher.**
   - *Permanent* (empty, over limit, 413, 400 Bad Request on a document): the file moves to
     `_failed/` together with a `.error.txt` file; optionally the admin gets a DM.
   - *Transient* (network, 5xx, timeouts): exponential backoff (15 s doubling, capped at 10 min). After
     `MAX_UPLOAD_ATTEMPTS` failures the file goes to quarantine. No infinite loops.
   - *Flood control* (429): wait `retry_after`. This doesn't count as an attempt.
   - *Chat/bot misconfiguration* (401/403/404, "chat not found", "not enough
     rights"): **not** the file's fault. The file stays in the queue and the loop
     pauses for 60 s. Without this, one wrong `PUBLISH_CHAT_ID` would push the whole
     queue into quarantine.
   - Files that can't be deleted after a successful send (locked by antivirus, an open
     preview) are remembered by `(size, mtime)` so they aren't posted again, and deletion is retried.

5. **The 50 MB limit is enforced as early as possible.** The downloader refuses
   oversize files using Content-Length, or mid-stream if the server didn't send it, and
   tells yt-dlp to prefer a single-file format under the limit (no ffmpeg needed) and to
   skip larger ones. The publisher re-checks, because files can also arrive by hand.
   Photos over 10 MB and files Telegram rejects as media are sent as documents.

6. **Two layers of restart.** The `run_bot.bat` loop restarts on crash after 10 s. Task
   Scheduler starts it at logon (no admin needed) or at boot via S4U (admin,
   no window). Exit code 2 means "bad `.env`" and stops the loop, so a typo doesn't
   cause an endless restart storm.

7. **Settings live in one frozen dataclass per bot, loaded from `.env` next to the
   code.** Relative paths resolve against the project root rather than the CWD, so
   Task Scheduler's working directory doesn't matter.

## Alternatives considered and rejected

| Alternative | Why rejected |
| --- | --- |
| `watchdog` (filesystem events) | Extra dependency. Windows `ReadDirectoryChangesW` drops events under load and fires several events per rename/copy. We'd still need the stability check and a periodic rescan, so polling alone is simpler and just as fast for this use case. |
| Single process running both bots | A crash or a blocking yt-dlp hang would take down publishing as well. Two processes match the grounding and isolate failures. |
| SQLite / JSON state file for the queue | The folder already *is* the state. A second source of truth can drift from the folder (files deleted by hand, crashes between the two writes). The only in-memory state (retry counters, stuck files) is safe to lose on restart. |
| "Claim" folder (`downloads/.processing/`) before upload | Considered for crash safety. It doesn't prevent duplicates (crash after send = file still unclaimed-or-claimed, same ambiguity), it adds a recovery step on startup, and it hides files from the user. Rejected in favour of documented at-least-once delivery. |
| Sidecar metadata (`file.json` with source URL/title for captions) | Useful later, but it creates a two-file atomicity problem (which file is "ready"?). The v1 caption is a simple `{name}`/`{stem}` template. |
| NSSM / WinSW / pywin32 Windows service | Extra binaries or admin-only installation. Running as a service also complicates per-user paths and logs. Task Scheduler + `.bat` loop ships with Windows and is enough for a home PC. |
| Python-level supervisor (one script spawning both bots) | It duplicates what the `.bat` loop and Task Scheduler already do, and it is itself a single point of failure. |
| yt-dlp for every URL | Slower and heavier for plain file links, and it can mangle names. Direct GET first, with yt-dlp used for known hosts and whenever the server returns HTML, gives the best of both. |
| Merged `bestvideo+bestaudio` formats by default | Requires ffmpeg on PATH, which a typical Windows user doesn't have. Users who install ffmpeg can opt in via `YTDLP_FORMAT`. |
| `requests` + threads in the downloader | aiogram is already asyncio. `httpx.AsyncClient` streams without blocking the bot, and only yt-dlp (blocking by design) goes to `asyncio.to_thread`. |
| Splitting/re-encoding files > 50 MB | Re-encoding needs ffmpeg and changes the content, and split archives make poor channel posts. Out of scope for v1, so oversize files are quarantined with a clear reason. The real fix is a local Bot API server, which the grounding marks out of scope. |
| Sending `.webm`/`.mkv`/`.mov` via `sendVideo` | Telegram only guarantees inline playback for MP4. Other containers go as documents, so they arrive intact instead of failing or showing a broken player. |
| Replying in the chat when the publisher posts | That would require the publisher to know who requested each file (metadata again). The admin DM covers the failure case, which is the one that matters. |

## Known limitations (accepted for v1)

- At-least-once delivery: a timeout after Telegram already accepted the upload can produce a duplicate post.
- Retry counters live in memory, so a restart gives a failing file a fresh set of attempts.
  That is bounded, never infinite.
- `downloads/` must be on the same volume as `.staging/` (it always is, because staging sits inside it).
