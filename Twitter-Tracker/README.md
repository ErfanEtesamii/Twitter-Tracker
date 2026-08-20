# Twitter/X Monitor Bot

A Telegram-controlled bot that watches a list of Twitter/X accounts, matches
their tweets against per-project regex rules, and forwards hits to Telegram
— with the account list and rules manageable entirely from Telegram, plus
optional Google Sheets integration for both the source list and a sent-tweet
log.

---

## Overview

Instead of one hardcoded script, the bot is organized around **projects**:
each project has its own tracked accounts, its own regex rules, and its own
Telegram destinations, so several unrelated monitoring jobs can run side by
side. Everything — adding accounts, tweaking regexes, enabling/disabling a
project, checking status — is done through Telegram commands, no redeploys
required.

## Core Features

- Multiple independent monitoring projects.
- Tracked accounts from Telegram commands **and/or** a Google Sheet (merged).
- Project-specific regex rules, HTML-safe Telegram alerts.
- Per-project tweet-age cutoff, so a new project doesn't dump its entire
  history into the chat on the first scan.
- Cache-based deduplication that survives restarts.
- Batched, retrying Google Sheets writes for the sent-tweet log.
- Admin-only Telegram commands with inline-keyboard shortcuts.
- Username import from `.txt`/`.csv` files sent directly to the bot.
- Headless-by-default browser automation (works on a plain VPS).

## Project Structure

```text
twitter-tracker/
├─ main.py             # Entry point: wires everything together, scan loop
├─ config.py            # Env-based configuration + startup validation
├─ models.py             # Project / PendingAction data models
├─ storage.py             # JSON persistence for projects.json and cache.json
├─ project_manager.py     # CRUD + business rules for projects
├─ sheets.py               # Google Sheets client (retrying wrapper over gspread)
├─ twitter_client.py        # Selenium scraper for public tweet timelines
├─ notifier.py                # Telegram outbound messages, rate-limited
├─ telegram_bot.py             # Admin command handlers
├─ utils.py                     # retry decorator, JSON I/O, regex/username helpers
├─ requirements.txt
├─ .env.example
├─ .gitignore
├─ data/                          # created at runtime — secrets & local state
│  ├─ service_account.json
│  ├─ projects.json
│  ├─ cache.json
│  ├─ cookies.pkl
│  └─ chrome_profile/
└─ logs/
```

## How It Works

On startup the bot loads its configuration, reads `projects.json`, and logs
into Twitter/X with a saved Chrome profile and cookie jar (an interactive
login is only needed once). It then starts polling Telegram for admin
commands and, in the background, scans every enabled project on a timer:

1. Build the account list for the project — the manually managed
   `usernames` list, unioned with any usernames found in the linked Google
   Sheet.
2. Scrape each account's recent timeline.
3. Skip tweets already sent, and skip tweets older than the project's
   `max_age_seconds`.
4. Match the remaining tweets against the project's compiled regexes.
5. Send matches to every chat ID configured for the project, and log them
   to the project's "sent" worksheet if one is configured.

A failure scanning one project (bad sheet ID, a blocked profile, a network
hiccup) is logged and skipped — it no longer prevents the other projects
from being scanned in the same cycle.

## Project Format

Each project is stored as a JSON object inside `data/projects.json`:

```json
{
  "name": "recall",
  "enabled": true,
  "source_sheet_id": "YOUR_SOURCE_SHEET_ID",
  "source_ws_title": "list_1",
  "usernames": ["account_one", "account_two"],
  "sent_sheet_id": "YOUR_SENT_SHEET_ID",
  "sent_ws_title": "sent_all",
  "regexes": ["#recall", "#recallnet", "@recallnet", "\\$recall"],
  "chat_ids": ["775753176", "6868791468"],
  "max_age_seconds": 10800
}
```

| Field              | Meaning                                                              |
|---------------------|-----------------------------------------------------------------------|
| `name`              | Project name (used as the identifier in Telegram commands).          |
| `enabled`           | Turns monitoring on/off without deleting the project.                |
| `source_sheet_id`   | Optional Google Sheet ID that also lists usernames (column A).       |
| `source_ws_title`   | Tab name inside that sheet.                                          |
| `usernames`         | Usernames managed directly through Telegram.                         |
| `sent_sheet_id`     | Sheet used to log matched tweets. Leave empty to disable logging.    |
| `sent_ws_title`     | History tab name.                                                    |
| `regexes`           | Patterns tested against tweet text (case-insensitive).               |
| `chat_ids`          | Telegram chats that receive alerts for this project.                 |
| `max_age_seconds`   | Tweets older than this are ignored instead of triggering an alert.   |

`usernames` and the Google Sheet source are **merged**, so you can seed a
project from a spreadsheet and then add or remove individual accounts from
Telegram without touching the sheet, or use either one exclusively.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # then fill in BOT_TOKEN and ADMIN_IDS
python main.py
```

On the very first run, if no `data/cookies.pkl` exists, a browser window
opens (unless `HEADLESS=true`, in which case log in with `HEADLESS=false`
once, then switch back) for a manual Twitter/X login; the session is saved
so future runs don't need it again.

### Environment variables

See `.env.example` for the full list. The important ones:

- `BOT_TOKEN` / `ADMIN_IDS` — required; the bot refuses to start without them.
- `HEADLESS` — run Chrome without a visible window (default: `true`).
- `SCAN_INTERVAL_SECONDS` — how often each project is scanned (default: `120`).
- `NOTIFY_MIN_INTERVAL` — minimum seconds between outgoing Telegram messages.

## Telegram Commands

**Basic**
- `/start`, `/help`, `/projects`, `/status`, `/health`, `/reload`

**Project management**
- `/addproject` — add a new project (prompts for `name|sheet_id|ws_title|chat_id1,chat_id2|regex1,regex2`).
- `/removeproject <name>`, `/enable <name>`, `/disable <name>`

**Regex management**
- `/addregex <project> <regex>`, `/removeregex <project> <regex>`

**Chat management**
- `/setchats <project> <chat1,chat2>` — replace the Telegram destinations.

**Account management**
- `/addusers <project>` — then send usernames (spaces, commas, or newlines).
- `/removeusers <project>` — same, to remove.
- `/importusers <project>` — then send a `.txt`/`.csv` file (one username per line/row).

**Export / broadcast**
- `/export` — download `projects.json`.
- `/broadcast <message>` — send a message to every admin.

All commands except `/start`, `/help`, `/projects`, and `/status` are
restricted to the IDs listed in `ADMIN_IDS`.

## Troubleshooting

**Bot doesn't send alerts** — check the bot token, that `chat_ids` are
correct, the project is `enabled`, the regexes actually match, and that the
account has recent public tweets.

**No usernames are loaded** — check the sheet ID/tab name/permissions if
you're using a sheet, and `/projects` to confirm the Telegram-managed
`usernames` count.

**Duplicate alerts** — check that `data/cache.json` is writable and isn't
being reset between runs.

**Browser/session issues** — delete `data/cookies.pkl` and `data/chrome_profile/`
to force a fresh login if Twitter/X's page structure changes or the session
expires.

---

## Fixes in this pass

This project previously had a working skeleton with several bugs that would
have shown up in real use. All of the following are fixed:

1. **`/addusers`, `/removeusers`, `/importusers` wrote to the wrong field.**
   They appended Twitter usernames into `chat_ids` — the *Telegram* alert
   destination list — instead of anywhere the scanner actually reads tracked
   accounts from. In practice, using these commands silently corrupted a
   project's notification targets and never added a single tracked account.
   `Project` now has a dedicated `usernames` field, and the scanner merges it
   with the Google Sheet source.

2. **Notifications were silently dropped, not delayed.** `Notifier.send()`
   returned `False` and skipped sending if called before `min_interval` had
   elapsed — under normal load (several matches in one scan) this lost real
   alerts with no error or log. It now blocks for the remaining wait instead
   of skipping, and also retries on network errors and on Telegram 429s.

3. **One broken project blocked every project.** `run_scan_once` raised on
   the first unhandled error (e.g. a bad `source_sheet_id`), and since the
   whole call was retried and re-raised, one misconfigured project could
   stop the entire monitoring loop from making progress. Each project is now
   scanned inside its own try/except.

4. **`max_age_seconds` was defined but never used**, so a brand-new project
   could immediately alert on old, already-published tweets that happened
   to match a regex. It's now enforced against each tweet's timestamp.

5. **The Selenium browser blocked the asyncio event loop.** `login()`
   (including the up-to-several-minute manual first-login wait) and the
   periodic scan both ran synchronously inside the async runtime, freezing
   Telegram bot polling for their entire duration. Both now run in a thread
   executor.

6. **No headless mode.** The browser always launched with a visible window,
   which crashes on a typical headless server. Headless mode is now the
   default (`HEADLESS=true`), with an easy opt-out for interactive login.

7. **Unescaped text in HTML-mode Telegram messages.** A username containing
   `<`, `>`, or `&` would break `parse_mode="HTML"` delivery. Alert text is
   now HTML-escaped.

8. **File-upload path didn't ensure its directory existed**, so `/importusers`
   could fail with a `FileNotFoundError` on a fresh install before `data/`
   had been created for any other reason. Uploads now go to a dedicated,
   always-created `data/uploads/` directory and are cleaned up afterward.

9. **Leaked file handles** in `/export` (`open(...)` without `close()`).
   Now uses context managers throughout.

10. **Dead dependency**: `pydantic` was listed in `requirements.txt` but
    never used (the models are plain dataclasses) — removed.

11. **No `.gitignore`**, despite the README instructing users to keep
    `data/` and `.env` private. Added one covering secrets, local state, and
    standard Python/editor noise.

12. **Minor robustness**: `save_json` now writes atomically (temp file +
    rename) so a crash mid-write can't corrupt `projects.json` or
    `cache.json`; `ProjectManager` ignores unknown/removed fields instead of
    crashing on schema drift; tweet scraping uses an explicit wait for the
    timeline to load instead of a fixed `sleep`, and reports (rather than
    silently swallowing) a profile that returned no tweets.
