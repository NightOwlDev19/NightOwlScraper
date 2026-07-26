"""
scraper/utils.py
----------------
Shared helper utilities for the scraper package.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse


# ---------------------------------------------------------------------------
# Filename helpers
# ---------------------------------------------------------------------------

def sanitize_filename(name: str, max_length: int = 64, replacement: str = "_") -> str:
    """
    Convert an arbitrary string into a safe filesystem filename.

    - Normalises unicode to ASCII where possible
    - Strips all characters that are not alphanumeric, dash, dot, or underscore
    - Collapses consecutive replacements
    - Trims to max_length
    """
    # Normalise unicode (ä → a, etc.)
    name = unicodedata.normalize("NFKD", name)
    name = name.encode("ascii", "ignore").decode("ascii")

    # Replace unsafe characters
    name = re.sub(r"[^\w\-.]", replacement, name)

    # Collapse repeated replacements
    name = re.sub(rf"{re.escape(replacement)}+", replacement, name)

    # Strip leading/trailing replacements
    name = name.strip(replacement)

    return name[:max_length] or "page"


def url_to_filename(url: str) -> str:
    """Derive a short, readable filename stem from a URL."""
    parsed = urlparse(url)
    host   = parsed.netloc.replace("www.", "")
    path   = parsed.path.strip("/").replace("/", "_")
    stem   = f"{host}_{path}" if path else host
    return sanitize_filename(stem, max_length=48) or "page"


# ---------------------------------------------------------------------------
# Output directory helpers
# ---------------------------------------------------------------------------

def ensure_output_dir(base_output: Path, job_id: str) -> Path:
    """
    Create and return ``base_output / job_id``.
    Raises RuntimeError if the path exists but is not a directory.
    """
    job_dir = base_output / job_id
    if job_dir.exists() and not job_dir.is_dir():
        raise RuntimeError(f"Output path exists but is not a directory: {job_dir}")
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def file_size(path: Path) -> int:
    """Return the size of a file in bytes, or 0 if it doesn't exist."""
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------

_URL_RE = re.compile(
    r"^https?://"                    # scheme
    r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+)"  # rest
    r"$",
    re.IGNORECASE,
)


def is_valid_url(url: str) -> bool:
    """Return True if *url* looks like a reachable HTTP/HTTPS URL."""
    return bool(_URL_RE.match(url.strip()))
