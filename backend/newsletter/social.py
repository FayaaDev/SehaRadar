"""Retired individual-article social sends; retain configuration inventory compatibility."""

import hashlib
import os
import re
from urllib.parse import urlsplit

from newsletter.services import ServiceError


def targets():
    """{hash: (url, host)} from SOCIAL_WEBHOOK_URLS (HTTPS, separated by spaces or commas)."""
    found = {}
    for value in re.split(r"[\s,]+", os.getenv("SOCIAL_WEBHOOK_URLS", "").strip()):
        if not value:
            continue
        try:
            url = urlsplit(value)
            if (url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment
                    or url.port == 0 or len(value) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in value)):
                raise ValueError
        except ValueError:
            raise ServiceError("SOCIAL_WEBHOOK_URLS must list HTTPS webhook addresses separated by spaces or commas") from None
        found[hashlib.sha256(value.encode()).hexdigest()] = (value, url.hostname)
    return found


def social_error():
    try:
        targets()
    except ServiceError as exc:
        return str(exc)
    return None


def enqueue(db, found):
    """Retired: leave historical targets and deliveries untouched."""
    return None


def process_social():
    """Retired worker hook; never send or alter queued deliveries."""
    return False


def request_send(story_id, resend=False):
    """Reject individual article sends, including explicit resends."""
    raise ValueError("Individual article social sends are retired")
