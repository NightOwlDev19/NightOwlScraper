"""
scraper/run-scraper-test.py
---------------------------
Quick CLI test runner for the scraper core.
Usage:
    python scraper/run-scraper-test.py <url> [--formats image pdf mhtml md] [--output ./output]

Example:
    python scraper/run-scraper-test.py https://example.com --formats image md
    python scraper/run-scraper-test.py https://example.com --formats image pdf mhtml md --full-page
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Make sure the project root is on sys.path when run directly
# __file__ is now inside scraper/, so .parent.parent reaches the project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scraper import (
    ExportFormat,
    ScraperEngine,
    ScrapeOptions,
    ScrapeRequest,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="NightOwlScraper — scrape a URL and export to multiple formats"
    )
    parser.add_argument("url", help="URL to scrape")
    parser.add_argument(
        "--formats",
        nargs="+",
        choices=["image", "pdf", "mhtml", "md"],
        default=["image"],
        metavar="FORMAT",
        help="Export formats: image pdf mhtml md (default: image)",
    )
    parser.add_argument(
        "--output",
        default="./output",
        help="Output directory (default: ./output)",
    )
    parser.add_argument(
        "--full-page",
        action="store_true",
        default=True,
        help="Capture full scrollable page (default: True)",
    )
    parser.add_argument(
        "--job-id",
        default=None,
        help="Custom job ID (default: auto-generated from URL)",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    formats = [ExportFormat(f) for f in args.formats]

    # Auto job-id from URL slug if not provided
    if args.job_id:
        job_id = args.job_id
    else:
        from scraper.utils import url_to_filename
        import uuid
        job_id = f"{url_to_filename(args.url)}-{uuid.uuid4().hex[:6]}"

    output_base = Path(args.output)

    request = ScrapeRequest(
        url=args.url,
        options=ScrapeOptions(
            formats=formats,
            full_page=args.full_page,
        ),
    )

    print(f"\n[NightOwlScraper]")
    print(f"   URL     : {args.url}")
    print(f"   Formats : {[f.value for f in formats]}")
    print(f"   Job ID  : {job_id}")
    print(f"   Output  : {output_base / job_id}\n")

    async with ScraperEngine() as engine:
        result = await engine.scrape(request, job_id=job_id, output_base=output_base)

    if not result.success:
        print(f"[FAILED] Scrape failed: {result.error}")
        sys.exit(1)

    print(f"[DONE]")
    if result.meta:
        print(f"   Title   : {result.meta.title}")
        print(f"   Links   : {result.meta.num_links} / Images: {result.meta.num_images}")
    print()
    for export in result.exports:
        size_kb = export.size_bytes / 1024
        print(f"   [{export.format.value.upper():5}]  {export.path.name}  ({size_kb:.1f} KB) ({export.path})") 
    print()


if __name__ == "__main__":
    asyncio.run(main())
