"""Application entry point: wires the scanner and the Telegram bot together."""
import asyncio
import logging
from datetime import datetime, timezone

from config import Config, ConfigError
from models import Project
from notifier import Notifier
from project_manager import ProjectManager
from sheets import SheetsClient
from storage import Storage
from telegram_bot import TelegramBot
from twitter_client import TwitterClient

logger = logging.getLogger(__name__)


class MonitorApp:
    def __init__(self):
        self.cfg = Config()
        self.cfg.validate()
        logging.basicConfig(
            level=getattr(logging, self.cfg.log_level, logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )

        self.storage = Storage(self.cfg.projects_path, self.cfg.cache_path)
        self.pm = ProjectManager(self.storage)
        self.sheets = SheetsClient(self.cfg.google_creds_path)
        self.notifier = Notifier(self.cfg.bot_token, min_interval=self.cfg.notify_min_interval)
        self.cache = self.storage.load_cache()
        self.twitter = TwitterClient(
            cookie_path=self.cfg.cookie_path,
            profile_dir=self.cfg.chrome_profile_dir,
            headless=self.cfg.headless,
            scroll_count=self.cfg.scroll_count,
        )
        self.bot = TelegramBot(
            self.cfg.bot_token, self.cfg.admin_ids, self.pm, self.storage, self.sheets, self.notifier, self
        )

    # ------------------------------------------------------------- cache

    def load_seen(self):
        return set(self.cache.get("sent", []))

    def save_seen(self, seen):
        self.cache["sent"] = list(seen)
        self.storage.save_cache(self.cache)

    # --------------------------------------------------------- usernames

    def _get_usernames(self, project: Project):
        """Combine usernames managed through Telegram with the ones listed
        in the linked Google Sheet, if any. A failure to read the sheet no
        longer aborts the whole project — it just falls back to the
        Telegram-managed list."""
        names = set(project.usernames)

        if project.source_sheet_id and project.source_ws_title:
            try:
                sh = self.sheets.open_by_key(project.source_sheet_id)
                ws = sh.worksheet(project.source_ws_title)
                values = self.sheets.col_values(ws, 1)
                names.update(
                    v.strip().lstrip("@") for v in values
                    if v.strip() and v.strip().lower() != "username"
                )
            except Exception:
                logger.exception(
                    "Could not read source sheet for project '%s'; using Telegram-managed usernames only.",
                    project.name,
                )

        return sorted(names)

    # -------------------------------------------------------------- scan

    def run_scan_once(self):
        seen = self.load_seen()

        for project in self.pm.list_projects():
            if not project.enabled:
                continue
            try:
                self._scan_project(project, seen)
            except Exception:
                # One misconfigured or temporarily-broken project (bad sheet
                # ID, dead worksheet, etc.) must not stop every other
                # project from being scanned.
                logger.exception("Scan failed for project '%s'; continuing with other projects.", project.name)

        self.save_seen(seen)

    def _scan_project(self, project: Project, seen: set):
        compiled = self.pm.compiled_regexes(project.name)
        if not compiled:
            return

        usernames = self._get_usernames(project)
        if not usernames:
            return

        ws = None
        if project.sent_sheet_id:
            ws = self.sheets.get_or_create_ws(
                project.sent_sheet_id,
                project.sent_ws_title,
                header=["timestamp_local", "username", "tweet_link", "project", "regex"],
            )
        rows_to_append = []
        now = datetime.now(timezone.utc)

        for username in usernames:
            try:
                tweets = self.twitter.get_tweets(username)
            except Exception:
                logger.exception("Failed to fetch tweets for @%s (project '%s')", username, project.name)
                continue

            for tw in tweets:
                link = tw["link"]
                if not link or link in seen:
                    continue

                age_seconds = (now - tw["created_at"]).total_seconds()
                if project.max_age_seconds and age_seconds > project.max_age_seconds:
                    seen.add(link)  # too old to alert on; don't re-check it every scan
                    continue

                matched = next((rx.pattern for rx in compiled if rx.search(tw["text"])), None)
                if not matched:
                    continue

                ts_local = tw["created_at"].astimezone().strftime("%Y-%m-%d %H:%M:%S")
                msg = f"🔔 <b>@{self.notifier.escape(username)}</b>\n{link}"
                for chat_id in project.chat_ids:
                    self.notifier.send(chat_id, msg)

                rows_to_append.append([ts_local, username, link, project.name, matched])
                seen.add(link)

        if ws is not None and rows_to_append:
            self.sheets.append_rows(ws, rows_to_append)

    # -------------------------------------------------------------- run

    async def run(self):
        loop = asyncio.get_running_loop()
        # Selenium login (including the up-to-3-minute manual-login wait on
        # first run) is blocking; running it in the event loop directly
        # would freeze Telegram bot polling until it finished.
        await loop.run_in_executor(None, self.twitter.login)

        app = self.bot.build_app()
        asyncio.create_task(self._monitor_loop(loop))
        await app.initialize()
        await app.start()
        await app.updater.start_polling()
        await app.updater.idle()

    async def _monitor_loop(self, loop):
        while True:
            try:
                await loop.run_in_executor(None, self.run_scan_once)
            except Exception:
                logger.exception("Unexpected error in monitor loop")
            await asyncio.sleep(self.cfg.scan_interval_seconds)


def main():
    try:
        app = MonitorApp()
    except ConfigError as exc:
        raise SystemExit(f"Configuration error: {exc}")
    asyncio.run(app.run())


if __name__ == "__main__":
    main()
