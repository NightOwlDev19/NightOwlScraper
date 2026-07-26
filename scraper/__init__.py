"""
scraper/__init__.py
-------------------
Public API for the NightOwlScraper scraper package.

Usage
-----
    from scraper import ScraperEngine, ScrapeRequest, ScrapeOptions, ExportFormat

    async with ScraperEngine() as engine:
        result = await engine.scrape(
            ScrapeRequest(
                url="https://example.com",
                options=ScrapeOptions(formats=[ExportFormat.IMAGE, ExportFormat.MD]),
            ),
            job_id="test-01",
            output_base=Path("output"),
        )
        print(result.meta.title)
        for export in result.exports:
            print(export.format, export.path, export.size_bytes)
"""

from scraper.engine import ScraperEngine, trigger_manual_capture, trigger_cancel_job, get_active_session
from scraper.models import (
    ExportFormat,
    ExportedFile,
    ImageFormat,
    PageMeta,
    PageSize,
    ScrapeOptions,
    ScrapeRequest,
    ScrapeResult,
)

__all__ = [
    "ScraperEngine",
    "trigger_manual_capture",
    "trigger_cancel_job",
    "ScrapeRequest",
    "ScrapeOptions",
    "ScrapeResult",
    "ExportFormat",
    "ExportedFile",
    "ImageFormat",
    "PageMeta",
    "PageSize",
]
