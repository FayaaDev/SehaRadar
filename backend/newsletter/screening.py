"""Pre-generation screening: health relevance and possible duplicates.

Both checks run after capture. Health relevance requires a positive classifier pass;
unavailable or inconclusive results hold generation for retry. Duplicates remain advisory.

- Relevance: a zero-shot classifier (classifier.dev by default) labels the article; only a
  confident "not health" answer skips generation. Retry always rechecks the classifier.
- Duplicates: a text embedding of the article is compared with articles captured in the last
  days; the closest match above the threshold is shown on the story for the editor to decide.
  Nothing is dropped automatically.
"""

import array
import logging
import math
import os
from urllib.parse import urlsplit

import httpx

from newsletter.images import bounded_json, same_host
from newsletter.services import ServiceError

HEALTH = "public health, medicine or health care"
OTHER = "not about health"
RELEVANCE_INSTRUCTIONS = ("Decide whether this news article is mainly about public health, disease, medicine, "
                          "health care, health policy or health research.")
TEXT_LIMIT = 6000
RELEVANCE_VERSION = "positive-health-v1"
MIN_HEALTH_CONFIDENCE = 0.7


def https_url(name, value):
    try:
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname or url.username or url.password or url.query
                or url.fragment or url.port == 0 or any(ord(c) <= 32 for c in value)):
            raise ValueError
    except ValueError:
        raise ServiceError(f"{name} must be an HTTPS address without credentials or query") from None
    return value.rstrip("/")


def number(name, default, low, high):
    raw = os.getenv(name, "").strip()
    try:
        value = float(raw) if raw else default
        if not low <= value <= high:
            raise ValueError
    except ValueError:
        raise ServiceError(f"{name} must be a number between {low:g} and {high:g}") from None
    return value


def relevance_configuration():
    """(url, key, skip confidence) or None when the filter is off."""
    url = os.getenv("RELEVANCE_FILTER_URL", "").strip()
    if not url:
        return None
    key = os.getenv("CLASSIFY_API_KEY", "").strip() or os.getenv("RELEVANCE_FILTER_API_KEY", "").strip()
    if key and (not key.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in key)):
        raise ServiceError("CLASSIFY_API_KEY contains invalid characters")
    return https_url("RELEVANCE_FILTER_URL", url), key, number("RELEVANCE_SKIP_CONFIDENCE", 0.85, 0.5, 1)


def embedding_configuration():
    """(base, model, key, threshold, window days) or None when duplicate detection is off."""
    model = os.getenv("EMBEDDING_MODEL", "").strip()
    if not model:
        return None
    base = os.getenv("EMBEDDING_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    key = os.getenv("EMBEDDING_API_KEY", "").strip()
    # Reuse the text or image key only for the same provider host; never send a key elsewhere.
    for base_name, key_name in (("LLM_BASE_URL", "LLM_API_KEY"), ("IMAGE_BASE_URL", "IMAGE_API_KEY")):
        if not key and same_host(base, os.getenv(base_name, "https://api.openai.com/v1").strip()):
            key = os.getenv(key_name, "").strip()
    try:
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
                or url.query or url.fragment or url.port == 0 or any(ord(c) <= 32 for c in base)):
            raise ValueError
    except ValueError:
        raise ServiceError("EMBEDDING_BASE_URL must be an HTTP(S) address without credentials or query") from None
    if not key:
        return None  # No credential: duplicates simply are not checked.
    if not key.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in key):
        raise ServiceError("EMBEDDING_API_KEY contains invalid characters")
    return (base, model, key, number("DUPLICATE_THRESHOLD", 0.85, 0.5, 1),
            int(number("DUPLICATE_WINDOW_DAYS", 14, 1, 90)))


def validate():
    """Fail fast at worker start on malformed screening settings."""
    relevance_configuration()
    embedding_configuration()


def article_text(job):
    return (job["source_title"] + "\n\n" + job["raw_content"])[:TEXT_LIMIT]


def check_relevance(client, job, config):
    """Return (skip, health confidence); uncertain/unavailable checks raise for retry."""
    url, key, threshold = config
    try:
        result = bounded_json(client, "POST", url + "/v1/classify", limit=256 * 1024, timeout=30,
                              headers={"Authorization": "Bearer " + key} if key else {},
                               json={"input": article_text(job), "labels": [HEALTH, OTHER],
                                     "instructions": RELEVANCE_INSTRUCTIONS, "share_data": False})["results"][0]
        label, confidence = result["label"], result["confidence"]
        if label not in (HEALTH, OTHER) or type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            raise ValueError
    except (httpx.HTTPError, httpx.InvalidURL, ServiceError, ValueError, KeyError, IndexError, TypeError):
        raise ServiceError("Health classifier unavailable; retry scheduled") from None
    if label == OTHER and confidence >= threshold:
        return True, 1 - confidence
    if label == HEALTH and confidence >= MIN_HEALTH_CONFIDENCE:
        return False, confidence
    raise ServiceError("Health classifier inconclusive; retry scheduled")


def embed(client, job, config):
    """Return the article's embedding as floats, or None when unavailable."""
    base, model, key, _, _ = config
    try:
        data = bounded_json(client, "POST", base + "/embeddings", limit=4 * 1024 * 1024, timeout=60,
                            headers={"Authorization": "Bearer " + key},
                            json={"model": model, "input": article_text(job)})["data"]
        vector = [float(value) for value in data[0]["embedding"]]
        if not 8 <= len(vector) <= 8192 or not all(math.isfinite(value) for value in vector):
            raise ValueError
        return vector
    except (httpx.HTTPError, httpx.InvalidURL, ServiceError, ValueError, KeyError, IndexError, TypeError):
        logging.warning("Embedding unavailable; duplicate check skipped")
        return None


def pack(vector):
    return array.array("f", vector).tobytes()


def unpack(data):
    values = array.array("f")
    values.frombytes(bytes(data))
    return values


def cosine(first, second):
    if len(first) != len(second):
        return 0.0
    dot = sum(a * b for a, b in zip(first, second))
    norm = math.sqrt(sum(a * a for a in first)) * math.sqrt(sum(b * b for b in second))
    return dot / norm if norm else 0.0


def closest(db, job_id, vector, model, window):
    """(job id, similarity) of the most similar recent article that has a story."""
    best = (None, 0.0)
    for row in db.execute("""SELECT j.id,j.embedding FROM newsletter_jobs j
            JOIN newsletter_stories s ON s.job_id=j.id
            WHERE j.id<>%s AND j.embedding IS NOT NULL AND j.embedding_model=%s
            AND j.created_at >= now() - (%s * interval '1 day')""", (job_id, model, window)):
        score = cosine(vector, unpack(row["embedding"]))
        if score > best[1]:
            best = (row["id"], score)
    return best
