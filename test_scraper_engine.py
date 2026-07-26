"""
test_scraper_engine.py
A simple demo run of the NightOwl scraper engine.
Usage: python test_scraper_engine.py [url]
"""

import asyncio, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scraper.models import ExportFormat, ScrapeOptions, ScrapeRequest
from scraper.engine import ScraperEngine

URL = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"

async def main():
    print(f"\n  Scraping: {URL}\n")

    req = ScrapeRequest(
        url=URL,
        options=ScrapeOptions(
            formats=[ExportFormat.IMAGE, ExportFormat.MD, ExportFormat.PDF],
            full_page=True,
            timeout_ms=30000,
        ),
    )

    async with ScraperEngine() as engine:
        result = await engine.scrape(req, job_id="test_run", output_base=Path("./output"))

    if not result.success:
        print(f"  FAILED: {result.error}")
        sys.exit(1)

    print(f"  Title   : {result.meta.title}")
    print(f"  URL     : {result.url}")
    print(f"  Links   : {result.meta.num_links}  |  Images: {result.meta.num_images}")
    print()
    for exp in result.exports:
        kb = exp.size_bytes / 1024
        print(f"  [{exp.format.value.upper():5}]  {exp.path.name}  ({kb:.1f} KB)")
    print()

if __name__ == "__main__":
    asyncio.run(main())
