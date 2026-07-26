"""
scraper/exporters/image.py
--------------------------
Screenshot export — PNG or JPEG, full-page or viewport clip.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from playwright.async_api import Page

from scraper.utils import file_size


async def export_image(
    page: Page,
    output_path: Path,
    *,
    full_page: bool = True,
    fmt: Literal["png", "jpeg"] = "png",
    jpeg_quality: int = 90,
) -> int:
    """
    Capture a screenshot of *page* and write it to *output_path*.

    Parameters
    ----------
    page        : Playwright Page object (must already be navigated)
    output_path : destination file path (extension is set by caller)
    full_page   : if True, captures the entire scrollable page;
                  if False, captures only the current viewport
    fmt         : "png" (lossless) or "jpeg" (smaller, lossy)
    jpeg_quality: quality 0-100, only used when fmt="jpeg"

    Returns
    -------
    int : file size in bytes
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    screenshot_kwargs: dict = {
        "path": str(output_path),
        "full_page": full_page,
        "type": fmt,
    }

    if fmt == "jpeg":
        screenshot_kwargs["quality"] = jpeg_quality

    await page.screenshot(**screenshot_kwargs)
    return file_size(output_path)
