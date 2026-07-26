"""
scraper/exporters/mhtml.py
--------------------------
MHTML (MIME HTML) archive export via Chrome DevTools Protocol (CDP).

CDP command: Page.captureSnapshot
Returns the full page — including all sub-resources (images, CSS, fonts) —
encoded as a single MHTML string.
"""

from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page

from scraper.utils import file_size


async def export_mhtml(page: Page, output_path: Path) -> int:
    """
    Capture a complete MHTML snapshot of *page* and write it to *output_path*.

    Uses the low-level CDP ``Page.captureSnapshot`` command which is only
    available in Chromium-based browser contexts.

    Parameters
    ----------
    page        : Playwright Page object (must already be navigated)
    output_path : destination .mhtml file path

    Returns
    -------
    int : file size in bytes

    Raises
    ------
    playwright._impl._errors.Error
        If the browser context is not Chromium (Firefox / WebKit lack CDP).
    RuntimeError
        If the CDP response doesn't contain the expected "data" key.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Access the underlying CDP session for this page
    cdp_session = await page.context.new_cdp_session(page)

    try:
        result = await cdp_session.send("Page.captureSnapshot", {"format": "mhtml"})
    finally:
        await cdp_session.detach()

    mhtml_data: str = result.get("data", "")
    if not mhtml_data:
        raise RuntimeError("CDP Page.captureSnapshot returned empty data")

    # Write in binary mode to preserve the CRLF (\r\n) line endings that CDP
    # returns — write_text() in text mode adds an extra \r on Windows,
    # producing \r\r\n which corrupts the MHTML MIME structure.
    output_path.write_bytes(mhtml_data.encode("utf-8"))
    return file_size(output_path)
