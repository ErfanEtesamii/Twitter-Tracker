# Twitter-Tracker: Telegram-controlled X/Twitter monitor

A bot that watches a list of Twitter/X accounts, matches their tweets against per-project regex rules and forwards the hits to Telegram. The account list and the rules are managed entirely from Telegram, with optional Google Sheets integration for both the source list and a log of sent tweets.

## Overview

The bot is organized around **projects**. Each project has its own tracked accounts, its own regex rules and its own Telegram destinations, so several unrelated monitoring jobs run side by side. Adding accounts, changing regexes, enabling or disabling a project and checking status are all Telegram commands, with no redeploy.

## Features

- Multiple independent monitoring projects.
- Tracked accounts from Telegram commands and/or a Google Sheet (merged).
- Project-specific regex rules and HTML-safe Telegram alerts.
- Per-project tweet-age cutoff (`max_age_seconds`), so a new project does not dump its history into the chat on the first scan.
- Cache-based deduplication that survives restarts.
- Batched, retrying Google Sheets writes for the sent-tweet log.
- Admin-only commands with inline-keyboard shortcuts.
- Username import from `.txt` / `.csv` files sent to the bot.
- Headless browser automation by default (works on a plain VPS).
- A failure in one project (bad sheet id, blocked profile, network error) is logged and skipped; the other projects still run.

## How it works

On startup the bot loads its configuration, reads `projects.json`, and logs into Twitter/X with a saved Chrome profile and cookie jar (an interactive login is needed only once). It then polls Telegram for admin commands and scans every enabled project on a timer:

1. Build the account list: the manually managed usernames plus any usernames in the linked Google Sheet.
2. Scrape each account's recent timeline with Selenium.
3. Skip tweets already sent and tweets older than `max_age_seconds`.
4. Match the rest against the project's compiled regexes.
5. Send matches to every chat id of the project and log them to the project's "sent" worksheet, if one is configured.

## Project format

Each project is a JSON object in `data/projects.json`:

```json
{
  "name": "example",
  "enabled": true,
  "source_sheet_id": "YOUR_SOURCE_SHEET_ID",
  "source_ws_title": "list_1",
  "usernames": ["account_one", "account_two"],
  "sent_sheet_id": "YOUR_SENT_SHEET_ID",
  "sent_ws_title": "sent_all",
  "regexes": ["#example", "@example", "\\$example"],
  "chat_ids": ["111111111", "222222222"],
  "max_age_seconds": 10800
}
```

| Field | Meaning |
|---|---|
| `name` | Project name, used as the identifier in Telegram commands |
| `enabled` | Turns monitoring on or off without deleting the project |
| `source_sheet_id` | Optional Google Sheet that also lists usernames (column A) |
| `source_ws_title` | Tab name inside that sheet |
| `usernames` | Usernames managed directly through Telegram |
| `sent_sheet_id` | Sheet used to log matched tweets (empty = no logging) |
| `sent_ws_title` | Tab name for that history |
| `regexes` | Patterns tested against tweet text (case-insensitive) |
| `chat_ids` | Telegram chats that receive alerts for this project |
| `max_age_seconds` | Tweets older than this are ignored |

`usernames` and the Google Sheet source are merged, so you can seed a project from a spreadsheet and then add or remove single accounts from Telegram, or use either source on its own.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env     # then fill in BOT_TOKEN and ADMIN_IDS
python main.py
```

On the first run, if `data/cookies.pkl` does not exist, a browser window opens for a manual Twitter/X login (with `HEADLESS=true`, log in once with `HEADLESS=false`, then switch back). The session is saved for later runs.

Main environment variables (full list in `.env.example`):

- `BOT_TOKEN`, `ADMIN_IDS`: required; the bot refuses to start without them.
- `HEADLESS`: run Chrome without a visible window (default `true`).
- `SCAN_INTERVAL_SECONDS`: how often each project is scanned (default `120`).
- `NOTIFY_MIN_INTERVAL`: minimum seconds between outgoing Telegram messages.

## Telegram commands

- Basic: `/start`, `/help`, `/projects`, `/status`, `/health`, `/reload`
- Projects: `/addproject`, `/removeproject <name>`, `/enable <name>`, `/disable <name>`
- Regexes: `/addregex <project> <regex>`, `/removeregex <project> <regex>`
- Chats: `/setchats <project> <chat1,chat2>`
- Accounts: `/addusers <project>`, `/removeusers <project>`, `/importusers <project>` (then send usernames or a `.txt` / `.csv` file)
- Export and broadcast: `/export` (download `projects.json`), `/broadcast <message>`

All commands except `/start`, `/help`, `/projects` and `/status` are restricted to the ids in `ADMIN_IDS`.

## Project structure

```
twitter-tracker/
  main.py              entry point and scan loop
  config.py            env-based configuration and startup validation
  models.py            Project / PendingAction data models
  storage.py           JSON persistence (projects.json, cache.json)
  project_manager.py   CRUD and business rules for projects
  sheets.py            Google Sheets client (retrying wrapper over gspread)
  twitter_client.py    Selenium scraper for public tweet timelines
  notifier.py          rate-limited Telegram messages
  telegram_bot.py      admin command handlers
  utils.py             retry decorator, JSON I/O, regex and username helpers
  data/                created at runtime: secrets and local state
  logs/
```

## Troubleshooting

- **No alerts:** check the bot token, the project's `chat_ids`, that the project is enabled, that the regexes actually match and that the accounts have recent public tweets.
- **No usernames loaded:** check the sheet id, tab name and permissions, and run `/projects` to see the count of Telegram-managed usernames.
- **Duplicate alerts:** make sure `data/cache.json` is writable and not reset between runs.
- **Browser or session problems:** delete `data/cookies.pkl` and `data/chrome_profile/` to force a fresh login (needed if X changes its page structure or the session expires).

## Notes

The scraper reads public timelines through the browser, so it depends on X's page structure and can break when that changes.