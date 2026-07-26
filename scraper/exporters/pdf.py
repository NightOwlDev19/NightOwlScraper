"""
scraper/exporters/pdf.py
------------------------
PDF export via Playwright's built-in page.pdf().
Only works with a Chromium browser context.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from playwright.async_api import Page

from scraper.utils import file_size

# Supported named page formats (passed directly to Playwright)
PageSizeLiteral = Literal["A4", "A3", "Letter", "Legal", "Tabloid"]


async def export_pdf(
    page: Page,
    output_path: Path,
    *,
    page_size: PageSizeLiteral = "A4",
    print_background: bool = True,
    margin_px: int = 40,
) -> int:
    """
    Render *page* as a PDF and write it to *output_path*.

    Parameters
    ----------
    page             : Playwright Page object (must already be navigated)
    output_path      : destination .pdf file path
    page_size        : paper format string, e.g. "A4", "Letter"
    print_background : include CSS backgrounds in the PDF
    margin_px        : uniform page margin in pixels

    Returns
    -------
    int : file size in bytes

    Notes
    -----
    PDF generation requires a headless Chromium context; it will raise
    ``playwright._impl._errors.Error`` if used with Firefox or WebKit.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    margin = f"{margin_px}px"

    await page.pdf(
        path=str(output_path),
        format=page_size,
        print_background=print_background,
        margin={
            "top":    margin,
            "right":  margin,
            "bottom": margin,
            "left":   margin,
        },
    )
    return file_size(output_path)
