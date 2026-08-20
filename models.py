"""Data models for the monitor bot."""
from dataclasses import dataclass, field
from typing import List


@dataclass
class Project:
    name: str
    enabled: bool = True

    # Twitter/X accounts to track can come from a Google Sheet and/or be
    # managed directly through Telegram (/addusers, /removeusers, /importusers).
    # Both sources are merged at scan time.
    source_sheet_id: str = ""
    source_ws_title: str = ""
    usernames: List[str] = field(default_factory=list)

    # Where matched tweets are logged.
    sent_sheet_id: str = ""
    sent_ws_title: str = "sent_all"

    # Matching rules.
    regexes: List[str] = field(default_factory=list)

    # Telegram destinations that receive alerts for this project.
    chat_ids: List[str] = field(default_factory=list)

    # Tweets older than this (in seconds) are ignored, so a fresh project
    # doesn't flood chats with historical matches on its first scan.
    max_age_seconds: int = 10800


@dataclass
class PendingAction:
    action: str
    project: str = ""
    extra: dict = field(default_factory=dict)
