"""
scraper/models.py
-----------------
Pydantic models shared across the scraper package.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, HttpUrl


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ExportFormat(str, Enum):
    IMAGE = "image"
    PDF   = "pdf"
    MHTML = "mhtml"
    MD    = "md"


class ImageFormat(str, Enum):
    PNG  = "png"
    JPEG = "jpeg"


class PageSize(str, Enum):
    A4     = "A4"
    LETTER = "Letter"
    A3     = "A3"


# ---------------------------------------------------------------------------
# Request / Options models
# ---------------------------------------------------------------------------

class ScrapeOptions(BaseModel):
    """Options controlling how a page is loaded and exported."""

    # Browser behaviour
    user_agent: Optional[str]   = None          # None → Playwright default
    viewport_width: int         = 1280
    viewport_height: int        = 800
    javascript_enabled: bool    = True
    wait_until: str             = "networkidle"  # load | domcontentloaded | networkidle
    extra_wait_ms: int          = 0              # additional ms to wait after load
    timeout_ms: int             = 30000          # default navigation timeout in ms
    headless: bool              = True           # True → headless, False → visible window
    interactive: bool           = False          # True → wait for manual capture trigger in browser/API



    # Export options
    formats: list[ExportFormat] = [ExportFormat.IMAGE]
    full_page: bool             = True

    # Image-specific
    image_format: ImageFormat   = ImageFormat.PNG

    # PDF-specific
    page_size: PageSize         = PageSize.A4
    pdf_print_background: bool  = True


class ScrapeRequest(BaseModel):
    """Top-level scrape job request."""
    url: str                    # validated as URL by the engine
    options: ScrapeOptions      = ScrapeOptions()


# ---------------------------------------------------------------------------
# Result models
# ---------------------------------------------------------------------------

class ExportedFile(BaseModel):
    format: ExportFormat
    path: Path
    size_bytes: int
    url: Optional[str] = None


class PageMeta(BaseModel):
    """Metadata extracted from the scraped page."""
    title: str              = ""
    description: str        = ""
    canonical_url: str      = ""
    language: str           = ""
    num_links: int          = 0
    num_images: int         = 0


class ScrapeResult(BaseModel):
    """Returned by the engine after a completed scrape."""
    url: str
    job_id: str
    success: bool
    error: Optional[str]            = None
    meta: Optional[PageMeta]        = None
    exports: list[ExportedFile]     = []
    created_at: Optional[float]     = None

