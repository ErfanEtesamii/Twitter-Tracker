"""Small shared helpers: retrying, JSON persistence, and safe regex compilation."""
import re
import time
import json
import logging
from pathlib import Path
from functools import wraps

logger = logging.getLogger(__name__)


def retry(max_attempts=3, delay=1.0, backoff=2.0, exceptions=(Exception,)):
    """Retry a function on failure with exponential backoff.

    Re-raises the last exception if every attempt fails, and logs each
    intermediate failure so retries are visible instead of silent.
    """

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            current_delay = delay
            last_exc = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except exceptions as exc:
                    last_exc = exc
                    if attempt < max_attempts:
                        logger.warning(
                            "%s failed (attempt %d/%d): %s — retrying in %.1fs",
                            fn.__name__, attempt, max_attempts, exc, current_delay,
                        )
                        time.sleep(current_delay)
                        current_delay *= backoff
            raise last_exc

        return wrapper

    return decorator


def ensure_parent_dir(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)


def load_json(path, default):
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("Failed to read %s (%s); falling back to default.", path, exc)
        return default


def save_json(path, data):
    ensure_parent_dir(path)
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)  # atomic on POSIX — avoids a truncated file if the process dies mid-write


def safe_regex_list(patterns):
    """Compile a list of regex strings, silently skipping invalid ones."""
    compiled = []
    for pattern in patterns:
        try:
            compiled.append(re.compile(pattern, re.IGNORECASE))
        except re.error as exc:
            logger.warning("Skipping invalid regex %r: %s", pattern, exc)
    return compiled


def normalize_usernames(raw_items):
    """Turn a list of raw strings (possibly with '@' prefixes/whitespace) into
    a clean, order-preserving, de-duplicated list of usernames."""
    seen = set()
    out = []
    for item in raw_items:
        name = item.strip().lstrip("@")
        if not name or name.lower() == "username":
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def split_free_text_usernames(text):
    """Split usernames a user typed separated by spaces, commas, or newlines."""
    raw = text.replace("\n", ",").replace(" ", ",")
    return normalize_usernames(raw.split(","))
