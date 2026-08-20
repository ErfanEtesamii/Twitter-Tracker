"""Application configuration loaded from environment variables (.env)."""
import os
from dotenv import load_dotenv

load_dotenv()


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""


class Config:
    def __init__(self):
        self.bot_token = os.getenv("BOT_TOKEN", "").strip()
        self.admin_ids = self._parse_id_list(os.getenv("ADMIN_IDS", ""))

        self.google_creds_path = os.getenv("GOOGLE_CREDS_PATH", "data/service_account.json")
        self.projects_path = os.getenv("PROJECTS_PATH", "data/projects.json")
        self.cache_path = os.getenv("CACHE_PATH", "data/cache.json")
        self.log_level = os.getenv("LOG_LEVEL", "INFO").upper()

        # Twitter scraping
        self.cookie_path = os.getenv("COOKIE_PATH", "data/cookies.pkl")
        self.chrome_profile_dir = os.getenv("CHROME_PROFILE_DIR", "data/chrome_profile")
        self.headless = self._parse_bool(os.getenv("HEADLESS", "true"))
        self.scroll_count = int(os.getenv("SCROLL_COUNT", "5"))

        # Scan loop
        self.scan_interval_seconds = int(os.getenv("SCAN_INTERVAL_SECONDS", "120"))

        # Telegram outbound rate limiting (seconds between messages)
        self.notify_min_interval = float(os.getenv("NOTIFY_MIN_INTERVAL", "1.2"))

    @staticmethod
    def _parse_id_list(raw):
        return [x.strip() for x in raw.split(",") if x.strip()]

    @staticmethod
    def _parse_bool(raw):
        return str(raw).strip().lower() not in ("0", "false", "no", "off")

    def validate(self):
        """Fail fast with a clear message instead of crashing deep in the app."""
        missing = []
        if not self.bot_token:
            missing.append("BOT_TOKEN")
        if not self.admin_ids:
            missing.append("ADMIN_IDS")
        if missing:
            raise ConfigError(
                f"Missing required configuration: {', '.join(missing)}. "
                "Copy .env.example to .env and fill in the values."
            )
