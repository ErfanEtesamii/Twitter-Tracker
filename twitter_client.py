"""Selenium-based scraper for public tweet timelines.

Uses a persisted Chrome profile + cookie jar so the bot only needs an
interactive login once. Runs headless by default, which is required for
any server without a display (the original code always launched a visible
browser window and would crash on a headless VPS).
"""
import logging
import os
import pickle
import re
import time
from datetime import datetime, timezone

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from utils import ensure_parent_dir, retry

logger = logging.getLogger(__name__)

TWEET_XPATH = '//article[@data-testid="tweet"]'


class TwitterClient:
    def __init__(self, cookie_path="data/cookies.pkl", profile_dir="data/chrome_profile",
                 headless=True, scroll_count=5):
        self.cookie_path = cookie_path
        self.profile_dir = profile_dir
        self.headless = headless
        self.scroll_count = scroll_count
        ensure_parent_dir(self.cookie_path)
        os.makedirs(self.profile_dir, exist_ok=True)
        self.driver = self._build_driver()

    def _build_driver(self):
        options = Options()
        if self.headless:
            options.add_argument("--headless=new")
            options.add_argument("--window-size=1400,2000")
        else:
            options.add_argument("--start-maximized")
        options.add_argument(f"--user-data-dir={os.path.abspath(self.profile_dir)}")
        options.add_argument("--profile-directory=Default")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        return webdriver.Chrome(options=options)

    def close(self):
        try:
            self.driver.quit()
        except WebDriverException:
            pass

    @retry(max_attempts=3, delay=2.0)
    def login(self, manual_login_timeout=180):
        """Reuse saved cookies if present; otherwise wait for a manual login.

        `manual_login_timeout` blocks this thread only — callers should run
        `login()` off the asyncio event loop (see main.py) so the rest of the
        app stays responsive during the first-run interactive login.
        """
        if not os.path.exists(self.cookie_path):
            self.driver.get("https://twitter.com/login")
            logger.info(
                "No saved session found. Log in manually in the opened browser "
                "within %ss; cookies will then be saved for future runs.",
                manual_login_timeout,
            )
            time.sleep(manual_login_timeout)
            with open(self.cookie_path, "wb") as f:
                pickle.dump(self.driver.get_cookies(), f)
            return True

        self.driver.get("https://twitter.com/")
        with open(self.cookie_path, "rb") as f:
            cookies = pickle.load(f)
        for cookie in cookies:
            try:
                self.driver.add_cookie(cookie)
            except WebDriverException:
                continue
        self.driver.refresh()
        time.sleep(3)
        return True

    @staticmethod
    def _tweet_id(link):
        m = re.search(r"/status/(\d+)", link or "")
        return m.group(1) if m else ""

    def get_tweets(self, username, scrolls=None):
        scrolls = self.scroll_count if scrolls is None else scrolls
        self.driver.get(f"https://twitter.com/{username}")

        try:
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.XPATH, TWEET_XPATH))
            )
        except TimeoutException:
            logger.warning("No tweets found for @%s (profile empty, private, or blocked).", username)
            return []

        for _ in range(scrolls):
            self.driver.execute_script("window.scrollBy(0, 600);")
            time.sleep(1.2)

        results = []
        for tweet_el in self.driver.find_elements(By.XPATH, TWEET_XPATH):
            try:
                results.append(self._parse_tweet(tweet_el, username))
            except Exception:
                logger.debug("Skipping a tweet element that failed to parse for @%s", username, exc_info=True)
        return results

    def _parse_tweet(self, tweet_el, username):
        try:
            show_more = tweet_el.find_element(By.XPATH, './/button[@data-testid="tweet-text-show-more-link"]')
            show_more.click()
            time.sleep(0.2)
        except Exception:
            pass

        timestamp = tweet_el.find_element(By.XPATH, './/time').get_attribute("datetime")
        link = tweet_el.find_element(By.XPATH, './/a[@role="link" and contains(@href, "/status/")]').get_attribute("href")
        try:
            text = tweet_el.find_element(By.XPATH, './/div[@data-testid="tweetText"]').text
        except Exception:
            text = ""

        created_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone(timezone.utc)
        return {
            "username": username,
            "tweet_id": self._tweet_id(link),
            "link": link,
            "text": text,
            "created_at": created_at,
        }
