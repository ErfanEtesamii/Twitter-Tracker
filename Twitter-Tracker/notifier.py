"""Telegram outbound messaging with rate limiting and HTML escaping.

The original implementation dropped a message outright if it was sent
before `min_interval` had elapsed since the previous one — under normal
load (several matches found in the same scan) this silently lost alerts.
This version waits out the remaining interval instead of skipping the send.
"""
import html
import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, bot_token, min_interval=1.2):
        self.bot_token = bot_token
        self.min_interval = min_interval
        self._last_send = 0.0
        self._lock = threading.Lock()

    def _throttle(self):
        """Block until enough time has passed since the last send."""
        with self._lock:
            wait = self.min_interval - (time.time() - self._last_send)
            if wait > 0:
                time.sleep(wait)
            self._last_send = time.time()

    def send(self, chat_id, text, parse_mode="HTML", retries=3):
        self._throttle()
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {"chat_id": chat_id, "text": text, "parse_mode": parse_mode}

        for attempt in range(1, retries + 1):
            try:
                r = requests.post(url, data=payload, timeout=15)
            except requests.RequestException as exc:
                logger.warning("Telegram send failed (attempt %d/%d): %s", attempt, retries, exc)
                time.sleep(1.5 * attempt)
                continue

            if r.status_code == 200:
                return True

            if r.status_code == 429:
                # Telegram tells us exactly how long to back off.
                retry_after = r.json().get("parameters", {}).get("retry_after", 2)
                logger.warning("Rate limited by Telegram; sleeping %ss", retry_after)
                time.sleep(retry_after + 0.5)
                continue

            logger.error("Telegram sendMessage failed [%s]: %s", r.status_code, r.text)
            return False

        return False

    @staticmethod
    def escape(text):
        """Escape text that will be embedded in an HTML-mode message."""
        return html.escape(str(text), quote=False)

    def send_document(self, chat_id, file_path, caption=""):
        url = f"https://api.telegram.org/bot{self.bot_token}/sendDocument"
        with open(file_path, "rb") as f:
            r = requests.post(
                url,
                data={"chat_id": chat_id, "caption": caption},
                files={"document": f},
                timeout=30,
            )
        if r.status_code != 200:
            logger.error("Telegram sendDocument failed [%s]: %s", r.status_code, r.text)
        return r.status_code == 200
